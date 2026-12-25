"""领域/服务层：任务 CRUD、校验、状态机与事务边界。

契约来源：
- docs/design/02-api-contract.md §1.3（Task 资源模型）、§3（任务接口）
- docs/design/03-data-and-state.md §1.4（时间格式）、§2（状态机）、§4（事务）

本模块不感知 HTTP：只抛出 ``TodoError`` 子类，由 ``app.py`` 映射为状态码。
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import cast

from . import db

TITLE_MAX = 200
NOTE_MAX = 2000

REMIND_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
REMIND_AT_FORMAT = "%Y-%m-%dT%H:%M"
TS_FORMAT = "%Y-%m-%dT%H:%M:%S"

MSG_TITLE_EMPTY = "标题不能为空"
MSG_TITLE_TOO_LONG = f"标题不能超过 {TITLE_MAX} 个字符"
MSG_TITLE_TYPE = "标题必须是文本"
MSG_NOTE_TOO_LONG = f"备注不能超过 {NOTE_MAX} 个字符"
MSG_NOTE_TYPE = "备注必须是文本"
MSG_REMIND_FORMAT = "提醒时间格式应为 YYYY-MM-DDTHH:MM"
MSG_COMPLETED_TYPE = "完成状态必须是布尔值"
MSG_NOT_FOUND = "任务不存在"
MSG_STORAGE = "保存失败，请重试"


class TodoError(Exception):
    """业务错误基类：携带错误码与中文 message。"""

    code = "TODO_ERROR"
    status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(TodoError):
    code = "VALIDATION_ERROR"
    status = 400


class NotFoundError(TodoError):
    code = "NOT_FOUND"
    status = 404

    def __init__(self, message: str = MSG_NOT_FOUND):
        super().__init__(message)


class StorageError(TodoError):
    code = "STORAGE_ERROR"
    status = 500

    def __init__(self, message: str = MSG_STORAGE):
        super().__init__(message)


# --------------------------------------------------------------------------
# 时间与字段校验
# --------------------------------------------------------------------------
def now_str() -> str:
    """服务端当前时间戳 ``YYYY-MM-DDTHH:MM:SS``。"""
    return datetime.now().strftime(TS_FORMAT)


def now_minute() -> str:
    """服务端当前分钟 ``YYYY-MM-DDTHH:MM``（用于到点判定）。"""
    return datetime.now().strftime(REMIND_AT_FORMAT)


# 别名：提醒查询内部使用，避免与局部变量同名造成遮蔽。
now_minute_str = now_minute


def validate_title(value) -> str:
    if not isinstance(value, str):
        raise ValidationError(MSG_TITLE_TYPE)
    title = value.strip()
    if not title:
        raise ValidationError(MSG_TITLE_EMPTY)
    if len(title) > TITLE_MAX:
        raise ValidationError(MSG_TITLE_TOO_LONG)
    return title


def validate_note(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError(MSG_NOTE_TYPE)
    if len(value) > NOTE_MAX:
        raise ValidationError(MSG_NOTE_TOO_LONG)
    return value


def validate_remind_at(value):
    """``None`` 表示未设置；否则必须是合法的 ``YYYY-MM-DDTHH:MM``。"""
    if value is None:
        return None
    if not isinstance(value, str) or not REMIND_AT_RE.match(value):
        raise ValidationError(MSG_REMIND_FORMAT)
    try:
        datetime.strptime(value, REMIND_AT_FORMAT)
    except ValueError:
        raise ValidationError(MSG_REMIND_FORMAT) from None
    return value


def validate_completed(value) -> bool:
    if not isinstance(value, bool):
        raise ValidationError(MSG_COMPLETED_TYPE)
    return value


# --------------------------------------------------------------------------
# 行 ↔ JSON 映射
# --------------------------------------------------------------------------
def row_to_task(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "note": row["note"] or "",
        "remind_at": row["remind_at"],
        "completed": bool(row["completed"]),
        "reminded_at": row["reminded_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row | None:
    cur = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
    return cur.fetchone()


def _require(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = _fetch(conn, task_id)
    if row is None:
        raise NotFoundError()
    return row


# --------------------------------------------------------------------------
# 任务 CRUD（FR-001）
# --------------------------------------------------------------------------
def list_tasks(db_path=None) -> list[dict]:
    """列出全部任务，固定排序 ``completed ASC, id DESC``。"""
    conn = db.get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM tasks ORDER BY completed ASC, id DESC"
        ).fetchall()
        return [row_to_task(r) for r in rows]
    except sqlite3.Error as exc:  # pragma: no cover - 依赖真实磁盘故障
        raise StorageError() from exc
    finally:
        conn.close()


def get_task(task_id: int, db_path=None) -> dict:
    conn = db.get_conn(db_path)
    try:
        return row_to_task(_require(conn, task_id))
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


def create_task(payload: dict, db_path=None) -> dict:
    """新增任务。``title`` 必填；``note`` / ``remind_at`` / ``completed`` 可选。"""
    if not isinstance(payload, dict):
        raise ValidationError("请求格式不正确")
    title = validate_title(payload.get("title"))
    note = validate_note(payload.get("note"))
    remind_at = validate_remind_at(payload.get("remind_at"))
    completed = payload.get("completed", False)
    completed = validate_completed(completed)

    ts = now_str()
    conn = db.get_conn(db_path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO tasks (title, note, remind_at, completed, reminded_at,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, NULL, ?, ?)",
                (title, note, remind_at, 1 if completed else 0, ts, ts),
            )
            new_id = cur.lastrowid
        return row_to_task(_require(conn, cast(int, new_id)))
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


def update_task(task_id: int, payload: dict, db_path=None) -> dict:
    """部分更新：仅提交出现的字段；未出现的字段保持原值。

    ``remind_at`` 语义（docs/design/02-api-contract.md §3.4）：
    - 显式传 ``null`` → 清除提醒，同时 ``reminded_at`` 重置为 ``null``
    - 改为与旧值不同的非空值 → ``reminded_at`` 重置为 ``null``（可再次触发）
    - 未变化 → ``reminded_at`` 保持不变（不重复触发）
    """
    if not isinstance(payload, dict):
        raise ValidationError("请求格式不正确")

    conn = db.get_conn(db_path)
    try:
        row = _require(conn, task_id)
        title = row["title"]
        note = row["note"] or ""
        remind_at = row["remind_at"]
        completed = bool(row["completed"])
        reminded_at = row["reminded_at"]

        if "title" in payload:
            title = validate_title(payload["title"])
        if "note" in payload:
            note = validate_note(payload["note"])
        if "completed" in payload:
            completed = validate_completed(payload["completed"])
        if "remind_at" in payload:
            new_remind_at = validate_remind_at(payload["remind_at"])
            if new_remind_at != remind_at:
                reminded_at = None
            remind_at = new_remind_at

        with conn:
            conn.execute(
                "UPDATE tasks SET title = ?, note = ?, remind_at = ?, completed = ?,"
                " reminded_at = ?, updated_at = ? WHERE id = ?",
                (
                    title,
                    note,
                    remind_at,
                    1 if completed else 0,
                    reminded_at,
                    now_str(),
                    task_id,
                ),
            )
        return row_to_task(_require(conn, task_id))
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


def set_completed(task_id: int, completed, db_path=None) -> dict:
    """完成状态切换（FR-002，docs/design/02-api-contract.md §3.6）。

    幂等：重复提交相同值不报错，``updated_at`` 更新。
    完成状态不影响 ``reminded_at``（docs/design/03-data-and-state.md §2.2）。
    """
    completed = validate_completed(completed)
    conn = db.get_conn(db_path)
    try:
        _require(conn, task_id)
        with conn:
            conn.execute(
                "UPDATE tasks SET completed = ?, updated_at = ? WHERE id = ?",
                (1 if completed else 0, now_str(), task_id),
            )
        return row_to_task(_require(conn, task_id))
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 提醒（FR-003）
# 契约来源：docs/design/02-api-contract.md §4、docs/design/03-data-and-state.md §2.3/§2.4/§3/§4
# --------------------------------------------------------------------------
def list_due_reminders(db_path=None, now: str | None = None) -> list[dict]:
    """返回当前应触发的提醒（纯查询，不修改任何数据）。

    判定式（唯一权威，docs/design/03-data-and-state.md §2.4）::

        remind_at IS NOT NULL AND reminded_at IS NULL
        AND completed = 0 AND remind_at <= now_minute
        ORDER BY remind_at ASC, id ASC

    ``now`` 可注入（测试用），默认取服务端当前分钟。
    """
    now_minute = now or now_minute_str()
    conn = db.get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT id, title, note, remind_at FROM tasks"
            " WHERE remind_at IS NOT NULL"
            "   AND reminded_at IS NULL"
            "   AND completed = 0"
            "   AND remind_at <= ?"
            " ORDER BY remind_at ASC, id ASC",
            (now_minute,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "note": r["note"] or "",
                "remind_at": r["remind_at"],
            }
            for r in rows
        ]
    except sqlite3.Error as exc:  # pragma: no cover - 依赖真实磁盘故障
        raise StorageError() from exc
    finally:
        conn.close()


def ack_reminder(task_id: int, db_path=None, now: str | None = None) -> dict:
    """确认提醒已触发（幂等）。

    - 任务不存在 → ``NotFoundError``（404）
    - ``reminded_at IS NULL`` → 写入 ``reminded_at = now``
    - ``reminded_at`` 已非空 → 不修改，返回首次触发时间（多标签页并发安全）
    - 任务没有提醒时间（``remind_at IS NULL``）→ 不写入，保持 INV-1
      （``remind_at IS NULL ⇒ reminded_at IS NULL``，docs/design/03-data-and-state.md §2.5）

    实现见 docs/design/03-data-and-state.md §4：条件 UPDATE + 回读当前行。
    """
    ts = now or now_str()
    conn = db.get_conn(db_path)
    try:
        _require(conn, task_id)
        with conn:
            conn.execute(
                "UPDATE tasks SET reminded_at = ?"
                " WHERE id = ? AND reminded_at IS NULL AND remind_at IS NOT NULL",
                (ts, task_id),
            )
        return row_to_task(_require(conn, task_id))
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


def consume_expired_reminders(db_path=None, now: str | None = None) -> dict:
    """静默消费已过期的未提醒任务（页面加载时调用，不返回提醒内容）。

    把所有满足「``remind_at IS NOT NULL`` 且 ``reminded_at IS NULL`` 且
    ``remind_at <= now``」的任务（**含已完成任务**）的 ``reminded_at`` 置为 ``now``。
    单条 UPDATE 语句，天然原子（docs/design/03-data-and-state.md §4）。
    """
    ts = now or now_str()
    now_minute = ts[:16]  # YYYY-MM-DDTHH:MM，与 remind_at 同格式比较
    conn = db.get_conn(db_path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE tasks SET reminded_at = ?"
                " WHERE remind_at IS NOT NULL"
                "   AND reminded_at IS NULL"
                "   AND remind_at <= ?",
                (ts, now_minute),
            )
            consumed = cur.rowcount if cur.rowcount is not None else 0
        return {"consumed": consumed}
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()


def delete_task(task_id: int, db_path=None) -> dict:
    """删除任务；不存在则 404。"""
    conn = db.get_conn(db_path)
    try:
        _require(conn, task_id)
        with conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return {"id": task_id, "deleted": True}
    except sqlite3.Error as exc:  # pragma: no cover
        raise StorageError() from exc
    finally:
        conn.close()
