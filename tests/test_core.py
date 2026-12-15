"""协议语义、待写恢复及 Web 的只读边界，不需要启动服务。"""
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.events import Journal, decode, event, present
from app.web import create_app, csv_line


class EventTests(unittest.TestCase):
    def test_empty_is_not_missing_or_malformed(self):
        self.assertIsNone(decode(None)[0])
        self.assertEqual(decode(b"")[0], "CLEAR")
        for payload in (b"null", b'""', b" ", b"\xff", b"\x00", b'{"state":"ON"}',
                        b'{"state":"ON","source":"serial","reported_at":"2026-01-01"}'):
            with self.subTest(payload=payload):
                self.assertEqual(decode(payload)[0], "INVALID")
        wire = b'{"state":"OFF","source":"serial","reported_at":"2026-01-01T12:01:23+08:00"}'
        item = present(event(12, "receive", who="A", flag=True, payload=wire))
        self.assertEqual((item["state"], item["source"], item["size"]), ("OFF", "serial", len(wire)))
        self.assertEqual(item["topic"], "lab/R12/fan/state")

    def test_pending_events_survive_restart_and_keep_wire_bytes(self):
        failed = Mock()
        failed.append.side_effect = OSError("offline")
        with tempfile.TemporaryDirectory() as tmp:
            a = Journal(failed, Path(tmp))
            events = [event(3, "receive", who="B", payload=b) for b in (b"", b"\xff", b"ON")]
            with self.assertLogs("app.events", level="WARNING"):
                for item in events:
                    a.record(item)
            self.assertEqual(len(a.pending), 3)
            store = Mock()
            b = Journal(store, Path(tmp))
            b.flush(limit=2)
            self.assertEqual(len(b.pending), 1)
            b.flush()
            self.assertEqual([call.args[0] for call in store.append.call_args_list], events)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_excel_cells_are_data(self):
        text = csv_line(["原始数据", "  =SUM(2,3)", "+1", "@x", "-1", 'a,b"c', 0])
        row = next(csv.reader(io.StringIO(text)))
        self.assertEqual(row[0], "原始数据")
        self.assertTrue(all(cell.startswith("'") for cell in row[1:5]))
        self.assertEqual(row[-2:], ['a,b"c', "0"])


class WebTests(unittest.TestCase):
    def setUp(self):
        self.lab = Mock(active=1)
        self.lab.status.return_value = {"live": [], "active": 1}
        self.lab.store.last.return_value = 1
        self.lab.store.runs.return_value = {"runs": [], "more": False}
        self.app = create_app(self.lab, lambda: True)
        self.client = self.app.test_client()
        self.token = self.client.get("/api/session").json["token"]

    def test_read_only_and_request_boundaries(self):
        for path in ("/", "/api/session", "/api/status", "/api/runs"):
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/api/action").status_code, 405)
        self.assertEqual(self.client.post("/api/action", json={}).status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "not-local.example"}).status_code, 400)
        self.assertEqual(self.client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.34"}).status_code, 403)
        h = {"X-Lab-Token": self.token, "Origin": "http://not-local.example"}
        self.assertEqual(self.client.post("/api/action", json={}, headers=h).status_code, 403)
        h.pop("Origin")
        self.assertEqual(self.client.post("/api/action", json=[], headers=h).status_code, 400)
        self.assertEqual(self.client.post("/api/action", json={"x": "z"*4000}, headers=h).status_code, 413)
        self.lab.execute.assert_not_called()

    def test_bad_filters_fail_before_query(self):
        for suffix in ("run=-1", "before=3.3", "who=a", "who=AA", "kind=arbitrary", "run=2+or+1"):
            self.assertEqual(self.client.get("/api/export?" + suffix).status_code, 400)
        self.lab.store.export.assert_not_called()


if __name__ == "__main__":
    unittest.main()
