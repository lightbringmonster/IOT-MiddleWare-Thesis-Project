"""实验站的专用 MySQL 实例。应用账户只需要本库 SELECT 和 INSERT。"""

from configparser import ConfigParser
from pathlib import Path

import mysql.connector

INSTANCE = Path(__file__).resolve().parents[1] / "instance" / "mysql"
HOST = "127.0.0.1"
PORT = 33316
DATABASE = "mqtt_lab"
USER = "mqtt_app"
CHECK_SQL = "SELECT DATABASE(), @@port, VERSION(), @@server_uuid, 1 AS connection_ok"


def connect():
    """网站和课堂查询都使用仅有项目库读写权限的账号。"""
    options = ConfigParser(interpolation=None)
    with (INSTANCE / "app.ini").open(encoding="ascii") as source:
        options.read_file(source)
    return mysql.connector.connect(
        host=HOST, port=PORT, database=DATABASE, user=USER,
        password=options["client"]["password"],
        connection_timeout=4, read_timeout=5, write_timeout=5,
        allow_local_infile=False, use_pure=True,
    )


def check_connection():
    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(CHECK_SQL)
            return cursor.fetchone()
