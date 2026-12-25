"""FR-004 专项测试：SQLite 持久化 + 固定地址 127.0.0.1:5050 + 中文界面。

覆盖 docs/design/02-api-contract.md §6 的 TC-15 / TC-16 / TC-17，
以及 docs/design/03-data-and-state.md §1.1（位置与配置）、§1.2（DDL 逐字落地）、§5（持久化验证方案）。

与 ``tests/test_persistence.py``（TC-15 基础版）互补：本文件补充
「真实子进程重启」「默认数据库路径 data/todo.db」「DDL 逐字落地」「固定地址」「中文界面」
五类证据，全部为可重复运行的自动化断言。
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from app import DEFAULT_HOST, DEFAULT_PORT, create_app
from tests.support import AppTestCase
from todo import db

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# DD-03 §1.2 冻结 DDL 的列定义（列名, 类型, notnull, 默认值, 主键序号）
EXPECTED_COLUMNS = [
    ("id", "INTEGER", 0, None, 1),
    ("title", "TEXT", 1, None, 0),
    ("note", "TEXT", 1, "''", 0),
    ("remind_at", "TEXT", 0, None, 0),
    ("completed", "INTEGER", 1, "0", 0),
    ("reminded_at", "TEXT", 0, None, 0),
    ("created_at", "TEXT", 1, None, 0),
    ("updated_at", "TEXT", 1, None, 0),
]


class SchemaContractTests(AppTestCase):
    """DD-03 §1.2：schema.sql 必须逐字落地（列名/类型/约束/索引）。"""

    def _columns(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("PRAGMA table_info(tasks)").fetchall()
        finally:
            conn.close()

    def test_tasks_table_columns_match_ddl(self):
        cols = [(r[1], r[2], r[3], r[4], r[5]) for r in self._columns()]
        self.assertEqual(cols, EXPECTED_COLUMNS)

    def test_remind_index_exists(self):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'tasks'"
            ).fetchall()
        finally:
            conn.close()
        names = [r[0] for r in rows]
        self.assertIn("idx_tasks_remind", names)
        sql = dict(rows)["idx_tasks_remind"]
        self.assertIn("WHERE remind_at IS NOT NULL", sql)

    def test_completed_check_constraint_rejects_other_values(self):
        """CHECK (completed IN (0,1)) 是 INV-4 的数据库级保证。"""
        conn = sqlite3.connect(self.db_path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tasks (title, note, completed, created_at, updated_at)"
                    " VALUES ('x', '', 2, '2025-01-01T00:00:00', '2025-01-01T00:00:00')"
                )
        finally:
            conn.close()

    def test_title_not_null_constraint(self):
        conn = sqlite3.connect(self.db_path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tasks (title, note, completed, created_at, updated_at)"
                    " VALUES (NULL, '', 0, '2025-01-01T00:00:00', '2025-01-01T00:00:00')"
                )
        finally:
            conn.close()


class DefaultDbPathTests(unittest.TestCase):
    """DD-03 §1.1：默认数据库文件为项目根下的 data/todo.db，可用 TODO_DB_PATH 覆盖。"""

    def test_default_db_path_is_data_todo_db(self):
        expected = os.path.join(BASE_DIR, "data", "todo.db")
        self.assertEqual(str(db.DEFAULT_DB_PATH), expected)

    def test_resolve_db_path_priority(self):
        old = os.environ.pop("TODO_DB_PATH", None)
        try:
            self.assertEqual(db.resolve_db_path(), str(db.DEFAULT_DB_PATH))
            self.assertEqual(db.resolve_db_path("explicit.db"), "explicit.db")
            os.environ["TODO_DB_PATH"] = "env.db"
            self.assertEqual(db.resolve_db_path(), "env.db")
            self.assertEqual(db.resolve_db_path("explicit.db"), "explicit.db")
        finally:
            os.environ.pop("TODO_DB_PATH", None)
            if old is not None:
                os.environ["TODO_DB_PATH"] = old

    def test_app_config_db_path_defaults_to_data_todo_db(self):
        """不传 db_path 且无 TODO_DB_PATH 时，应用使用默认 data/todo.db。

        为避免测试污染工作区真实数据，这里只断言路径解析结果，不实例化应用。
        """
        old = os.environ.pop("TODO_DB_PATH", None)
        try:
            self.assertEqual(db.resolve_db_path(None), str(db.DEFAULT_DB_PATH))
        finally:
            if old is not None:
                os.environ["TODO_DB_PATH"] = old

    def test_env_var_overrides_db_path(self):
        tmpdir = tempfile.mkdtemp(prefix="todo_env_")
        target = os.path.join(tmpdir, "env.db")
        old = os.environ.get("TODO_DB_PATH")
        os.environ["TODO_DB_PATH"] = target
        try:
            app = create_app()
            self.assertEqual(app.config["DB_PATH"], target)
            self.assertTrue(os.path.exists(target))
        finally:
            if old is None:
                os.environ.pop("TODO_DB_PATH", None)
            else:
                os.environ["TODO_DB_PATH"] = old

    def test_missing_parent_directory_is_created(self):
        tmpdir = tempfile.mkdtemp(prefix="todo_mkdir_")
        nested = os.path.join(tmpdir, "a", "b", "todo.db")
        app = create_app({"db_path": nested})
        self.assertTrue(os.path.exists(nested))
        client = app.test_client()
        self.assertEqual(client.get("/api/tasks").status_code, 200)


class FixedAddressTests(unittest.TestCase):
    """TC-16 / FR-004：应用固定运行在 http://127.0.0.1:5050。"""

    def test_module_defaults_are_loopback_5050(self):
        self.assertEqual(DEFAULT_HOST, "127.0.0.1")
        self.assertEqual(DEFAULT_PORT, 5050)

    def test_app_config_defaults_are_loopback_5050(self):
        tmpdir = tempfile.mkdtemp(prefix="todo_addr_")
        app = create_app({"db_path": os.path.join(tmpdir, "addr.db")})
        self.assertEqual(app.config["HOST"], "127.0.0.1")
        self.assertEqual(app.config["PORT"], 5050)

    def test_main_uses_loopback_5050_by_default(self):
        """``python app.py`` 的默认监听地址必须是 127.0.0.1:5050（ADR-06/ADR-07）。

        行为断言（不依赖源码字面量）：无环境变量时 ``resolve_host()``/``resolve_port()``
        返回回环地址与 5050；``TODO_HOST`` 只接受回环取值（NFR-001 / ADR-07）。
        """
        import app as app_module

        with open(os.path.join(BASE_DIR, "app.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn('DEFAULT_HOST = "127.0.0.1"', source)
        self.assertIn("DEFAULT_PORT = 5050", source)
        self.assertNotIn("0.0.0.0", source)

        old_host = os.environ.pop("TODO_HOST", None)
        old_port = os.environ.pop("TODO_PORT", None)
        try:
            self.assertEqual(app_module.resolve_host(), "127.0.0.1")
            self.assertEqual(app_module.resolve_port(), 5050)
            os.environ["TODO_PORT"] = "5099"
            self.assertEqual(app_module.resolve_port(), 5099)
            os.environ["TODO_HOST"] = "0.0.0.0"
            with self.assertRaises(ValueError):
                app_module.resolve_host()
        finally:
            if old_host is None:
                os.environ.pop("TODO_HOST", None)
            else:
                os.environ["TODO_HOST"] = old_host
            if old_port is None:
                os.environ.pop("TODO_PORT", None)
            else:
                os.environ["TODO_PORT"] = old_port


class ChineseUiTests(AppTestCase):
    """TC-17 / FR-004：界面为中文。"""

    def test_index_page_is_chinese(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('lang="zh-CN"', html)
        self.assertIn("utf-8", html.lower())
        for text in ["每日待办", "任务列表", "标题", "备注", "提醒时间"]:
            self.assertIn(text, html, f"页面缺少中文文案「{text}」")

    def test_api_error_messages_are_chinese(self):
        res = self.client.post("/api/tasks", json={"title": ""})
        self.assertEqual(res.status_code, 400)
        message = res.get_json()["error"]["message"]
        self.assertEqual(message, "标题不能为空")

    def test_api_success_payload_keeps_chinese_unencoded(self):
        """``ensure_ascii=False``：中文以 UTF-8 原样返回，便于中文界面直接展示。"""
        self.create_task_ok(title="中文标题", note="中文备注")
        res = self.client.get("/api/tasks")
        self.assertIn("中文标题", res.get_data(as_text=True))


class RealProcessRestartTests(unittest.TestCase):
    """TC-15 强化证据：真实启动 / 终止 Flask 进程，重启后任务与完成状态仍在。"""

    def test_tasks_survive_real_process_restart(self):
        tmpdir = tempfile.mkdtemp(prefix="todo_restart_")
        db_path = os.path.join(tmpdir, "restart.db")
        env = dict(os.environ, TODO_DB_PATH=db_path)

        first = subprocess.run(
            [sys.executable, "-c", _WRITE_SCRIPT],
            cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("WROTE", first.stdout)

        # 进程已退出（等价于应用重启），用同一 db 文件启动第二个进程读取
        second = subprocess.run(
            [sys.executable, "-c", _READ_SCRIPT],
            cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("READ_OK", second.stdout)
        self.assertIn("已完成任务|True|备注A", second.stdout)
        self.assertIn("未完成任务|False|2030-05-01T09:00", second.stdout)

        # 数据库文件真实落盘且非空
        self.assertTrue(os.path.exists(db_path))
        self.assertGreater(os.path.getsize(db_path), 0)


_WRITE_SCRIPT = """
from app import create_app
app = create_app()
c = app.test_client()
done = c.post('/api/tasks', json={'title': '已完成任务', 'note': '备注A'}).get_json()['data']
c.post('/api/tasks', json={'title': '未完成任务', 'remind_at': '2030-05-01T09:00'})
c.patch('/api/tasks/%d/completion' % done['id'], json={'completed': True})
print('WROTE', done['id'])
"""

_READ_SCRIPT = """
from app import create_app
app = create_app()
c = app.test_client()
tasks = c.get('/api/tasks').get_json()['data']
for t in tasks:
    print('%s|%s|%s' % (t['title'], t['completed'], t['remind_at'] or t['note']))
print('READ_OK', len(tasks))
"""


if __name__ == "__main__":
    unittest.main()
