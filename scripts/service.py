"""本机服务进程。只管理本次创建的 Mosquitto 子进程和项目专属 MySQL。"""
import json
import logging
import msvcrt
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import mysql.connector
from waitress import create_server

from app import database
from app.lab import Lab, LabError
from app.web import create_app
from scripts import mysql_lab

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "instance"
CONTROL = RUNTIME / "station.json"
LOG = logging.getLogger(__name__)


def can_bind(port):
    with socket.socket() as conn:
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            conn.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def free_port(requested, defaults):
    for port in ((requested,) if requested else defaults):
        if 0 < port < 65536 and can_bind(port):
            return port
    raise RuntimeError(f"本机端口不可用：{requested or defaults}。未停止任何占用进程。")


def find_broker():
    file = RUNTIME / "mosquitto.path"
    paths = [os.getenv("MOSQUITTO_EXE"), file.read_text(encoding="utf-8-sig").strip() if file.exists() else None,
             ROOT / "resources/tools/mosquitto/mosquitto.exe",
             Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "mosquitto/mosquitto.exe",
             shutil.which("mosquitto")]
    for item in paths:
        if item and Path(item).is_file() and Path(item).name.lower() == "mosquitto.exe":
            return Path(item).resolve()
    raise RuntimeError("找不到 mosquitto.exe，请配置 MOSQUITTO_EXE，详见 README。")


class Broker:
    def __init__(self, port):
        self.port = port
        self.proc = None
        self.execution = find_broker()
        self.lock = threading.Lock()

    def ready(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            if self.ready():
                return
            if not can_bind(self.port):
                raise RuntimeError("代理端口已被其他程序占用。")
            data = (ROOT / "config/mosquitto.conf").read_text(encoding="utf-8")
            config = RUNTIME / f"broker-{self.port}.conf"
            data = data.replace("listener 1883 127.0.0.1", f"listener {self.port} 127.0.0.1")
            config.write_text(data, encoding="utf-8")
            with (RUNTIME / "broker.log").open("ab") as log:
                self.proc = subprocess.Popen(
                    [str(self.execution), "-c", config.name], cwd=RUNTIME,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            deadline = time.monotonic() + 8
            while self.ready() and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=0.3):
                        return
                except OSError:
                    time.sleep(0.12)
            self._stop()
            raise RuntimeError("消息代理启动失败，详见 instance/broker.log。")

    def _stop(self):
        if self.ready():
            # 代理只在内存中保留值，持久历史由 MySQL 管理。
            self.proc.terminate()
            self.proc.wait(timeout=8)

    def stop(self):
        with self.lock:
            self._stop()


def ensure_database():
    if not database.INSTANCE.exists():
        mysql_lab.initialize()
    try:
        mysql_lab.verify_instance(database.check_connection())
    except mysql.connector.Error as exc:
        if exc.errno not in (2002, 2003):
            raise
        mysql_lab.start()
        return True
    return False


def serve(web_port=None, mqtt_port=None):
    RUNTIME.mkdir(exist_ok=True)
    # 同一个目录只能有一个写入进程。进程退出后 Windows 自动释放锁。
    with (RUNTIME / "station.lock").open("a+b") as gate:
        gate.seek(0)
        try:
            msvcrt.locking(gate.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("实验站已在运行或启动中，请稍后重试。") from exc
        _run(web_port, mqtt_port)


def _run(web_port, mqtt_port):
    address = free_port(web_port, (80, 5050, 5051))
    mqtt = free_port(mqtt_port, (1883, 18883, 18884))
    if mqtt == address:
        raise ValueError("网页和 MQTT 不能使用同一端口")
    broker = Broker(mqtt)
    quit_event = threading.Event()
    key = secrets.token_urlsafe(32)
    sid = secrets.token_hex(12)
    start_db = False
    server = lab = None

    def control(secret, data):
        if not secrets.compare_digest(secret.encode(), key.encode()) or not isinstance(data, dict):
            raise LabError("无效的管理请求。", 403)
        action = data.get("action")
        if action == "stop":
            quit_event.set()
            return "正在关闭实验站。"
        if action == "broker-off":
            broker.stop()
            return "项目代理已停止。"
        if action == "broker-on":
            broker.start()
            return "项目代理已启动，请重新加入监控。"
        raise LabError("管理动作无效。")

    try:
        start_db = ensure_database()
        mysql_lab.prepare()
        broker.start()
        lab = Lab(RUNTIME / "pending", mqtt)
        app = create_app(lab, broker.ready, control=control, service_id=sid)
        server = create_server(app, host="127.0.0.1", port=address, threads=5,
                               max_request_body_size=4096, expose_tracebacks=False,
                               asyncore_loop_timeout=0.3, clear_untrusted_proxy_headers=True)
        worker = threading.Thread(target=server.run, daemon=True, name="local-http")
        lab.start()
        worker.start()
        marker = CONTROL.with_suffix(".tmp")
        marker.write_text(json.dumps(dict(port=address, mqtt=mqtt, key=key, id=sid, pid=os.getpid())),
                          encoding="utf-8")
        marker.replace(CONTROL)
        LOG.info("网页已启动，HTTP %d，MQTT %d，MySQL %d", address, mqtt, database.PORT)
        print(f"实验站已就绪 http://127.0.0.1:{address}/", flush=True)
        while not quit_event.wait(0.5):
            if not worker.is_alive() or not lab.thread.is_alive():
                raise RuntimeError("服务线程已退出，请检查日志。")
    finally:
        try:
            if server:
                server.task_dispatcher.shutdown(timeout=8)
                server.close()
            if lab:
                lab.close()
        finally:
            broker.stop()
            if start_db:
                try:
                    mysql_lab.stop()
                except (mysql.connector.Error, OSError, RuntimeError, subprocess.TimeoutExpired):
                    LOG.exception("项目数据库未能正常关闭，请用 mysql_lab check 核对")
            if CONTROL.is_file() and json.loads(CONTROL.read_text(encoding="utf-8")).get("id") == sid:
                CONTROL.unlink()
            LOG.info("实验站已关闭")
