"""FR-004 持久化测试（TC-15）：重建应用实例后数据仍在。

方案见 docs/design/03-data-and-state.md §5。
"""

from __future__ import annotations

import os
import unittest

from app import create_app
from tests.support import AppTestCase


class PersistenceTests(AppTestCase):
    def test_tasks_survive_app_restart(self):
        # 1) 实例 A：新增 2 个任务，其中一个标记完成
        done = self.create_task_ok(title="已完成任务", note="备注A")
        pending = self.create_task_ok(title="未完成任务", remind_at="2030-05-01T09:00")
        res = self.client.patch(
            f"/api/tasks/{done['id']}/completion", json={"completed": True}
        )
        self.assertEqual(res.status_code, 200)

        # 2) 丢弃实例 A，用同一 db 文件创建实例 B（等价于重启应用）
        app_b = create_app({"db_path": self.db_path})
        app_b.config["TESTING"] = True
        client_b = app_b.test_client()

        res = client_b.get("/api/tasks")
        self.assertEqual(res.status_code, 200)
        tasks = res.get_json()["data"]
        self.assertEqual(len(tasks), 2)

        by_id = {t["id"]: t for t in tasks}
        self.assertTrue(by_id[done["id"]]["completed"])
        self.assertEqual(by_id[done["id"]]["note"], "备注A")
        self.assertFalse(by_id[pending["id"]]["completed"])
        self.assertEqual(by_id[pending["id"]]["remind_at"], "2030-05-01T09:00")

        # 3) 数据库文件真实落盘
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)

    def test_edit_and_delete_survive_app_restart(self):
        task = self.create_task_ok(title="原标题")
        self.client.put(f"/api/tasks/{task['id']}", json={"title": "改后标题"})
        other = self.create_task_ok(title="待删除")
        self.client.delete(f"/api/tasks/{other['id']}")

        app_b = create_app({"db_path": self.db_path})
        client_b = app_b.test_client()
        tasks = client_b.get("/api/tasks").get_json()["data"]
        self.assertEqual([t["title"] for t in tasks], ["改后标题"])

    def test_init_db_is_idempotent(self):
        """重复创建应用实例不会清空或破坏已有数据。"""
        self.create_task_ok(title="幂等建表")
        for _ in range(2):
            app_b = create_app({"db_path": self.db_path})
            client_b = app_b.test_client()
            self.assertEqual(len(client_b.get("/api/tasks").get_json()["data"]), 1)


if __name__ == "__main__":
    unittest.main()
