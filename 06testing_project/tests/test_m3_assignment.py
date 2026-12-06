"""M6 契约测试：M3 任务分配算法参考实现。"""
import pytest

from engine import generate
import assign


@pytest.fixture(scope="module")
def plan():
    return generate("课程管理系统：学生选课、成绩录入、教师发布作业", force_mock=True)


@pytest.fixture(scope="module")
def result(plan):
    return assign.assign(plan)


def test_every_task_assigned_exactly_once(plan, result):
    ids = [a["task_id"] for a in result["assignments"]]
    assert len(ids) == len(set(ids)) == len(plan["nodes"])
    assert set(ids) == {n["id"] for n in plan["nodes"]}


def test_waves_respect_dependencies(plan, result):
    wave = {a["task_id"]: a["wave"] for a in result["assignments"]}
    nodes = {n["id"]: n for n in plan["nodes"]}
    for task_id, level in wave.items():
        assert level >= 1
        for dep in nodes[task_id].get("depends_on", []):
            if dep in wave:
                assert wave[dep] < level


def test_assigned_agents_belong_to_catalog(result):
    catalog = {p["agent"] for p in result["per_agent"]}
    assert all(a["agent"] in catalog for a in result["assignments"])


def test_assignment_is_deterministic(plan):
    first = assign.assign(plan)
    second = assign.assign(plan)
    assert first["assignments"] == second["assignments"]
    assert first["per_agent"] == second["per_agent"]


def test_metrics_within_contract(result):
    assert 0 < result["balance"] <= 1
    assert result["role_match_rate"] >= 0.5
    assert result["makespan"] > 0
    assert result["waves"] >= 1
    assert round(sum(p["effort"] for p in result["per_agent"]), 2) == result["total_effort"]


def test_cycle_is_rejected():
    cyclic = {"nodes": [
        {"id": "A", "depends_on": ["B"], "effort": 1, "priority": "P0", "agent": "pm"},
        {"id": "B", "depends_on": ["A"], "effort": 1, "priority": "P0", "agent": "qa"},
    ], "agents": [{"id": "pm"}, {"id": "qa"}]}
    with pytest.raises(ValueError):
        assign.assign(cyclic)
