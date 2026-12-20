"""M6 契约测试：core 模式（出厂配置）下的平台人工审批链与工件绑定。

`backend/features/design_spec/engine/config/settings.yaml` 里 `workflow.mode: core`，此时流程要经过
五个人工节点，且每次审批都必须绑定「当前工件 + 修订号 + 版本号」。
`test_platform_api_contract.py` 通过 autouse 夹具把 mode 强制改成 lightweight 以保留
旧契约，因此 core 链路由本文件覆盖。
"""
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

import backend.features.design_spec.api as platform_a
from backend.app.main import app
from backend.shared.config import load_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_ARTIFACT = {
    "accept-idea": "idea",
    "approve-proposal": "proposal",
    "approve-review": "review",
    "approve": "requirements",
    "approve-design": "design",
}
NEXT_ACTION = ["approve", "approve-design", "approve-review", "approve-proposal", "accept-idea", "decide", "revise-spec"]


@pytest.fixture(scope="module")
def core_client():
    """使用出厂配置（core 模式），不打任何 mode 补丁。"""
    data_root = REPO_ROOT / "data"
    data_root.mkdir(exist_ok=True)
    with __import__("tempfile").TemporaryDirectory(dir=data_root, prefix="m6-core-") as directory:
        old = platform_a.DATA_ROOT
        platform_a.DATA_ROOT = Path(directory)
        yield app.test_client()
        platform_a.DATA_ROOT = old


class Harness:
    def __init__(self, client):
        self.client = client
        self.run_id = client.post("/api/requirements/runs",
                                  json={"idea": "课程管理系统", "mode": "mock"}).get_json()["run_id"]
        self.actions_by_stage = {}

    def settle(self, timeout=120):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = self.client.get(f"/api/requirements/runs/{self.run_id}").get_json()
            if not data["busy"]:
                return data
            time.sleep(0.2)
        pytest.fail("core 流程未在时限内停在节点")

    def artifacts(self):
        return self.client.get(f"/api/requirements/runs/{self.run_id}/artifacts").get_json()["artifacts"]

    def respond(self, action, note="已审阅并确认"):
        state = self.settle()["state"]
        kind = GATE_ARTIFACT.get(action)
        pool = [a for a in self.artifacts() if a["kind"] == kind] or self.artifacts()
        target = pool[-1]
        return self.client.post(f"/api/requirements/runs/{self.run_id}/respond", json={
            "action": action, "actor": "契约测试", "note": note,
            "artifact_id": target["artifact_id"], "revision": state["revision"], "version": target["version"],
        })

    def post(self, payload):
        return self.client.post(f"/api/requirements/runs/{self.run_id}/respond", json=payload)

    def run_to_completion(self, limit=12):
        for _ in range(limit):
            data = self.settle()
            stage = data["state"]["stage"]
            self.actions_by_stage.setdefault(stage, list(data["actions"]))
            if stage in {"COMPLETED", "FAILED", "CANCELLED"}:
                return data
            action = next((a for a in NEXT_ACTION if a in data["actions"]), None)
            assert action, f"{stage} 没有可推进动作，可选 {data['actions']}"
            assert self.respond(action).status_code == 200, f"{stage} 的 {action} 被拒"
        pytest.fail("core 流程未在限定步数内完成")


@pytest.fixture(scope="module")
def chain(core_client):
    """跑一次完整 core 链路，记录每个节点暴露的动作，供各用例断言。"""
    harness = Harness(core_client)
    final = harness.run_to_completion()
    return harness, final


