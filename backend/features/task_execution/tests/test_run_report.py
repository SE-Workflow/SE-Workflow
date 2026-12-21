import io
import json
import time
import zipfile
from collections import deque
from types import SimpleNamespace

from flask import Flask

from backend.features.task_execution import api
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


def test_report_and_download_follow_run_id_across_new_revision_and_restart(tmp_path, monkeypatch):
    settings = Settings(api_key="fixture", execution_backend="agent")
    root = tmp_path / "workspaces"
    model = FixtureModel("first")
    manager = AgentExecutionManager(settings=settings, workspace_root=root, llm_factory=lambda _: model)
    plan_id = "run-report-plan"
    source_plan = {
        "requirement": {"raw": "生成一个可核对的产物"},
        "nodes": [{"id": "T01", "acceptance_ids": ["AC-SAVED"]}],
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
    monkeypatch.setattr(api, "load_settings", lambda: settings)
    monkeypatch.setattr(api, "configure_agent_execution", manager.configure)
    monkeypatch.setattr(api, "AGENT_EXECUTION_MANAGER", manager)
    app = Flask(__name__)
    app.register_blueprint(api.create_blueprint(
        get_store=lambda: {plan_id: source_plan}, ensure_plan=lambda _: None, plan_locked=lambda _: False,
    ))
    client = app.test_client()

    def start():
        response = client.post(f"/api/plan/{plan_id}/execution/start", json={})
        assert response.status_code == 200, response.json
        run_url = f"/api/execution/runs/{response.json['run_id']}"
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            report = client.get(run_url).json
            if report["finished_at"]:
                assert report["status"] == "completed", report
                return run_url, report
            time.sleep(0.05)
        raise AssertionError("执行超时")

    def assert_bundle(report, value):
        assert report["artifacts"]["files"] == [{"path": "dist/result.txt", "size": len(value)}]
        response = client.get(report["artifacts"]["download_url"])
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            assert archive.namelist() == ["dist/result.txt"]
            assert archive.read("dist/result.txt").decode() == value

    first_url, first = start()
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
    assert_bundle(first, "first")

    source_plan["task_decomposition"]["revision"] = 4
    model = FixtureModel("second")
    second_url, second = start()
    assert second_url != first_url and second["plan_version"]["revision"] == 4
    assert_bundle(second, "second")
    assert client.get(first_url).json["record_source"] == "saved"

    reopened = AgentExecutionManager(settings=settings, workspace_root=root)
    monkeypatch.setattr(api, "AGENT_EXECUTION_MANAGER", reopened)
    saved = client.get(first_url).json
    assert saved["plan_version"]["revision"] == 3
    assert saved["verification"] == first["verification"]
    assert_bundle(saved, "first")

    first_state, _ = reopened.get_run(saved["run_id"], settings)
    archive, _ = reopened.run_artifact_root(first_state, settings)
    archive.rename(archive.with_name(f"moved-{archive.name}"))
    fallback = client.get(first_url).json
    assert fallback["artifacts"]["source"] == "workspace"
    assert_bundle(fallback, "first")
    workspace, _ = reopened.run_artifact_root(first_state, settings)
    workspace.rename(workspace.with_name(f"moved-{workspace.name}"))
    assert client.get(first_url).json["artifacts"]["status"] == "missing"
    assert client.get(f"{first_url}/artifacts.zip").status_code == 404
    assert client.get("/api/execution/runs/no-such-run").status_code == 404
