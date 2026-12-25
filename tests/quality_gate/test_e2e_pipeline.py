"""M6 端到端质量门禁：M1 冻结需求规格 → V5 任务分解与编排 → 结构校验。

模拟真实交付链路：需求平台审批冻结 SRS，把 SRS 文档原文作为任务分解板块的输入，
校验生成的工作流图满足有向无环、阶段覆盖、关键路径与统计一致性。
"""
import io
import json
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

import backend.features.design_spec.api as platform_a
from backend.app.main import app
from backend.shared.engine import PipelineError, build_view, generate, validate_saved_plan
from backend.shared.config import MAX_TASKS, MIN_TASKS

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def pipeline():
    """跑通一次 M1 Mock 全流程并审批冻结，返回 (client, run_id, spec_json, spec_md)。"""
    data_root = REPO_ROOT / "data"
    data_root.mkdir(exist_ok=True)
    old = platform_a.DATA_ROOT
    with tempfile.TemporaryDirectory(dir=data_root, prefix="m6-e2e-") as directory:
        platform_a.DATA_ROOT = Path(directory)
        client = app.test_client()
        run_id = _create(client)
        for action in ("approve-proposal", "approve-proposal", "approve-review", "approve", "approve-design"):
            data = _wait(client, run_id)
            assert action in data["actions"], data["state"].get("error")
            approved = client.post(f"/api/requirements/runs/{run_id}/respond",
                                   json=data["gate"] | {"action": action, "actor": "端到端测试", "note": "确认版本"})
            assert approved.status_code == 200, approved.get_json()
        assert _wait(client, run_id)["handoff"]["design_version"] == 1
        spec = client.get(f"/api/requirements/runs/{run_id}/spec.json").get_json()
        spec_md = client.get(f"/api/requirements/runs/{run_id}/spec.md").get_data(as_text=True)
        yield client, run_id, spec, spec_md
        platform_a.DATA_ROOT = old


