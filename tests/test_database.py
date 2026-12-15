"""在临时目录验证实例边界，不连接也不停用真实 MySQL。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import mysql_lab as lab


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        instance = Path(folder.name)
        self.enterContext(patch.object(lab.db, "INSTANCE", instance))
        (instance / "data").mkdir()
        (instance / "data/auto.cnf").write_text("[auto]\nserver-uuid=test-id\n", encoding="ascii")
        self.row = ("mqtt_lab", 33316, "8.4.13", "test-id", 1)

    def test_both_clients_verify_same_instance(self):
        summary = lab.verify_instance(self.row)
        self.assertEqual(summary, lab.verify_instance([str(v) for v in self.row]))
        self.assertIn("connection_ok=1", summary)

    def test_do_not_shutdown_another_instance(self):
        for index, changed in ((0, "other"), (1, 3306), (3, "other-id"), (4, 0)):
            row = list(self.row)
            row[index] = changed
            with self.subTest(index=index), patch.object(lab.db, "check_connection", return_value=row):
                with patch.object(lab.subprocess, "run") as shutdown:
                    with self.assertRaisesRegex(RuntimeError, "不符"):
                        lab.stop()
                    shutdown.assert_not_called()

    def test_existing_directory_is_not_reinitialized(self):
        with patch.object(lab.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "拒绝重复初始化"):
                lab.initialize()
            run.assert_not_called()

    def test_start_needs_initialized_instance(self):
        with patch.object(lab, "require_free_port"), patch.object(lab.subprocess, "Popen") as run:
            with self.assertRaisesRegex(RuntimeError, "缺少初始化文件"):
                lab.start()
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
