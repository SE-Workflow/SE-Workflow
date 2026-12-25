"""FR-001 任务列表 + 新增 / 编辑 / 删除 的接口测试。

对应 docs/design/02-api-contract.md §6 的 TC-01 ~ TC-05。
"""

from __future__ import annotations

import unittest

from tests.support import AppTestCase


class TaskListTests(AppTestCase):
    """验收点 1：任务列表能显示任务。"""

    def test_empty_list_initially(self):
        self.assertEqual(self.list_tasks(), [])

    def test_list_returns_all_tasks_with_full_fields(self):
        self.create_task_ok(title="任务A")
        self.create_task_ok(title="任务B", note="备注B", remind_at="2030-01-02T09:30")

        tasks = self.list_tasks()
        self.assertEqual(len(tasks), 2)
        for task in tasks:
            self.assertEqual(
                set(task.keys()),
                {
                    "id",
                    "title",
                    "note",
                    "remind_at",
                    "completed",
                    "reminded_at",
                    "created_at",
                    "updated_at",
                },
            )
        by_title = {t["title"]: t for t in tasks}
        self.assertEqual(by_title["任务A"]["note"], "")
        self.assertIsNone(by_title["任务A"]["remind_at"])
        self.assertFalse(by_title["任务A"]["completed"])
        self.assertEqual(by_title["任务B"]["note"], "备注B")
        self.assertEqual(by_title["任务B"]["remind_at"], "2030-01-02T09:30")

    def test_list_order_is_completed_asc_then_id_desc(self):
        first = self.create_task_ok(title="第一条")
        second = self.create_task_ok(title="第二条")
        third = self.create_task_ok(title="第三条")
        # 把第一条标记为已完成（FR-002 接口，此处仅用于验证列表排序契约）
        res = self.client.patch(
            f"/api/tasks/{first['id']}/completion", json={"completed": True}
        )
        self.assertEqual(res.status_code, 200)

        ids = [t["id"] for t in self.list_tasks()]
        self.assertEqual(ids, [third["id"], second["id"], first["id"]])


