"""FR-003 提醒接口测试：一次性提醒的服务端裁决（TC-09 ~ TC-14）。

契约来源：docs/design/02-api-contract.md §4、docs/design/03-data-and-state.md §2.3/§2.4/§3/§4。
"""

from __future__ import annotations

import os
import sqlite3
import unittest
from datetime import datetime, timedelta

from tests.support import AppTestCase

REMIND_FORMAT = "%Y-%m-%dT%H:%M"


def minute(offset_minutes: int = 0) -> str:
    """相对当前时间偏移若干分钟的 ``YYYY-MM-DDTHH:MM`` 字符串。"""
    return (datetime.now() + timedelta(minutes=offset_minutes)).strftime(REMIND_FORMAT)


class ReminderApiTestCase(AppTestCase):
    """提醒接口公共辅助。"""

    def due(self):
        res = self.client.get("/api/reminders/due")
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        body = res.get_json()
        self.assertTrue(body["ok"])
        return body["data"]

    def due_ids(self):
        return [r["id"] for r in self.due()]

    def ack(self, task_id: int):
        return self.client.post(f"/api/tasks/{task_id}/remind-ack", json={})

    def consume(self):
        res = self.client.post("/api/reminders/consume-expired", json={})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        body = res.get_json()
        self.assertTrue(body["ok"])
        return body["data"]["consumed"]

    def db_row(self, task_id: int):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        finally:
            conn.close()


class ReminderSaveTests(ReminderApiTestCase):
    """验收标准 1：任务可保存一个提醒时间。"""

    def test_create_task_with_remind_at_persists(self):
        remind_at = minute(30)
        task = self.create_task_ok(title="写周报", remind_at=remind_at)
        self.assertEqual(task["remind_at"], remind_at)
        self.assertIsNone(task["reminded_at"], "新建任务的 reminded_at 必须为 null")
        self.assertEqual(self.db_row(task["id"])["remind_at"], remind_at)

    def test_create_task_without_remind_at(self):
        task = self.create_task_ok(title="无提醒")
        self.assertIsNone(task["remind_at"])
        self.assertIsNone(task["reminded_at"])

    def test_update_task_sets_remind_at(self):
        task = self.create_task_ok(title="待设置提醒")
        remind_at = minute(45)
        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": remind_at})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["data"]["remind_at"], remind_at)
        self.assertEqual(self.db_row(task["id"])["remind_at"], remind_at)

    def test_update_task_clears_remind_at_and_resets_reminded_at(self):
        task = self.create_task_ok(title="清除提醒", remind_at=minute(-5))
        self.ack(task["id"])
        self.assertIsNotNone(self.db_row(task["id"])["reminded_at"])

        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": None})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()["data"]
        self.assertIsNone(data["remind_at"])
        self.assertIsNone(data["reminded_at"], "清除提醒必须同时重置 reminded_at（INV-1）")

    def test_invalid_remind_at_rejected(self):
        for bad in ["2025-03-01 09:00", "2025-03-01T09:00:00", "2025-13-01T09:00",
                    "2025-02-30T09:00", "明天九点", "", 12345, True]:
            with self.subTest(remind_at=bad):
                status, body = self.create_task(title="非法提醒", remind_at=bad)
                self.assertEqual(status, 400, f"{bad!r} 应被拒绝")
                self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
                self.assertIn("提醒时间", body["error"]["message"])

    def test_remind_at_survives_restart(self):
        remind_at = minute(60)
        task = self.create_task_ok(title="重启后仍在", remind_at=remind_at)
        from app import create_app

        app2 = create_app({"db_path": self.db_path})
        client2 = app2.test_client()
        data = client2.get(f"/api/tasks/{task['id']}").get_json()["data"]
        self.assertEqual(data["remind_at"], remind_at)