def _create(client):
    idea = (platform_a.MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
    response = client.post("/api/requirements/runs", json={"idea": idea, "mode": "mock"})
    assert response.status_code == 202
    return response.get_json()["run_id"]


def _wait(client, run_id, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/api/requirements/runs/{run_id}").get_json()
        if not data["busy"]:
            return data
        time.sleep(0.1)
    pytest.fail("M1 Mock 流程未在时限内到达人工节点")


def _topological_ok(nodes, edges):
    ids = {n["id"] for n in nodes}
    incoming = {i: set() for i in ids}
    outgoing = {i: set() for i in ids}
    for e in edges:
        if e["from"] not in ids or e["to"] not in ids:
            return False
        incoming[e["to"]].add(e["from"])
        outgoing[e["from"]].add(e["to"])
    queue = [i for i, s in incoming.items() if not s]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for nxt in outgoing[node]:
            incoming[nxt].discard(node)
            if not incoming[nxt]:
                queue.append(nxt)
    return seen == len(ids)


class TestSrsToPlan:
    def test_frozen_srs_markdown_is_valid_decomposition_input(self, pipeline):
        _, _, spec, spec_md = pipeline
        assert spec["status"] == "frozen"
        assert "FR-001" in spec_md
        assert len(spec_md.strip()) <= 20000, "SRS 原文必须能直接喂给任务分解（平台输入上限 20000 字）"

    def test_generate_plan_from_srs_structure_gates(self, pipeline):
        _, _, _, spec_md = pipeline
        plan = generate(spec_md, force_mock=True)
        assert plan["requirement"]["raw"] == spec_md.strip()
        nodes, edges, stages = plan["nodes"], plan["edges"], plan["stages"]
        assert MIN_TASKS <= len(nodes) <= MAX_TASKS
        assert _topological_ok(nodes, edges)
        stage_members = [nid for s in stages for nid in s["node_ids"]]
        assert len(stage_members) == len(set(stage_members)) == len(nodes)
        critical = set(plan["critical_path"])
        assert critical and critical <= {n["id"] for n in nodes}
        assert plan["stats"]["nodes"] == len(nodes)
        assert plan["stats"]["edges"] == len(edges)

    def test_plan_roundtrips_through_save_validation(self, pipeline):
        _, _, _, spec_md = pipeline
        plan = generate(spec_md, force_mock=True)
        saved = validate_saved_plan(plan)
        assert saved["nodes"] and saved["stats"]["nodes"] == len(plan["nodes"])
        view = build_view(saved)
        assert isinstance(view, dict) and view

    def test_every_task_has_agent_priority_and_effort(self, pipeline):
        _, _, _, spec_md = pipeline
        plan = generate(spec_md, force_mock=True)
        for node in plan["nodes"]:
            assert node["agent"] and node["priority"] in {"P0", "P1", "P2"}
            assert node["effort"] > 0
            assert node["earliest_finish"] >= node["earliest_start"]


class TestPlanApiHandoff:
    def test_analyze_plan_save_cycle(self, pipeline):
        _, _, _, spec_md = pipeline
        created = app.test_client().post("/api/analyze", json={"requirement": spec_md, "mock": True})
        assert created.status_code == 200, created.get_json()
        body = created.get_json()
        plan_id, plan = body["plan_id"], body["plan"]
        fetched = app.test_client().get(f"/api/plan/{plan_id}").get_json()
        assert fetched["plan"] == plan
        saved = app.test_client().put(f"/api/plan/{plan_id}", json={"plan": plan})
        assert saved.status_code == 200, saved.get_json()
        result = saved.get_json()
        assert result["ok"] is True
        assert result["stats"]["nodes"] == len(plan["nodes"])
        assert result["view"]

    def test_save_repairs_dangling_references(self, pipeline):
        _, _, _, spec_md = pipeline
        client = app.test_client()
        plan_id = client.post("/api/analyze", json={"requirement": spec_md, "mock": True}).get_json()["plan_id"]
        plan = client.get(f"/api/plan/{plan_id}").get_json()["plan"]
        victim = next(n for n in plan["nodes"] if n["depends_on"])
        plan["nodes"] = [n for n in plan["nodes"] if n["id"] != victim["id"]]
        response = client.put(f"/api/plan/{plan_id}", json={"plan": plan})
        assert response.status_code == 200, response.get_json()
        repaired = response.get_json()["plan"]
        ids = {n["id"] for n in repaired["nodes"]}
        assert victim["id"] not in ids
        assert all(e["from"] in ids and e["to"] in ids for e in repaired["edges"])
        assert all(victim["id"] not in n["depends_on"] for n in repaired["nodes"])
        assert _topological_ok(repaired["nodes"], repaired["edges"])

    def test_save_rejects_plan_without_nodes(self, pipeline):
        _, _, _, spec_md = pipeline
        client = app.test_client()
        plan_id = client.post("/api/analyze", json={"requirement": spec_md, "mock": True}).get_json()["plan_id"]
        plan = client.get(f"/api/plan/{plan_id}").get_json()["plan"]
        plan["nodes"] = []
        response = client.put(f"/api/plan/{plan_id}", json={"plan": plan})
        assert response.status_code == 400, response.get_json()

    def test_analyze_input_boundaries(self):
        client = app.test_client()
        assert client.post("/api/analyze", json={}).status_code == 400
        assert client.post("/api/analyze", json={"requirement": "   "}).status_code == 400
        assert client.post("/api/analyze", json={"requirement": "x" * 20001}).status_code == 400
        assert client.get("/api/plan/no-such-plan").status_code == 404

    def test_engine_rejects_blank_and_oversized(self):
        with pytest.raises(PipelineError):
            generate("  ", force_mock=True)
        with pytest.raises(PipelineError):
            generate("需求" * 20001, force_mock=True)


class TestTraceabilityGate:
    def test_spec_traceability_complete(self, pipeline):
        _, _, spec, _ = pipeline
        matrix = spec["traceability"]
        assert matrix["errors"] == []
        assert matrix["coverage"] == 1
        rows = {row["requirement_id"] for row in matrix["rows"]}
        assert rows == {r["requirement_id"] for r in spec["requirements"]}

    def test_exported_matrix_lists_every_requirement(self, pipeline):
        client, run_id, spec, _ = pipeline
        bundle = client.get(f"/api/requirements/runs/{run_id}/artifacts.zip")
        assert bundle.status_code == 200
        with zipfile.ZipFile(io.BytesIO(bundle.data)) as archive:
            trace = archive.read("TraceabilityMatrix.md").decode("utf-8")
            exported = json.loads(archive.read("RequirementsSpec.json"))
        assert exported["status"] == "frozen"
        for requirement in spec["requirements"]:
            assert requirement["requirement_id"] in trace


class TestPlatformPagesSmoke:
    @pytest.mark.parametrize("path", ["/", "/requirements", "/tools/planner", "/settings", "/api/health"])
    def test_pages_alive(self, path):
        response = app.test_client().get(path, follow_redirects=path == "/tools/planner")
        assert response.status_code == 200
        if path == "/api/health":
            assert response.get_json()["status"] == "ok"


class TestFullChain:
    """SRS → 分解 → 真实 HEFT 编排 → 任务文档 → 真实执行运行时，四层任务集必须一致。"""

    def _chain(self, spec_md):
        from backend.shared.engine.agent_document import generate_agent_document
        from backend.features.task_execution.engine.execution_runtime import ExecutionManager
        from backend.shared.engine.orchestrator_bridge import ensure_schedule_snapshot, external_snapshot, orchestrate_from_plan

        plan = ensure_schedule_snapshot(generate(spec_md, force_mock=True))
        snapshot = external_snapshot(orchestrate_from_plan(plan))
        document = generate_agent_document(plan)["markdown"]
        manager = ExecutionManager()
        manager.start("chain", plan)
        state: dict | None = None
        for _ in range(400):
            state = manager.step("chain")
            if state["status"] != "running":
                break
        assert state is not None
        return plan, snapshot, document, state

    def test_all_layers_agree_on_task_set(self, pipeline):
        _, _, _, spec_md = pipeline
        plan, snapshot, document, state = self._chain(spec_md)
        node_ids = {n["id"] for n in plan["nodes"]}
        assert {a["task_id"] for a in snapshot["plan"]["assignments"]} == node_ids
        assert set(state["tasks"]) == node_ids
        assert set(state["order"]) == node_ids
        for node_id in node_ids:
            assert node_id in document

    def test_chain_completes_without_failure(self, pipeline):
        _, _, _, spec_md = pipeline
        plan, _, _, state = self._chain(spec_md)
        assert state["status"] == "completed"
        assert state["summary"]["completed"] == len(plan["nodes"])
        assert state["summary"]["failed"] == state["summary"]["blocked"] == 0

    def test_schedule_and_execution_agree_on_agents(self, pipeline):
        _, _, _, spec_md = pipeline
        plan, snapshot, _, state = self._chain(spec_md)
        assigned = {a["task_id"]: a["agent_id"] for a in snapshot["plan"]["assignments"]}
        for task_id, agent_id in assigned.items():
            assert state["tasks"][task_id]["agent"] == agent_id

    def test_critical_path_is_executed_in_order(self, pipeline):
        _, _, _, spec_md = pipeline
        plan, snapshot, _, state = self._chain(spec_md)
        index = {t: i for i, t in enumerate(state["order"])}
        path = snapshot["critical_path"]
        positions = [index[t] for t in path if t in index]
        assert positions == sorted(positions)
