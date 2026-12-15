"""可选的 Windows 端到端验收。全程隔离临时实例，不占用现有课堂服务。"""
import os
import socket
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from app import database
from app.events import Store, event
from app.lab import Lab
from app.web import create_app


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(os.environ.get("STATION_LIVE") == "1" and os.name == "nt",
                     "需要 Windows、项目 MySQL 程序和 Mosquitto，显式设置 STATION_LIVE=1")
class StationTests(unittest.TestCase):
    def setUp(self):
        from scripts import mysql_lab
        from scripts.service import Broker, RUNTIME, find_broker
        self.server = mysql_lab
        RUNTIME.mkdir(exist_ok=True)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = self.stack.enter_context(tempfile.TemporaryDirectory(dir=RUNTIME, prefix="station-qa-"))
        self.temp = Path(folder)
        self.assertEqual(self.temp.resolve().parent, RUNTIME.resolve())
        self.stack.enter_context(patch.object(database, "INSTANCE", self.temp / "db"))
        self.stack.enter_context(patch.object(database, "PORT", unused_port()))
        self.stack.enter_context(patch.object(database, "DATABASE", "station_qa"))
        # 只把可执行文件路径带入测试，配置、日志、端口和数据库都独立。
        self.stack.enter_context(patch.dict(os.environ, {"MOSQUITTO_EXE": str(find_broker())}))
        self.stack.enter_context(patch("scripts.service.RUNTIME", self.temp))
        self.server.initialize()
        self.server.start()
        self.stack.callback(self.ensure_shutdown)
        self.server.prepare()
        self.broker = Broker(unused_port())
        self.broker.start()
        self.stack.callback(self.broker.stop)
        self.open_lab()
        self.stack.callback(lambda: self.lab.close())

    def ensure_shutdown(self):
        if (database.INSTANCE / "data" / "server.pid").exists():
            self.server.stop()

    def open_lab(self):
        self.lab = Lab(self.temp / "pending", self.broker.port, pace=0.12)
        self.lab.start()
        self.http = create_app(self.lab, self.broker.ready).test_client()
        self.token = self.http.get("/api/session").json["token"]

    def send(self, op, code=200, **params):
        body = {"run": self.lab.active, "op": op, **params}
        response = self.http.post("/api/action", json=body, headers={"X-Lab-Token": self.token})
        self.assertEqual(response.status_code, code, (body,response.get_json()))
        return response.get_json()

    def snapshot(self, suffix=""):
        response = self.http.get("/api/snapshot" + suffix)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def wait(self, test, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            state = self.snapshot()
            if test(state):
                return state
            time.sleep(0.08)
        self.fail(f"等待超时：{state['system']} {state['counts']}")

    def scene(self, name):
        self.send("new", scenario=name)
        data = self.wait(lambda v: v["system"]["demo"]["phase"] in ("done", "failed"))
        self.assertEqual(data["system"]["demo"]["phase"], "done", data["system"])
        self.assertEqual(data["counts"]["error"], 0)
        return data

    def test_e1_to_e7(self):
        # 真正的新主题与实时对照，确认持续在线和晚订阅的区别。
        plain = self.scene("ordinary")
        self.assertEqual(plain["counts"]["window"], 1)
        self.assertEqual(plain["observers"][0]["last"]["flag"], 0)
        print("E1 普通发布、订阅后实时对照通过")
        self.send("new", scenario="cycle")
        self.send("new", code=409)
        waiting = self.wait(lambda s: s["counts"]["window"] == 1)
        self.assertEqual(waiting["counts"]["receive"], 5)
        self.assertEqual(self.snapshot("?kind=receive&who=C")["events"], [])
        full = self.wait(lambda s:s["system"]["demo"]["phase"] == "done")
        self.assertEqual(full["counts"]["publish"], 4)
        self.assertEqual(full["counts"]["receive"], 8)
        self.assertEqual([r["received"] for r in full["observers"]], [4,3,1])
        received = self.snapshot("?kind=receive")["events"]
        self.assertEqual(sum(item["size"]==0 for item in received), 2)
        self.assertEqual(sum(item["flag"] for item in received), 2)
        self.assertEqual(len(set(r["client_id"] for r in full["observers"])), 3)
        self.assertIsNotNone(full["observers"][0]["last"]["reported_at"])
        self.assertEqual(full["retention"]["state"], "CLEAR")
        self.assertEqual(self.snapshot()["events"],full["events"])
        print("E2–E4 更新、清除、A/B/C 接收及刷新只读通过")
        stale = self.scene("stale")
        old = [e for e in stale["events"] if e["kind"]=="receive" and e["who"]=="B" and e["flag"]==1]
        self.assertEqual([e["state"] for e in old], ["ON"])
        self.assertEqual(stale["observers"][-1]["last"]["state"],"OFF")
        self.assertEqual(self.snapshot("?run="+str(full["id"]))["events"],full["events"])
        self.assertNotEqual(full["topic"],stale["topic"])
        self.send("publish",state="ON",retain=True,run=full["id"],code=409)
        print("E6 旧保留值、纠正与跨轮次隔离通过")
        self.send("new")
        self.send("serial",state="ON")
        time.sleep(1.1)
        self.send("join")
        first = self.wait(lambda v: v["counts"]["receive"]==1)
        packet = first["observers"][0]["last"]
        self.assertEqual((packet["flag"],packet["source"]),(1,"serial"))
        self.assertLess(packet["reported_at"], packet["stamp"])
        self.assertEqual(packet["reported_at"],first["publication"]["reported_at"])
        print("E5 保留上报原时刻和网关输入通过")
        self.send("leave",who="A")
        self.send("publish",state="xxx",retain=True,code=400)
        self.send("publish",state="ON",retain=1,code=400)
        before = self.snapshot()
        self.assertEqual(before["counts"]["publish"],1)
        self.broker.stop()
        self.send("publish",state="ON",retain=False,code=503)
        self.send("join",code=503)
        failed=self.snapshot()
        self.assertEqual(failed["counts"]["publish"],1)
        self.assertEqual(failed["counts"]["error"],2)
        self.broker.start()
        self.send("join")
        # 代理重启后不保留旧状态。先等无消息事件写入，再隔离测试发布过程的写入失败。
        self.wait(lambda s: s["counts"]["window"] == 1)
        self.server.stop()
        self.assertEqual(self.http.get("/api/snapshot").status_code,503)
        with self.assertLogs("app.events",level="WARNING"):
            partial = self.send("publish",state="OFF",retain=True,code=503)
        self.assertIn("代理已确认", partial["message"])
        self.assertIn("尚未写入", partial["message"])
        self.assertGreaterEqual(len(self.lab.journal.pending),1)
        self.server.start()
        saved = self.wait(lambda v: v["counts"]["receive"]==2 and v["system"]["pending"]==0)
        self.assertEqual(saved["counts"]["publish"],2)
        self.assertEqual(saved["observers"][-1]["last"]["state"],"OFF")
        self.lab.close()
        self.server.prepare()
        self.open_lab()
        reloaded=self.snapshot()
        self.assertFalse(reloaded["system"]["live"])
        self.assertEqual(reloaded["events"],saved["events"])
        self.send("join")
        restored=self.wait(lambda v: v["counts"]["receive"]==3)
        self.assertEqual(restored["observers"][-1]["who"],"C")
        self.assertEqual(restored["observers"][-1]["last"]["flag"],1)
        print("E7 断线、异常、写入补偿、重启与历史回查通过")
        store=Store()
        line=event(self.lab.active,"error",detail="测试幂等")
        store.append(line)
        store.append(line)
        self.assertEqual(self.snapshot()["counts"]["error"],3)
        data=self.http.get("/api/export?run="+str(full["id"])+"&who=C&kind=receive").data
        self.assertEqual(len(data.decode("utf-8-sig").splitlines()),2)
        for _ in range(42):
            store.append(event(self.lab.active,"error",detail="分页验证"))
        page1=self.snapshot()
        self.assertTrue(page1["more"])
        page2=self.snapshot("?before="+str(page1["events"][-1]["id"]))
        self.assertFalse(page2["more"])
        ids=[item["id"] for item in page1["events"]+page2["events"]]
        self.assertEqual(ids,sorted(set(ids),reverse=True))


if __name__ == "__main__":
    unittest.main()
