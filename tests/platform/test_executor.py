"""真实执行器适配层测试。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.features.task_execution.engine.execution_runtime import ExecutionManager
from backend.features.task_execution.engine.task_executor import ExecutorError, HttpTaskExecutor, normalize_result


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


class _FakeExecutor:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0
        self.contexts = []

    def execute(self, task, context):
        self.calls += 1
        self.contexts.append(context)
        if self.error:
            raise self.error
        return self.result


def _plan():
    return {
        "requirement": {"raw": "测试需求"},
        "nodes": [
            {
                "id": "T01",
                "name": "测试任务",
                "description": "任务说明",
                "acceptance": "验收通过",
                "agent": "pm",
                "agent_name": "PM Agent",
                "priority": "P0",
            }
        ],
        "edges": [],
    }


class HttpExecutorTests(unittest.TestCase):
    def test_normalize_result(self) -> None:
        result = normalize_result(
            {
                "summary": "完成",
                "output": "交付物",
                "artifacts": ["out/T01.md"],
                "checks": [{"item": "验收 1", "passed": True}],
                "needs_human": False,
            }
        )
        self.assertEqual(result["summary"], "完成")
        self.assertTrue(result["checks"][0]["passed"])
        self.assertEqual(result["artifacts"], ["out/T01.md"])

    def test_http_executor_posts_task_and_normalizes(self) -> None:
        executor = HttpTaskExecutor(
            "http://agent.local/execute",
            api_key="secret-key",
            timeout=30,
        )
        captured = {}

        def fake_post(url, **kwargs):
            captured.update({"url": url, **kwargs})
            return _FakeResponse(
                payload={
                    "summary": "真实执行完成",
                    "output": "产物",
                    "artifacts": ["out/T01.md"],
                    "checks": [{"item": "验收 1", "passed": True}],
                }
            )

        with patch("backend.features.task_execution.engine.task_executor.requests.post", side_effect=fake_post):
            result = executor.execute(
                {"id": "T01", "name": "测试任务", "acceptance": "验收通过", "agent": "pm"},
                {"run_id": "r1", "plan_id": "p1", "requirement": "需求", "upstream_results": {}},
            )

        self.assertEqual(captured["url"], "http://agent.local/execute")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer secret-key")
        self.assertEqual(captured["json"]["task"]["id"], "T01")
        self.assertEqual(captured["json"]["context"]["upstream_results"], {})
        self.assertEqual(result["summary"], "真实执行完成")
        self.assertEqual(result["artifacts"], ["out/T01.md"])

    def test_http_executor_forwards_m5_context(self) -> None:
        executor = HttpTaskExecutor("http://agent.local/execute")
        captured = {}

        def fake_post(url, **kwargs):
            captured.update({"url": url, **kwargs})
            return _FakeResponse(payload={"summary": "ok", "checks": []})

        m5_context = {
            "task_inputs": ["设计规格"],
            "deliverables": ["接口代码"],
            "requirements": {"FR-001": {"title": "接口"}},
            "handoffs": [{"source_task_id": "T1"}],
        }
        with patch("backend.features.task_execution.engine.task_executor.requests.post", side_effect=fake_post):
            executor.execute(
                {"id": "T02", "name": "接口实现", "agent": "api-engineer", "m5": m5_context},
                {"run_id": "r1", "plan_id": "p1", "requirement": "需求", "upstream_results": {}},
            )

        self.assertEqual(captured["json"]["context"]["m5"], m5_context)
        self.assertNotIn("m5", captured["json"]["task"])

    def test_http_executor_reports_http_error(self) -> None:
        executor = HttpTaskExecutor("http://agent.local/execute")
        with patch(
            "backend.features.task_execution.engine.task_executor.requests.post",
            return_value=_FakeResponse(status_code=500, text="boom"),
        ):
            with self.assertRaises(ExecutorError) as context:
                executor.execute({"id": "T01"}, {})
        self.assertIn("500", str(context.exception))


class RealExecutionManagerTests(unittest.TestCase):
    def test_executor_success(self) -> None:
        executor = _FakeExecutor(
            result={
                "summary": "完成",
                "output": "产物",
                "artifacts": ["out/T01.md"],
                "checks": [{"item": "验收通过", "passed": True}],
                "error": "",
                "needs_human": False,
            }
        )
        manager = ExecutionManager(executor=executor)
        state = manager.start("p1", _plan())
        state = manager.step("p1")
        state = manager.step("p1")
        self.assertEqual(state["tasks"]["T01"]["status"], "completed")
        self.assertEqual(executor.calls, 1)
        self.assertEqual(executor.contexts[0]["run_id"], state["run_id"])

    def test_executor_failure_enters_human_after_three_calls(self) -> None:
        executor = _FakeExecutor(
            result={
                "summary": "未通过",
                "output": "",
                "checks": [{"item": "验收通过", "passed": False}],
                "error": "",
                "needs_human": False,
            }
        )
        manager = ExecutionManager(executor=executor)
        state = manager.start("p2", _plan())
        for _ in range(4):
            state = manager.step("p2")
            if state["status"] == "waiting_human":
                break
        self.assertEqual(state["status"], "waiting_human")
        self.assertEqual(executor.calls, 3)
        self.assertEqual(state["human"]["attempts"], 3)


if __name__ == "__main__":
    unittest.main()
