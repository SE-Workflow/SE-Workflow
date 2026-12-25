"""FR-002 完成状态切换测试（TC-06 / TC-07 / TC-08）。

需求原文：系统必须支持把任务勾选为已完成，并可以再次操作恢复未完成；
完成状态在刷新页面和重启应用后保持。

契约来源：
- docs/design/02-api-contract.md §3.6（PATCH /api/tasks/<id>/completion）
- docs/design/03-data-and-state.md §2.2（完成状态迁移表）、§5（持久化验证方案）
"""

from __future__ import annotations

import os
import sqlite3
import unittest

from app import create_app
from tests.support import AppTestCase


class CompletionToggleTests(AppTestCase):
    """验收点 1：勾选完成后任务显示已完成状态并持久化。"""

    def test_mark_completed_returns_task_with_completed_true(self):
        task = self.create_task_ok(title="写周报")
        self.assertFalse(task["completed"])

        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        data = body["data"]
        self.assertEqual(data["id"], task["id"])
        self.assertTrue(data["completed"])
        # 其余字段不受影响
        self.assertEqual(data["title"], "写周报")
        self.assertEqual(data["created_at"], task["created_at"])
        self.assertGreaterEqual(data["updated_at"], task["updated_at"])

    def test_completed_state_is_visible_in_list_and_single_get(self):
        task = self.create_task_ok(title="写周报")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})

        listed = self.list_tasks()
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["completed"])

        res = self.client.get(f"/api/tasks/{task['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["data"]["completed"])

    def test_completed_state_is_written_to_sqlite_file(self):
        """直接读数据库文件，证明状态真实落盘（不是内存态）。"""
        task = self.create_task_ok(title="落盘验证")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})

        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT completed FROM tasks WHERE id = ?", (task["id"],)
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], 1)

    def test_completed_task_sorts_after_open_tasks(self):
        """列表排序契约 completed ASC, id DESC：已完成沉到后面。"""
        a = self.create_task_ok(title="A")
        b = self.create_task_ok(title="B")
        self.client.patch(f"/api/tasks/{a['id']}/completion", json={"completed": True})

        ids = [t["id"] for t in self.list_tasks()]
        self.assertEqual(ids, [b["id"], a["id"]])

    def test_completion_does_not_touch_remind_fields(self):
        """完成状态与提醒相互独立（DD-03 §2.2 注）。"""
        task = self.create_task_ok(title="带提醒", remind_at="2030-01-01T09:00")
        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        data = res.get_json()["data"]
        self.assertEqual(data["remind_at"], "2030-01-01T09:00")
        self.assertIsNone(data["reminded_at"])

    def test_completion_does_not_touch_title_and_note(self):
        task = self.create_task_ok(title="原标题", note="原备注")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        listed = self.list_tasks()[0]
        self.assertEqual(listed["title"], "原标题")
        self.assertEqual(listed["note"], "原备注")


class CompletionRestoreTests(AppTestCase):
    """验收点 2：再次操作可恢复未完成。"""

    def test_restore_to_open(self):
        task = self.create_task_ok(title="可恢复")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})

        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": False}
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()["data"]
        self.assertFalse(data["completed"])
        self.assertFalse(self.list_tasks()[0]["completed"])

    def test_toggle_back_and_forth_multiple_times(self):
        task = self.create_task_ok(title="反复切换")
        for expected in [True, False, True, False, True]:
            res = self.client.patch(
                f"/api/tasks/{task['id']}/completion", json={"completed": expected}
            )
            self.assertEqual(res.status_code, 200)
            self.assertIs(res.get_json()["data"]["completed"], expected)
            self.assertIs(self.list_tasks()[0]["completed"], expected)

    def test_restored_task_sorts_back_to_front(self):
        a = self.create_task_ok(title="A")
        b = self.create_task_ok(title="B")
        self.client.patch(f"/api/tasks/{a['id']}/completion", json={"completed": True})
        self.assertEqual([t["id"] for t in self.list_tasks()], [b["id"], a["id"]])

        self.client.patch(f"/api/tasks/{a['id']}/completion", json={"completed": False})
        self.assertEqual([t["id"] for t in self.list_tasks()], [b["id"], a["id"]])
        self.assertFalse(self.list_tasks()[1]["completed"])

    def test_restore_does_not_affect_other_tasks(self):
        a = self.create_task_ok(title="A")
        b = self.create_task_ok(title="B")
        self.client.patch(f"/api/tasks/{a['id']}/completion", json={"completed": True})
        self.client.patch(f"/api/tasks/{b['id']}/completion", json={"completed": True})
        self.client.patch(f"/api/tasks/{a['id']}/completion", json={"completed": False})

        by_id = {t["id"]: t for t in self.list_tasks()}
        self.assertFalse(by_id[a["id"]]["completed"])
        self.assertTrue(by_id[b["id"]]["completed"])


