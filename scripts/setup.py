"""为 Windows x64 首次准备环境。只写项目目录，不安装系统服务。"""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "resources" / "tools"
ENV = ROOT / ".venv"
MYSQL = "mysql-8.4.13.1-winx64"
ARCHIVE_SHA256 = "b96b13299bd0e74deaf543ae77d7aea5dac57bfae24ae30902d8899912a43382"
URL = f"https://cdn.mysql.com/Downloads/MySQL-8.4/{MYSQL}.zip"


def digest(file):
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def unpack_mysql(download):
    if (TOOLS / MYSQL / "bin/mysqld.exe").is_file():
        return
    archive = TOOLS / (MYSQL + ".zip")
    if not archive.exists():
        if not download:
            raise RuntimeError(f"请将 {archive.name} 放入 resources/tools，或运行 setup.cmd --fetch-mysql")
        print("正在从 Oracle MySQL 官方 CDN 下载 ZIP（约 268 MiB）…", flush=True)
        part = archive.with_suffix(".part")
        with urllib.request.urlopen(URL, timeout=90) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
        if digest(part) != ARCHIVE_SHA256:
            raise RuntimeError("下载内容的 SHA-256 不符，未解压。")
        part.rename(archive)
    if digest(archive) != ARCHIVE_SHA256:
        raise RuntimeError("本地 MySQL ZIP 的 SHA-256 不符，请核对版本。")
    target = (TOOLS / MYSQL).resolve()
    if target.exists():
        raise RuntimeError("MySQL 程序目录不完整，请先保留现场，不自动覆盖。")
    with zipfile.ZipFile(archive) as z:
        if not all((TOOLS/name).resolve().is_relative_to(target) for name in z.namelist()):
            raise RuntimeError("ZIP 目录异常，未解压。")
        z.extractall(TOOLS)


def prepare():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch-mysql", action="store_true", help="缺少 MySQL 时下载并校验官方 ZIP")
    parser.add_argument("--offline", action="store_true", help="仅使用已缓存的安装包")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3,12) or sys.version_info.micro < 8 or platform.machine().lower()!="amd64":
        raise RuntimeError("请使用 Windows x64 和 64 位 Python 3.12.8 或更高的 3.12 补丁版本。")
    if args.offline and args.fetch_mysql:
        parser.error("--offline 与 --fetch-mysql 不能同时使用")
    TOOLS.mkdir(parents=True, exist_ok=True)
    unpack_mysql(args.fetch_mysql)
    env_python = ENV / "Scripts/python.exe"
    if not env_python.exists():
        venv.EnvBuilder(with_pip=True).create(ENV)
    req = ROOT / "requirements.txt"
    required = set(re.findall(r"sha256:([a-f0-9]{64})", req.read_text(encoding="utf-8")))
    cached = {digest(f) for f in TOOLS.glob("*.whl")}
    index = (["--no-index","--find-links",str(TOOLS)] if args.offline or required <= cached
             else ["--index-url","https://pypi.org/simple"])
    subprocess.run([env_python,"-m","pip","install","--disable-pip-version-check",
                    "--require-hashes","--only-binary=:all:",*index,"-r",req],cwd=ROOT,check=True)
    subprocess.run([env_python,"-m","pip","check"],cwd=ROOT,check=True)
    subprocess.run([env_python,"-B","-c","from scripts.service import find_broker; find_broker()"],
                   cwd=ROOT,check=True)
    print("准备完成。请双击“启动实验站.cmd”。")


if __name__ == "__main__":
    try:
        prepare()
    except (OSError, RuntimeError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print(f"准备未完成：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