class TestCoreApprovalChain:
    GATES = ("WAITING_FOR_USER", "PROPOSAL_APPROVAL", "REVIEW_APPROVAL", "HUMAN_APPROVAL", "DESIGN_APPROVAL")

    def test_flow_passes_five_human_gates_then_completes(self, chain):
        harness, final = chain
        assert final["state"]["stage"] == "COMPLETED"
        assert all(gate in harness.actions_by_stage for gate in self.GATES)

    def test_first_gate_asks_for_idea_confirmation(self, chain):
        harness, _ = chain
        assert set(harness.actions_by_stage["WAITING_FOR_USER"]) == {"clarify", "accept-idea", "cancel"}

    def test_completion_requires_design_gate(self, chain):
        """core 下 HUMAN_APPROVAL 不含直接完成动作，必须再经设计审批。"""
        harness, _ = chain
        assert "approve" in harness.actions_by_stage["HUMAN_APPROVAL"]
        assert "approve-design" not in harness.actions_by_stage["HUMAN_APPROVAL"]
        assert "approve-design" in harness.actions_by_stage["DESIGN_APPROVAL"]

    def test_each_gate_offers_return_paths(self, chain):
        """每个审批节点都必须给出退回选项，不能只有“同意”。"""
        harness, _ = chain
        for gate in ("PROPOSAL_APPROVAL", "REVIEW_APPROVAL", "HUMAN_APPROVAL", "DESIGN_APPROVAL"):
            assert any(action.startswith(("reject", "return", "revise"))
                       for action in harness.actions_by_stage[gate]), gate

    def test_completed_run_still_offers_revision(self, chain):
        """完成后仍可发起设计/需求修订，因此动作不为空。"""
        _, final = chain
        assert set(final["actions"]) == {"revise-design", "revise-spec"}

    def test_requirements_are_frozen_before_design(self, chain):
        harness, final = chain
        specs = final["state"]["specs"]
        assert specs and specs[-1]["status"] == "frozen"

    def test_artifact_list_covers_passed_stages(self, chain):
        harness, _ = chain
        kinds = {a["kind"] for a in harness.artifacts()}
        assert {"idea", "proposal", "review", "requirements"} <= kinds

    def test_decomposition_context_exposes_design_handoff(self, chain, core_client):
        harness, _ = chain
        handoff = core_client.get(
            f"/api/requirements/runs/{harness.run_id}"
        ).get_json()["handoff"]
        query = parse_qs(urlsplit(handoff["url"]).query)
        response = core_client.get(
            "/api/planner/decomposition/context",
            query_string={
                "run": query["run"][0],
                "version": query["version"][0],
                "design": query["design"][0],
            },
        )
        assert response.status_code == 200
        payload = response.get_json()
        assert payload["product_name"]
        assert payload["handoff"]["design_artifact_id"]
        assert payload["handoff"]["requirements_artifact_id"]
        assert payload["handoff"]["design_modules"]


@pytest.fixture(scope="class")
def fresh(core_client):
    """每个绑定用例一个独立流程，避免共享状态被推进。"""
    return Harness(core_client)


class TestArtifactBinding:
    def test_missing_artifact_id_is_rejected(self, fresh):
        state = fresh.settle()["state"]
        response = fresh.post({"action": "accept-idea", "actor": "探针", "note": "确认",
                               "revision": state["revision"], "version": 1})
        assert response.status_code == 409
        assert "工件" in response.get_json()["error"]

    def test_wrong_revision_is_rejected(self, fresh):
        state = fresh.settle()["state"]
        artifact = fresh.artifacts()[-1]
        response = fresh.post({"action": "accept-idea", "actor": "探针", "note": "确认",
                               "artifact_id": artifact["artifact_id"],
                                           "revision": state["revision"] + 5, "version": artifact["version"]})
        assert response.status_code == 409

    def test_wrong_version_is_rejected(self, fresh):
        state = fresh.settle()["state"]
        artifact = fresh.artifacts()[-1]
        response = fresh.post({"action": "accept-idea", "actor": "探针", "note": "确认",
                               "artifact_id": artifact["artifact_id"],
                                           "revision": state["revision"], "version": artifact["version"] + 9})
        assert response.status_code == 409

    def test_string_revision_is_rejected(self, fresh):
        state = fresh.settle()["state"]
        artifact = fresh.artifacts()[-1]
        response = fresh.post({"action": "accept-idea", "actor": "探针", "note": "确认",
                               "artifact_id": artifact["artifact_id"],
                                           "revision": str(state["revision"]), "version": artifact["version"]})
        assert response.status_code == 409

    def test_rejected_attempt_leaves_state_untouched(self, fresh):
        before = fresh.settle()
        response = fresh.post({"action": "accept-idea", "actor": "探针", "note": "确认",
                               "artifact_id": "NOPE-001", "revision": before["state"]["revision"],
                                           "version": 1})
        assert response.status_code == 409
        after = fresh.settle()
        assert after["state"]["stage"] == before["state"]["stage"]
        assert after["state"]["human_decisions"] == before["state"]["human_decisions"]


