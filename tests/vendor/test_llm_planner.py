"""LLM 编排器测试：解析、容错重试与失败回退。"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.llm.planner import LLMOrchestrator
from agent_orchestrator.models import AgentProfile, Priority, TaskSpec


class FakePort:
    """可编程的假 LLM 端口。"""

    def __init__(self, responses: list):
        self.responses = responses
        self.calls = 0
        self.last_messages = None

    def complete(self, messages, **opts):
        self.last_messages = messages
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return response


def make_tasks():
    return [
        TaskSpec(id="T01", name="t1", priority=Priority.P0, effort=2),
        TaskSpec(id="T02", name="t2", priority=Priority.P1, effort=3),
    ]


def make_agents():
    return [AgentProfile(id="backend", name="Backend", skills=["backend"])]


VALID = json.dumps(
    {
        "summary": "先规划后并行",
        "edges": [{"from": "T01", "to": "T02", "kind": "dependency"}],
        "assignments": [
            {"task_id": "T01", "agent_id": "backend", "confidence": 0.9},
            {"task_id": "T02", "agent_id": "backend", "confidence": 0.8},
        ],
        "parallel_groups": [],
        "risks": [{"task_id": "T02", "risk": "潜在瓶颈"}],
    },
    ensure_ascii=False,
)


class LLMPlannerTest(unittest.TestCase):
    def test_valid_output(self):
        port = FakePort([VALID])
        hints = LLMOrchestrator(port).plan("req", make_tasks(), make_agents())
        self.assertEqual(hints.summary, "先规划后并行")
        self.assertEqual(hints.preferred_agents, {"T01": "backend", "T02": "backend"})
        self.assertEqual(len(hints.edges), 1)
        self.assertEqual(hints.risks[0]["risk"], "潜在瓶颈")
        self.assertEqual(hints.attempts, 1)

    def test_fenced_output(self):
        port = FakePort([f"```json\n{VALID}\n```"])
        hints = LLMOrchestrator(port).plan("req", make_tasks(), make_agents())
        self.assertEqual(hints.attempts, 1)
        self.assertIn("T01", hints.preferred_agents)

    def test_retry_after_bad_json(self):
        port = FakePort(["这不是JSON", VALID])
        hints = LLMOrchestrator(port, max_attempts=2).plan(
            "req", make_tasks(), make_agents()
        )
        self.assertEqual(port.calls, 2)
        self.assertEqual(hints.attempts, 2)
        self.assertTrue(hints.preferred_agents)

    def test_persistent_failure_returns_empty(self):
        port = FakePort(["坏输出1", "坏输出2", "坏输出3"])
        hints = LLMOrchestrator(port, max_attempts=3).plan(
            "req", make_tasks(), make_agents()
        )
        self.assertEqual(hints.preferred_agents, {})
        self.assertEqual(hints.edges, [])

    def test_messages_include_catalog(self):
        port = FakePort([VALID])
        LLMOrchestrator(port).plan("req", make_tasks(), make_agents())
        joined = json.dumps(port.last_messages, ensure_ascii=False)
        self.assertIn("backend", joined)


if __name__ == "__main__":
    unittest.main()
