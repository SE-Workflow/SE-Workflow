"""Bridge the execution API to locally persisted M5 Agent runs."""
import json
from pathlib import Path
import re
import sqlite3
from contextlib import closing

from flask import current_app

from .agent_execution import AgentExecutionManager
from .agent_workspace import AgentWorkspace
from .execution_runtime import ExecutionGateError
from .task_files import snapshot


def _database():
    path = current_app.extensions.get("m5_graph", {}).get("path")
    return Path(path()).resolve() / "graph-versions.sqlite3" if callable(path) else None


def find_run(run_id):
    if not re.fullmatch("[a-f0-9]{32}", run_id):
        return None
    database = _database()
    if not database or not database.is_file():
        return None
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='m5_runs'").fetchone():
            return None
        row = db.execute("SELECT body FROM m5_runs WHERE run=?", (run_id,)).fetchone()
    if not row:
        return None
    state = json.loads(row[0])
    if state.get("execution_mode") != "agent" or state.get("run_id") != run_id:
        return None
    state["plan_version"] = state.get("revision")
    return state, "m5"


def interrupted_task(state):
    if state.get("status") != "failed" or not state.get("events"):
        return None
    if state["events"][-1].get("title") != "执行中断":
        return None
    return next((t for t in state["tasks"].values() if t["status"] in ("failed", "pending", "running")), None)


def archive_run(state, settings):
    root = Path(settings.workspace_root).resolve()
    manager = AgentExecutionManager(workspace_root=root)
    path = root / state["plan_id"] / state["run_id"]
    if path.resolve() != path or not path.is_dir() or not path.is_relative_to(root):
        raise ExecutionGateError("执行工作区不可用。")
    workspace = AgentWorkspace(path, initialize_git=False)
    if not state.get("verified_files") or not state.get("delivery", {}).get("passed") or snapshot(workspace) != state.get("verified_files"):
        raise ExecutionGateError("工作区与最终验收记录不一致，禁止归档。")
    state.setdefault("workspace", str(path))
    state["publish_deliverables"] = True
    manager._archive_session(state, settings)
    manager._persist_session(state)


def update_run(state, settings, *, archive=False):
    """Only mutate the execution record. Retry goes through normal M5 approval checks."""
    run_id = state["run_id"]
    with closing(sqlite3.connect(_database())) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT body FROM m5_runs WHERE run=?", (run_id,)).fetchone()
        if not current or json.loads(current[0])["tick"] != state["tick"]:
            raise ExecutionGateError("运行记录已更新，请刷新。")
        if archive:
            if not AgentExecutionManager.can_retry_archive(state, "m5"):
                raise ExecutionGateError("本次运行没有待重试的归档。")
            archive_run(state, settings)
        else:
            task = interrupted_task(state)
            pid = state["plan_id"]
            latest = db.execute("SELECT run FROM m5_runs WHERE workflow=? ORDER BY rowid DESC LIMIT 1", (pid,)).fetchone()
            version = db.execute("SELECT max(seq) FROM snapshots WHERE id=?", (pid,)).fetchone()
            if not task or latest != (run_id,) or version != (state["sequence"],):
                raise ExecutionGateError("仅可恢复当前发布版本最近一次中断的任务。")
            state.update(status="waiting_human", current_task=task["id"], finished_at=None)
            task.update(status="waiting_human", finished_at=None)
            state["human"] = {
                "task_id": task["id"], "title": task["name"], "task_name": task["name"],
                "problem": "执行中断，请核对工作区后重试。",
                "detail": "将重新检查发布版本、依赖和上游产物。",
                "attempts": task["attempts"],
                "options": [{"id": "retry", "label": "重试当前任务"}, {"id": "abort", "label": "终止执行"}],
            }
            for key in ("failed", "pending", "running", "waiting_human"):
                state["summary"][key] = sum(t["status"] == key for t in state["tasks"].values())
        state["tick"] += 1
        db.execute("UPDATE m5_runs SET body=?, status=? WHERE run=?",
                   (json.dumps(state, ensure_ascii=False), state["status"], run_id))
