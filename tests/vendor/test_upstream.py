"""模块2（TaskPlan）上游对接测试。

覆盖上游对接层的完整职责：
- 解析与严格契约校验（标识符、枚举、引用完整性、编号唯一性）；
- 人时 → 人天的单位换算与可配置性；
- 中文执行角色 → 角色 key 的映射与标准 Agent 自动生成；
- 转换为 TaskSpec 时的信息无损（extra 留存原始人时）；
- 编排覆盖校验（每个上游任务都被分配、追溯链不断）；
- 高层入口 orchestrate_taskplan 的端到端行为。
"""

from __future__ import annotations

import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator import (
    OrchestrationCoverage,
    SchedulingPolicy,
    TaskPlan,
    UpstreamConfig,
    ValidationError,
    agents_from_taskplan,
    orchestrate_taskplan,
    parse_taskplan,
    tasks_from_taskplan,
    verify_orchestration_coverage,
)
from agent_orchestrator.models import Priority, TaskSpec


def _task(task_id, *, deps=None, role="后端开发", priority="P0", effort=8.0):
    return {
        "task_id": task_id,
        "module_id": "M-01",
        "work_package_id": "WP-01",
        "title": f"任务{task_id}",
        "description": "描述",
        "objective": "目标",
        "requirement_ids": ["FR-001"],
        "acceptance_ids": ["AC-FR-001-01"],
        "steps": ["步骤"],
        "inputs": ["输入"],
        "outputs": ["输出"],
        "deliverables": ["交付物"],
        "dependencies": list(deps or []),
        "owner_role": role,
        "priority": priority,
        "estimated_effort": effort,
        "completion_criteria": ["完成标准"],
        "acceptance_criteria": ["验收条件"],
        "risks": ["风险"],
        "status": "todo",
    }


def _valid_plan():
    """最小合法 TaskPlan：1 模块 / 1 工作包 / 2 任务（T02 依赖 T01）。"""
    return {
        "summary": "测试计划",
        "plan_id": "PLAN-1",
        "project_id": "P-1",
        "source_project_id": "SP-1",
        "plan_version": 1,
        "revision": 1,
        "status": "draft",
        "modules": [
            {
                "module_id": "M-01",
                "title": "模块一",
                "objective": "目标",
                "responsibilities": ["职责"],
                "deliverables": ["模块交付"],
            }
        ],
        "work_packages": [
            {
                "work_package_id": "WP-01",
                "module_id": "M-01",
                "title": "工作包一",
                "objective": "目标",
                "scope": ["范围"],
                "deliverables": ["工作包交付"],
            }
        ],
        "tasks": [_task("T01"), _task("T02", deps=["T01"], priority="P1", effort=16.0)],
        "assumptions": ["假设"],
        "risks": ["计划风险"],
    }