class ReminderDueTests(ReminderApiTestCase):
    """验收标准 2：页面打开时到点只触发一次（服务端裁决部分）。"""

    def test_tc09_due_returns_task_when_time_reached(self):
        task = self.create_task_ok(title="到点任务", note="备注", remind_at=minute(-1))
        due = self.due()
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["id"], task["id"])
        self.assertEqual(due[0]["title"], "到点任务")
        self.assertEqual(due[0]["note"], "备注")
        self.assertEqual(due[0]["remind_at"], task["remind_at"])
        self.assertEqual(set(due[0].keys()), {"id", "title", "note", "remind_at"})

    def test_tc09_due_at_exact_current_minute(self):
        """提醒时间恰好等于当前分钟 → 视为已到点（边界情形表）。"""
        task = self.create_task_ok(title="正好到点", remind_at=minute(0))
        self.assertIn(task["id"], self.due_ids())

    def test_tc11_future_reminder_not_due(self):
        # 用「当前分钟 + 2 分钟」而不是 +1：到点判定按分钟粒度比较，
        # 若用例恰好在整分钟边界前执行，+1 分钟会跨到下一分钟而被判为已到点（时间相关抖动）。
        self.create_task_ok(title="未来任务", remind_at=minute(2))
        self.assertEqual(self.due(), [])

    def test_tc11_task_without_remind_at_never_due(self):
        self.create_task_ok(title="无提醒任务")
        self.assertEqual(self.due(), [])

    def test_tc13_completed_task_not_due(self):
        task = self.create_task_ok(title="已完成任务", remind_at=minute(-1))
        res = self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.due(), [], "已完成任务到点也不得提醒")

    def test_tc13_restored_task_becomes_due_again(self):
        task = self.create_task_ok(title="恢复未完成", remind_at=minute(-1))
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertEqual(self.due(), [])
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": False})
        self.assertIn(task["id"], self.due_ids())

    def test_due_is_pure_query(self):
        """due 接口不修改任何数据（可被每 5 秒安全轮询）。"""
        task = self.create_task_ok(title="纯查询", remind_at=minute(-1))
        self.due()
        self.due()
        self.assertIsNone(self.db_row(task["id"])["reminded_at"])
        self.assertEqual(len(self.due()), 1)

    def test_due_ordering(self):
        """排序：remind_at ASC, id ASC。"""
        a = self.create_task_ok(title="A", remind_at=minute(-30))
        b = self.create_task_ok(title="B", remind_at=minute(-10))
        c = self.create_task_ok(title="C", remind_at=minute(-30))
        self.assertEqual(self.due_ids(), [a["id"], c["id"], b["id"]])

    def test_due_skips_reminded_tasks(self):
        fired = self.create_task_ok(title="已提醒", remind_at=minute(-5))
        pending = self.create_task_ok(title="未提醒", remind_at=minute(-1))
        self.ack(fired["id"])
        self.assertEqual(self.due_ids(), [pending["id"]])


class ReminderAckTests(ReminderApiTestCase):
    """验收标准 2：同一次提醒不得重复触发（ack 幂等）。"""

    def test_tc10_ack_marks_reminded_and_removes_from_due(self):
        task = self.create_task_ok(title="写周报", remind_at=minute(-1))
        res = self.ack(task["id"])
        self.assertEqual(res.status_code, 200)
        data = res.get_json()["data"]
        self.assertIsNotNone(data["reminded_at"])
        self.assertEqual(self.due(), [], "ack 后 due 不得再返回该任务")
        self.assertEqual(self.db_row(task["id"])["reminded_at"], data["reminded_at"])

    def test_tc10_ack_is_idempotent(self):
        task = self.create_task_ok(title="幂等 ack", remind_at=minute(-1))
        first = self.ack(task["id"]).get_json()["data"]["reminded_at"]
        for _ in range(3):
            res = self.ack(task["id"])
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["data"]["reminded_at"], first,
                             "重复 ack 不得改写首次触发时间")
        self.assertEqual(self.db_row(task["id"])["reminded_at"], first)

    def test_ack_does_not_change_updated_at(self):
        """ack 只写 reminded_at，不改 updated_at（提醒与编辑相互独立）。"""
        task = self.create_task_ok(title="不改 updated_at", remind_at=minute(-1))
        before = self.db_row(task["id"])["updated_at"]
        self.ack(task["id"])
        self.assertEqual(self.db_row(task["id"])["updated_at"], before)

    def test_ack_unknown_task_returns_404(self):
        res = self.ack(999999)
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "NOT_FOUND")
        self.assertEqual(body["error"]["message"], "任务不存在")

    def test_ack_after_delete_returns_404(self):
        task = self.create_task_ok(title="将被删除", remind_at=minute(-1))
        self.client.delete(f"/api/tasks/{task['id']}")
        self.assertEqual(self.ack(task["id"]).status_code, 404)

    def test_ack_accepts_empty_body(self):
        task = self.create_task_ok(title="空请求体", remind_at=minute(-1))
        res = self.client.post(f"/api/tasks/{task['id']}/remind-ack")
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.get_json()["data"]["reminded_at"])

    def test_ack_on_task_without_remind_at(self):
        """无提醒时间的任务被 ack：不报错，但不得违反 INV-1/INV-2。"""
        task = self.create_task_ok(title="无提醒")
        res = self.ack(task["id"])
        self.assertEqual(res.status_code, 200)
        row = self.db_row(task["id"])
        self.assertIsNone(row["remind_at"])
        self.assertIsNone(row["reminded_at"], "remind_at 为空时 reminded_at 必须保持为空")

    def test_ack_method_not_allowed(self):
        task = self.create_task_ok(title="方法不允许", remind_at=minute(-1))
        res = self.client.get(f"/api/tasks/{task['id']}/remind-ack")
        self.assertEqual(res.status_code, 405)
        self.assertEqual(res.get_json()["error"]["code"], "METHOD_NOT_ALLOWED")


