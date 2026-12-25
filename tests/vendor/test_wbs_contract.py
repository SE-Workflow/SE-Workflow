"""WBS 契约测试：完整字典字段映射、JSON 往返稳定性与显式依赖优先级。

覆盖本次增强的两条主线：
- ``TaskSpec`` 对齐 PMI WBS 字典：治理字段原样留存、未识别字段进 ``extra``，
  且多次 JSON 往返不丢信息、不嵌套；
- 依赖解析优先级：WBS 显式依赖 > LLM 建议 > 模块化兜底。
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.adapters import (
    agents_from_catalog,
    tasks_from_decomposition,
)
from agent_orchestrator.models import TaskSpec
from agent_orchestrator.reconciliation import explicit_dependency_edges
from agent_orchestrator.service import OrchestrationMode, OrchestrationService


CATALOG = {
    "backend": {"name": "Backend", "role": "后端"},
    "frontend": {"name": "Frontend", "role": "前端"},
}


# --------------------------------------------------------------------------
# 一、WBS 字典字段映射
# --------------------------------------------------------------------------
class WbsDictionaryMappingTest(unittest.TestCase):
    def test_full_dictionary_fields(self):
        raw = {
            "id": "T01",
            "name": "后端模块",
            "wbs_code": "1.2.3",
            "exclusions": "不含前端页面",
            "deliverable_format": "OpenAPI YAML",
            "deliverable_recipient": "架构组",
            "cost": 800,
            "charge_code": "CC-009",
            "management_owner": "张经理",
            "assumptions": "依赖已就绪",
            "constraints": "仅用标准库",
            "risks": "接口可能变更",
            "quality_requirements": "覆盖率≥80%",
            "revision": "v2",
        }
        task = TaskSpec.from_dict(raw)
        self.assertEqual(task.wbs_code, "1.2.3")
        self.assertEqual(task.exclusions, "不含前端页面")
        self.assertEqual(task.deliverable_format, "OpenAPI YAML")
        self.assertEqual(task.deliverable_recipient, "架构组")
        self.assertEqual(task.cost, 800.0)
        self.assertEqual(task.charge_code, "CC-009")
        self.assertEqual(task.management_owner, "张经理")
        self.assertEqual(task.assumptions, "依赖已就绪")
        self.assertEqual(task.constraints, "仅用标准库")
        self.assertEqual(task.risks, "接口可能变更")
        self.assertEqual(task.quality_requirements, "覆盖率≥80%")
        self.assertEqual(task.revision, "v2")

    def test_depends_on_aliases(self):
        for alias in ("depends_on", "dependencies", "prerequisites", "前置依赖"):
            task = TaskSpec.from_dict({"id": "T02", alias: ["T01"]})
            self.assertEqual(task.depends_on, ["T01"], msg=alias)

    def test_depends_on_string_split(self):
        task = TaskSpec.from_dict(
            {"id": "T03", "depends_on": "T01, T02、T00"}
        )
        self.assertEqual(task.depends_on, ["T01", "T02", "T00"])

    def test_unknown_fields_go_to_extra(self):
        task = TaskSpec.from_dict(
            {"id": "T01", "contract_no": "C-1", "custom_field": 42}
        )
        self.assertEqual(task.extra, {"contract_no": "C-1", "custom_field": 42})

    def test_cost_empty_is_none(self):
        self.assertIsNone(TaskSpec.from_dict({"id": "T01"}).cost)
        self.assertIsNone(TaskSpec.from_dict({"id": "T01", "cost": ""}).cost)
        self.assertEqual(TaskSpec.from_dict({"id": "T01", "cost": "12.5"}).cost, 12.5)

    def test_round_trip_is_stable(self):
        raw = {
            "id": "T01",
            "name": "x",
            "wbs_code": "1.1",
            "cost": 500,
            "risks": "r",
            "contract_no": "C-1",
            "custom_field": 42,
        }
        task = TaskSpec.from_dict(raw)
        # 连续两次往返，治理字段与 extra 均保持稳定、不嵌套
        for _ in range(2):
            task = TaskSpec.from_dict(task.to_dict())
        self.assertEqual(task.wbs_code, "1.1")
        self.assertEqual(task.cost, 500.0)
        self.assertEqual(task.extra, {"contract_no": "C-1", "custom_field": 42})


# --------------------------------------------------------------------------
# 二、显式依赖提取与优先级
# --------------------------------------------------------------------------
class ExplicitDependencyTest(unittest.TestCase):
    def test_extract_edges_and_diagnostics(self):
        tasks = [
            TaskSpec(id="T01", name="t1"),
            TaskSpec(id="T02", name="t2", depends_on=["T01", "T99", "T02"]),
        ]
        edges, warnings = explicit_dependency_edges(tasks, {"T01", "T02"})
        # 仅保留合法的 T01→T02；T99 悬空、T02 自环被过滤
        self.assertEqual(edges, [("T01", "T02")])
        self.assertTrue(any("T99" in w for w in warnings))
        self.assertTrue(any("自身" in w for w in warnings))

    def test_explicit_overrides_module_fallback(self):
        # T01/T03 同模块，T02 另一模块；仅显式声明 T03 依赖 T01
        payload = [
            {"id": "T01", "name": "a", "module": "模块A", "agent": "backend"},
            {"id": "T02", "name": "b", "module": "模块B", "agent": "frontend"},
            {"id": "T03", "name": "c", "module": "模块A",
             "agent": "backend", "depends_on": ["T01"]},
        ]
        tasks = tasks_from_decomposition({"tasks": payload})
        agents = agents_from_catalog(CATALOG)
        plan = OrchestrationService().orchestrate("req", tasks, agents)
        pairs = {(e.source, e.target) for e in plan.edges}
        # 显式边保留；模块兜底本会额外产生 T03→T02，显式模式下不应出现
        self.assertEqual(pairs, {("T01", "T03")})
        self.assertNotIn(("T03", "T02"), pairs)

    def test_conflicting_llm_edge_is_dropped(self):
        payload = [
            {"id": "T01", "name": "a", "module": "M", "agent": "backend"},
            {"id": "T02", "name": "b", "module": "M",
             "agent": "frontend", "depends_on": ["T01"]},
        ]
        tasks = tasks_from_decomposition({"tasks": payload})
        agents = agents_from_catalog(CATALOG)

        # LLM 给出反向边 T02→T01，与显式 T01→T02 成环
        llm_payload = json.dumps({
            "summary": "冲突建议",
            "edges": [{"from": "T02", "to": "T01"}],
            "assignments": [],
            "parallel_groups": [],
            "risks": [],
        }, ensure_ascii=False)

        class FakePort:
            def complete(self, messages, **opts):
                return llm_payload

        plan = OrchestrationService(llm_port=FakePort()).orchestrate(
            "req", tasks, agents, mode=OrchestrationMode.LLM_ASSISTED
        )
        pairs = {(e.source, e.target) for e in plan.edges}
        self.assertEqual(pairs, {("T01", "T02")})
        self.assertTrue(
            any("T02" in w and "T01" in w and "形成环" in w for w in plan.warnings)
        )

    def test_dangling_explicit_dependency_warns_end_to_end(self):
        payload = [
            {"id": "T01", "name": "a", "module": "M",
             "agent": "backend", "depends_on": ["T99"]},
        ]
        tasks = tasks_from_decomposition({"tasks": payload})
        agents = agents_from_catalog(CATALOG)
        plan = OrchestrationService().orchestrate("req", tasks, agents)
        self.assertTrue(any("T99" in w and "不存在" in w for w in plan.warnings))


if __name__ == "__main__":
    unittest.main()