class ParseTaskPlanTest(unittest.TestCase):
    def test_parse_minimal_plan(self):
        plan = parse_taskplan(_valid_plan())
        self.assertIsInstance(plan, TaskPlan)
        self.assertEqual(len(plan.tasks), 2)
        self.assertEqual(len(plan.modules), 1)
        self.assertEqual(len(plan.work_packages), 1)
        self.assertEqual(plan.summary, "测试计划")
        self.assertEqual(plan.plan_version, 1)
        self.assertEqual(plan.tasks[1].dependencies, ["T01"])

    def test_parse_content_wrapper(self):
        wrapped = {"content": _valid_plan()}
        plan = parse_taskplan(wrapped)
        self.assertEqual(len(plan.tasks), 2)

    def test_non_dict_raises(self):
        with self.assertRaises(ValidationError):
            parse_taskplan(["not", "a", "dict"])
        with self.assertRaises(ValidationError):
            parse_taskplan("string")

    def test_roundtrip_to_dict(self):
        plan = parse_taskplan(_valid_plan())
        encoded = json.dumps(plan.to_dict(), ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(len(decoded["tasks"]), 2)
        self.assertEqual(decoded["tasks"][0]["task_id"], "T01")
        # 重新解析往返结果仍合法
        reparsed = parse_taskplan(decoded)
        self.assertEqual(len(reparsed.tasks), 2)

    def test_top_level_unknown_field_preserved(self):
        payload = _valid_plan()
        payload["future_meta"] = {"owner": "team-x"}
        plan = parse_taskplan(payload)
        self.assertEqual(plan.extra["future_meta"], {"owner": "team-x"})
        self.assertEqual(
            plan.to_dict()["extra"]["future_meta"], {"owner": "team-x"}
        )


class ContractValidationTest(unittest.TestCase):
    def _assert_error_contains(self, payload, fragment):
        with self.assertRaises(ValidationError) as ctx:
            parse_taskplan(payload)
        self.assertTrue(
            any(fragment in item for item in ctx.exception.errors),
            msg=f"错误信息未包含 {fragment!r}：{ctx.exception.errors}",
        )

    def test_missing_tasks(self):
        payload = _valid_plan()
        payload["tasks"] = []
        self._assert_error_contains(payload, "缺少可执行任务")

    def test_missing_modules(self):
        payload = _valid_plan()
        payload["modules"] = []
        self._assert_error_contains(payload, "缺少交付模块")

    def test_missing_work_packages(self):
        payload = _valid_plan()
        payload["work_packages"] = []
        self._assert_error_contains(payload, "缺少工作包")

    def test_duplicate_task_id(self):
        payload = _valid_plan()
        payload["tasks"][1]["task_id"] = "T01"
        self._assert_error_contains(payload, "任务编号存在重复")

    def test_illegal_identifier(self):
        payload = _valid_plan()
        payload["tasks"][0]["task_id"] = "bad id!!"
        self._assert_error_contains(payload, "任务编号非法")

    def test_illegal_priority(self):
        payload = _valid_plan()
        payload["tasks"][0]["priority"] = "P9"
        self._assert_error_contains(payload, "优先级非法")

    def test_illegal_status(self):
        payload = _valid_plan()
        payload["tasks"][0]["status"] = "unknown"
        self._assert_error_contains(payload, "状态非法")

    def test_negative_effort(self):
        payload = _valid_plan()
        payload["tasks"][0]["estimated_effort"] = -3
        self._assert_error_contains(payload, "人时估算不能为负")

    def test_dangling_module_reference(self):
        payload = _valid_plan()
        payload["tasks"][0]["module_id"] = "M-NOPE"
        self._assert_error_contains(payload, "引用了不存在的模块")

    def test_dangling_work_package_reference(self):
        payload = _valid_plan()
        payload["tasks"][0]["work_package_id"] = "WP-NOPE"
        self._assert_error_contains(payload, "引用了不存在的工作包")

    def test_work_package_wrong_module(self):
        payload = _valid_plan()
        payload["work_packages"][0]["module_id"] = "M-01"
        payload["tasks"][0]["module_id"] = "M-01"
        # 新增第二个模块并让任务归属错位
        payload["modules"].append(
            {"module_id": "M-02", "title": "模块二", "objective": "",
             "responsibilities": [], "deliverables": []}
        )
        payload["tasks"][0]["module_id"] = "M-02"
        self._assert_error_contains(payload, "不属于其声明模块")

    def test_unknown_owner_role(self):
        payload = _valid_plan()
        payload["tasks"][0]["owner_role"] = "不存在的角色"
        self._assert_error_contains(payload, "执行角色无法识别")

    def test_dangling_dependency(self):
        payload = _valid_plan()
        payload["tasks"][1]["dependencies"] = ["T99"]
        self._assert_error_contains(payload, "依赖了不存在的任务")

    def test_self_dependency(self):
        payload = _valid_plan()
        payload["tasks"][0]["dependencies"] = ["T01"]
        self._assert_error_contains(payload, "不能依赖自身")

    def test_lenient_mode_collects_issues(self):
        payload = _valid_plan()
        payload["tasks"][0]["owner_role"] = "不存在的角色"
        plan = parse_taskplan(payload, UpstreamConfig(strict=False))
        self.assertTrue(plan.issues)
        self.assertIn("执行角色无法识别", plan.issues[0])


class UnitConversionTest(unittest.TestCase):
    def test_default_hours_to_days(self):
        plan = parse_taskplan(_valid_plan())
        specs = tasks_from_taskplan(plan)
        # T01: 8 人时 -> 1 人天；T02: 16 人时 -> 2 人天
        self.assertEqual(specs[0].effort, 1.0)
        self.assertEqual(specs[1].effort, 2.0)

    def test_custom_hours_per_day(self):
        plan = parse_taskplan(_valid_plan())
        cfg = UpstreamConfig(hours_per_person_day=4.0)
        specs = tasks_from_taskplan(plan, cfg)
        self.assertEqual(specs[0].effort, 2.0)  # 8 / 4

    def test_disable_conversion_keeps_hours(self):
        plan = parse_taskplan(_valid_plan())
        cfg = UpstreamConfig(convert_hours_to_days=False)
        specs = tasks_from_taskplan(plan, cfg)
        self.assertEqual(specs[0].effort, 8.0)
        self.assertEqual(specs[0].extra["internal_unit"], "person-hour")

    def test_invalid_hours_per_day(self):
        with self.assertRaises(ValidationError):
            UpstreamConfig(hours_per_person_day=0)

    def test_original_hours_preserved_in_extra(self):
        plan = parse_taskplan(_valid_plan())
        specs = tasks_from_taskplan(plan)
        self.assertEqual(specs[0].extra["estimated_effort_hours"], 8.0)
        self.assertEqual(specs[0].extra["source_unit"], "person-hour")


class RoleMappingTest(unittest.TestCase):
    def test_all_twelve_roles_mapped(self):
        from agent_orchestrator.upstream import ROLE_TO_KEY
        self.assertEqual(len(ROLE_TO_KEY), 12)
        self.assertEqual(ROLE_TO_KEY["产品经理"], "pm")
        self.assertEqual(ROLE_TO_KEY["AI 工程"], "ai")

    def test_suggested_agent_on_spec(self):
        plan = parse_taskplan(_valid_plan())
        specs = tasks_from_taskplan(plan)
        self.assertEqual(specs[0].suggested_agent, "backend")

    def test_agents_from_taskplan(self):
        plan = parse_taskplan(_valid_plan())
        agents = agents_from_taskplan(plan)
        self.assertEqual(len(agents), 1)  # 仅用到 backend
        agent = agents[0]
        self.assertEqual(agent.id, "backend")
        self.assertEqual(agent.name, "后端开发")
        self.assertTrue(agent.skills)
        self.assertEqual(agent.capacity, 4)

    def test_agents_from_taskplan_carries_resource_capacity(self):
        payload = _valid_plan()
        payload["tasks"][0]["resources"] = {"cpu": 2.0, "gpu": 1.0}
        payload["tasks"][1]["resources"] = {"cpu": 3.0}
        agents = agents_from_taskplan(parse_taskplan(payload))
        agent = next(item for item in agents if item.id == "backend")
        self.assertEqual(agent.resource_capacity["cpu"], 3.0)
        self.assertEqual(agent.resource_capacity["gpu"], 1.0)


class TaskConversionTest(unittest.TestCase):
    def test_fields_mapped(self):
        plan = parse_taskplan(_valid_plan())
        spec = tasks_from_taskplan(plan)[0]
        self.assertIsInstance(spec, TaskSpec)
        self.assertEqual(spec.id, "T01")
        self.assertEqual(spec.name, "任务T01")
        self.assertEqual(spec.module_id, "M-01")
        self.assertEqual(spec.work_package_id, "WP-01")
        self.assertIsInstance(spec.priority, Priority)
        self.assertEqual(spec.priority, Priority.P0)
        self.assertEqual(spec.depends_on, [])
        self.assertEqual(spec.upstream_status, "todo")
        self.assertEqual(spec.requirement_ids, ["FR-001"])
        self.assertEqual(spec.acceptance_ids, ["AC-FR-001-01"])
        self.assertIn("验收条件", spec.acceptance)

    def test_extra_lossless(self):
        plan = parse_taskplan(_valid_plan())
        spec = tasks_from_taskplan(plan)[0]
        self.assertEqual(spec.extra["steps"], ["步骤"])
        self.assertEqual(spec.extra["inputs"], ["输入"])
        self.assertEqual(spec.extra["outputs"], ["输出"])
        self.assertEqual(spec.extra["deliverables"], ["交付物"])
        self.assertEqual(spec.extra["owner_role"], "后端开发")
        self.assertEqual(spec.extra["completion_criteria"], ["完成标准"])


class CoverageTest(unittest.TestCase):
    def test_coverage_passes_for_complete_plan(self):
        output = orchestrate_taskplan(_valid_plan())
        plan = parse_taskplan(_valid_plan())
        coverage = verify_orchestration_coverage(output, plan)
        self.assertIsInstance(coverage, OrchestrationCoverage)
        self.assertTrue(coverage.passed)
        self.assertEqual(coverage.upstream_task_count, 2)
        self.assertEqual(coverage.assigned_task_count, 2)
        self.assertEqual(coverage.requirement_refs_carried, 1)
        self.assertEqual(coverage.acceptance_refs_carried, 1)
        self.assertEqual(coverage.issues, [])

    def test_coverage_detects_missing_assignment(self):
        output = orchestrate_taskplan(_valid_plan())
        plan = parse_taskplan(_valid_plan())
        # 删除 T02 的指派，模拟编排遗漏
        output.assignments = [
            a for a in output.assignments if a.task_id != "T02"
        ]
        coverage = verify_orchestration_coverage(output, plan)
        self.assertFalse(coverage.passed)
        self.assertIn("T02", coverage.missing_tasks)
        self.assertIn("T02", coverage.unassigned_tasks)

    def test_coverage_detects_unresolved_role(self):
        output = orchestrate_taskplan(_valid_plan())
        payload = _valid_plan()
        payload["tasks"][0]["owner_role"] = "未知角色"
        plan = parse_taskplan(payload, UpstreamConfig(strict=False))
        coverage = verify_orchestration_coverage(output, plan)
        self.assertIn("未知角色", coverage.unresolved_roles)


class OrchestrateTaskPlanTest(unittest.TestCase):
    def test_end_to_end_default_agents(self):
        output = orchestrate_taskplan(_valid_plan())
        self.assertEqual(len(output.assignments), 2)
        self.assertTrue(output.meta["orchestration_coverage"]["passed"])
        self.assertEqual(output.meta["upstream"]["plan_id"], "PLAN-1")
        self.assertEqual(output.meta["upstream"]["internal_effort_unit"], "person-day")

    def test_end_to_end_with_explicit_agents(self):
        plan = parse_taskplan(_valid_plan())
        agents = agents_from_taskplan(plan)
        output = orchestrate_taskplan(_valid_plan(), agents=agents)
        self.assertEqual(len(output.assignments), 2)

    def test_end_to_end_round_robin_policy(self):
        output = orchestrate_taskplan(
            _valid_plan(), policy=SchedulingPolicy.ROUND_ROBIN
        )
        self.assertEqual(len(output.assignments), 2)

    def test_output_json_serializable(self):
        output = orchestrate_taskplan(_valid_plan())
        encoded = json.dumps(output.to_dict(), ensure_ascii=False)
        self.assertTrue(encoded)


if __name__ == "__main__":
    unittest.main(verbosity=2)