class TestCreateIdempotency:
    def test_same_request_id_returns_same_run(self, core_client):
        key = "a" * 32
        first = core_client.post("/api/requirements/runs",
                                 json={"idea": "课程管理系统", "mode": "mock", "request_id": key})
        second = core_client.post("/api/requirements/runs",
                                  json={"idea": "课程管理系统", "mode": "mock", "request_id": key})
        assert first.status_code == second.status_code == 202
        assert first.get_json()["run_id"] == second.get_json()["run_id"]

    @pytest.mark.parametrize("bad", ["zzz", "0" * 31, "0" * 33, "A" * 32, 123],
                            ids=["non-hex", "short", "long", "uppercase", "int"])
    def test_malformed_request_id_rejected(self, core_client, bad):
        response = core_client.post("/api/requirements/runs",
                                    json={"idea": "课程管理系统", "mode": "mock", "request_id": bad})
        assert response.status_code == 409
        assert "请求编号" in response.get_json()["error"]

    def test_absent_request_id_creates_independent_runs(self, core_client):
        first = core_client.post("/api/requirements/runs", json={"idea": "课程管理系统", "mode": "mock"})
        second = core_client.post("/api/requirements/runs", json={"idea": "课程管理系统", "mode": "mock"})
        assert first.status_code == second.status_code == 202
        assert first.get_json()["run_id"] != second.get_json()["run_id"]

    def test_explicit_null_request_id_is_treated_as_absent(self, core_client):
        response = core_client.post("/api/requirements/runs",
                                    json={"idea": "课程管理系统", "mode": "mock", "request_id": None})
        assert response.status_code == 202

    def test_request_id_reuse_with_different_idea_rejected(self, core_client):
        key = "b" * 32
        core_client.post("/api/requirements/runs", json={"idea": "课程管理系统", "mode": "mock", "request_id": key})
        other = core_client.post("/api/requirements/runs", json={"idea": "另一个产品", "mode": "mock", "request_id": key})
        assert other.status_code == 409
        assert "请求编号" in other.get_json()["error"]


