"""M6 契约测试：任务执行与人工干预（真实实现 task_execution/engine 下的执行运行时与执行器）。

覆盖推进语义、依赖时序、失败传播、冲突人工干预，以及外部执行服务返回值的归一化契约。
不再针对占位参考实现建立契约。
"""
import pytest

from backend.shared.engine import generate
from backend.features.task_execution.engine.execution_runtime import ExecutionManager
from backend.shared.engine.orchestrator_bridge import ensure_schedule_snapshot
from backend.features.task_execution.engine.task_executor import ExecutorError, normalize_result

REQUIREMENT = "校园二手交易平台：发布闲置、按校区搜索、站内私聊、线下自提"


@pytest.fixture(scope="module")
def plan():
    return ensure_schedule_snapshot(generate(REQUIREMENT, force_mock=True))


def _run(manager, plan, plan_id="p", **kwargs):
    state = manager.start(plan_id, plan, **kwargs)
    for _ in range(400):
        state = manager.step(plan_id)
        if state["status"] != "running" or state.get("human"):
            break
    return state


def _advance_past_human(manager, plan_id, option):
    state = manager.decide(plan_id, option)
    for _ in range(400):
        state = manager.step(plan_id)
        if state["status"] != "running" or state.get("human"):
            break
    return state


class TestDefaultRun:
    def test_all_tasks_reach_terminal_state(self, plan):
        state = _run(ExecutionManager(), plan)
        assert state["status"] == "completed"
        assert state["execution_backend"] == "simulated"
        assert all(not task["result"]["artifacts"] and not task["result"]["output"] for task in state["tasks"].values())
        assert len(state["tasks"]) == len(plan["nodes"])
        assert all(t["status"] in {"completed", "skipped", "failed", "blocked", "cancelled"}
                   for t in state["tasks"].values())

    def test_summary_matches_statuses(self, plan):
        state = _run(ExecutionManager(), plan)
        summary = state["summary"]
        assert summary["total"] == len(plan["nodes"])
        assert summary["completed"] + summary["skipped"] + summary["failed"] + summary["blocked"] == summary["total"]

    def test_order_respects_dependencies(self, plan):
        state = _run(ExecutionManager(), plan)
        index = {task_id: i for i, task_id in enumerate(state["order"])}
        nodes = {n["id"]: n for n in plan["nodes"]}
        checked = 0
        for task_id, at in index.items():
            for dep in nodes[task_id].get("depends_on", []):
                if dep in index:
                    assert index[dep] < at
                    checked += 1
        assert checked >= len(plan["nodes"]) // 2, "依赖顺序校验样本过少，用例可能已空转"

    def test_run_is_deterministic(self, plan):
        first = _run(ExecutionManager(), plan)
        second = _run(ExecutionManager(), plan)
        assert first["order"] == second["order"]

    def test_each_task_records_agent_and_attempts(self, plan):
        state = _run(ExecutionManager(), plan)
        for task in state["tasks"].values():
            assert task["agent"] and task["priority"]
            assert task["attempts"] >= 1
            assert task["started_at"] and task["finished_at"]


class TestFailurePropagation:
    def test_executor_error_escalates_to_human_then_blocks_downstream(self, plan):
        nodes = {n["id"]: n for n in plan["nodes"]}
        victim = next(n["id"] for n in plan["nodes"]
                      if nodes[n["id"]].get("depends_on")
                      and any(n["id"] in m.get("depends_on", []) for m in plan["nodes"]))

        def closure(start, direction):
            seen, stack = set(), [start]
            while stack:
                current = stack.pop()
                if direction == "down":
                    nxt = [n["id"] for n in plan["nodes"] if current in n.get("depends_on", [])]
                else:
                    nxt = [d for d in nodes[current].get("depends_on", []) if d in nodes]
                for item in nxt:
                    if item not in seen:
                        seen.add(item)
                        stack.append(item)
            return seen

        expected_down, expected_up = closure(victim, "down"), closure(victim, "up")

        class Failing:
            def execute(self, task, context):
                if task["id"] == victim:
                    return {"error": "注入故障"}
                return {"summary": "ok"}

        manager = ExecutionManager(executor=Failing())
        state = _run(manager, plan)
        assert state["status"] == "waiting_human", "执行服务报错应先重试并在耗尽后请求人工"
        assert state["human"]["task_id"] == victim
        assert state["human"]["attempts"] >= 3

        final = manager.decide("p", "abort")
        status = {tid: t["status"] for tid, t in final["tasks"].items()}
        assert final["status"] == "cancelled"
        assert status[victim] == "failed"
        assert all(status[t] == "completed" for t in expected_up)
        assert all(status[t] != "completed" for t in expected_down)

    def test_executor_can_request_human_directly(self, plan):
        class NeedsHuman:
            def execute(self, task, context):
                if task["id"] == plan["nodes"][0]["id"]:
                    return {"needs_human": True, "error": "需要业务确认"}
                return {"summary": "ok"}

        state = _run(ExecutionManager(executor=NeedsHuman()), plan)
        assert state["status"] == "waiting_human"
        assert state["human"]["task_id"] == plan["nodes"][0]["id"]

    def test_failed_acceptance_check_is_treated_as_issue(self, plan):
        class BadChecks:
            def execute(self, task, context):
                if task["id"] == plan["nodes"][0]["id"]:
                    return {"artifacts": ["reports/check.txt"],
                            "checks": [{"item": "验收项", "passed": False, "error": "预期不符"}]}
                return {"summary": "ok"}

        state = _run(ExecutionManager(executor=BadChecks()), plan)
        assert state["status"] == "waiting_human"
        assert state["execution_backend"] == "http"
        result = state["tasks"][state["human"]["task_id"]]["result"]
        assert result["artifacts"] == ["reports/check.txt"]
        assert result["checks"][0]["error"] == "预期不符"

    def test_each_run_keeps_its_execution_backend(self, plan):
        class External:
            def execute(self, task, context):
                return {"summary": "HTTP result"}

        manager = ExecutionManager()
        manager.start("demo", plan)
        manager.set_executor(External())
        real = _run(manager, plan, plan_id="real")
        assert real["execution_backend"] == "http"
        assert all(task["result"]["summary"] == "HTTP result" for task in real["tasks"].values())
        manager.step("demo")
        demo = manager.step("demo")
        assert demo["execution_backend"] == "simulated"
        assert "模拟执行完成" in demo["tasks"][demo["order"][0]]["result"]["summary"]

    def test_executor_receives_upstream_results(self, plan):
        seen: dict[str, dict] = {}

        class Recording:
            def execute(self, task, context):
                seen[task["id"]] = dict(context.get("upstream_results") or {})
                return {"summary": "ok"}

        _run(ExecutionManager(executor=Recording()), plan)
        nodes = {n["id"]: n for n in plan["nodes"]}
        checked = 0
        for task_id, upstream in seen.items():
            for dep in nodes[task_id].get("depends_on", []):
                if dep in seen:
                    assert dep in upstream, f"{task_id} 未收到上游 {dep} 的结果"
                    checked += 1
        assert checked >= len(plan["nodes"]) // 2, "上游传递校验样本过少，用例可能已空转"


