"""M6 契约测试：platform_a 需求平台 API。

钉住对外契约：错误码映射（404/409/500）、输入边界、人工节点动作与版本语义、
事件增量、导出一致性，以及后台失败不泄露上游异常内容。

⚠️ 本文件由 `legacy_contract_settings` 夹具把 `workflow.mode` 强制改为
`lightweight`，覆盖的是兼容链路；出厂配置是 `core`，其转移图、人工节点数量与
工件绑定规则都不同。core 链路由 `test_platform_core_flow.py` 覆盖，
两个文件缺一不可，只看本文件全绿不代表生产配置可用。
"""
import io
import json
import re
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

import backend.features.design_spec.api as platform_a
from backend.app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_IDEA = (platform_a.MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
UNKNOWN_ID = "0" * 32
APPROVAL_ACTIONS = ["approve", "reject-spec", "reject-solution", "cancel"]


@pytest.fixture(scope="module", autouse=True)
def legacy_contract_settings():
    config = platform_a.modules()["config"]
    load = config.load_settings

    def settings(path):
        value = load(path)
        value.workflow.mode = "lightweight"
        return value

    with patch.object(config, "load_settings", side_effect=settings):
        yield


def make_client(directory):
    platform_a.DATA_ROOT = Path(directory)
    return app.test_client()


@pytest.fixture
def client():
    data_root = REPO_ROOT / "data"
    data_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_root, prefix="m6-api-") as directory:
        old = platform_a.DATA_ROOT
        yield make_client(directory)
        platform_a.DATA_ROOT = old


@pytest.fixture(scope="class")
def approval_run(request):
    """停在 HUMAN_APPROVAL 的共享流程；类内用例只做只读或拒绝性操作。"""
    data_root = REPO_ROOT / "data"
    data_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_root, prefix="m6-api-") as directory:
        old = platform_a.DATA_ROOT
        client = make_client(directory)
        run_id = create(client)
        data = wait(client, run_id)
        assert data["state"]["stage"] == "HUMAN_APPROVAL", data["state"].get("error")
        yield client, run_id, data
        platform_a.DATA_ROOT = old


@pytest.fixture(scope="class")
def completed_run(request):
    data_root = REPO_ROOT / "data"
    data_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_root, prefix="m6-api-") as directory:
        old = platform_a.DATA_ROOT
        client = make_client(directory)
        run_id = create(client)
        data = wait(client, run_id)
        version = data["state"]["specs"][-1]["version"]
        result = client.post(f"/api/requirements/runs/{run_id}/respond",
                             json={"action": "approve", "actor": "契约测试", "note": "确认版本", "version": version})
        assert result.status_code == 200, result.get_json()
        yield client, run_id, version
        platform_a.DATA_ROOT = old


def create(client, idea="课程管理系统", mode="mock"):
    response = client.post("/api/requirements/runs", json={"idea": idea, "mode": mode})
    assert response.status_code == 202, response.get_json()
    run_id = response.get_json()["run_id"]
    assert re.fullmatch(r"[0-9a-f]{32}", run_id)
    return run_id


