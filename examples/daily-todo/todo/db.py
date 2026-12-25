"""数据访问层：SQLite 连接管理与建表。

契约来源：docs/design/03-data-and-state.md §1.1 / §1.2。
本模块只负责持久化，不做任何业务校验。
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

# 项目根目录（todo/ 的上一级）
BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "todo.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def resolve_db_path(db_path: str | os.PathLike | None = None) -> str:
    """解析数据库文件路径。

    优先级：显式参数 > 环境变量 ``TODO_DB_PATH`` > 默认 ``data/todo.db``。
    """
    if db_path:
        return str(db_path)
    env_path = os.environ.get("TODO_DB_PATH")
    if env_path:
        return env_path
    return str(DEFAULT_DB_PATH)


def get_conn(db_path: str | os.PathLike | None = None) -> sqlite3.Connection:
    """打开一个连接（每请求一个连接），``row_factory`` 为 ``sqlite3.Row``。"""
    path = resolve_db_path(db_path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | os.PathLike | None = None) -> None:
    """幂等建表：执行 ``schema.sql``（全部为 IF NOT EXISTS 语句）。"""
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_conn(db_path)
    try:
        with conn:
            conn.executescript(sql)
    finally:
        conn.close()