class TestHumanIntervention:
    def test_conflict_escalates_after_repeated_adjustments(self, plan):
        state = _run(ExecutionManager(), plan, inject_conflict=True)
        assert state.get("human"), "冲突模拟未触发人工干预"
        assert state["human"]["attempts"] == 3
        assert state["human"]["task_name"]
        options = {o["id"] for o in state["human"]["options"]}
        assert options == {"retry", "skip", "abort"}

    def test_retry_escalates_again_when_problem_persists(self, plan):
        manager = ExecutionManager()
        state = _run(manager, plan, inject_conflict=True)
        victim = state["human"]["task_id"]
        state = _advance_past_human(manager, "p", "retry")
        assert state["status"] == "waiting_human"
        assert state["human"]["task_id"] == victim
        stored = manager.get("p")
        assert stored is not None
        assert stored["tasks"][victim]["attempts"] >= 1

    def test_skip_allows_run_to_finish(self, plan):
        manager = ExecutionManager()
        state = _run(manager, plan, inject_conflict=True)
        victim = state["human"]["task_id"]
        final = _advance_past_human(manager, "p", "skip")
        assert final["status"] == "completed"
        assert final["tasks"][victim]["status"] == "skipped"
        assert final["summary"]["skipped"] == 1

    def test_abort_terminates_run(self, plan):
        manager = ExecutionManager()
        state = _run(manager, plan, inject_conflict=True)
        victim = state["human"]["task_id"]
        final = manager.decide("p", "abort")
        assert final["status"] != "running"
        assert final["tasks"][victim]["status"] == "failed"

    def test_decision_without_pending_human_is_rejected(self, plan):
        manager = ExecutionManager()
        manager.start("p", plan)
        with pytest.raises(Exception):
            manager.decide("p", "retry")

    def test_stop_ends_session(self, plan):
        manager = ExecutionManager()
        manager.start("p", plan)
        manager.step("p")
        state = manager.stop("p")
        assert state["status"] != "running"


class TestExecutorResultContract:
    def test_non_object_response_is_rejected(self):
        with pytest.raises(ExecutorError):
            normalize_result(["not", "an", "object"])

    def test_defaults_are_applied(self):
        result = normalize_result({})
        assert result == {"summary": "", "output": "", "artifacts": [], "checks": [],
                          "error": "", "needs_human": False, "agent": "", "duration_ms": 0}

    def test_checks_accept_both_forms(self):
        result = normalize_result({"checks": ["验收项A", {"item": "验收项B", "passed": False},
                                              {"name": "验收项C", "passed": True}]})
        assert [c["item"] for c in result["checks"]] == ["验收项A", "验收项B", "验收项C"]
        assert [c["passed"] for c in result["checks"]] == [True, False, True]

    def test_artifacts_are_stringified(self):
        result = normalize_result({"artifacts": [1, "doc.md", None]})
        assert result["artifacts"] == ["1", "doc.md", "None"]

    def test_error_and_human_flags_are_coerced(self):
        result = normalize_result({"error": "失败原因", "needs_human": 1, "duration_ms": "120"})
        assert result["error"] == "失败原因"
        assert result["needs_human"] is True
        assert result["duration_ms"] == 120
