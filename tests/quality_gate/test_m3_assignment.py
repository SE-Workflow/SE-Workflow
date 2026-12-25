"""M6 契约测试：任务分配与排期（真实实现 agent_orchestrator，经 engine/orchestrator_bridge）。

覆盖 HEFT 排期结果的正确性：指派完整性、依赖时序、关键路径、指标一致性与确定性，
以及对外编排接口。不再针对占位参考实现建立契约。
"""
import pytest

from backend.app.main import app
from backend.shared.engine import generate
from backend.shared.engine.orchestrator_bridge import (
    agent_catalog,
    ensure_schedule_snapshot,
    external_snapshot,
    orchestrate_from_plan,
)

REQUIREMENT = "校园二手交易平台：发布闲置、按校区搜索、站内私聊、线下自提"


@pytest.fixture(scope="module")
def plan():
    return ensure_schedule_snapshot(generate(REQUIREMENT, force_mock=True))


@pytest.fixture(scope="module")
def snapshot(plan):
    return external_snapshot(orchestrate_from_plan(plan))


@pytest.fixture(scope="module")
def assignments(snapshot):
    return snapshot["plan"]["assignments"]


class TestAssignmentContract:
    def test_every_task_assigned_exactly_once(self, plan, assignments):
        ids = [a["task_id"] for a in assignments]
        assert len(ids) == len(set(ids)) == len(plan["nodes"])
        assert set(ids) == {n["id"] for n in plan["nodes"]}

    def test_assigned_agents_exist_in_catalog(self, plan, assignments):
        catalog = set(agent_catalog(plan["nodes"]))
        assert {a["agent_id"] for a in assignments} <= catalog

    def test_time_window_is_wellformed(self, assignments):
        for a in assignments:
            assert a["finish"] > a["start"] >= 0
            assert a["duration"] > 0

    def test_dependencies_finish_before_dependents_start(self, plan, assignments):
        finish = {a["task_id"]: a["finish"] for a in assignments}
        start = {a["task_id"]: a["start"] for a in assignments}
        nodes = {n["id"]: n for n in plan["nodes"]}
        checked = 0
        for task_id, at in start.items():
            for dep in nodes[task_id].get("depends_on", []):
                if dep in finish:
                    assert finish[dep] <= at + 1e-6
                    checked += 1
        assert checked >= len(plan["nodes"]) // 2, "依赖校验样本过少，用例可能已空转"

    def test_scores_are_reported(self, assignments):
        for a in assignments:
            assert a["score"]["agent_id"] == a["agent_id"]
            assert a["score"]["eft"] == a["finish"]

    def test_schedule_is_deterministic(self, plan):
        first = [(a["task_id"], a["agent_id"]) for a in
                 external_snapshot(orchestrate_from_plan(plan))["plan"]["assignments"]]
        second = [(a["task_id"], a["agent_id"]) for a in
                  external_snapshot(orchestrate_from_plan(plan))["plan"]["assignments"]]
        assert first == second


class TestOrchestrationResult:
    def test_critical_path_is_valid(self, plan, snapshot):
        ids = {n["id"] for n in plan["nodes"]}
        path = snapshot["critical_path"]
        assert path and set(path) <= ids

    def test_metrics_are_consistent(self, plan, snapshot):
        metrics = snapshot["metrics"]
        assert metrics["makespan"] > 0
        assert metrics["total_effort"] > 0
        assert metrics["critical_path_length"] > 0
        balance = metrics["load_balance"]
        assert 0 <= balance["cv"] <= 1
        assert 0 <= balance["gini"] <= 1
        assert balance["basis"]
        assert metrics["agent_stats"]

    def test_agent_stats_cover_assigned_agents(self, assignments, snapshot):
        stats = snapshot["metrics"]["agent_stats"]
        assert set(stats) >= {a["agent_id"] for a in assignments}

    def test_effort_normalisation_is_reported(self, plan, snapshot):
        """超边界工作量必须在编排前统一并留痕，不能静默改数。"""
        assert snapshot["warnings"], "工作量归一化应至少产生一条警告"
        assert any("人天" in w for w in snapshot["warnings"])
        assert all(a["duration"] <= 15 for a in snapshot["plan"]["assignments"])


class TestOrchestrationApi:
    def test_endpoint_returns_snapshot(self):
        client = app.test_client()
        plan_id = client.post("/api/analyze",
                              json={"requirement": REQUIREMENT, "mock": True}).get_json()["plan_id"]
        response = client.get(f"/api/plan/{plan_id}/orchestration")
        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert set(body) >= {"version", "mode", "metrics", "critical_path", "plan"}

    def test_unknown_plan_is_404(self):
        assert app.test_client().get("/api/plan/" + "0" * 32 + "/orchestration").status_code == 404
