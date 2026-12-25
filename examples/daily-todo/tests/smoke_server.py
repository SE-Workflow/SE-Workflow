"""启动冒烟脚本：真实启动 app.py 并走一遍 FR-001 的增删改查。

用法：``python tests/smoke_server.py``（使用临时数据库，不污染 data/todo.db）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:5050"


def call(method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def wait_ready(timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/", timeout=2) as res:
                if res.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("服务未在预期时间内就绪")


def start_server(env: dict) -> subprocess.Popen:
    """启动一个真实的 ``python app.py`` 进程（固定 127.0.0.1:5050）。"""
    return subprocess.Popen(
        [sys.executable, "app.py"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def stop_server(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="todo_smoke_")
    db_file = os.path.join(tmpdir, "smoke.db")
    env = dict(os.environ, TODO_DB_PATH=db_file)
    proc = start_server(env)
    try:
        wait_ready()
        print("GET / ->", urllib.request.urlopen(BASE + "/", timeout=5).status)

        status, body = call("POST", "/api/tasks", {
            "title": "冒烟任务", "note": "备注", "remind_at": "2030-01-01T09:00",
        })
        print("POST /api/tasks ->", status, body)
        task_id = body["data"]["id"]

        status, body = call("GET", "/api/tasks")
        print("GET /api/tasks ->", status, [t["title"] for t in body["data"]])

        status, body = call("PUT", f"/api/tasks/{task_id}", {
            "title": "冒烟任务-改", "note": "新备注", "remind_at": "2030-02-02T10:30",
        })
        print("PUT /api/tasks/%s ->" % task_id, status, body["data"])

        # FR-002：勾选完成 → 恢复未完成
        status, body = call("PATCH", f"/api/tasks/{task_id}/completion", {"completed": True})
        print("PATCH completion true ->", status, body["data"]["completed"])
        status, body = call("PATCH", f"/api/tasks/{task_id}/completion", {"completed": False})
        print("PATCH completion false ->", status, body["data"]["completed"])

        # FR-003：提醒接口（未来时间 → due 为空；过期时间 → consume-expired 静默消费）
        status, body = call("GET", "/api/reminders/due")
        print("GET /api/reminders/due ->", status, body["data"])

        status, body = call("POST", "/api/tasks", {"title": "过期提醒", "remind_at": "2020-01-01T09:00"})
        expired_id = body["data"]["id"]
        status, body = call("GET", "/api/reminders/due")
        print("GET /api/reminders/due (过期) ->", status, [r["title"] for r in body["data"]])
        status, body = call("POST", f"/api/tasks/{expired_id}/remind-ack", {})
        print("POST remind-ack ->", status, body["data"]["reminded_at"])
        status, body = call("GET", "/api/reminders/due")
        print("GET /api/reminders/due (ack 后) ->", status, body["data"])
        status, body = call("POST", "/api/reminders/consume-expired", {})
        print("POST /api/reminders/consume-expired ->", status, body["data"])
        call("DELETE", f"/api/tasks/{expired_id}")

        status, body = call("DELETE", f"/api/tasks/{task_id}")
        print("DELETE /api/tasks/%s ->" % task_id, status, body)

        status, body = call("GET", "/api/tasks")
        print("GET /api/tasks ->", status, body["data"])

        # ---------------- FR-004：真实进程重启后数据仍在 ----------------
        status, body = call("POST", "/api/tasks", {"title": "重启后仍在", "note": "持久化"})
        keep_id = body["data"]["id"]
        call("PATCH", f"/api/tasks/{keep_id}/completion", {"completed": True})
        print("重启前任务 ->", keep_id, "completed=True")
    finally:
        stop_server(proc)

    # 进程已退出（等价于应用重启），用同一 db 文件重新启动
    proc2 = start_server(env)
    try:
        wait_ready()
        status, body = call("GET", "/api/tasks")
        tasks = body["data"]
        print("重启后 GET /api/tasks ->", status, [(t["id"], t["title"], t["completed"]) for t in tasks])
        assert any(t["id"] == keep_id and t["completed"] is True for t in tasks), "重启后任务或完成状态丢失"
        print("FR-004 重启持久化 -> OK；db 文件:", db_file, os.path.getsize(db_file), "bytes")
        return 0
    finally:
        stop_server(proc2)


if __name__ == "__main__":
    raise SystemExit(main())