class ReminderConsumeExpiredTests(ReminderApiTestCase):
    """验收标准 3：关闭页面不触发，重新打开不补发过期提醒。"""

    def test_tc12_consume_expired_marks_and_returns_count(self):
        a = self.create_task_ok(title="过期1", remind_at=minute(-180))
        b = self.create_task_ok(title="过期2", remind_at=minute(-60))
        consumed = self.consume()
        self.assertEqual(consumed, 2)
        self.assertEqual(self.due(), [], "消费后 due 必须为空（不补发）")
        for task in (a, b):
            self.assertIsNotNone(self.db_row(task["id"])["reminded_at"])

    def test_consume_expired_ignores_future_reminders(self):
        future = self.create_task_ok(title="未来", remind_at=minute(30))
        self.assertEqual(self.consume(), 0)
        self.assertIsNone(self.db_row(future["id"])["reminded_at"])
        self.assertEqual(self.due(), [])

    def test_consume_expired_includes_completed_tasks(self):
        """契约 §4.3：含已完成任务（避免恢复未完成时补发）。"""
        task = self.create_task_ok(title="已完成过期", remind_at=minute(-30))
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertEqual(self.consume(), 1)
        self.assertIsNotNone(self.db_row(task["id"])["reminded_at"])

        # 恢复未完成后也不补发
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": False})
        self.assertEqual(self.due(), [])

    def test_consume_expired_is_idempotent(self):
        self.create_task_ok(title="过期", remind_at=minute(-10))
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.consume(), 0, "第二次消费不得重复计数")
        self.assertEqual(self.consume(), 0)

    def test_consume_expired_does_not_return_reminder_content(self):
        self.create_task_ok(title="机密标题", remind_at=minute(-10))
        res = self.client.post("/api/reminders/consume-expired", json={})
        body = res.get_json()
        self.assertEqual(set(body["data"].keys()), {"consumed"})
        self.assertNotIn("机密标题", res.get_data(as_text=True))

    def test_consume_expired_skips_already_reminded(self):
        task = self.create_task_ok(title="已提醒", remind_at=minute(-10))
        self.ack(task["id"])
        self.assertEqual(self.consume(), 0)

    def test_consume_expired_ignores_tasks_without_remind_at(self):
        self.create_task_ok(title="无提醒")
        self.assertEqual(self.consume(), 0)

    def test_consume_expired_method_not_allowed(self):
        res = self.client.get("/api/reminders/consume-expired")
        self.assertEqual(res.status_code, 405)
        self.assertEqual(res.get_json()["error"]["code"], "METHOD_NOT_ALLOWED")


