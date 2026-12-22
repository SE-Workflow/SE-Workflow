"""Exercise both requirements routes and the unchanged Studio planner consumer."""
import io
import json
import time
from uuid import uuid4
from zipfile import ZipFile

import pytest

from backend.app.main import app
from backend.features.design_spec import api


def test_input_routes_and_idempotency(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(api, "launch", lambda key: None)
    client = app.test_client()
    path = "/api/requirements/"
    doc = client.post("/api/v1/requirements/documents", data={"file": (io.BytesIO(b"# Hello"), "brief.md")})
    assert doc.status_code == 201, doc.get_json()
    key = doc.get_json()["data"]["document_id"]
    assert client.post(path + "documents", data={"file": (io.BytesIO(b""), "empty.txt")}).status_code == 400
    project = client.post(path + "projects", data={"files": [
        (io.BytesIO(b"from flask import Flask"), "app/src/app.py"),
        (io.BytesIO(b"ignore"), "app/.env"),
    ], "commit": "a"*40})
    assert project.status_code == 201, project.get_json()
    ref = project.get_json()
    assert ref["count"] == ref["skipped"] == 1 and ref["commit"] == "a"*40
    batch = client.post("/api/v1/requirements/projects", data={
        "files": (io.BytesIO(b"def check(): pass"), "app/tests/test.py"),
        "commit": "a"*40, "previous_id": ref["project_id"],
    })
    assert batch.status_code == 201 and batch.get_json()["data"]["count"] == 2
    assert client.post(path + "projects", data={"files": (io.BytesIO(b"xx"), "../x.py")}).status_code == 400
    payload = {"document_ids": [key], "project_id": ref["project_id"], "request_id": uuid4().hex}
    created = client.post(path + "runs", json=payload)
    assert created.status_code == 202, created.get_json()
    assert client.post(path + "runs", json=payload).get_json() == created.get_json()
    assert client.post(path + "runs", json=payload | {"project_id": None}).status_code == 409
    state = client.get(path + "runs/" + created.get_json()["run_id"]).get_json()["state"]
    assert state["schema_version"] == 2
    old = {"idea": "原有格式", "schema_version": 1, "request_id": uuid4().hex}
    legacy = client.post(path + "runs", json=old)
    assert legacy.status_code == 202
    assert client.get(path + "runs/" + legacy.get_json()["run_id"]).get_json()["state"]["schema_version"] == 1
    del old["schema_version"]
    assert client.post(path + "runs", json=old).get_json() == legacy.get_json()
    assert state["project_kind"] == "existing" and state["document_ids"] == [key]
    assert client.post(path + "runs", json={"document_ids": ["../tmp"]}).status_code == 409
    assert client.post(path + "runs", json={"document_ids": [ref["project_id"]]}).status_code == 409
    assert client.post(path + "runs", json={"idea": "a", "project_id": key}).status_code == 409


@pytest.mark.parametrize("existing", [False, True])
def test_v2_workflow_handoff_to_planner(tmp_path, monkeypatch, existing):
    monkeypatch.setattr(api, "DATA_ROOT", tmp_path)
    saved = {}
    monkeypatch.setitem(app.extensions, "design_taskplan_preview",
                        (lambda plan, key: saved.update({key: plan}), saved.get))
    client = app.test_client()
    endpoint = "/api/v1/requirements/runs"
    data = {"idea": "名称：借还\n目标：追踪记录\n用户：社团成员\n范围：登记借用、确认归还\n验收：能查询未归还物品",
            "mode": "mock", "schema_version": 2, "profile": "standard", "request_id": uuid4().hex}
    assert client.post(endpoint, json=data | {"profile": "invalid"}).status_code == 400
    assert client.post(endpoint, json=data | {"project_kind": "existing"}).status_code == 409
    if existing:
        project = io.BytesIO()
        with ZipFile(project, "w") as files:
            files.comment = b"1" * 40
            files.writestr("src/loan.py", "@app.get('/loan')\ndef read(): pass")
            files.writestr("tests/test_loan.py", "from loan import read")
        project.seek(0)
        baseline = client.post("/api/requirements/projects", data={"file": (project, "old.zip")})
        doc = client.post("/api/requirements/documents", data={
            "file": (io.BytesIO(data["idea"].encode()), "changes.md"),
        })
        assert baseline.status_code == doc.status_code == 201
        data.update(idea="完善借还", project_id=baseline.get_json()["project_id"],
                    document_ids=[doc.get_json()["document_id"]])
    for invalid in (3, "2", True):
        assert client.post(endpoint, json=data | {"schema_version": invalid}).status_code == 400
    response = client.post(endpoint, json=data)
    assert response.status_code == 202
    run_id = response.get_json()["data"]["run_id"]
    url = f"/api/requirements/runs/{run_id}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        run = client.get(url).get_json()
        if run["busy"]:
            time.sleep(0.1)
            continue
        if run["state"]["stage"] == "COMPLETED":
            break
        action = next((a for a in run["actions"] if a in
                       {"accept-idea", "approve-proposal", "approve-review", "approve", "approve-design"}), None)
        assert action, run["state"]["error"]
        if action == "approve-design":
            assert run["state"]["design_reviews"] and not run["handoff"]
        result = client.post(f"{url}/respond", json=run["gate"] | {
            "action": action, "actor": "测试", "note": "核对当前版本",
        })
        assert result.status_code == 200
    else:
        raise AssertionError("v2 六阶段流程超时")
    assert client.post(endpoint, json=data | {"schema_version": 1}).status_code == 409
    assert client.post(endpoint, json=data | {"profile": "quick"}).status_code == 409
    assert run["profile"] == "core" and run["state"]["profile"] == "standard"
    with ZipFile(io.BytesIO(client.get(f"{url}/artifacts.zip").data)) as files:
        handoff = json.loads(files.read("handoff.json"))
        if existing:
            assert handoff["project_impact"]["status"] == "assessed"
            assert "src/loan.py" in handoff["design_content"] and "1" * 40 in handoff["design_content"]
            assert "changes.md" in files.read("requirements.md").decode()
            assert len(json.loads(files.read("ProjectInventory.json"))) == 2
        assert json.loads(files.read("AnalysisProfile.json"))[-1]["requested"] == "standard"
        assert handoff["schema_version"] == 2 and handoff["design_contracts"]["interfaces"]
        assert handoff["verification_plan"] and "DesignReviews.json" in files.namelist()
    result = client.post("/api/planner/decomposition", json={
        "source": f"{run_id}:{handoff['requirements_version']}", "request_id": uuid4().hex,
        "design_version": str(handoff["design_version"]),
    })
    assert result.status_code == 200, result.get_json()
    plan = saved[result.get_json()["plan_id"]]
    assert any(node["design_ids"] for node in plan["nodes"])
    validation = plan["task_decomposition"]["validation_result"]
    assert validation["acceptance_total"] == validation["acceptance_covered"] > 0


def test_idea_data_choice_generation_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DATA_ROOT", tmp_path)
    client = app.test_client()
    endpoint = "/api/v1/requirements/runs"
    response = client.post(endpoint, json={
        "idea": "名称：校园图书\n目标：管理图书并支持按书名和作者搜索\n用户：学生\n"
                "范围：查询和搜索图书\n验收：能按书名和作者找到图书",
        "mode": "mock", "schema_version": 2, "profile": "standard", "request_id": uuid4().hex,
    })
    assert response.status_code == 202
    url = f"/api/requirements/runs/{response.get_json()['data']['run_id']}"

    def wait_for(predicate):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            payload = client.get(url).get_json()
            if not payload["busy"] and predicate(payload):
                return payload
            time.sleep(0.05)
        raise AssertionError("想法数据选择接口在限定时间内未到达预期状态")

    waiting = wait_for(lambda payload: payload["state"]["stage"] == "WAITING_FOR_USER")
    need = waiting["state"]["data_needs"][0]
    assert need["status"] == "pending"
    result = client.post(f"{url}/respond", json=waiting["gate"] | {
        "action": "clarify", "actor": "测试", "note": "生成示例数据",
        "data_choices": [{"need_id": need["need_id"], "action": "generate"}],
    })
    assert result.status_code == 200, result.get_json()
    done = wait_for(lambda payload: payload["state"]["stage"] != "WAITING_FOR_USER")
    final = done["state"]
    assert final["data_needs"][0]["status"] == "generated"
    asset = next(row for row in final["data_assets"] if row["need_id"] == need["need_id"])
    assert asset["origin"] == "generated" and asset["input_id"]
