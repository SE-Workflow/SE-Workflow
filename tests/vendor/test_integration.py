"""端到端集成测试：两种模式、JSON 往返、并行压缩与降级鲁棒性。"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator import (
    OrchestrationService,
    SchedulingPolicy,
    agents_from_catalog,
    tasks_from_decomposition,
    to_legacy_orchestration,
)
from agent_orchestrator.service import OrchestrationMode


CATALOG = {
    "backend": {"name": "Backend", "role": "后端", "color": "#10b981", "icon": "B"},
    "frontend": {"name": "Frontend", "role": "前端", "color": "#3b82f6", "icon": "F"},
    "qa": {"name": "QA", "role": "测试", "color": "#ef4444", "icon": "Q"},
}


def build_service(tasks_payload, port=None):
    tasks = tasks_from_decomposition({"tasks": tasks_payload})
    agents = agents_from_catalog(CATALOG)
    service = OrchestrationService(llm_port=port)
    return service, tasks, agents


class FakePort:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, messages, **opts):
        return self.payload


class AlgorithmicModeTest(unittest.TestCase):
    def test_runs_without_llm(self):
        payload = [
            {"id": "T01", "name": "接口", "module": "后端", "effort": 4, "agent": "backend"},
            {"id": "T02", "name": "页面", "module": "前端", "effort": 3, "agent": "frontend"},
            {"id": "T03", "name": "测试", "module": "质量", "effort": 2, "agent": "qa"},
        ]
        service, tasks, agents = build_service(payload)
        plan = service.orchestrate("需求", tasks, agents)
        self.assertEqual(plan.meta["mode"], OrchestrationMode.ALGORITHMIC.value)
        self.assertEqual(len(plan.assignments), 3)
        # 保守串行：总工作量 9，两次跨 Agent 交接各加 0.5 通信，工期 10
        self.assertEqual(plan.metrics["makespan"], 10)


class LLMAssistedModeTest(unittest.TestCase):
    def test_parallel_plan_compresses_makespan(self):
        tasks_payload = [
            {"id": "T01", "name": "接口", "module": "后端", "effort": 4, "agent": "backend"},
            {"id": "T02", "name": "页面", "module": "前端", "effort": 4, "agent": "frontend"},
            {"id": "T03", "name": "测试", "module": "质量", "effort": 2, "agent": "qa"},
        ]
        llm_output = json.dumps(
            {
                "summary": "前后端并行，测试收口",
                "edges": [
                    {"from": "T01", "to": "T03"},
                    {"from": "T02", "to": "T03"},
                ],
                "assignments": [
                    {"task_id": "T01", "agent_id": "backend", "confidence": 0.95},
                    {"task_id": "T02", "agent_id": "frontend", "confidence": 0.95},
                    {"task_id": "T03", "agent_id": "qa", "confidence": 0.9},
                ],
                "parallel_groups": [
                    {"name": "研发并行", "nodes": ["T01", "T02"]}
                ],
                "risks": [],
            },
            ensure_ascii=False,
        )
        port = FakePort(llm_output)
        service, tasks, agents = build_service(tasks_payload, port)
        plan = service.orchestrate(
            "需求", tasks, agents, mode=OrchestrationMode.LLM_ASSISTED
        )
        # 并行执行 4+2=6，收口跨 Agent 通信加 0.5，工期 6.5（仍远小于串行）
        self.assertEqual(plan.metrics["makespan"], 6.5)
        self.assertEqual(plan.assignments[0].agent_id, "backend")
        self.assertTrue(any("研发并行" in g.name for g in plan.parallel_groups))

    def test_bad_llm_falls_back_gracefully(self):
        tasks_payload = [
            {"id": "T01", "name": "接口", "module": "后端", "effort": 4, "agent": "backend"},
            {"id": "T02", "name": "测试", "module": "质量", "effort": 2, "agent": "qa"},
        ]
        port = FakePort("无法解析的内容")
        service, tasks, agents = build_service(tasks_payload, port)
        plan = service.orchestrate("需求", tasks, agents)
        self.assertEqual(len(plan.assignments), 2)
        self.assertTrue(plan.warnings)


class JsonRoundTripTest(unittest.TestCase):
    def test_plan_is_json_serializable(self):
        payload = [
            {"id": "T01", "name": "接口", "module": "后端", "effort": 4, "agent": "backend"},
        ]
        service, tasks, agents = build_service(payload)
        plan = service.orchestrate("需求", tasks, agents)
        encoded = json.dumps(plan.to_dict(), ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["metrics"]["makespan"], 4)

    def test_legacy_output_round_trip(self):
        payload = [
            {"id": "T01", "name": "接口", "module": "后端", "effort": 4, "agent": "backend"},
            {"id": "T02", "name": "测试", "module": "质量", "effort": 2, "agent": "qa"},
        ]
        service, tasks, agents = build_service(payload)
        plan = service.orchestrate("需求", tasks, agents)
        legacy = to_legacy_orchestration(plan)
        re_encoded = json.dumps(legacy, ensure_ascii=False)
        self.assertTrue(json.loads(re_encoded))


class TimelineConsistencyTest(unittest.TestCase):
    def test_no_overlap_beyond_capacity(self):
        payload = [
            {"id": f"T{i:02d}", "name": f"t{i}", "module": "后端",
             "effort": 2, "agent": "backend"}
            for i in range(1, 6)
        ]
        service, tasks, agents = build_service(payload)
        plan = service.orchestrate("需求", tasks, agents)
        entries = plan.to_dict()["timeline"]["backend"]
        # capacity 默认 4，单 Agent 串行兜底时区间互不重叠
        for earlier, later in zip(entries, entries[1:]):
            self.assertLessEqual(earlier["finish"], later["start"])


if __name__ == "__main__":
    unittest.main()
