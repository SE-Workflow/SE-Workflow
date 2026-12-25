"""T09 · QA 独立验收测试（需求：Test，6 条需求）。

本文件是 T09 的**独立验证**证据：不复用实现方（T02–T07）的断言口径，
而是按需求原文逐条重新设计输入数据与预期结果，用黑盒方式（HTTP 接口 +
真实子进程 + 真实 SQLite 文件 + 真实执行 static/app.js）验证。

覆盖映射（需求 → 测试类）：

| 需求 | 验收语句 | 测试类 |
|---|---|---|
| FR-001 | 列表能显示任务；创建后出现在列表；编辑后标题/备注/提醒时间更新；删除后不再显示 | ``Fr001TaskCrudAcceptanceTests`` |
| FR-002 | 勾选完成并持久化；再次操作恢复未完成；刷新与重启后状态保持 | ``Fr002CompletionAcceptanceTests`` |
| FR-003 | 可保存一个提醒时间；页面打开时到点只触发一次页内提醒并尝试浏览器通知；关闭页面不触发，重新打开不补发过期提醒 | ``Fr003ReminderAcceptanceTests`` |
| FR-004 | 可在 127.0.0.1:5050 打开中文页面；任务保存在 SQLite 文件，重启 Flask 进程后任务与完成状态仍在 | ``Fr004RuntimeAcceptanceTests`` |
| FR-005 | README 提供启动步骤；``python -m pytest -q`` 通过并覆盖四类逻辑 | ``Fr005ReadmeAndSuiteAcceptanceTests`` |
| NFR-001 | 仅 Flask + SQLite + 原生前端；无登录、无外部服务、无重复提醒/优先级/搜索/排序 | ``Nfr001ScopeAcceptanceTests`` |

运行：``python -m pytest tests/test_qa_acceptance.py -q``
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from tests.support import AppTestCase

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(BASE_DIR, "tests", "js", "reminder_harness.js")
BASE_URL = "http://127.0.0.1:5050"


def read(rel_path: str) -> str:
    with open(os.path.join(BASE_DIR, rel_path), encoding="utf-8") as fh:
        return fh.read()


def port_is_free(host: str = "127.0.0.1", port: int = 5050) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) != 0


def http_json(method: str, path: str, payload=None, timeout: float = 5.0):
    """真实 HTTP 调用（标准库 urllib），返回 (status, body_text)。"""
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也要能读到包络
        return exc.code, exc.read().decode("utf-8")


# ==========================================================================
# FR-001 · 任务列表 / 新增 / 编辑 / 删除
# ==========================================================================
class Fr001TaskCrudAcceptanceTests(AppTestCase):
    """FR-001：本地网页任务列表，支持新增、编辑、删除；任务含标题、备注、提醒时间、完成状态。"""

    def test_ac_01_list_shows_existing_tasks(self):
        """验收：任务列表能显示任务。"""
        self.create_task_ok(title="买牛奶", note="两盒")
        self.create_task_ok(title="写周报", note="周五前提交", remind_at="2030-05-01T09:00")

        res = self.client.get("/api/tasks")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        titles = [t["title"] for t in body["data"]]
        self.assertEqual(sorted(titles), ["买牛奶", "写周报"])
        # 列表项必须带齐界面渲染所需的 4 个字段
        for task in body["data"]:
            for field in ("id", "title", "note", "remind_at", "completed"):
                self.assertIn(field, task, f"列表项缺少字段 {field}")

    def test_ac_02_created_task_appears_in_list(self):
        """验收：创建后任务出现在列表中。"""
        status, body = self.create_task(title="QA 新增任务", note="来自 T09", remind_at="2030-06-01T08:30")
        self.assertEqual(status, 201)
        created = body["data"]
        self.assertEqual(created["title"], "QA 新增任务")
        self.assertEqual(created["note"], "来自 T09")
        self.assertEqual(created["remind_at"], "2030-06-01T08:30")
        self.assertFalse(created["completed"], "新建任务默认未完成")

        listed = self.list_tasks()
        self.assertEqual([t["id"] for t in listed], [created["id"]])
        self.assertEqual(listed[0]["title"], "QA 新增任务")

    def test_ac_03_edit_updates_title_note_and_remind_at(self):
        """验收：编辑后标题、备注和提醒时间更新。"""
        task = self.create_task_ok(title="旧标题", note="旧备注", remind_at="2030-01-01T07:00")

        res = self.client.put(
            f"/api/tasks/{task['id']}",
            json={"title": "新标题", "note": "新备注", "remind_at": "2030-12-31T23:59"},
        )
        self.assertEqual(res.status_code, 200)
        updated = res.get_json()["data"]
        self.assertEqual(updated["title"], "新标题")
        self.assertEqual(updated["note"], "新备注")
        self.assertEqual(updated["remind_at"], "2030-12-31T23:59")
        self.assertEqual(updated["id"], task["id"], "编辑不得改变任务 id")

        # 回读列表确认已落库（不是仅回显请求体）
        listed = self.list_tasks()
        self.assertEqual(listed[0]["title"], "新标题")
        self.assertEqual(listed[0]["note"], "新备注")
        self.assertEqual(listed[0]["remind_at"], "2030-12-31T23:59")

        # 直读 SQLite 文件确认持久化
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT title, note, remind_at FROM tasks WHERE id = ?", (task["id"],)
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("新标题", "新备注", "2030-12-31T23:59"))

    def test_ac_03b_edit_can_clear_remind_at(self):
        """编辑时显式传 null 可清除提醒时间（界面「清空提醒」路径）。"""
        task = self.create_task_ok(title="带提醒", remind_at="2030-03-03T03:03")
        res = self.client.put(f"/api/tasks/{task['id']}", json={"remind_at": None})
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.get_json()["data"]["remind_at"])
        self.assertIsNone(self.list_tasks()[0]["remind_at"])

    def test_ac_04_deleted_task_no_longer_listed(self):
        """验收：删除后任务不再显示。"""
        keep = self.create_task_ok(title="保留任务")
        gone = self.create_task_ok(title="待删除任务")

        res = self.client.delete(f"/api/tasks/{gone['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["ok"])

        listed = self.list_tasks()
        self.assertEqual([t["id"] for t in listed], [keep["id"]])
        self.assertNotIn("待删除任务", [t["title"] for t in listed])

        # 删除后按 id 读取应 404（确实不存在，而非仅被过滤）
        detail = self.client.get(f"/api/tasks/{gone['id']}")
        self.assertEqual(detail.status_code, 404)
        self.assertEqual(detail.get_json()["error"]["code"], "NOT_FOUND")

        # 直读 SQLite 确认行已删除
        conn = sqlite3.connect(self.db_path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 1)

    def test_ac_05_page_exposes_crud_ui_hooks(self):
        """界面层：页面提供新增表单、列表容器与编辑/删除入口（中文文案）。"""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        for hook in ['id="task-form"', 'id="task-list"', 'id="title"', 'id="note"',
                     'id="remind_at"', 'id="cancel-edit"', 'id="list-empty"']:
            self.assertIn(hook, html, f"页面缺少界面钩子 {hook}")
        for text in ["新增任务", "任务列表", "标题", "备注", "提醒时间", "添加任务"]:
            self.assertIn(text, html, f"页面缺少中文文案「{text}」")

        js = read("static/app.js")
        for call in ["request('POST', API, payload)", "request('PUT', API + '/' + state.editingId, payload)",
                     "request('DELETE', API + '/' + task.id)"]:
            self.assertIn(call, js, f"app.js 缺少 CRUD 调用：{call}")
        for label in ["'编辑'", "'删除'", "'保存修改'"]:
            self.assertIn(label, js, f"app.js 缺少中文按钮文案：{label}")

    def test_ac_06_validation_rejects_bad_input_with_chinese_message(self):
        """异常路径：空标题 / 非法提醒时间被拒绝，错误信息为中文。"""
        status, body = self.create_task(title="   ")
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(body["error"]["message"], "标题不能为空")

        status, body = self.create_task(title="格式错误", remind_at="2030/01/01 09:00")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["message"], "提醒时间格式应为 YYYY-MM-DDTHH:MM")
        self.assertEqual(self.list_tasks(), [], "校验失败不得写入任何任务")


# ==========================================================================
# FR-002 · 完成状态切换与持久化
# ==========================================================================
class Fr002CompletionAcceptanceTests(AppTestCase):
    """FR-002：勾选完成 / 恢复未完成 / 刷新与重启后状态保持。"""

    def test_ac_07_check_completed_persists(self):
        """验收：勾选完成后任务显示已完成状态并持久化。"""
        task = self.create_task_ok(title="完成我")
        res = self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["data"]["completed"])

        # 回读接口
        self.assertTrue(self.list_tasks()[0]["completed"])
        # 直读 SQLite 文件
        conn = sqlite3.connect(self.db_path)
        try:
            value = conn.execute(
                "SELECT completed FROM tasks WHERE id = ?", (task["id"],)
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(value, 1, "完成状态必须落库为 completed = 1")

    def test_ac_08_uncheck_restores_not_completed(self):
        """验收：再次操作可恢复未完成。"""
        task = self.create_task_ok(title="反复切换")
        for expected in (True, False, True, False):
            res = self.client.patch(
                f"/api/tasks/{task['id']}/completion", json={"completed": expected}
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["data"]["completed"], expected)
            self.assertEqual(self.list_tasks()[0]["completed"], expected)

        conn = sqlite3.connect(self.db_path)
        try:
            value = conn.execute(
                "SELECT completed FROM tasks WHERE id = ?", (task["id"],)
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(value, 0, "恢复未完成后必须落库为 completed = 0")

    def test_ac_09_state_survives_refresh(self):
        """验收：刷新（重新请求列表 / 重建应用实例）后状态保持。"""
        done = self.create_task_ok(title="已完成任务")
        self.create_task_ok(title="未完成任务")
        self.client.patch(f"/api/tasks/{done['id']}/completion", json={"completed": True})

        # 刷新 = 重新 GET 列表
        first = {t["title"]: t["completed"] for t in self.list_tasks()}
        second = {t["title"]: t["completed"] for t in self.list_tasks()}
        self.assertEqual(first, {"已完成任务": True, "未完成任务": False})
        self.assertEqual(first, second)

        # 刷新 = 重建应用实例（同一 SQLite 文件）
        from app import create_app

        app2 = create_app({"db_path": self.db_path})
        client2 = app2.test_client()
        after = {t["title"]: t["completed"] for t in client2.get("/api/tasks").get_json()["data"]}
        self.assertEqual(after, {"已完成任务": True, "未完成任务": False})

    def test_ac_10_state_survives_real_process_restart(self):
        """验收：重启（真实子进程）后完成状态保持。"""
        tmpdir = tempfile.mkdtemp(prefix="todo_qa_restart_")
        db_path = os.path.join(tmpdir, "qa_restart.db")
        env = dict(os.environ, TODO_DB_PATH=db_path)
        try:
            write = subprocess.run(
                [sys.executable, "-c", _QA_WRITE_SCRIPT],
                cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(write.returncode, 0, write.stdout + write.stderr)
            self.assertIn("QA_WROTE", write.stdout)

            read_back = subprocess.run(
                [sys.executable, "-c", _QA_READ_SCRIPT],
                cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(read_back.returncode, 0, read_back.stdout + read_back.stderr)
            self.assertIn("QA_READ_OK", read_back.stdout)
            self.assertIn("QA已完成|True", read_back.stdout)
            self.assertIn("QA未完成|False", read_back.stdout)
            self.assertTrue(os.path.exists(db_path))
            self.assertGreater(os.path.getsize(db_path), 0)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_ac_11_completion_ui_shows_status(self):
        """界面层：勾选控件与「已完成/未完成」状态文案存在。"""
        js = read("static/app.js")
        self.assertIn("checkbox.type = 'checkbox'", js)
        self.assertIn("checkbox.checked = !!task.completed", js)
        self.assertIn("'/completion'", js)
        self.assertIn("task.completed ? '已完成' : '未完成'", js)
        self.assertIn("'task-item' + (task.completed ? ' done' : '')", js)
        css = read("static/app.css")
        self.assertIn(".task-status", css)
        self.assertIn(".task-checkbox", css)


_QA_WRITE_SCRIPT = """
from app import create_app
app = create_app()
c = app.test_client()
done = c.post('/api/tasks', json={'title': 'QA已完成', 'note': '重启前勾选'}).get_json()['data']
c.post('/api/tasks', json={'title': 'QA未完成', 'note': '重启前未勾选'})
c.patch('/api/tasks/%d/completion' % done['id'], json={'completed': True})
print('QA_WROTE', done['id'])
"""

_QA_READ_SCRIPT = """
from app import create_app
app = create_app()
c = app.test_client()
tasks = c.get('/api/tasks').get_json()['data']
for t in tasks:
    print('%s|%s' % (t['title'], t['completed']))