def wait(client, run_id, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/requirements/runs/{run_id}")
        assert response.status_code == 200
        data = response.get_json()
        if not data["busy"]:
            return data
        time.sleep(0.1)
    pytest.fail("后台流程未在时限内停在人工节点")


def idle_run():
    """只建库不启动后台线程，用于需要确定初始状态的边界夹具。"""
    m = platform_a.modules()
    settings = m["config"].load_settings(platform_a.MODULE_ROOT / "config" / "settings.yaml")
    return m["workflow"].create_run(platform_a.store(), FIXTURE_IDEA, "mock", settings)


def endpoint(run_id, suffix=""):
    return f"/api/requirements/runs/{run_id}{suffix}"


class TestCreateBoundaries:
    @pytest.mark.parametrize("payload", [
        {}, {"idea": ""}, {"idea": "   "}, {"idea": 123}, {"idea": None},
        {"idea": "x" * 20001}, {"idea": "正常想法", "mode": "real"},
        {"idea": "正常想法", "mode": None}, {"idea": "正常想法", "mode": 1},
    ], ids=["empty-body", "empty-idea", "blank-idea", "int-idea", "null-idea",
            "over-limit", "bad-mode", "null-mode", "int-mode"])
    def test_invalid_create_rejected(self, client, payload):
        response = client.post("/api/requirements/runs", json=payload)
        assert response.status_code == 409
        assert "error" in response.get_json()

    def test_idea_at_limit_accepted(self, client):
        run_id = create(client, idea="x" * 20000)
        wait(client, run_id)

    def test_mode_defaults_to_mock(self, client):
        response = client.post("/api/requirements/runs", json={"idea": "课程管理系统"})
        assert response.status_code == 202
        wait(client, response.get_json()["run_id"])

    def test_model_mode_requires_key(self, client, monkeypatch):
        monkeypatch.setattr(platform_a.modules()["config"], "api_key", lambda: "")
        response = client.post("/api/requirements/runs", json={"idea": "课程管理系统", "mode": "model"})
        assert response.status_code == 409
        assert "MODEL_API_KEY" in response.get_json()["error"]

    def test_mock_never_labels_custom_idea_as_analyzed(self, client):
        run_id = create(client, idea="我的自定义产品")
        wait(client, run_id)
        detail = client.get(endpoint(run_id)).get_json()
        assert detail["state"]["raw_idea"] == FIXTURE_IDEA.strip()
        listed = client.get("/api/requirements/runs").get_json()["runs"]
        entry = next(r for r in listed if r["run_id"] == run_id)
        assert entry["idea"] == FIXTURE_IDEA.strip()
        assert entry["mode"] == "mock"
        assert "busy" in entry


class TestErrorMapping:
    @pytest.mark.parametrize("suffix,method", [
        ("", "GET"), ("/events", "GET"), ("/spec.md", "GET"),
        ("/spec.json", "GET"), ("/artifacts.zip", "GET"),
        ("/respond", "POST"), ("/resume", "POST"),
    ])
    def test_malformed_id_is_409_everywhere(self, client, suffix, method):
        response = client.open(endpoint("not-a-run", suffix), method=method, json={})
        assert response.status_code == 409

    @pytest.mark.parametrize("bad_id", ["0" * 31, "0" * 33, "A" * 32, "xyz"])
    def test_id_format_is_strict(self, client, bad_id):
        assert client.get(endpoint(bad_id)).status_code == 409

    @pytest.mark.parametrize("suffix,method", [
        ("", "GET"), ("/events", "GET"), ("/spec.md", "GET"),
        ("/artifacts.zip", "GET"), ("/respond", "POST"), ("/resume", "POST"),
    ])
    def test_unknown_run_is_404(self, client, suffix, method):
        response = client.open(endpoint(UNKNOWN_ID, suffix), method=method,
                               json={"actor": "测试", "note": "说明"})
        assert response.status_code == 404
        assert response.get_json()["error"] == "没有找到该流程"

    def test_internal_error_never_leaks_detail(self, client, monkeypatch):
        def boom():
            raise Exception("internal-secret-sk-123")
        monkeypatch.setattr(platform_a, "store", boom)
        response = client.get(endpoint(UNKNOWN_ID))
        assert response.status_code == 500
        body = response.get_json()
        assert body["error"] == "平台请求失败，请查看服务端日志。"
        assert "internal-secret-sk-123" not in response.get_data(as_text=True)


class TestSnapshotContract:
    def test_snapshot_shape_and_approval_actions(self, client):
        run_id = create(client)
        data = wait(client, run_id)
        assert set(data) >= {"state", "actions", "busy", "metrics"}
        assert data["busy"] is False
        assert data["actions"] == APPROVAL_ACTIONS
        assert isinstance(data["metrics"], dict)
        assert data["state"]["run_id"] == run_id

    def test_completed_run_offers_versioned_revision(self, client):
        run_id = create(client)
        data = wait(client, run_id)
        version = data["state"]["specs"][-1]["version"]
        client.post(endpoint(run_id, "/respond"),
                    json={"action": "approve", "actor": "测试", "note": "确认", "version": version})
        after = client.get(endpoint(run_id)).get_json()
        assert after["state"]["stage"] == "COMPLETED"
        assert after["actions"] == ["revise-spec"]


class TestEvents:
    def test_incremental_polling_and_kinds(self, client):
        run_id = create(client)
        wait(client, run_id)
        events = client.get(endpoint(run_id, "/events")).get_json()["events"]
        assert events
        revisions = [e["revision"] for e in events]
        assert revisions == sorted(set(revisions))
        assert all(e["kind"] not in {"team_state", "team_snapshot"} for e in events)
        tail = client.get(endpoint(run_id, f"/events?after={revisions[-1]}")).get_json()["events"]
        assert tail == []
        middle = client.get(endpoint(run_id, f"/events?after={revisions[0]}")).get_json()["events"]
        assert [e["revision"] for e in middle] == revisions[1:]

    def test_invalid_after_falls_back_to_full(self, client):
        run_id = create(client)
        wait(client, run_id)
        full = client.get(endpoint(run_id, "/events?after=0")).get_json()["events"]
        degraded = client.get(endpoint(run_id, "/events?after=bad")).get_json()["events"]
        assert degraded == full


class TestRespondBoundaries:
    @pytest.mark.parametrize("payload", [
        {"action": "approve", "note": "说明", "version": 1},
        {"action": "approve", "actor": "测试", "version": 1},
        {"action": "approve", "actor": "  ", "note": "说明", "version": 1},
        {"action": "approve", "actor": "测试", "note": "  ", "version": 1},
        {"action": "approve", "actor": 1, "note": "说明", "version": 1},
        {"action": "approve", "actor": "测试", "note": None, "version": 1},
        {"action": "decide", "actor": "测试", "note": "说明"},
        {"action": None, "actor": "测试", "note": "说明"},
        {"action": "", "actor": "测试", "note": "说明"},
        {"action": "approve", "actor": "测试", "note": "说明", "version": 999},
        {"action": "approve", "actor": "测试", "note": "说明"},
        {"action": "approve", "actor": "测试", "note": "说明", "version": "1"},
    ], ids=["no-actor", "no-note", "blank-actor", "blank-note", "int-actor", "null-note",
            "wrong-stage-action", "null-action", "empty-action", "unknown-version",
            "missing-version", "string-version"])
    def test_invalid_respond_rejected_without_mutation(self, approval_run, payload):
        client, run_id, _ = approval_run
        response = client.post(endpoint(run_id, "/respond"), json=payload)
        assert response.status_code == 409
        data = client.get(endpoint(run_id)).get_json()
        assert data["state"]["stage"] == "HUMAN_APPROVAL"
        assert data["state"]["human_decisions"] == []

    def test_approve_freezes_exact_version(self, approval_run):
        client, run_id, data = approval_run
        version = data["state"]["specs"][-1]["version"]
        response = client.post(endpoint(run_id, "/respond"),
                               json={"action": "approve", "actor": "审批人", "note": "已审阅", "version": version})
        assert response.status_code == 200, response.get_json()
        state = response.get_json()["state"]
        assert state["stage"] == "COMPLETED"
        assert state["specs"][-1]["status"] == "frozen"
        assert state["human_decisions"][-1]["action"] == "approve"
        assert state["human_decisions"][-1]["actor"] == "审批人"
        assert client.get(endpoint(run_id, "/spec.json")).get_json()["status"] == "frozen"
        again = client.post(endpoint(run_id, "/respond"),
                            json={"action": "approve", "actor": "审批人", "note": "重复", "version": version})
        assert again.status_code == 409
        assert client.post(endpoint(run_id, "/resume"), json={}).status_code == 409


class TestCancel:
    def test_cancel_preserves_records_and_blocks_further_actions(self, client):
        run_id = create(client)
        wait(client, run_id)
        response = client.post(endpoint(run_id, "/respond"),
                               json={"action": "cancel", "actor": "操作者", "note": "演示取消"})
        assert response.status_code == 200
        data = response.get_json()
        assert data["state"]["stage"] == "CANCELLED"
        assert data["actions"] == []
        assert client.get(endpoint(run_id, "/spec.json")).get_json()["status"] != "frozen"
        assert client.post(endpoint(run_id, "/respond"),
                           json={"action": "approve", "actor": "操作者", "note": "迟到的审批", "version": 1}).status_code == 409
        assert client.post(endpoint(run_id, "/resume"), json={}).status_code == 409
        assert client.get(endpoint(run_id, "/artifacts.zip")).status_code == 200


class TestRejectSpecLoop:
    def test_reject_spec_regenerates_and_old_version_stays_queryable(self, client):
        run_id = create(client)
        data = wait(client, run_id)
        first = data["state"]["specs"][-1]["version"]
        response = client.post(endpoint(run_id, "/respond"),
                               json={"action": "reject-spec", "actor": "操作者", "note": "验收标准不够具体", "version": first})
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["state"]["stage"] == "REQUIREMENTS_GENERATION"
        assert response.get_json()["busy"] is True
        again = wait(client, run_id)
        specs = again["state"]["specs"]
        assert len(specs) == 2
        assert specs[0]["status"] == "rejected"
        assert specs[-1]["version"] == first + 1
        assert again["state"]["stage"] == "HUMAN_APPROVAL"
        old = client.get(endpoint(run_id, f"/spec.json?version={first}")).get_json()
        assert old["status"] == "rejected"
        assert client.get(endpoint(run_id, "/spec.json")).get_json()["version"] == first + 1
        stale = client.post(endpoint(run_id, "/respond"),
                            json={"action": "approve", "actor": "操作者", "note": "批旧版", "version": first})
        assert stale.status_code == 409
        done = client.post(endpoint(run_id, "/respond"),
                           json={"action": "approve", "actor": "操作者", "note": "确认新版", "version": first + 1})
        assert done.status_code == 200
        assert done.get_json()["state"]["stage"] == "COMPLETED"


class TestRejectSolutionLoop:
    def test_reject_solution_rebuilds_from_new_proposal(self, client):
        run_id = create(client)
        data = wait(client, run_id)
        version = data["state"]["specs"][-1]["version"]
        old_proposal = data["state"]["proposals"][-1]["version"]
        response = client.post(endpoint(run_id, "/respond"),
                               json={"action": "reject-solution", "actor": "操作者", "note": "方案成本过高", "version": version})
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["state"]["stage"] == "SOLUTION_REVISION"
        again = wait(client, run_id)
        state = again["state"]
        assert state["stage"] == "HUMAN_APPROVAL"
        assert state["proposals"][-1]["version"] == old_proposal + 1
        assert state["specs"][-1]["proposal_version"] == state["proposals"][-1]["version"]
        done = client.post(endpoint(run_id, "/respond"),
                           json={"action": "approve", "actor": "操作者", "note": "确认重做版本",
                                 "version": state["specs"][-1]["version"]})
        assert done.status_code == 200
        assert done.get_json()["state"]["stage"] == "COMPLETED"


class TestResumeGuards:
    def test_waiting_node_rejects_resume(self, approval_run):
        client, run_id, _ = approval_run
        assert client.post(endpoint(run_id, "/resume"), json={}).status_code == 409

    def test_busy_guard_blocks_respond_and_resume(self, client):
        state = idle_run()
        with platform_a._lock:
            platform_a._active.add(state.run_id)
        try:
            respond = client.post(endpoint(state.run_id, "/respond"),
                                  json={"action": "cancel", "actor": "测试", "note": "运行中提交"})
            assert respond.status_code == 409
            assert "正在运行" in respond.get_json()["error"]
            assert client.post(endpoint(state.run_id, "/resume"), json={}).status_code == 409
        finally:
            with platform_a._lock:
                platform_a._active.discard(state.run_id)

    def test_background_failure_sanitized_then_resumable(self, client, monkeypatch):
        state = idle_run()

        class Boom:
            async def run(self):
                raise RuntimeError("sk-secret-upstream-body")

        monkeypatch.setattr(platform_a.modules()["workflow"], "Workflow", lambda *a, **k: Boom())
        platform_a.background(state.run_id)
        failed = client.get(endpoint(state.run_id)).get_json()
        assert failed["state"]["stage"] == "FAILED"
        assert failed["state"]["recoverable"] is True
        assert failed["state"]["failed_stage"] == "INITIALIZED"
        assert "RuntimeError" in failed["state"]["error"]
        assert "sk-secret-upstream-body" not in failed["state"]["error"]
        assert failed["busy"] is False
        monkeypatch.undo()
        resumed = client.post(endpoint(state.run_id, "/resume"), json={})
        assert resumed.status_code == 202, resumed.get_json()
        data = wait(client, state.run_id)
        assert data["state"]["stage"] == "HUMAN_APPROVAL", data["state"].get("error")


class TestSpecAndArtifacts:
    def test_spec_not_generated_yet(self, client):
        state = idle_run()
        assert client.get(endpoint(state.run_id, "/spec.md")).status_code == 409
        assert client.get(endpoint(state.run_id, "/spec.json")).status_code == 409

    @pytest.mark.parametrize("query", ["?version=bad", "?version=999", "?version=0", "?version=-1"])
    def test_bad_version_is_409(self, completed_run, query):
        client, run_id, _ = completed_run
        assert client.get(endpoint(run_id, "/spec.json" + query)).status_code == 409
        assert client.get(endpoint(run_id, "/spec.md" + query)).status_code == 409

    @pytest.mark.parametrize("fmt", ["txt", "pdf", "html"])
    def test_unsupported_format_is_409(self, completed_run, fmt):
        client, run_id, _ = completed_run
        assert client.get(endpoint(run_id, f"/spec.{fmt}")).status_code == 409

    def test_download_headers_and_content(self, completed_run):
        client, run_id, version = completed_run
        md = client.get(endpoint(run_id, "/spec.md"))
        assert md.status_code == 200
        assert md.mimetype == "text/markdown"
        assert md.headers["Content-Disposition"] == f'attachment; filename="SRS-{version:03}.md"'
        assert "FR-001" in md.get_data(as_text=True)
        js = client.get(endpoint(run_id, "/spec.json"))
        assert js.mimetype == "application/json"
        assert js.headers["Content-Disposition"] == f'attachment; filename="SRS-{version:03}.json"'
        assert js.get_json()["version"] == version
        pinned = client.get(endpoint(run_id, f"/spec.json?version={version}")).get_json()
        assert pinned == js.get_json()

    def test_artifacts_zip_consistency(self, completed_run):
        client, run_id, version = completed_run
        response = client.get(endpoint(run_id, "/artifacts.zip"))
        assert response.status_code == 200
        assert response.mimetype == "application/zip"
        assert response.headers["Content-Disposition"] == f'attachment; filename="requirements-{run_id[:8]}.zip"'
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            expected = {"Run.json", "Metrics.json", "HumanDecisions.json", "IdeaBrief.json",
                        "MeetingRecord.md", "OpenIssues.md", "RequirementsSpec.md",
                        "RequirementsSpec.json", "TraceabilityMatrix.md",
                        "SolutionProposal-v001.md", "Scorecard-v001.md"}
            names = archive.namelist()
            assert expected.issubset(names), names
            assert not any("/" in name or ".env" in name for name in names)
            exported = json.loads(archive.read("RequirementsSpec.json"))
            assert exported == client.get(endpoint(run_id, "/spec.json")).get_json()
            assert exported["status"] == "frozen"
            assert json.loads(archive.read("Run.json"))
            assert json.loads(archive.read("Metrics.json"))
