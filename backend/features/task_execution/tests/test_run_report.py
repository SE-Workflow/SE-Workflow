import io
import json
import multiprocessing
import threading
import time
import zipfile
from collections import deque
from types import SimpleNamespace

from flask import Flask

from backend.features.task_execution import api
from backend.features.task_execution.engine import agent_execution
from backend.features.task_execution.engine.agent_execution import AgentExecutionManager, DELIVERY_ACCEPTANCE
from backend.shared.config import Settings
from backend.shared.engine.llm_client import ChatResult


class FixtureModel:
    settings = SimpleNamespace(model="run-report-fixture", temperature=0)

    def __init__(self, value):
        delivery_ids = [f"delivery:{index:02d}" for index in range(1, len(DELIVERY_ACCEPTANCE) + 1)]

        def report(identifiers):
            return {
                "passed": True,
                "checks": [
                    {"acceptance_id": identifier, "passed": True, "evidence": "检查命令已核对产物"}
                    for identifier in identifiers
                ],
            }

        command = f"python -c \"assert open('dist/result.txt').read() == '{value}'; print('{value}')\""
        self.calls = deque([
            ("write_file", {"path": "dist/result.txt", "content": value}),
            ("write_file", {"path": ".env", "content": "FAKE_TEST_CREDENTIAL=fixture"}),
            ("submit_task", {"summary": "生成产物"}),
            ("run_command", {"command": command, "acceptance_ids": ["AC-SAVED"]}),
            ("submit_verification", report(["AC-SAVED"])),
            ("run_command", {"command": command, "acceptance_ids": delivery_ids}),
            ("submit_verification", report(delivery_ids)),
        ])

    def chat(self, messages, **kwargs):
        name, arguments = self.calls.popleft()
        return ChatResult(content="", model=self.settings.model, tool_calls=[{
            "id": f"fixture-{len(self.calls)}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }])


def _plan():
    return {
        "requirement": {"raw": "生成一个可核对的产物"},
        "nodes": [{"id": "T01", "name": "生成并核对产物", "acceptance_ids": ["AC-SAVED"]}],
        "edges": [],
        "task_decomposition": {
            "plan_id": "task-plan-1",
            "plan_version": "1.0",
            "revision": 3,
            "source_requirement_version": "2",
            "source": {"requirements": [{"acceptance": [{"id": "AC-SAVED", "text": "产物内容正确"}]}]},
            "validation_result": {"passed": True, "execution_ready": True, "acceptance_total": 1},
            "tasks": [{"task_id": "T01", "acceptance_ids": ["AC-SAVED"]}],
        },
    }


def _client(monkeypatch, settings, manager, plan_id, source_plan):
    monkeypatch.setattr(api, "load_settings", lambda: settings)
    monkeypatch.setattr(api, "configure_agent_execution", manager.configure)
    monkeypatch.setattr(api, "AGENT_EXECUTION_MANAGER", manager)
    app = Flask(__name__)
    app.register_blueprint(api.create_blueprint(
        get_store=lambda: {plan_id: source_plan}, ensure_plan=lambda _: None, plan_locked=lambda _: False,
    ))
    return app.test_client()


def _run(client, plan_id, expected_status):
    response = client.post(f"/api/plan/{plan_id}/execution/start", json={})
    assert response.status_code == 200, response.json
    run_url = f"/api/execution/runs/{response.json['run_id']}"
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        report = client.get(run_url).json
        if report["finished_at"]:
            assert report["status"] == expected_status, report
            return run_url, report
        time.sleep(0.05)
    raise AssertionError("执行超时")


def _assert_bundle(client, report, value):
    assert report["artifacts"]["files"] == [{"path": "dist/result.txt", "size": len(value)}]
    response = client.get(report["artifacts"]["download_url"])
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        assert archive.namelist() == ["dist/result.txt"]
        assert archive.read("dist/result.txt").decode() == value


def test_report_and_download_follow_run_id_across_new_revision_and_restart(tmp_path, monkeypatch):
    settings = Settings(api_key="fixture", execution_backend="agent")
    root = tmp_path / "workspaces"
    model = FixtureModel("first")
    manager = AgentExecutionManager(settings=settings, workspace_root=root, llm_factory=lambda _: model)
    plan_id = "run-report-plan"
    source_plan = _plan()
    client = _client(monkeypatch, settings, manager, plan_id, source_plan)

    first_url, first = _run(client, plan_id, "completed")
    assert first["record_source"] == "live"
    assert first["plan_version"] == {
        "revision": 3, "task_plan_id": "task-plan-1", "version": "1.0", "source_requirement_version": "2",
    }
    task = first["verification"]["tasks"][0]
    assert task["task_id"] == "T01" and task["attempt"] == 1
    check = task["checks"][0]
    assert check["acceptance_id"] == "AC-SAVED" and check["passed"] is True
    assert check["tool_evidence"][0]["result"]["exit_code"] == 0
    assert check["tool_evidence"][0]["result"]["output"].strip() == "first"
    assert first["verification"]["delivery"]["passed"] is True
    assert first["artifacts"]["source"] == "deliverable"
    _assert_bundle(client, first, "first")

    source_plan["task_decomposition"]["revision"] = 4
    model = FixtureModel("second")
    second_url, second = _run(client, plan_id, "completed")
    assert second_url != first_url and second["plan_version"]["revision"] == 4
    _assert_bundle(client, second, "second")
    assert client.get(first_url).json["record_source"] == "saved"

    reopened = AgentExecutionManager(settings=settings, workspace_root=root)
    monkeypatch.setattr(api, "AGENT_EXECUTION_MANAGER", reopened)
    saved = client.get(first_url).json
    assert saved["status"] == "completed"
    assert saved["interruption"] is None
    assert saved["artifacts"]["partial"] is False
    assert saved["plan_version"]["revision"] == 3
    assert saved["verification"] == first["verification"]
    _assert_bundle(client, saved, "first")

    first_state, _ = reopened.get_run(saved["run_id"], settings)
    archive, _ = reopened.run_artifact_root(first_state, settings)
    archive.rename(archive.with_name(f"moved-{archive.name}"))
    fallback = client.get(first_url).json
    assert fallback["artifacts"]["source"] == "workspace"
    _assert_bundle(client, fallback, "first")
    workspace, _ = reopened.run_artifact_root(first_state, settings)
    workspace.rename(workspace.with_name(f"moved-{workspace.name}"))
    assert client.get(first_url).json["artifacts"]["status"] == "missing"
    assert client.get(f"{first_url}/artifacts.zip").status_code == 404
    assert client.get("/api/execution/runs/no-such-run").status_code == 404


def test_retry_archive_copy_failure_without_running_model_or_verification_again(tmp_path, monkeypatch):
    settings = Settings(api_key="fixture", execution_backend="agent")
    workspace_root = tmp_path / "workspaces"
    archive_root = tmp_path / "deliverables"
    model = FixtureModel("already verified")
    manager = AgentExecutionManager(
        settings=settings, workspace_root=workspace_root, deliverables_root=archive_root, llm_factory=lambda _: model,
    )
    plan_id = "archive-retry"
    client = _client(monkeypatch, settings, manager, plan_id, _plan())

    def fail_after_partial_copy(source, target, **kwargs):
        target.mkdir()
        (target / "partial.txt").write_text("partial", encoding="utf-8")
        raise OSError("simulated archive write failure")

    with monkeypatch.context() as fault:
        fault.setattr(agent_execution.shutil, "copytree", fail_after_partial_copy)
        run_url, failed = _run(client, plan_id, "archive_failed")
        retry_url = failed["artifacts"]["archive_retry_url"]
        assert client.post(retry_url).status_code == 500

    assert failed["verification"]["delivery"]["passed"] is True
    assert failed["artifacts"]["archive_status"] == "failed"
    assert not failed["artifacts"]["delivered"]
    assert "simulated archive write failure" in failed["artifacts"]["archive_error"]
    assert list(archive_root.iterdir()) == []
    _assert_bundle(client, failed, "already verified")
    assert not model.calls
    assert client.get(f"/api/plan/{plan_id}/execution").json["status"] == "archive_failed"

    def unexpected_model(_):
        raise AssertionError("重试归档不应创建模型客户端")

    reopened = AgentExecutionManager(
        settings=settings, workspace_root=workspace_root, deliverables_root=archive_root, llm_factory=unexpected_model,
    )
    monkeypatch.setattr(api, "AGENT_EXECUTION_MANAGER", reopened)
    response = client.post(retry_url)
    assert response.status_code == 200, response.json
    success = response.json
    assert success["run_id"] == failed["run_id"]
    assert success["plan_version"] == failed["plan_version"]
    assert success["finished_at"] == failed["finished_at"]
    assert success["status"] == "completed" and success["artifacts"]["delivered"] is True
    assert success["artifacts"]["archive_status"] == "published"
    assert success["artifacts"]["archive_retry_url"] is None
    assert success["verification"] == failed["verification"]
    _assert_bundle(client, success, "already verified")
    assert client.get(run_url).json == success
    assert client.post(retry_url).json == success
    assert len(list(archive_root.iterdir())) == 1


def _run_until_verification(workspace_root, plan_id, ready):
    verifying = threading.Event()

    class PausedModel(FixtureModel):
        def chat(self, messages, **kwargs):
            if self.calls[0][0] == "submit_verification":
                verifying.set()
                threading.Event().wait(60)
                raise AssertionError("执行进程应在验收结论提交前被终止")
            return super().chat(messages, **kwargs)

    settings = Settings(api_key="fixture", execution_backend="agent")
    model = PausedModel("partial result")
    manager = AgentExecutionManager(settings=settings, workspace_root=workspace_root, llm_factory=lambda _: model)
    started = manager.start(plan_id, _plan())
    if verifying.wait(25):
        ready.send(started["run_id"])
        threading.Event().wait(60)


def test_interrupted_process_record_and_partial_bundle(tmp_path, monkeypatch):
    root = tmp_path / "workspaces"
    plan_id = "interrupted-plan"
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    worker = context.Process(target=_run_until_verification, args=(root, plan_id, send))
    worker.start()
    send.close()
    try:
        assert receive.poll(30), "子进程未进入验收阶段"
        run_id = receive.recv()
    finally:
        receive.close()
        if worker.is_alive():
            worker.terminate()
        worker.join(timeout=10)
    assert not worker.is_alive()

    settings = Settings(api_key="fixture", execution_backend="agent")

    def unexpected_model(_):
        raise AssertionError("读取中断运行不应创建模型客户端")

    reopened = AgentExecutionManager(settings=settings, workspace_root=root, llm_factory=unexpected_model)
    client = _client(monkeypatch, settings, reopened, plan_id, _plan())
    response = client.get(f"/api/execution/runs/{run_id}")
    assert response.status_code == 200
    report = response.json
    assert report["status"] == "interrupted" and report["record_source"] == "saved"
    assert report["phase"] == "verifying"
    assert report["interruption"] == {
        "last_status": "running", "phase": "verifying",
        "task_id": "T01", "task_name": "生成并核对产物", "attempt": 1,
    }
    assert report["last_saved_at"] and report["finished_at"] is None
    assert report["verification"]["tasks"][0]["checks"][0]["passed"] is None
    assert report["recent_events"][-1]["title"] == "验收 Agent · run_command"
    assert report["artifacts"]["partial"] is True
    assert report["artifacts"]["delivered"] is False
    assert report["artifacts"]["source"] == "workspace"
    _assert_bundle(client, report, "partial result")
    assert reopened.get(plan_id) is None

    # Restart from the interrupted verification: a partial attempt is not a pass.
    model = FixtureModel("partial result")
    reopened.set_llm_factory(lambda _: model)
    resumed = client.post(report["resume_url"])
    assert resumed.status_code == 202, resumed.json
    assert resumed.json["run_id"] == run_id
    assert resumed.json["resumes"][-1]["retained"] == []
    done = _wait_completed(reopened, plan_id)
    assert done["tasks"]["T01"]["attempts"] == 2
    assert done["delivery"]["passed"] and not model.calls
    assert client.post(report["resume_url"]).status_code == 409


def _wait_completed(manager, plan_id):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        state = manager.get(plan_id)
        if state["status"] != "running":
            assert state["status"] == "completed", state.get("human")
            return state
        time.sleep(0.05)
    raise AssertionError("续跑超时")


def test_resume_failed_delivery_rechecks_checkpoint_plan_and_evidence(tmp_path, monkeypatch):
    settings = Settings(api_key="fixture", execution_backend="agent")
    plan_id = "resume-delivery"
    plan = _plan()
    root = tmp_path / "workspaces"
    model = FixtureModel("valid")
    model.calls[-1][1]["passed"] = False
    manager = AgentExecutionManager(settings=settings, workspace_root=root, llm_factory=lambda _: model)
    client = _client(monkeypatch, settings, manager, plan_id, plan)
    url, report = _run(client, plan_id, "failed")
    run_id = report["run_id"]
    retry = report["resume_url"]
    original = manager.get(plan_id)["tasks"]["T01"]
    verification_only = FixtureModel("valid")
    verification_only.calls = deque(list(verification_only.calls)[-2:])
    reopened = AgentExecutionManager(settings=settings, workspace_root=root,
                                     llm_factory=lambda _: verification_only)
    client = _client(monkeypatch, settings, reopened, plan_id, plan)
    tp = plan["task_decomposition"]
    tp["revision"] += 1
    assert client.post(retry).status_code == 409
    tp["revision"] -= 1
    tp["validation_result"]["execution_ready"] = False
    assert client.post(retry).status_code == 409
    tp["validation_result"]["execution_ready"] = True
    record = root / plan_id / (run_id + ".execution.json")
    clean = record.read_bytes()
    altered = json.loads(clean)
    task = altered["tasks"]["T01"]
    for verification in (task["verification"], task["history"][-1]["verification"]):
        verification["checks"][0]["tool_evidence"] = []
    record.write_text(json.dumps(altered), encoding="utf8")
    assert client.post(retry).status_code == 409
    record.write_bytes(clean)
    artifact = root / plan_id / run_id / "dist/result.txt"
    artifact.write_text("changed", encoding="utf8")
    assert client.post(retry).status_code == 409
    artifact.write_text("valid", encoding="utf8")
    assert reopened.get(plan_id) is None
    assert client.post(retry).status_code == 202
    done = _wait_completed(reopened, plan_id)
    assert done["tasks"]["T01"] == original
    assert done["delivery"]["passed"] and not verification_only.calls
    assert client.get(url).json["resumes"][-1]["retained"] == ["T01"]