print('QA_READ_OK', len(tasks))
"""


# ==========================================================================
# FR-003 · 一次性提醒
# ==========================================================================
class Fr003ReminderAcceptanceTests(AppTestCase):
    """FR-003：一次性日期时间提醒；页面打开时到点触发一次；关闭页面不触发、重开不补发。"""

    def test_ac_12_task_can_store_one_remind_at(self):
        """验收：任务可保存一个提醒时间。"""
        task = self.create_task_ok(title="提醒任务", remind_at="2030-07-07T07:07")
        self.assertEqual(task["remind_at"], "2030-07-07T07:07")
        self.assertIsNone(task["reminded_at"], "新建任务的 reminded_at 必须为空")

        detail = self.client.get(f"/api/tasks/{task['id']}").get_json()["data"]
        self.assertEqual(detail["remind_at"], "2030-07-07T07:07")

        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT remind_at, reminded_at FROM tasks WHERE id = ?", (task["id"],)
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("2030-07-07T07:07", None))

    def test_ac_13_due_reminder_returned_once_then_acked(self):
        """验收：到点后 due 返回该提醒；ack 之后不再返回（一次性）。"""
        task = self.create_task_ok(title="到点提醒", note="正文", remind_at="2020-01-01T09:00")

        due = self.client.get("/api/reminders/due").get_json()["data"]
        self.assertEqual([d["id"] for d in due], [task["id"]])
        self.assertEqual(due[0]["title"], "到点提醒")
        self.assertEqual(due[0]["note"], "正文")

        # due 是纯查询：多次轮询结果一致，且不写 reminded_at
        again = self.client.get("/api/reminders/due").get_json()["data"]
        self.assertEqual([d["id"] for d in again], [task["id"]])
        self.assertIsNone(self.client.get(f"/api/tasks/{task['id']}").get_json()["data"]["reminded_at"])

        ack = self.client.post(f"/api/tasks/{task['id']}/remind-ack", json={})
        self.assertEqual(ack.status_code, 200)
        self.assertIsNotNone(ack.get_json()["data"]["reminded_at"])

        after = self.client.get("/api/reminders/due").get_json()["data"]
        self.assertEqual(after, [], "同一次提醒不得重复触发（一次性）")

    def test_ac_14_ack_is_idempotent(self):
        """重复 ack 不改变首次触发时间（多标签页并发安全）。"""
        task = self.create_task_ok(title="幂等 ack", remind_at="2020-01-01T09:00")
        first = self.client.post(f"/api/tasks/{task['id']}/remind-ack", json={}).get_json()["data"]
        second = self.client.post(f"/api/tasks/{task['id']}/remind-ack", json={}).get_json()["data"]
        self.assertEqual(first["reminded_at"], second["reminded_at"])

    def test_ac_15_future_reminder_not_due(self):
        """未到点不触发（用 +2 分钟规避分钟粒度边界抖动）。"""
        from datetime import datetime, timedelta

        future = (datetime.now() + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")
        self.create_task_ok(title="未来提醒", remind_at=future)
        self.assertEqual(self.client.get("/api/reminders/due").get_json()["data"], [])

    def test_ac_16_expired_reminder_consumed_silently_on_reopen(self):
        """验收：关闭页面期间到点 → 重新打开不补发（过期提醒被静默消费）。"""
        task = self.create_task_ok(title="过期提醒", remind_at="2020-01-01T09:00")

        res = self.client.post("/api/reminders/consume-expired", json={})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["data"]["consumed"], 1)

        # 消费后 due 为空 → 页面重新打开时不会补发
        self.assertEqual(self.client.get("/api/reminders/due").get_json()["data"], [])
        detail = self.client.get(f"/api/tasks/{task['id']}").get_json()["data"]
        self.assertIsNotNone(detail["reminded_at"], "过期提醒必须被标记为已提醒")
        self.assertEqual(detail["remind_at"], "2020-01-01T09:00", "消费不得清除提醒时间")

        # 重复消费幂等
        again = self.client.post("/api/reminders/consume-expired", json={})
        self.assertEqual(again.get_json()["data"]["consumed"], 0)

    def test_ac_17_completed_task_does_not_remind(self):
        """已完成任务到点不提醒（提醒只针对未完成任务）。"""
        task = self.create_task_ok(title="已完成不提醒", remind_at="2020-01-01T09:00")
        self.client.patch(f"/api/tasks/{task['id']}/completion", json={"completed": True})
        self.assertEqual(self.client.get("/api/reminders/due").get_json()["data"], [])

    def test_ac_18_frontend_fires_once_and_attempts_notification(self):
        """验收：页面打开时到点只触发一次页内提醒并尝试浏览器通知（真实执行 app.js）。"""
        if not shutil.which("node"):
            self.skipTest("需要 Node.js 才能执行前端行为夹具")
        proc = subprocess.run(
            ["node", HARNESS], cwd=BASE_DIR, capture_output=True, text=True,
            encoding="utf-8", timeout=120
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(proc.returncode, 0, f"提醒行为夹具失败：\n{output}")
        self.assertIn("失败 0 项", output, output)
        for expected in [
            "PASS | S1 页内横幅显示中文提醒文案",
            "PASS | S1 浏览器通知被调用一次",
            "PASS | S1 remind-ack 只调用一次",
            "PASS | S1 多轮轮询后通知仍只触发一次",
            "PASS | S1 多轮轮询后 ack 仍只调用一次",
            "PASS | S3 页面加载先调用 consume-expired",
            "PASS | S3 过期提醒不弹横幅",
            "PASS | S3 过期提醒被静默消费",
        ]:
            self.assertIn(expected, output, output)

    def test_ac_19_frontend_has_no_trigger_when_page_closed(self):
        """验收：关闭页面不触发 —— 提醒只由页面内轮询驱动，服务端无后台调度器。"""
        js = read("static/app.js")
        self.assertIn("setInterval(pollReminders, REMINDER_POLL_MS)", js)
        self.assertIn("DEFAULT_REMINDER_POLL_MS = 5000", js)
        # 服务端不得存在后台线程/调度器（否则关闭页面也会触发）
        for rel in ["app.py", "todo/service.py", "todo/db.py"]:
            code = read(rel)
            for token in ["threading", "Timer(", "apscheduler", "schedule.", "asyncio"]:
                self.assertNotIn(token, code, f"{rel} 不应包含后台调度：{token}")
        # 页面加载顺序：先静默消费过期提醒，再启动轮询
        init_body = js.split("function init()", 1)[1]
        self.assertLess(init_body.index("CONSUME_EXPIRED"), init_body.index("startReminderPolling()"))


# ==========================================================================
# FR-004 · 固定地址 + 中文界面 + SQLite 持久化
# ==========================================================================
class Fr004RuntimeAcceptanceTests(unittest.TestCase):
    """FR-004：应用固定运行在 http://127.0.0.1:5050，界面中文，SQLite 持久化。"""

    def test_ac_20_default_address_is_loopback_5050(self):
        import app as app_module

        self.assertEqual(app_module.DEFAULT_HOST, "127.0.0.1")
        self.assertEqual(app_module.DEFAULT_PORT, 5050)
        old_host = os.environ.pop("TODO_HOST", None)
        old_port = os.environ.pop("TODO_PORT", None)
        try:
            self.assertEqual(app_module.resolve_host(), "127.0.0.1")
            self.assertEqual(app_module.resolve_port(), 5050)
        finally:
            if old_host is not None:
                os.environ["TODO_HOST"] = old_host
            if old_port is not None:
                os.environ["TODO_PORT"] = old_port

    def test_ac_21_chinese_page_served(self):
        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_qa_page_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "page.db")})
            client = app.test_client()
            res = client.get("/")
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn('lang="zh-CN"', html)
            self.assertIn("每日待办", html)
            self.assertIn("任务列表", html)
            res.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_ac_22_default_sqlite_file_is_data_todo_db(self):
        from todo import db

        self.assertEqual(str(db.DEFAULT_DB_PATH).replace("\\", "/").endswith("data/todo.db"), True)
        old = os.environ.pop("TODO_DB_PATH", None)
        try:
            self.assertTrue(db.resolve_db_path().replace("\\", "/").endswith("data/todo.db"))
        finally:
            if old is not None:
                os.environ["TODO_DB_PATH"] = old

    def test_ac_23_real_server_restart_keeps_tasks_and_completion(self):
        """验收：真实启动 Flask 进程 → 写入 → 终止 → 重启 → 任务与完成状态仍在。"""
        if not port_is_free():
            self.skipTest("127.0.0.1:5050 已被占用，跳过真实端口重启验证")

        tmpdir = tempfile.mkdtemp(prefix="todo_qa_live_")
        db_path = os.path.join(tmpdir, "live.db")
        env = dict(os.environ, TODO_DB_PATH=db_path)
        try:
            # ---- 第一次启动 ----
            proc = subprocess.Popen(
                [sys.executable, "app.py"], cwd=BASE_DIR, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
            try:
                self._wait_ready(proc)
                status, body = http_json("GET", "/")
                self.assertEqual(status, 200)
                self.assertIn('lang="zh-CN"', body, "首页应为中文页面")

                status, body = http_json("POST", "/api/tasks",
                                         {"title": "重启验证任务", "note": "T09", "remind_at": "2030-09-09T09:09"})
                self.assertEqual(status, 201, body)
                task_id = json.loads(body)["data"]["id"]

                status, body = http_json("PATCH", f"/api/tasks/{task_id}/completion",
                                         {"completed": True})
                self.assertEqual(status, 200, body)
                self.assertTrue(json.loads(body)["data"]["completed"])
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:  # pragma: no cover
                    proc.kill()
                if proc.stdout:
                    proc.stdout.close()

            self.assertTrue(os.path.exists(db_path), "SQLite 文件必须落盘")
            self.assertGreater(os.path.getsize(db_path), 0)

            # ---- 第二次启动（重启）----
            proc2 = subprocess.Popen(
                [sys.executable, "app.py"], cwd=BASE_DIR, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
            try:
                self._wait_ready(proc2)
                status, body = http_json("GET", "/api/tasks")
                self.assertEqual(status, 200, body)
                tasks = json.loads(body)["data"]
                self.assertEqual(len(tasks), 1, f"重启后任务应仍在：{tasks}")
                self.assertEqual(tasks[0]["title"], "重启验证任务")
                self.assertTrue(tasks[0]["completed"], "重启后完成状态应保持")
                self.assertEqual(tasks[0]["remind_at"], "2030-09-09T09:09")
            finally:
                proc2.terminate()
                try:
                    proc2.wait(timeout=10)
                except subprocess.TimeoutExpired:  # pragma: no cover
                    proc2.kill()
                if proc2.stdout:
                    proc2.stdout.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _wait_ready(self, proc, attempts: int = 60):
        last = None
        for _ in range(attempts):
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                self.fail(f"服务进程提前退出（code={proc.returncode}）：{out[:800]}")
            time.sleep(0.5)
            try:
                status, _ = http_json("GET", "/", timeout=2.0)
                if status == 200:
                    return
            except Exception as exc:  # 尚未就绪
                last = exc
        self.fail(f"服务未在预期时间内就绪：{last}")


# ==========================================================================
# FR-005 · README + 自动化测试
# ==========================================================================
class Fr005ReadmeAndSuiteAcceptanceTests(unittest.TestCase):
    """FR-005：README 提供启动步骤；pytest 通过并覆盖四类逻辑。"""

    def test_ac_24_readme_has_startup_steps(self):
        readme = read("README.md")
        for token in ["python app.py", "http://127.0.0.1:5050", "pip install -r requirements.txt",
                      "python -m pytest -q", "TODO_DB_PATH", "data/todo.db"]:
            self.assertIn(token, readme, f"README 缺少启动要素：{token}")
        self.assertIn("启动", readme, "README 应有「启动」章节")

    def test_ac_25_readme_documents_test_coverage(self):
        readme = read("README.md")
        for token in ["tests/test_tasks_api.py", "tests/test_completion.py",
                      "tests/test_persistence.py", "tests/test_reminders.py"]:
            self.assertIn(token, readme, f"README 未列出关键测试文件：{token}")
        for req in ["FR-001", "FR-002", "FR-003", "FR-004", "FR-005", "NFR-001"]:
            self.assertIn(req, readme, f"README 未提及需求编号 {req}")

    def test_ac_26_test_suite_covers_four_required_areas(self):
        """四类逻辑各有对应测试文件且文件非空（覆盖声明可核对）。"""
        required = {
            "增删改": "tests/test_tasks_api.py",
            "完成状态切换": "tests/test_completion.py",
            "SQLite 持久化": "tests/test_persistence.py",
            "页面打开时的提醒逻辑": "tests/test_reminders.py",
        }
        for area, rel in required.items():
            path = os.path.join(BASE_DIR, rel)
            self.assertTrue(os.path.exists(path), f"{area} 缺少测试文件 {rel}")
            source = read(rel)
            self.assertIn("def test_", source, f"{rel} 未包含任何用例")
        # 前端提醒行为夹具存在且被测试引用
        self.assertTrue(os.path.exists(HARNESS), "缺少前端提醒行为夹具")
        self.assertIn("reminder_harness.js", read("tests/test_reminder_frontend.py"))

    def test_ac_27_pytest_collects_whole_suite(self):
        """``python -m pytest -q`` 可收集到全部用例（不实际重跑，避免递归）。"""
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q"],
            cwd=BASE_DIR, capture_output=True, text=True, timeout=300,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(proc.returncode, 0, output[-2000:])
        self.assertIn("tests/test_tasks_api.py", output)
        self.assertIn("tests/test_completion.py", output)
        self.assertIn("tests/test_persistence.py", output)
        self.assertIn("tests/test_reminders.py", output)
        self.assertIn("tests/test_qa_acceptance.py", output)


# ==========================================================================
# NFR-001 · 技术栈与范围约束
# ==========================================================================
class Nfr001ScopeAcceptanceTests(unittest.TestCase):
    """NFR-001：仅 Flask + SQLite + 原生前端；无登录、无外部服务、无重复提醒/优先级/搜索/排序。"""

    def test_ac_28_only_flask_dependency(self):
        lines = [ln.strip() for ln in read("requirements.txt").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        self.assertEqual(len(lines), 1, f"requirements.txt 只应声明 Flask：{lines}")
        self.assertTrue(lines[0].lower().startswith("flask"))

    def test_ac_29_frontend_is_native(self):
        html = read("templates/index.html")
        self.assertIn("<!DOCTYPE html>", html)
        for token in ["react", "vue", "angular", "jquery", "bootstrap", "cdn"]:
            self.assertNotIn(token, html.lower(), f"页面不应引入前端框架/CDN：{token}")
        js = read("static/app.js")
        for token in ["import ", "require(", "XMLHttpRequest", "WebSocket"]:
            self.assertNotIn(token, js, f"app.js 应为原生实现：{token}")
        for name in ["package.json", "node_modules", "webpack.config.js", "vite.config.js"]:
            self.assertFalse(os.path.exists(os.path.join(BASE_DIR, name)),
                             f"不应存在前端构建产物：{name}")

    def test_ac_30_no_login_required(self):
        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_qa_nfr_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "nfr.db")})
            client = app.test_client()
            res = client.get("/api/tasks")
            self.assertEqual(res.status_code, 200, "接口无需登录即可访问")
            self.assertNotIn("Set-Cookie", res.headers)
            res.close()
            res = client.post("/api/tasks", json={"title": "匿名可写"})
            self.assertEqual(res.status_code, 201)
            res.close()
            html = client.get("/").get_data(as_text=True)
            for token in ["登录", "注册", "密码", "账号"]:
                self.assertNotIn(token, html, f"页面不应出现登录界面：{token}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_ac_31_no_external_service_dependency(self):
        import re

        pattern = re.compile(r"https?://(?!(?:127\.0\.0\.1|localhost|\[::1\]))", re.I)
        for rel in ["app.py", "todo/db.py", "todo/service.py",
                    "templates/index.html", "static/app.js", "static/app.css"]:
            match = pattern.search(read(rel))
            self.assertIsNone(match, f"{rel} 出现外部 URL：{match.group(0) if match else ''}")
        for rel in ["app.py", "todo/db.py", "todo/service.py"]:
            code = read(rel)
            for token in ["requests.", "httpx.", "urlopen", "smtplib", "boto3"]:
                self.assertNotIn(token, code, f"{rel} 不应发起外部调用：{token}")

    def test_ac_32_no_repeat_priority_search_sort(self):
        schema = read("todo/schema.sql").lower()
        for token in ["repeat", "recur", "cron", "priority", "urgent", "sort_order"]:
            self.assertNotIn(token, schema, f"schema.sql 不应包含被排除的字段：{token}")
        html = read("templates/index.html")
        for token in ["搜索", "排序", "优先级", 'type="search"']:
            self.assertNotIn(token, html, f"页面不应提供被排除的功能：{token}")
        js = read("static/app.js")
        for token in ["搜索", "排序", "优先级", ".sort("]:
            self.assertNotIn(token, js, f"app.js 不应实现被排除的功能：{token}")

    def test_ac_33_route_table_has_no_extra_features(self):
        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_qa_routes_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "routes.db")})
            rules = {
                (rule.rule, method)
                for rule in app.url_map.iter_rules()
                for method in (rule.methods or ())
                if method not in {"HEAD", "OPTIONS"}
            }
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        expected = {
            ("/", "GET"),
            ("/api/tasks", "GET"), ("/api/tasks", "POST"),
            ("/api/tasks/<int:task_id>", "GET"), ("/api/tasks/<int:task_id>", "PUT"),
            ("/api/tasks/<int:task_id>", "DELETE"),
            ("/api/tasks/<int:task_id>/completion", "PATCH"),
            ("/api/reminders/due", "GET"),
            ("/api/tasks/<int:task_id>/remind-ack", "POST"),
            ("/api/reminders/consume-expired", "POST"),
            ("/static/<path:filename>", "GET"),
        }
        self.assertEqual(rules, expected, f"路由表与契约不一致：{sorted(rules ^ expected)}")

    def test_ac_34_task_payload_has_exactly_contract_fields(self):
        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_qa_fields_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "fields.db")})
            client = app.test_client()
            res = client.post("/api/tasks", json={"title": "字段检查", "priority": "high",
                                                  "repeat": "daily", "owner": "me"})
            self.assertEqual(res.status_code, 201)
            task = res.get_json()["data"]
            res.close()
            self.assertEqual(
                set(task.keys()),
                {"id", "title", "note", "remind_at", "completed",
                 "reminded_at", "created_at", "updated_at"},
                f"任务字段应严格等于契约定义：{sorted(task.keys())}",
            )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
