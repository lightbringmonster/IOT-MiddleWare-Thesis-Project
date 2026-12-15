"""统一事件格式。发布请求、订阅获准和实际收到的 PUBLISH 分开记。"""
import base64
import json
import logging
from datetime import datetime
from pathlib import Path
from time import time_ns
from uuid import uuid4

import mysql.connector

from app import database
from app.device import fan_topic

LOG = logging.getLogger(__name__)
STORE_ERRORS = (mysql.connector.Error, OSError, KeyError)
PAGE_SIZE = 40
SCENARIOS = {
    "manual": "自由实验",
    "ordinary": "普通发布对照",
    "cycle": "保留、更新与清除",
    "stale": "旧状态误判",
}
KINDS = {
    "publish": "发布确认", "receive": "收到消息", "subscribe": "订阅获准",
    "window": "观察结束", "leave": "退出监控", "error": "异常",
}
COLUMNS = ("event_key", "experiment_id", "kind", "who", "client_id", "topic",
           "stamp", "reported_at", "flag", "qos", "payload", "detail")


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def label(number):
    return f"R{number:02d}"


def decode(payload):
    """空负载、无法识别的负载和未收到要保留为三种不同的事实。"""
    if payload is None:
        return None, None, None
    if payload == b"":
        return "CLEAR", None, None
    try:
        data = json.loads(payload.decode("utf-8"))
        state, source, stamp = data["state"], data["source"], data["reported_at"]
        if (state not in ("ON", "OFF") or source not in ("simulator", "serial")
                or len(stamp) > 35 or datetime.fromisoformat(stamp).utcoffset() is None):
            raise ValueError("状态、来源或时区无效")
        return state, source, stamp
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return "INVALID", None, None


def event(run, kind, *, who="", client_id="", stamp=None, flag=None, qos=None,
          payload=None, detail=""):
    if kind not in KINDS:
        raise ValueError("未知事件")
    state, _, reported = decode(payload)
    if state == "INVALID":
        detail = "收到非约定格式的消息，不能据此判断设备状态"
    return dict(event_key=uuid4().hex, experiment_id=run, kind=kind, who=who,
                client_id=client_id, topic=fan_topic(label(run)), stamp=stamp or now(),
                reported_at=reported, flag=flag, qos=qos, payload=payload, detail=detail)


def present(row):
    if not row:
        return None
    record = dict(row)
    record.pop("event_key", None)
    raw = record.pop("payload")
    state, source, _ = decode(raw)
    record.update(
        state=state, source=source,
        size=len(raw) if raw is not None else None,
        body=raw.decode("utf-8", errors="replace") if raw is not None else None,
    )
    return record