class TestKnownDefects:
    @pytest.mark.xfail(reason="platform_a.py:218 条件写反：`mode == 'mock' and settings.workflow.mode != 'core'` "
                              "在出厂 core 配置下恒为假，Mock 不再使用课程案例原文，"
                              "导致用户输入的短句被直接当作已分析对象", strict=False)
    def test_mock_should_still_use_course_fixture(self, core_client):
        fixture = (platform_a.MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig").strip()
        run_id = core_client.post("/api/requirements/runs",
                                 json={"idea": "我的自定义产品", "mode": "mock"}).get_json()["run_id"]
        deadline = time.monotonic() + 60
        state = None
        while time.monotonic() < deadline:
            state = core_client.get(f"/api/requirements/runs/{run_id}").get_json()["state"]
            if not core_client.get(f"/api/requirements/runs/{run_id}").get_json()["busy"]:
                break
            time.sleep(0.3)
        assert state is not None
        assert state["raw_idea"] == fixture


class TestCoreSnapshotContract:
    """core 模式下 /api/requirements/runs/<id> 的响应结构。

    出厂快照除旧的 state/actions/busy/metrics 外，还暴露 profile、stages、gate、
    can_resume、retry_budget、change_requests 与 handoff；前端与 M5 桥接都依赖它们。
    """

    def test_all_contract_fields_present(self, chain):
        _, final = chain
        assert set(final) >= {"state", "actions", "busy", "metrics", "handoff", "change_requests",
                              "profile", "stages", "can_resume", "gate", "retry_budget"}

    def test_profile_reports_core(self, chain):
        _, final = chain
        assert final["profile"] == "core"

    def test_stages_cover_six_phases(self, chain):
        _, final = chain
        kinds = [stage["kind"] for stage in final["stages"]]
        assert kinds == ["idea", "discussion", "proposal", "review", "requirements", "design"]
        assert all(stage["status"] == "completed" for stage in final["stages"])
        assert sum(1 for stage in final["stages"] if stage["active"]) <= 1

    def test_completed_run_is_not_resumable_and_has_no_retry_budget(self, chain):
        _, final = chain
        assert final["can_resume"] is False
        assert final["retry_budget"] is None

    def test_gate_points_at_a_listed_artifact(self, chain):
        harness, final = chain
        gate = final["gate"]
        assert gate and gate["kind"] == "design"
        assert gate["artifact_id"] in {a["artifact_id"] for a in harness.artifacts()}

    def test_change_requests_is_a_list(self, chain):
        _, final = chain
        assert isinstance(final["change_requests"], list)

    def test_handoff_links_to_planner_with_frozen_versions(self, chain):
        """M1 → M5 的交接：完成后必须给出可解析的规划页链接，并带上冻结的需求与设计版本。"""
        _, final = chain
        handoff = final["handoff"]
        assert handoff, "完成后应提供 handoff"
        assert {"kind", "version", "design_version", "url"} <= set(handoff)
        specs = final["state"]["specs"]
        assert handoff["version"] == specs[-1]["version"]
        assert f"run={final['state']['run_id']}" in handoff["url"]

    def test_handoff_url_resolves_to_decomposition_page(self, core_client, chain):
        """Mock 设计交接可生成带追溯的任务计划，且在 HTTP 模式下禁止执行。"""
        harness, final = chain
        url = final["handoff"]["url"]
        first = core_client.get(url, follow_redirects=False)
        assert first.status_code == 302
        landing = core_client.get(url, follow_redirects=True)
        assert landing.status_code == 200, f"handoff 落地失败：{landing.status_code}"
        assert "任务分解" in landing.get_data(as_text=True)

        idea = core_client.get(f"/api/requirements/runs/{harness.run_id}/artifacts/idea/1?format=md")
        assert idea.status_code == 200
        markdown = idea.get_data(as_text=True)
        assert "## 待确认事项" in markdown
        assert "## 暂用假设" in markdown
        assert "## 假设与待确认" not in markdown

        handoff = final["handoff"]
        form = {
            "source": f"{harness.run_id}:{handoff['version']}",
            "design_version": str(handoff["design_version"]),
            "request_id": uuid4().hex,
        }
        generated = core_client.post("/tools/planner/decomposition", data=form)
        assert generated.status_code == 303, generated.get_data(as_text=True)
        result_path = urlsplit(generated.location).path
        plan_id = result_path.rsplit("/", 1)[-1]
        plan = core_client.get(f"/api/plan/{plan_id}").get_json()["plan"]
        source = plan["task_decomposition"]["source"]["context"]
        traceability = source["traceability"]
        traced_nodes = [node for node in plan["nodes"] if node["design_ids"]]
        assert traced_nodes, "设计交接应保留可追溯到设计的任务"
        for node in plan["nodes"]:
            expected = {
                design_id for req_id in node["requirement_ids"]
                for design_id in traceability.get(req_id, [])
            }
            assert set(node["design_ids"]) == expected, node["id"]
        document = core_client.get(f"/api/plan/{plan_id}/document").get_json()["document"]["markdown"]
        assert f"来源设计：SDD-{handoff['design_version']:03d}" in document
        for node in traced_nodes:
            assert f"设计追溯：{'、'.join(node['design_ids'])}" in document

        http_settings = replace(load_settings(), execution_backend="http", execution_endpoint="http://unused.invalid")
        with patch("backend.features.task_execution.api.load_settings", return_value=http_settings), patch("backend.features.task_execution.api.configure_execution_manager") as configure:
            blocked = core_client.post(f"/api/plan/{plan_id}/execution/start", json={})
            assert blocked.status_code == 400
            page = core_client.get(result_path)
            assert page.status_code == 200
            assert '<div id="root"></div>' in page.get_data(as_text=True)
            context = core_client.get(
                f"/api/plan/{plan_id}/execution-context"
            ).get_json()
            assert "演示或 Mock 预览计划" in context["execution_block"]["error"]
            configure.assert_not_called()
        replay = core_client.post("/tools/planner/decomposition", data=form)
        assert replay.location == generated.location

    def test_waiting_node_exposes_gate_without_handoff(self, core_client):
        """未完成的流程不应给出 handoff，但应给出待处理的 gate。"""
        harness = Harness(core_client)
        data = harness.settle()
        assert data["state"]["stage"] == "WAITING_FOR_USER"
        assert data["handoff"] is None
        assert data["gate"] and data["gate"]["kind"] == "idea"
        assert data["can_resume"] is False
