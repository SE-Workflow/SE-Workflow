"""每日待办 · Flask 应用入口。

职责（docs/design/01-architecture.md §2.3）：路由、参数解析、HTTP 状态码、JSON 包装。
不写 SQL，不实现提醒语义（在 ``todo/service.py``）。

启动：``python app.py`` → 本机回环地址 127.0.0.1 的 5050 端口（见 ``DEFAULT_HOST``/``DEFAULT_PORT``）。

NFR-001 约束：只依赖 Flask 与标准库（SQLite 走 ``sqlite3``），不引入 ORM、鉴权、
外部服务客户端或任何前端框架；服务只绑定回环地址，不对外暴露（ADR-07）。
"""

from __future__ import annotations

import os
from typing import cast

from flask import Flask, jsonify, render_template, request
from flask.json.provider import DefaultJSONProvider

from todo import db, service
from todo.service import TodoError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5050

# 只允许绑定回环地址（ADR-07 / NFR-001）：任何非回环取值都会被拒绝。
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

MSG_BAD_REQUEST = "请求格式不正确"
MSG_METHOD_NOT_ALLOWED = "不支持的请求方法"
MSG_NOT_FOUND_ROUTE = "接口不存在"
MSG_INTERNAL = "服务器内部错误"


def ok(data, status: int = 200):
    """成功响应包络：``{"ok": true, "data": ...}``。"""
    return jsonify({"ok": True, "data": data}), status


def fail(code: str, message: str, status: int):
    """失败响应包络：``{"ok": false, "error": {"code", "message"}}``。"""
    return jsonify({"ok": False, "error": {"code": code, "message": message}}), status


def _json_body() -> dict:
    """解析请求体为 JSON 对象；非法则抛 ``ValidationError``（400 BAD_REQUEST）。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise service.ValidationError(MSG_BAD_REQUEST)
    return payload


def create_app(config: dict | None = None) -> Flask:
    """应用工厂：``config`` 可注入 ``db_path``（测试用临时文件）。"""
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False
    cast(DefaultJSONProvider, app.json).ensure_ascii = False
    app.config["DB_PATH"] = db.resolve_db_path((config or {}).get("db_path"))
    app.config["HOST"] = DEFAULT_HOST
    app.config["PORT"] = DEFAULT_PORT

    db.init_db(app.config["DB_PATH"])

    def db_path():
        return app.config["DB_PATH"]

    # ---------------- 页面路由 ----------------
    @app.get("/")
    def index():
        return render_template("index.html")

    # ---------------- 任务接口（FR-001） ----------------
    @app.get("/api/tasks")
    def api_list_tasks():
        return ok(service.list_tasks(db_path()))

    @app.post("/api/tasks")
    def api_create_task():
        task = service.create_task(_json_body(), db_path())
        return ok(task, 201)

    @app.get("/api/tasks/<int:task_id>")
    def api_get_task(task_id: int):
        return ok(service.get_task(task_id, db_path()))

    @app.put("/api/tasks/<int:task_id>")
    def api_update_task(task_id: int):
        return ok(service.update_task(task_id, _json_body(), db_path()))

    @app.delete("/api/tasks/<int:task_id>")
    def api_delete_task(task_id: int):
        return ok(service.delete_task(task_id, db_path()))

    # ---------------- 完成状态切换（FR-002） ----------------
    @app.patch("/api/tasks/<int:task_id>/completion")
    def api_set_completion(task_id: int):
        payload = _json_body()
        if "completed" not in payload:
            raise service.ValidationError(service.MSG_COMPLETED_TYPE)
        return ok(service.set_completed(task_id, payload["completed"], db_path()))

    # ---------------- 提醒（FR-003） ----------------
    @app.get("/api/reminders/due")
    def api_due_reminders():
        return ok(service.list_due_reminders(db_path()))

    @app.post("/api/tasks/<int:task_id>/remind-ack")
    def api_remind_ack(task_id: int):
        # 请求体可为空对象或空体，均视为合法（docs/design/02-api-contract.md §4.2）
        return ok(service.ack_reminder(task_id, db_path()))

    @app.post("/api/reminders/consume-expired")
    def api_consume_expired():
        return ok(service.consume_expired_reminders(db_path()))

    # ---------------- 统一错误映射 ----------------
    @app.errorhandler(TodoError)
    def handle_todo_error(exc: TodoError):
        return fail(exc.code, exc.message, exc.status)

    @app.errorhandler(404)
    def handle_not_found(exc):  # noqa: ARG001 - Flask 传入 HTTPException
        return fail("NOT_FOUND", MSG_NOT_FOUND_ROUTE, 404)

    @app.errorhandler(405)
    def handle_method_not_allowed(exc):  # noqa: ARG001
        return fail("METHOD_NOT_ALLOWED", MSG_METHOD_NOT_ALLOWED, 405)

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):  # pragma: no cover - 兜底
        # Flask 的 HTTPException 自带 HTTP 状态码：按状态码映射，不当作 500。
        status = getattr(exc, "code", None)
        if isinstance(status, int):
            if status == 404:
                return fail("NOT_FOUND", MSG_NOT_FOUND_ROUTE, 404)
            if status == 405:
                return fail("METHOD_NOT_ALLOWED", MSG_METHOD_NOT_ALLOWED, 405)
            return fail("BAD_REQUEST", MSG_BAD_REQUEST, status)
        app.logger.exception("未处理的异常: %s", exc)
        return fail("STORAGE_ERROR", MSG_INTERNAL, 500)

    return app


def resolve_host() -> str:
    """解析监听地址：只允许回环地址（ADR-07 / NFR-001）。

    ``TODO_HOST`` 仅用于测试/排障，且取值必须落在 ``LOOPBACK_HOSTS`` 内；
    任何非回环取值（例如对外网卡地址）都会被拒绝，回退到 ``DEFAULT_HOST``。
    """
    host = os.environ.get("TODO_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"TODO_HOST 只允许回环地址 {LOOPBACK_HOSTS}，实际：{host!r}")
    return host


def resolve_port() -> int:
    """解析监听端口：默认 5050（FR-004 固定地址），``TODO_PORT`` 仅测试可覆盖。"""
    raw = os.environ.get("TODO_PORT", "").strip()
    if not raw:
        return DEFAULT_PORT
    return int(raw)


def main() -> None:  # pragma: no cover - 启动入口
    create_app().run(host=resolve_host(), port=resolve_port(), debug=False)


if __name__ == "__main__":  # pragma: no cover
    main()