class TaskCreateTests(AppTestCase):
    """验收点 2：创建后任务出现在列表中（TC-01 / TC-02）。"""

    def test_create_task_appears_in_list(self):
        task = self.create_task_ok(title="写周报", note="周五前提交", remind_at="2030-03-01T09:00")

        self.assertIsInstance(task["id"], int)
        self.assertEqual(task["title"], "写周报")
        self.assertEqual(task["note"], "周五前提交")
        self.assertEqual(task["remind_at"], "2030-03-01T09:00")
        self.assertFalse(task["completed"])
        self.assertIsNone(task["reminded_at"])
        self.assertRegex(task["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
        self.assertEqual(task["created_at"], task["updated_at"])

        listed = self.list_tasks()
        self.assertEqual([t["id"] for t in listed], [task["id"]])
        self.assertEqual(listed[0]["title"], "写周报")

    def test_create_with_only_title_uses_defaults(self):
        task = self.create_task_ok(title="只有标题")
        self.assertEqual(task["note"], "")
        self.assertIsNone(task["remind_at"])
        self.assertFalse(task["completed"])

    def test_create_trims_title_whitespace(self):
        task = self.create_task_ok(title="  带空格的标题  ")
        self.assertEqual(task["title"], "带空格的标题")

    def test_create_ignores_server_managed_fields(self):
        task = self.create_task_ok(
            title="忽略服务端字段",
            id=999,
            created_at="1999-01-01T00:00:00",
            updated_at="1999-01-01T00:00:00",
            reminded_at="1999-01-01T00:00:00",
        )
        self.assertNotEqual(task["id"], 999)
        self.assertNotEqual(task["created_at"], "1999-01-01T00:00:00")
        self.assertIsNone(task["reminded_at"])

    def test_create_rejects_empty_title(self):
        for bad in ["", "   ", "\t\n"]:
            status, body = self.create_task(title=bad)
            self.assertEqual(status, 400, f"标题 {bad!r} 应被拒绝")
            self.assertFalse(body["ok"])
            self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
            self.assertEqual(body["error"]["message"], "标题不能为空")
        self.assertEqual(self.list_tasks(), [])

    def test_create_rejects_missing_title(self):
        status, body = self.create_task(note="没有标题")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")

    def test_create_rejects_too_long_title(self):
        status, body = self.create_task(title="字" * 201)
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("200", body["error"]["message"])

    def test_create_accepts_max_length_title(self):
        task = self.create_task_ok(title="字" * 200)
        self.assertEqual(len(task["title"]), 200)

    def test_create_rejects_too_long_note(self):
        status, body = self.create_task(title="备注过长", note="字" * 2001)
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")

    def test_create_rejects_bad_remind_at_format(self):
        for bad in ["2030-03-01 09:00", "2030-03-01T09:00:00", "2030/03/01T09:00", "明天九点"]:
            status, body = self.create_task(title="提醒格式", remind_at=bad)
            self.assertEqual(status, 400, f"remind_at={bad!r} 应被拒绝")
            self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
            self.assertEqual(body["error"]["message"], "提醒时间格式应为 YYYY-MM-DDTHH:MM")

    def test_create_rejects_impossible_date(self):
        status, body = self.create_task(title="非法日期", remind_at="2030-02-30T09:00")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")

    def test_create_allows_past_remind_at(self):
        task = self.create_task_ok(title="过去时间", remind_at="2000-01-01T00:00")
        self.assertEqual(task["remind_at"], "2000-01-01T00:00")

    def test_create_rejects_non_json_body(self):
        res = self.client.post("/api/tasks", data="not json", content_type="text/plain")
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(body["error"]["message"], "请求格式不正确")

    def test_create_rejects_non_object_json_body(self):
        res = self.client.post("/api/tasks", json=["标题"])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json()["error"]["code"], "VALIDATION_ERROR")


class TaskUpdateTests(AppTestCase):
    """验收点 3：编辑后标题、备注和提醒时间更新（TC-03）。"""

    def test_update_title_note_and_remind_at(self):
        task = self.create_task_ok(title="旧标题", note="旧备注", remind_at="2030-01-01T08:00")

        res = self.client.put(
            f"/api/tasks/{task['id']}",
            json={"title": "新标题", "note": "新备注", "remind_at": "2030-06-01T18:45"},
        )
        self.assertEqual(res.status_code, 200)
        updated = res.get_json()["data"]
        self.assertEqual(updated["id"], task["id"])
        self.assertEqual(updated["title"], "新标题")
        self.assertEqual(updated["note"], "新备注")
        self.assertEqual(updated["remind_at"], "2030-06-01T18:45")
        self.assertEqual(updated["created_at"], task["created_at"])
        self.assertGreaterEqual(updated["updated_at"], task["updated_at"])

        listed = self.list_tasks()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["title"], "新标题")
        self.assertEqual(listed[0]["note"], "新备注")
        self.assertEqual(listed[0]["remind_at"], "2030-06-01T18:45")

    def test_update_is_partial(self):
        task = self.create_task_ok(title="原标题", note="原备注", remind_at="2030-01-01T08:00")

        res = self.client.put(f"/api/tasks/{task['id']}", json={"title": "只改标题"})
        self.assertEqual(res.status_code, 200)
        updated = res.get_json()["data"]
        self.assertEqual(updated["title"], "只改标题")
        self.assertEqual(updated["note"], "原备注")
        self.assertEqual(updated["remind_at"], "2030-01-01T08:00")

    def test_update_can_clear_remind_at(self):
        task = self.create_task_ok(title="清除提醒", remind_at="2030-01-01T08:00")

        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": None})
        self.assertEqual(res.status_code, 200)
        updated = res.get_json()["data"]
        self.assertIsNone(updated["remind_at"])
        self.assertIsNone(updated["reminded_at"])

    def test_update_can_clear_note(self):
        task = self.create_task_ok(title="清除备注", note="有备注")
        res = self.client.put(f"/api/tasks/{task['id']}", json={"note": ""})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["data"]["note"], "")

    def test_update_rejects_empty_title(self):
        task = self.create_task_ok(title="原标题")
        res = self.client.put(f"/api/tasks/{task['id']}", json={"title": "   "})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json()["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(self.list_tasks()[0]["title"], "原标题")

    def test_update_rejects_bad_remind_at(self):
        task = self.create_task_ok(title="原标题")
        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": "2030-13-01T08:00"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json()["error"]["code"], "VALIDATION_ERROR")
        self.assertIsNone(self.list_tasks()[0]["remind_at"])

    def test_update_missing_task_returns_404(self):
        res = self.client.put("/api/tasks/9999", json={"title": "不存在"})
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")
        self.assertEqual(body["error"]["message"], "任务不存在")

    def test_update_rejects_non_json_body(self):
        task = self.create_task_ok(title="原标题")
        res = self.client.put(
            f"/api/tasks/{task['id']}", data="oops", content_type="text/plain"
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json()["error"]["code"], "VALIDATION_ERROR")


class TaskDeleteTests(AppTestCase):
    """验收点 4：删除后任务不再显示（TC-04 / TC-05）。"""

    def test_delete_removes_task_from_list(self):
        keep = self.create_task_ok(title="保留")
        gone = self.create_task_ok(title="删除我")

        res = self.client.delete(f"/api/tasks/{gone['id']}")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["data"], {"id": gone["id"], "deleted": True})

        listed = self.list_tasks()
        self.assertEqual([t["id"] for t in listed], [keep["id"]])
        self.assertNotIn("删除我", self.titles())

    def test_deleted_task_returns_404_on_get(self):
        task = self.create_task_ok(title="删除后读取")
        self.client.delete(f"/api/tasks/{task['id']}")

        res = self.client.get(f"/api/tasks/{task['id']}")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json()["error"]["code"], "NOT_FOUND")

    def test_delete_missing_task_returns_404(self):
        res = self.client.delete("/api/tasks/4242")
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")
        self.assertEqual(body["error"]["message"], "任务不存在")

    def test_delete_twice_returns_404_second_time(self):
        task = self.create_task_ok(title="重复删除")
        self.assertEqual(self.client.delete(f"/api/tasks/{task['id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/tasks/{task['id']}").status_code, 404)

    def test_delete_does_not_affect_other_tasks(self):
        a = self.create_task_ok(title="A")
        b = self.create_task_ok(title="B")
        c = self.create_task_ok(title="C")
        self.client.delete(f"/api/tasks/{b['id']}")
        self.assertEqual(sorted(self.titles()), ["A", "C"])
        self.assertEqual(
            sorted(t["id"] for t in self.list_tasks()), sorted([a["id"], c["id"]])
        )


class TaskReadTests(AppTestCase):
    """TC-05：读取单个任务与不存在任务。"""

    def test_get_single_task(self):
        task = self.create_task_ok(title="读取我", note="备注")
        res = self.client.get(f"/api/tasks/{task['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["data"], task)

    def test_get_missing_task_returns_404(self):
        res = self.client.get("/api/tasks/12345")
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")
        self.assertEqual(body["error"]["message"], "任务不存在")


class ErrorEnvelopeTests(AppTestCase):
    """统一响应包络与错误码（docs/design/02-api-contract.md §1.1 / §1.2）。"""

    def test_unknown_route_returns_json_404(self):
        res = self.client.get("/api/not-exist")
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")

    def test_method_not_allowed_returns_json_405(self):
        res = self.client.post("/api/tasks/1/completion", json={})
        self.assertEqual(res.status_code, 405)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "METHOD_NOT_ALLOWED")
        self.assertEqual(body["error"]["message"], "不支持的请求方法")

    def test_error_message_is_chinese(self):
        status, body = self.create_task(title="")
        self.assertEqual(status, 400)
        message = body["error"]["message"]
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in message), message)


if __name__ == "__main__":
    unittest.main()
