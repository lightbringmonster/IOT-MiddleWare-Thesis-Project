"""在项目根目录执行 python -m scripts.station start / status / stop。"""
import argparse
import http.client
import json
import logging
import subprocess
import sys
import time
import webbrowser
from logging.handlers import RotatingFileHandler

import mysql.connector

from scripts.service import CONTROL, ROOT, RUNTIME, serve


def url(port):
    return "http://127.0.0.1" + (f":{port}" if port != 80 else "") + "/"


def call(port, action=None, key=""):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        if action:
            conn.request("POST", "/_control", json.dumps({"action": action}),
                         {"X-Control-Key": key, "Content-Type": "application/json"})
        else:
            conn.request("GET", "/api/status")
        reply = conn.getresponse()
        data = json.loads(reply.read(16384))
        if action and reply.status != 200:
            raise RuntimeError(data.get("message", "控制请求失败"))
        return data
    finally:
        conn.close()


def running():
    if not CONTROL.is_file():
        return None
    try:
        record = json.loads(CONTROL.read_text(encoding="utf-8"))
        response = call(record["port"])
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return None
    if response.get("service_id") != record["id"]:
        return None
    return record, response


def launch(args):
    if running():
        return
    cmd = [sys.executable, "-B", "-u", "-m", "scripts.station", "serve"]
    for name in ("web", "mqtt"):
        port = getattr(args, name)
        if port:
            cmd.extend(["--" + name, str(port)])
    with (RUNTIME / "startup.log").open("wb") as out:
        child = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=out, creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 160
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("启动失败，详见 instance/startup.log 和 instance/station.log。")
        result = running()
        # Windows venv 的启动程序还会创建解释器子进程，两个 PID 可能不同。
        # running 已通过每次启动随机生成的 service_id 核对服务身份。
        if result:
            return
        time.sleep(0.3)
    raise RuntimeError("启动超时，请先检查运行状态和日志。")


def command(args):
    RUNTIME.mkdir(exist_ok=True)
    if args.action == "serve":
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                            handlers=[RotatingFileHandler(RUNTIME / "station.log", maxBytes=1_000_000,
                                                          backupCount=3, encoding="utf-8")])
        serve(args.web, args.mqtt)
        return 0
    if args.action == "start":
        launch(args)
    result = running()
    if not result:
        print("实验站未运行。")
        return 0 if args.action == "stop" else 1
    record, status = result
    if args.action in ("broker-on", "broker-off", "stop"):
        print(call(record["port"], args.action, record["key"])["message"])
        if args.action == "stop":
            deadline = time.monotonic() + 60
            while CONTROL.exists() and time.monotonic() < deadline:
                time.sleep(0.2)
            if CONTROL.exists():
                raise RuntimeError("尚未关闭，请查看 instance/station.log。")
        return 0
    address = url(record["port"])
    print("实验站", address)
    print("Mosquitto", record["mqtt"], "运行中" if status["broker"] else "已停止")
    print("MySQL", "可用" if status["database"] else "不可用")
    if args.open:
        webbrowser.open(address)
    return 0 if status["database"] and status["broker"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "status", "stop", "serve", "broker-on", "broker-off"])
    parser.add_argument("--open", action="store_true", help="就绪后打开系统浏览器")
    parser.add_argument("--web", type=int)
    parser.add_argument("--mqtt", type=int)
    args = parser.parse_args()
    try:
        return command(args)
    except KeyboardInterrupt:
        return 0
    except (mysql.connector.Error, OSError, RuntimeError, ValueError, http.client.HTTPException,
            subprocess.TimeoutExpired) as exc:
        if isinstance(exc, mysql.connector.Error):
            print("数据库不可用，MySQL 错误码", exc.errno, file=sys.stderr)
        else:
            print(f"操作失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