class Store:
    """网页仅使用专用的读写账户。每次查询独立获取一个一致的数据库快照。"""

    def create(self, scenario):
        with database.connect() as conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO experiments (started_at,scenario) VALUES (%s,%s)",
                           (now(), scenario))
            run = cursor.lastrowid
            conn.commit()
            return run

    def last(self):
        with database.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT MAX(id) FROM experiments")
            return cur.fetchone()[0]

    def append(self, entry):
        names = ",".join(COLUMNS)
        values = ",".join(["%s"] * len(COLUMNS))
        with database.connect() as conn, conn.cursor() as cur:
            try:
                cur.execute(f"INSERT INTO lab_event ({names}) VALUES ({values})",
                            tuple(entry[k] for k in COLUMNS))
                conn.commit()
            except mysql.connector.IntegrityError as exc:
                # 断线可能发生在 COMMIT 之后。仅已写入同一事件时允许幂等重试。
                if exc.errno != 1062:
                    raise
                conn.rollback()
                cur.execute("SELECT id FROM lab_event WHERE event_key=%s", (entry["event_key"],))
                if not cur.fetchone():
                    raise

    def runs(self, before=None):
        with database.connect() as conn, conn.cursor(dictionary=True) as cur:
            cur.execute(
                "SELECT r.id,r.scenario,r.started_at,"
                " COUNT(CASE WHEN e.kind='publish' THEN 1 END) published,"
                " COUNT(CASE WHEN e.kind='receive' THEN 1 END) received,"
                " COUNT(CASE WHEN e.kind='subscribe' THEN 1 END) observers"
                " FROM (SELECT * FROM experiments WHERE id<%s ORDER BY id DESC LIMIT 31) r"
                " LEFT JOIN lab_event e ON e.experiment_id=r.id"
                " GROUP BY r.id,r.scenario,r.started_at ORDER BY r.id DESC",
                (before or 2**63-1,),
            )
            rows = cur.fetchall()
            for item in rows:
                item["name"] = label(item["id"])
            return {"runs": rows[:30], "more": len(rows) > 30}

    def read(self, run, who="", kind="", before=None):
        with database.connect() as conn, conn.cursor(dictionary=True) as cur:
            cur.execute("SELECT * FROM experiments WHERE id=%s", (run,))
            result = cur.fetchone()
            if not result:
                raise LookupError("找不到这一轮实验")
            result.update(name=label(run), topic=fan_topic(label(run)))
            cur.execute(
                "SELECT kind,COUNT(*) AS n,MAX(id) AS last_id FROM lab_event"
                " WHERE experiment_id=%s GROUP BY kind", (run,))
            totals = {r["kind"]: r for r in cur.fetchall()}
            result["counts"] = {k: totals.get(k, {}).get("n", 0) for k in KINDS}
            result["revision"] = max((v["last_id"] for v in totals.values()), default=0)
            cur.execute(
                "SELECT * FROM lab_event WHERE experiment_id=%s AND kind='publish'"
                " ORDER BY id DESC LIMIT 1", (run,))
            result["publication"] = present(cur.fetchone())
            cur.execute(
                "SELECT * FROM lab_event WHERE experiment_id=%s AND kind='publish' AND flag=1"
                " ORDER BY id DESC LIMIT 1", (run,))
            result["retention"] = present(cur.fetchone())
            cur.execute(
                "SELECT who,MAX(CASE WHEN kind='subscribe' THEN id END) AS sub,"
                " MAX(CASE WHEN kind='receive' THEN id END) AS last_id,"
                " COUNT(CASE WHEN kind='receive' THEN 1 END) AS n,"
                " COUNT(CASE WHEN kind='window' THEN 1 END) AS windows"
                " FROM lab_event WHERE experiment_id=%s AND who<>''"
                " GROUP BY who HAVING sub IS NOT NULL ORDER BY sub", (run,))
            groups = cur.fetchall()
            ids = [i for group in groups for i in (group["sub"], group["last_id"]) if i]
            if ids:
                marks = ",".join(["%s"] * len(ids))
                cur.execute(f"SELECT * FROM lab_event WHERE id IN ({marks})", tuple(ids))
                lines = {row["id"]: row for row in cur.fetchall()}
            result["observers"] = [
                dict(who=g["who"], received=g["n"], window=bool(g["windows"]),
                     subscribed_at=lines[g["sub"]]["stamp"],
                     client_id=lines[g["sub"]]["client_id"],
                     last=present(lines.get(g["last_id"]))) for g in groups
            ]
            where, args = self.selection(run, who, kind)
            if before:
                where += " AND id<%s"
                args.append(before)
            cur.execute("SELECT * FROM lab_event WHERE " + where +
                        " ORDER BY id DESC LIMIT %s", tuple(args + [PAGE_SIZE + 1]))
            rows = cur.fetchall()
            result.update(events=[present(e) for e in rows[:PAGE_SIZE]], more=len(rows) > PAGE_SIZE)
            return result

    @staticmethod
    def selection(run, who, kind):
        where, args = "experiment_id=%s", [run]
        if who:
            where += " AND who=%s"
            args.append(who)
        if kind:
            where += " AND kind=%s"
            args.append(kind)
        return where, args

    def export(self, run, who="", kind=""):
        where, args = self.selection(run, who, kind)
        with database.connect() as conn, conn.cursor(dictionary=True) as cur:
            cur.execute("SELECT * FROM lab_event WHERE " + where + " ORDER BY id", tuple(args))
            for row in cur:
                yield present(row)


class Journal:
    """一次请求的网络效果不可回滚。若写库失败，先在本机排队，按原顺序重试。"""

    def __init__(self, store, folder: Path):
        self.store = store
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.pending = sorted(folder.glob("*.json"))
        self.blocked = False

    def record(self, entry):
        if not self.pending:
            try:
                self.store.append(entry)
                return
            except STORE_ERRORS as exc:
                LOG.warning("写库失败，事件转入本地待写目录 (%s)", type(exc).__name__)
        packed = dict(entry)
        if packed["payload"] is not None:
            packed["payload"] = base64.b64encode(packed["payload"]).decode("ascii")
        order = max(time_ns(), int(self.pending[-1].stem.split("-")[0])+1 if self.pending else 0)
        path = self.folder / f"{order:020}-{entry['event_key']}.json"
        temp = path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps(packed, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
            self.pending.append(path)
        except OSError:
            self.blocked = True
            LOG.exception("无法暂存事件，实验记录可能不完整")

    def flush(self, limit=40):
        for path in self.pending[:limit]:
            try:
                entry = json.loads(path.read_text(encoding="utf-8"))
                if entry["payload"] is not None:
                    entry["payload"] = base64.b64decode(entry["payload"], validate=True)
                self.store.append(entry)
                path.unlink()
                self.pending.pop(0)
            except (ValueError, TypeError, KeyError):
                self.blocked = True
                LOG.exception("待写记录格式异常，已保留原文件")
                return
            except STORE_ERRORS:
                return
