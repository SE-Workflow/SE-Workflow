"""适配器测试：输入转换、LLM 适配与同构输出。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.adapters import (
    LLMClientAdapter,
    agents_from_catalog,
    tasks_from_decomposition,
    to_legacy_orchestration,
)
from agent_orchestrator.models import Priority
from agent_orchestrator.service import OrchestrationService


class InputAdapterTest(unittest.TestCase):
    def test_full_decomposition(self):
        tasks = tasks_from_decomposition(
            {"tasks": [{"id": "T01", "name": "a"}, {"id": "T02", "name": "b"}]}
        )
        self.assertEqual([t.id for t in tasks], ["T01", "T02"])

    def test_bare_list_and_single(self):
        self.assertEqual(len(tasks_from_decomposition([{"id": "T01"}])), 1)
        self.assertEqual(len(tasks_from_decomposition({"id": "T01"})), 1)

    def test_priority_coerced(self):
        tasks = tasks_from_decomposition([{"id": "T01", "priority": "P0"}])
        self.assertEqual(tasks[0].priority, Priority.P0)

    def test_duplicate_id_rejected(self):
        with self.assertRaises(ValueError):
            tasks_from_decomposition(
                [{"id": "T01"}, {"id": "T01"}]
            )


class AgentCatalogTest(unittest.TestCase):
    def test_default_skills_filled(self):
        agents = agents_from_catalog(
            {"backend": {"name": "Backend", "role": "后端"}}
        )
        self.assertIn("backend", agents[0].skills)
        self.assertEqual(agents[0].capacity, 4)

    def test_explicit_fields_kept(self):
        agents = agents_from_catalog(
            {"backend": {"name": "Backend", "capacity": 8, "efficiency": 2}}
        )
        self.assertEqual(agents[0].capacity, 8)
        self.assertEqual(agents[0].efficiency, 2)


class LLMClientAdapterTest(unittest.TestCase):
    def test_adapts_chat_result(self):
        class Result:
            content = "hello"

        class Client:
            def chat(self, messages, **opts):
                return Result()

        adapter = LLMClientAdapter(Client())
        self.assertEqual(adapter.complete([]), "hello")


class LegacyOutputTest(unittest.TestCase):
    def _build(self, tasks_payload, catalog=None):
        catalog = catalog or {"backend": {"name": "Backend", "role": "后端"}}
        tasks = tasks_from_decomposition({"tasks": tasks_payload})
        agents = agents_from_catalog(catalog)
        return OrchestrationService().orchestrate("req", tasks, agents)

    def test_legacy_shape(self):
        plan = self._build([
            {"id": "T01", "name": "a", "agent": "backend", "effort": 2},
            {"id": "T02", "name": "b", "agent": "backend", "effort": 3},
        ])
        legacy = to_legacy_orchestration(plan)
        # 核心契约保持超集：旧字段仍在，新增排期/关键链字段供引擎回填使用
        self.assertTrue(
            {"summary", "edges", "stages", "assignments", "parallel_groups", "warnings"}
            <= set(legacy.keys())
        )
        self.assertEqual(set(legacy["assignments"].keys()), {"T01", "T02"})
        self.assertEqual(legacy["assignments"]["T01"]["agent"], "backend")
        self.assertIn("nodes", legacy)
        self.assertIn("critical_path", legacy)
        self.assertIn("metrics", legacy)

    def test_edge_matches_native_contract(self):
        plan = self._build([
            {"id": "T01", "name": "a", "agent": "backend", "effort": 2},
            {"id": "T02", "name": "b", "agent": "backend", "effort": 3},
        ])
        edge = to_legacy_orchestration(plan)["edges"][0]
        # 原生约定：仅 from/to/kind/label，不含 critical
        self.assertEqual(set(edge.keys()), {"from", "to", "kind", "label"})
        self.assertEqual(edge["from"], "T01")
        self.assertEqual(edge["to"], "T02")

    def test_parallel_group_uses_node_ids(self):
        import json

        from agent_orchestrator.service import OrchestrationMode

        catalog = {
            "backend": {"name": "BE", "role": "be"},
            "frontend": {"name": "FE", "role": "fe"},
        }
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T01", "name": "a", "agent": "backend", "effort": 2},
            {"id": "T02", "name": "b", "agent": "frontend", "effort": 2},
        ]})
        agents = agents_from_catalog(catalog)

        class FakeLLM:
            def complete(self, messages, **opts):
                return json.dumps({
                    "summary": "两路并行",
                    "edges": [],
                    "assignments": [
                        {"task_id": "T01", "agent_id": "backend", "confidence": 0.9},
                        {"task_id": "T02", "agent_id": "frontend", "confidence": 0.9},
                    ],
                    "parallel_groups": [
                        {"name": "并行波次", "nodes": ["T01", "T02"]}
                    ],
                    "risks": [],
                })

        plan = OrchestrationService(llm_port=FakeLLM()).orchestrate(
            "req", tasks, agents, mode=OrchestrationMode.LLM_ASSISTED
        )
        groups = to_legacy_orchestration(plan)["parallel_groups"]
        self.assertTrue(groups)
        self.assertIn("node_ids", groups[0])
        self.assertNotIn("nodes", groups[0])


if __name__ == "__main__":
    unittest.main()
