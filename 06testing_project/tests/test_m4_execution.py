"""M6 契约测试：M4 执行阶段与执行可视化参考实现。"""
import pytest

from engine import generate
import assign
import executor


@pytest.fixture(scope="module")
def plan():
    return generate("课程管理系统：学生选课、成绩录入、教师发布作业", force_mock=True)


@pytest.fixture(scope="module")
def assignment(plan):
    return assign.assign(plan)


def _transitive(plan, start, direction):
    nodes = {n["id"]: n for n in plan["nodes"]}
    seen, stack = set(), [start]
    while stack:
        current = stack.pop()
        if direction == "down":
            successors = [n["id"] for n in nodes.values() if current in n.get("depends_on", [])]
        else:
            successors = [d for d in nodes[current].get("depends_on", []) if d in nodes]
        for nxt in successors:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def test_default_run_succeeds_every_task(plan, assignment):
    result = executor.run(plan, assignment)
    assert result["counts"]["succeeded"] == len(plan["nodes"])
    assert result["counts"]["failed"] == result["counts"]["skipped"] == 0
    assert len(result["order"]) == len(plan["nodes"])


def test_execution_order_respects_dependencies(plan, assignment):
    result = executor.run(plan, assignment)
    index = {t["task_id"]: t["start_index"] for t in result["tasks"] if t["status"] == "succeeded"}
    nodes = {n["id"]: n for n in plan["nodes"]}
    for task_id, at in index.items():
        for dep in nodes[task_id].get("depends_on", []):
            if dep in index:
                assert index[dep] < at


def test_run_is_deterministic(plan, assignment):
    first = executor.run(plan, assignment)
    second = executor.run(plan, assignment)
    assert first["order"] == second["order"]
    assert first["tasks"] == second["tasks"]


def test_failure_skips_only_downstream(plan, assignment):
    victim = next(n["id"] for n in plan["nodes"]
                  if any(m["id"] in n.get("depends_on", []) for m in plan["nodes"])
                  and any(n["id"] in m.get("depends_on", []) for m in plan["nodes"]))
    downstream = _transitive(plan, victim, "down")
    upstream = _transitive(plan, victim, "up")

    def runner(task, agent):
        if task["task_id"] == victim:
            return {"status": "failed", "duration": 1.0, "error": "注入故障"}
        return executor.default_runner(task, agent)

    result = executor.run(plan, assignment, runner=runner)
    status = {t["task_id"]: t["status"] for t in result["tasks"]}
    assert status[victim] == "failed"
    assert all(status[t] == "skipped" for t in downstream)
    assert all(status[t] == "succeeded" for t in upstream)
    assert result["counts"]["failed"] == 1


def test_blocked_tasks_record_dependency(plan, assignment):
    root = next(n["id"] for n in plan["nodes"] if not n.get("depends_on"))
    child = next(n["id"] for n in plan["nodes"] if root in n.get("depends_on", []))

    def runner(task, agent):
        if task["task_id"] == root:
            return {"status": "failed", "duration": 1.0}
        return executor.default_runner(task, agent)

    result = executor.run(plan, assignment, runner=runner)
    blocked = next(t for t in result["tasks"] if t["task_id"] == child)
    assert blocked["status"] == "skipped"
    assert root in blocked["blocked_by"]


def test_timeline_covers_succeeded_tasks_sorted(plan, assignment):
    result = executor.run(plan, assignment)
    timeline = executor.build_timeline(result)
    succeeded = {t["task_id"] for t in result["tasks"] if t["status"] == "succeeded"}
    bars = {b["task_id"] for row in timeline["rows"] for b in row["bars"]}
    assert bars == succeeded
    for row in timeline["rows"]:
        starts = [b["start"] for b in row["bars"]]
        assert starts == sorted(starts)
