"""测试公共支撑：临时数据库 + Flask test_client。"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from app import create_app


class AppTestCase(unittest.TestCase):
    """每个测试用例使用独立的临时 SQLite 文件，互不污染。"""

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="todo_test_")
        self.db_path = os.path.join(self.tmpdir, "todo_test.db")
        self.app = create_app({"db_path": self.db_path})
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # ---------------- 便捷断言辅助 ----------------
    def create_task(self, **payload):
        """POST /api/tasks，返回 (status_code, body)。"""
        res = self.client.post("/api/tasks", json=payload)
        return res.status_code, res.get_json()

    def create_task_ok(self, **payload):
        """新增任务并断言成功，返回任务对象。"""
        status, body = self.create_task(**payload)
        self.assertEqual(status, 201, f"新增任务应返回 201，实际 {status}: {body}")
        self.assertTrue(body["ok"])
        return body["data"]

    def list_tasks(self):
        res = self.client.get("/api/tasks")
        self.assertEqual(res.status_code, 200)
        return res.get_json()["data"]

    def titles(self):
        return [t["title"] for t in self.list_tasks()]