class CompletionIdempotencyTests(AppTestCase):
    """TC-08：重复提交相同值仍 200（幂等），updated_at 更新。"""

    def test_repeat_completed_true_is_idempotent(self):
        task = self.create_task_ok(title="幂等完成")
        first = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        second = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.get_json()["data"]["completed"])
        self.assertGreaterEqual(
            second.get_json()["data"]["updated_at"], first.get_json()["data"]["updated_at"]
        )

    def test_repeat_completed_false_on_open_task_is_idempotent(self):
        task = self.create_task_ok(title="幂等未完成")
        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": False}
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["data"]["completed"])

    def test_completion_updates_updated_at(self):
        task = self.create_task_ok(title="更新时间戳")
        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        self.assertGreaterEqual(res.get_json()["data"]["updated_at"], task["updated_at"])


class CompletionValidationTests(AppTestCase):
    """异常路径：非法请求体、缺失字段、任务不存在。"""

    def test_missing_completed_field_returns_400(self):
        task = self.create_task_ok(title="缺字段")
        res = self.client.patch(f"/api/tasks/{task['id']}/completion", json={})
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(body["error"]["message"], "完成状态必须是布尔值")
        self.assertFalse(self.list_tasks()[0]["completed"])

    def test_non_boolean_completed_returns_400(self):
        task = self.create_task_ok(title="非布尔")
        for bad in ["true", 1, 0, None, [], {}]:
            res = self.client.patch(
                f"/api/tasks/{task['id']}/completion", json={"completed": bad}
            )
            self.assertEqual(res.status_code, 400, f"completed={bad!r} 应被拒绝")
            body = res.get_json()
            self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
            self.assertEqual(body["error"]["message"], "完成状态必须是布尔值")
        self.assertFalse(self.list_tasks()[0]["completed"])

    def test_non_json_body_returns_400(self):
        task = self.create_task_ok(title="非 JSON")
        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion",
            data="completed=true",
            content_type="text/plain",
        )
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(body["error"]["message"], "请求格式不正确")

    def test_non_object_json_body_returns_400(self):
        task = self.create_task_ok(title="非对象")
        res = self.client.patch(f"/api/tasks/{task['id']}/completion", json=[True])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json()["error"]["code"], "VALIDATION_ERROR")

    def test_missing_task_returns_404(self):
        res = self.client.patch("/api/tasks/9999/completion", json={"completed": True})
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")
        self.assertEqual(body["error"]["message"], "任务不存在")

    def test_deleted_task_cannot_be_completed(self):
        task = self.create_task_ok(title="删除后切换")
        self.client.delete(f"/api/tasks/{task['id']}")
        res = self.client.patch(
            f"/api/tasks/{task['id']}/completion", json={"completed": True}
        )
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json()["error"]["code"], "NOT_FOUND")

    def test_wrong_method_returns_405(self):
        task = self.create_task_ok(title="方法不支持")
        res = self.client.post(f"/api/tasks/{task['id']}/completion", json={})
        self.assertEqual(res.status_code, 405)
        self.assertEqual(res.get_json()["error"]["code"], "METHOD_NOT_ALLOWED")


class CompletionPersistenceTests(AppTestCase):
    """验收点 3：刷新与重启后状态保持（TC-15 的 FR-002 部分）。"""

    def test_completed_state_survives_app_restart(self):
        done = self.create_task_ok(title="已完成任务")
        pending = self.create_task_ok(title="未完成任务")
        self.client.patch(f"/api/tasks/{done['id']}/completion", json={"completed": True})

        # 丢弃当前实例，用同一 db 文件重建应用（等价于重启应用）
        app_b = create_app({"db_path": self.db_path})
        app_b.config["TESTING"] = True
        client_b = app_b.test_client()

        tasks = client_b.get("/api/tasks").get_json()["data"]
        by_id = {t["id"]: t for t in tasks}
        self.assertTrue(by_id[done["id"]]["completed"])
        self.assertFalse(by_id[pending["id"]]["completed"])

    def test_restored_state_survives_app_restart(self):
        task = self.create_task_ok(title="先完成再恢复")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": False})

        app_b = create_app({"db_path": self.db_path})
        client_b = app_b.test_client()
        tasks = client_b.get("/api/tasks").get_json()["data"]
        self.assertEqual(len(tasks), 1)
        self.assertFalse(tasks[0]["completed"])

    def test_completion_survives_repeated_restarts(self):
        task = self.create_task_ok(title="多次重启")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})

        for _ in range(3):
            app_b = create_app({"db_path": self.db_path})
            client_b = app_b.test_client()
            tasks = client_b.get("/api/tasks").get_json()["data"]
            self.assertTrue(tasks[0]["completed"])

    def test_completion_persists_after_edit_of_other_fields(self):
        """编辑标题/备注不应把完成状态改回未完成。"""
        task = self.create_task_ok(title="原标题")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        res = self.client.put(f"/api/tasks/{task['id']}", json={"title": "新标题"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["data"]["completed"])

        app_b = create_app({"db_path": self.db_path})
        client_b = app_b.test_client()
        tasks = client_b.get("/api/tasks").get_json()["data"]
        self.assertTrue(tasks[0]["completed"])
        self.assertEqual(tasks[0]["title"], "新标题")

    def test_db_file_exists_after_completion(self):
        task = self.create_task_ok(title="文件存在")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)


if __name__ == "__main__":
    unittest.main()
