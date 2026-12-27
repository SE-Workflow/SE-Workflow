"""Offline regression of M5 budgets, saved runs and archive recovery."""
import json
import sqlite3
from types import SimpleNamespace

from flask import Flask
import pytest

from backend.features.task_execution.engine import m5_records
from backend.features.task_execution.engine.agent_workspace import AgentWorkspace
from backend.features.task_execution.engine.coding_agent import AgentError
from backend.features.task_execution.engine.execution_budget import MeteredModel
from backend.features.task_execution.engine.execution_runtime import ExecutionGateError
from backend.features.task_execution.engine.task_files import snapshot


def test_budget_preflight_and_cumulative(monkeypatch):
    monkeypatch.setenv("AGENT_TASK_TOKEN_BUDGET", "1000")
    monkeypatch.setenv("AGENT_RUN_TOKEN_BUDGET", "2000")
    calls = []

    def chat(messages, **kwargs):
        calls.append(kwargs["max_tokens"])
        return SimpleNamespace(usage={"prompt_tokens": 80, "completion_tokens": 10})

    client = SimpleNamespace(chat=chat, settings=None)
    for task, run in [(900, 900), (0, 1900)]:
        model = MeteredModel(client, task, run)
        model.chat([], max_tokens=512)
        assert model.usage["total_tokens"] == 90
        with pytest.raises(AgentError):
            model.chat([], max_tokens=512)
    assert len(calls) == 2 and max(calls) < 100
    with pytest.raises(AgentError):
        MeteredModel(client, 0, 0).chat(["任务" * 1000], max_tokens=512)
    assert len(calls) == 2


def test_resume_only_requeues_interrupted_task_and_preserves_completed(tmp_path):
    app = Flask(__name__)
    app.extensions["m5_graph"] = {"path": lambda: tmp_path}
    run = "a" * 32
    state = dict(run_id=run, plan_id="p1", sequence=3, tick=4, execution_mode="agent",
                 status="failed", events=[{"title": "执行中断"}], summary={},
                 tasks={"A": {"status": "completed"}, "B": dict(id="B", name="B", status="failed", attempts=1)})
    with sqlite3.connect(tmp_path / "graph-versions.sqlite3") as db:
        db.execute("create table m5_runs(run,workflow,status,body)")
        db.execute("create table snapshots(id,seq)")
        db.execute("insert into snapshots values('p1',3)")
        db.execute("insert into m5_runs values(?, 'p1', 'failed', ?)", (run, json.dumps(state)))
    with app.app_context():
        saved, _ = m5_records.find_run(run)
        m5_records.update_run(saved, None)
        current, _ = m5_records.find_run(run)
        assert current["status"] == "waiting_human" and current["current_task"] == "B"
        assert current["tasks"]["A"]["status"] == "completed"
        with pytest.raises(ExecutionGateError):
            m5_records.update_run(state, None)


def test_archive_requires_verified_workspace_and_supports_retry(tmp_path):
    settings = SimpleNamespace(workspace_root=tmp_path / "workspaces")
    path = settings.workspace_root / "p1" / "run"
    ws = AgentWorkspace(path, initialize_git=False)
    ws.write_file("index.html", "ok")
    state = dict(plan_id="p1", run_id="run", delivery={"passed": True},
                 project_name="demo", events=[], verified_files=snapshot(ws))
    ws.write_file("index.html", "modified")
    with pytest.raises(ExecutionGateError):
        m5_records.archive_run(state, settings)
    ws.write_file("index.html", "ok")
    m5_records.archive_run(state, settings)
    assert state["deliverable"]["status"] == "published"
    assert (tmp_path / "deliverables/demo-run/index.html").read_text() == "ok"
