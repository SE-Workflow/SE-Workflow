"""QA 启动方式实测脚本（T08 / FR-005 验收证据）。

按 README §3 的方式真实启动 ``python app.py``（默认监听 127.0.0.1:5050），
用标准库 urllib 走一遍「打开页面 → 新增任务 → 读取列表」，然后终止进程，
再确认 SQLite 文件已落盘。仅使用临时数据库（TODO_DB_PATH），不污染 data/todo.db。

用法：
    python tests/qa_startup_check.py
退出码 0 表示全部检查通过。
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

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_URL = "http://127.0.0.1:5050"


def _get(path: str):
    with urllib.request.urlopen(BASE_URL + path, timeout=5) as resp:
        return resp.status, resp.read().decode("utf-8")


def _post(path: str, payload: dict):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, resp.read().decode("utf-8")


def main() -> int:
    tmp_dir = tempfile.mkdtemp(prefix="todo_qa_")
    db_path = os.path.join(tmp_dir, "qa.db")
    env = dict(os.environ, TODO_DB_PATH=db_path)
    proc = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    failures: list[str] = []
    try:
        ready = False
        last_error: Exception | None = None
        status, body = 0, ""
        for _ in range(60):
            time.sleep(0.5)
            try:
                status, body = _get("/")
                ready = True
                break
            except Exception as exc:  # 服务尚未就绪
                last_error = exc
        if not ready:
            print(f"FAIL | 无法访问 {BASE_URL}/ ：{last_error}")
            return 1

        print(f"PASS | GET / -> {status}（页面长度 {len(body)} 字节）")
        if 'lang="zh-CN"' in body:
            print("PASS | 页面语言为中文（lang=zh-CN）")
        else:
            failures.append("页面缺少 lang=zh-CN")

        status, body = _post("/api/tasks", {"title": "QA 启动验证", "note": "来自 qa_startup_check"})
        created = json.loads(body)
        print(f"PASS | POST /api/tasks -> {status} {body}")
        if status != 201 or not created.get("ok"):
            failures.append("新增任务未返回 201/ok=true")

        status, body = _get("/api/tasks")
        listed = json.loads(body)
        titles = [t["title"] for t in listed.get("data", [])]
        print(f"PASS | GET /api/tasks -> {status} 标题={titles}")
        if "QA 启动验证" not in titles:
            failures.append("列表未包含刚新增的任务")

        if os.path.exists(db_path) and os.path.getsize(db_path) > 0:
            print(f"PASS | SQLite 文件已落盘：{db_path}（{os.path.getsize(db_path)} 字节）")
        else:
            failures.append("SQLite 数据文件未生成")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
        output = proc.stdout.read() if proc.stdout else ""
        print("--- 服务进程输出（前 800 字符）---")
        print(output[:800])

    if failures:
        for item in failures:
            print(f"FAIL | {item}")
        return 1
    print("QA 启动方式实测：全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