class ReminderRescheduleTests(ReminderApiTestCase):
    """TC-14：修改提醒时间可再次触发。"""

    def test_tc14_changing_remind_at_resets_reminded_at(self):
        task = self.create_task_ok(title="改期", remind_at=minute(-10))
        self.ack(task["id"])
        self.assertEqual(self.due(), [])

        new_time = minute(-1)
        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": new_time})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()["data"]
        self.assertEqual(data["remind_at"], new_time)
        self.assertIsNone(data["reminded_at"], "改期后 reminded_at 必须重置为 null")
        self.assertIn(task["id"], self.due_ids(), "改期到已到点时间后应可再次触发")

    def test_tc14_same_remind_at_keeps_reminded_at(self):
        remind_at = minute(-10)
        task = self.create_task_ok(title="未改期", remind_at=remind_at)
        self.ack(task["id"])
        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": remind_at})
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.get_json()["data"]["reminded_at"],
                             "remind_at 未变化时不得重置 reminded_at（不重复触发）")
        self.assertEqual(self.due(), [])

    def test_editing_other_fields_keeps_reminded_at(self):
        task = self.create_task_ok(title="改标题", remind_at=minute(-10))
        self.ack(task["id"])
        res = self.client.put(f"/api/tasks/{task['id']}", json={"title": "改标题-新"})
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.get_json()["data"]["reminded_at"])
        self.assertEqual(self.due(), [])

    def test_completion_toggle_keeps_reminded_at(self):
        task = self.create_task_ok(title="完成切换", remind_at=minute(-10))
        self.ack(task["id"])
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": False})
        self.assertIsNotNone(self.db_row(task["id"])["reminded_at"])
        self.assertEqual(self.due(), [], "已提醒的提醒不得因完成状态切换而重新触发")


class ReminderInvariantTests(ReminderApiTestCase):
    """docs/design/03-data-and-state.md §2.5 不变量（提醒相关部分）。"""

    def test_inv1_remind_at_null_implies_reminded_at_null(self):
        task = self.create_task_ok(title="INV-1", remind_at=minute(-5))
        self.ack(task["id"])
        self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": None})
        row = self.db_row(task["id"])
        self.assertIsNone(row["remind_at"])
        self.assertIsNone(row["reminded_at"])

    def test_inv2_reminded_at_not_null_implies_remind_at_not_null(self):
        task = self.create_task_ok(title="INV-2", remind_at=minute(-5))
        self.ack(task["id"])
        row = self.db_row(task["id"])
        self.assertIsNotNone(row["reminded_at"])
        self.assertIsNotNone(row["remind_at"])

    def test_inv3_reminded_task_never_due_again(self):
        task = self.create_task_ok(title="INV-3", remind_at=minute(-5))
        self.ack(task["id"])
        for _ in range(3):
            self.assertNotIn(task["id"], self.due_ids())

    def test_inv6_deleted_task_not_in_any_response(self):
        task = self.create_task_ok(title="INV-6", remind_at=minute(-5))
        self.client.delete(f"/api/tasks/{task['id']}")
        self.assertEqual(self.due(), [])
        self.assertEqual(self.consume(), 0)
        self.assertEqual(self.ack(task["id"]).status_code, 404)


class ReminderPersistenceTests(ReminderApiTestCase):
    """提醒状态在应用重启后保持（FR-004 与 FR-003 的交叉验证）。"""

    def test_reminded_at_survives_restart(self):
        from app import create_app

        task = self.create_task_ok(title="重启后不重复提醒", remind_at=minute(-5))
        acked = self.ack(task["id"]).get_json()["data"]["reminded_at"]

        app2 = create_app({"db_path": self.db_path})
        client2 = app2.test_client()
        data = client2.get(f"/api/tasks/{task['id']}").get_json()["data"]
        self.assertEqual(data["reminded_at"], acked)
        due = client2.get("/api/reminders/due").get_json()["data"]
        self.assertEqual(due, [], "重启后已提醒的任务不得再次触发")

    def test_pending_reminder_survives_restart(self):
        from app import create_app

        remind_at = minute(30)
        task = self.create_task_ok(title="重启后仍待提醒", remind_at=remind_at)
        app2 = create_app({"db_path": self.db_path})
        client2 = app2.test_client()
        data = client2.get(f"/api/tasks/{task['id']}").get_json()["data"]
        self.assertEqual(data["remind_at"], remind_at)
        self.assertIsNone(data["reminded_at"])

    def test_db_file_exists_and_non_empty(self):
        self.create_task_ok(title="落盘", remind_at=minute(-1))
        self.ack(1)
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)


if __name__ == "__main__":
    unittest.main()
