"""管理本项目 Windows 版 MySQL。只在 init 时创建独立数据目录。"""

import argparse
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from configparser import ConfigParser
from pathlib import Path

import mysql.connector

from app import database as db

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "resources" / "tools" / "mysql-8.4.13.1-winx64"
BIN = BASE / "bin"
_children = {}


def server_args():
    # Windows 上 mysqld 可能重启子进程。传相对路径，避免中文绝对路径在转码时被截断。
    return [
        "bin\\mysqld.exe", "--no-defaults", "--basedir=.",
        "--datadir=" + os.path.relpath(db.INSTANCE / "data", BASE),
    ]


def require_free_port():
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((db.HOST, db.PORT))
        except OSError as exc:
            raise RuntimeError(f"本机 {db.PORT} 不可用，未启动。若本项目已运行，请用 check 核对。") from exc


def initialize():
    if sys.version_info < (3, 12, 8) or os.name != "nt":
        raise RuntimeError("请使用本项目的 Windows Python 3.12.8 环境")
    # 首次创建专用目录，拒绝覆盖已有数据。Windows 上 0700 限制其他普通用户读取。
    if db.INSTANCE.exists():
        raise RuntimeError("实例目录已存在，拒绝重复初始化。已有实例请用 start 或 check。")
    require_free_port()
    db.INSTANCE.parent.mkdir(exist_ok=True)
    db.INSTANCE.mkdir(mode=0o700)
    print("正在初始化独立数据目录，请等待……", flush=True)
    # MySQL 可能输出一次性密码，禁止将初始化输出写到课堂日志。
    result = subprocess.run(server_args() + ["--initialize", "--console"],
                            executable=BIN / "mysqld.exe", cwd=BASE,
                            capture_output=True, timeout=120)
    if result.returncode:
        codes = re.findall(rb"MY-\d+", result.stderr)
        raise RuntimeError(f"初始化失败，保留现场。MySQL 错误代码 {codes[-6:]}")

    root_password = secrets.token_hex(24)
    app_password = secrets.token_hex(24)
    for name, user, password in (("admin", "root", root_password), ("app", db.USER, app_password)):
        with (db.INSTANCE / f"{name}.ini").open("x", encoding="ascii") as f:
            f.write(f"[client]\nuser={user}\npassword={password}\n")
    # 只有首次启动使用这份文件。账号和密码均由本程序在本机生成。
    with (db.INSTANCE / "bootstrap.sql").open("x", encoding="ascii") as f:
        f.write(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{root_password}';\n")
        f.write(f"CREATE DATABASE {db.DATABASE} CHARACTER SET utf8mb4;\n")
        f.write(f"CREATE USER '{db.USER}'@'{db.HOST}' IDENTIFIED BY '{app_password}';\n")
        f.write(f"GRANT SELECT, INSERT ON {db.DATABASE}.* TO '{db.USER}'@'{db.HOST}';\n")
    print("数据目录已初始化。请运行 start 启动本项目的 MySQL。")


def client_args(program, role):
    return [
        BIN / program, "--defaults-file=" + os.path.relpath(db.INSTANCE / (role + ".ini"), ROOT),
        "--no-login-paths", "--protocol=TCP", f"--host={db.HOST}",
        f"--port={db.PORT}", "--connect-timeout=4",
    ]


def verify_instance(row):
    local = ConfigParser()
    with (db.INSTANCE / "data" / "auto.cnf").open(encoding="ascii") as file:
        local.read_file(file)
    name, port, version, server_id, ok = row
    if (name, int(port), server_id, int(ok)) != (
        db.DATABASE, db.PORT, local["auto"]["server-uuid"], 1
    ):
        raise RuntimeError("库名、端口或实例编号不符，停止操作")
    return f"database={name} port={port} version={version} connection_ok={ok}"


def start():
    require_free_port()
    bootstrap = db.INSTANCE / "bootstrap.sql"
    if not all((db.INSTANCE / part).is_file() for part in ("app.ini", "admin.ini", "data/auto.cnf")):
        raise RuntimeError("缺少初始化文件。首次使用请先执行 init。")
    args = server_args() + [
        f"--bind-address={db.HOST}", f"--port={db.PORT}", "--mysqlx=OFF",
        "--secure-file-priv=NULL", "--local-infile=OFF", "--skip-log-bin",
        "--log-error=server.err", "--pid-file=server.pid",
    ]
    if bootstrap.is_file():
        # MySQL 在数据目录中打开初始 SQL 文件。
        args.append("--init-file=../bootstrap.sql")
    proc = subprocess.Popen(args, executable=BIN / "mysqld.exe", cwd=BASE,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    end = time.monotonic() + 45
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise RuntimeError("服务器已退出。请检查本项目数据目录下 server.err 的错误代码")
        try:
            summary = verify_instance(db.check_connection())
        except mysql.connector.Error as exc:
            if exc.errno not in (2002, 2003, 2013):
                raise
            time.sleep(0.25)
            continue
        if bootstrap.exists():
            bootstrap.unlink()
        _children[db.INSTANCE] = proc
        print(f"MySQL 已启动，仅监听 {db.HOST}:{db.PORT}")
        print("启动检查", summary)
        return
    raise TimeoutError("启动检查超时。先用 check 检查已启动的进程，勿重复初始化。")


def check():
    python_result = verify_instance(db.check_connection())
    print("Python     ", python_result)
    cmd = client_args("mysql.exe", "app") + [
        f"--database={db.DATABASE}", "--batch", "--skip-column-names", "--execute", db.CHECK_SQL
    ]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=12)
    if result.returncode:
        raise RuntimeError(f"mysql.exe 查询失败，退出码 {result.returncode}")
    cli_result = verify_instance(result.stdout.decode("ascii").strip().split("\t"))
    if python_result != cli_result:
        raise RuntimeError("两种客户端的查询结果不一致")
    print("mysql.exe  ", cli_result)


def prepare():
    """在已核对的项目实例上幂等建表，不给网页账户授予建表权限。"""
    verify_instance(db.check_connection())
    schema = (ROOT / "config" / "schema.sql").read_bytes()
    cmd = client_args("mysql.exe", "admin") + [
        f"--database={db.DATABASE}", "--default-character-set=utf8mb4", "--batch",
    ]
    result = subprocess.run(cmd, cwd=ROOT, input=schema, capture_output=True, timeout=25)
    if result.returncode:
        code = re.search(rb"ERROR (\d+)", result.stderr)
        number = code.group(1).decode("ascii") if code else str(result.returncode)
        raise RuntimeError(f"实验表初始化失败（MySQL {number}），未重置现有数据")
    with db.connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT id, started_at, scenario FROM experiments LIMIT 0")
        cursor.fetchall()
        cursor.execute(
            "SELECT id, event_key, experiment_id, kind, who, client_id, topic, stamp, "
            "reported_at, flag, qos, payload, detail FROM lab_event LIMIT 0"
        )
        cursor.fetchall()
    print("实验表已就绪，已有记录保留。")


def stop():
    # 对照数据目录里的 server_uuid，防止在同端口误停其他实例。
    verify_instance(db.check_connection())
    pid_file = db.INSTANCE / "data" / "server.pid"
    if not pid_file.is_file():
        raise RuntimeError("缺少项目进程标识，未发送关闭请求")
    cmd = client_args("mysqladmin.exe", "admin") + ["shutdown"]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=40)
    if result.returncode:
        raise RuntimeError("未收到正常关停结果，请检查实例和日志")
    # 端口可能已关闭，但 InnoDB 仍在写回数据。等服务器自行移除进程标识再返回。
    deadline = time.monotonic() + 40
    while pid_file.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError("服务器尚未完成关停，请检查 server.err，暂勿重新启动")
        time.sleep(0.2)
    owned = _children.pop(db.INSTANCE, None)
    if owned is not None:
        owned.wait(timeout=10)
    print("本项目 MySQL 已正常关闭，数据目录保留。")


def main():
    commands = {"init": initialize, "start": start, "check": check, "prepare": prepare, "stop": stop}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=commands)
    args = parser.parse_args()
    try:
        if not all((BIN / f).is_file() for f in ("mysql.exe", "mysqld.exe", "mysqladmin.exe")):
            raise RuntimeError("请先解压项目的 MySQL 8.4.13 安装包")
        commands[args.action]()
    except mysql.connector.Error as exc:
        print(f"MySQL 错误 {exc.errno}。请检查本机 {db.PORT} 和项目实例状态。", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"操作未完成。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
