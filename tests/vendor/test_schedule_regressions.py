"""模块3 排期/可视化回归：资源原因、关键链、阶段并发与报告转义。"""

from __future__ import annotations

import unittest

from agent_orchestrator import (
    OrchestrationService,
    agents_from_catalog,
    render_plan_html,
    tasks_from_decomposition,
)
from agent_orchestrator.exceptions import OrchestratorError
from agent_orchestrator.timeline import AgentTimeline


class TimelineReasonTest(unittest.TestCase):
    def test_resource_error_names_dimension_and_numbers(self):
        timeline = AgentTimeline("be", capacity=1, resource_capacity={"cpu": 1.0})
        timeline.add("T1", 0, 2, resources={"cpu": 1.0})
        with self.assertRaises(OrchestratorError) as ctx:
            timeline.earliest_slot(0, 1, resources={"cpu": 2.0})
        message = str(ctx.exception)
        self.assertIn("cpu", message)
        self.assertIn("本次需求 2", message)
        self.assertIn("容量 1", message)


class ScheduleRegressionTest(unittest.TestCase):
    def _plan(self):
        tasks = tasks_from_decomposition(
            {
                "tasks": [
                    {"id": "A", "name": "甲", "agent": "be", "effort": 2, "resources": {"cpu": 1}},
                    {"id": "B", "name": "乙", "agent": "be", "effort": 3, "resources": {"cpu": 1}},
                    {"id": "C", "name": "丙", "agent": "be", "effort": 1, "depends_on": ["A"]},
                ]
            }
        )
        agents = agents_from_catalog(
            {
                "be": {
                    "name": "BE",
                    "role": "后端",
                    "capacity": 1,
                    "resource_capacity": {"cpu": 1},
                }
            }
        )
        return OrchestrationService().orchestrate("回归", tasks, agents)

    def test_critical_chain_length_equals_makespan(self):
        plan = self._plan()
        makespan = plan.metrics["makespan"]
        self.assertAlmostEqual(plan.metrics["critical_path_length"], makespan, places=2)
        self.assertEqual(plan.critical_path[-1], "C")
        self.assertGreaterEqual(len(plan.critical_links), 1)

    def test_stage_parallel_uses_actual_schedule(self):
        plan = self._plan()
        first = plan.stages[0]
        self.assertEqual(first.node_ids, ["A", "B"])
        self.assertEqual(first.peak, 1)
        self.assertFalse(first.parallel)
        self.assertGreaterEqual(first.waiting, 1)
        self.assertEqual(plan.metrics["parallelism"]["peak_concurrency"], 1)

    def test_wait_reason_is_carried_into_assignment(self):
        plan = self._plan()
        waiting = [item for item in plan.assignments if item.wait_kind]
        self.assertTrue(waiting)
        self.assertTrue(all(item.wait_reason for item in waiting))

    def test_report_escapes_dynamic_task_name(self):
        tasks = tasks_from_decomposition(
            {
                "tasks": [
                    {
                        "id": "T1",
                        "name": '<img src=x onerror=alert(1)>',
                        "agent": "be",
                        "effort": 1,
                    }
                ]
            }
        )
        agents = agents_from_catalog({"be": {"name": "BE", "role": "后端"}})
        plan = OrchestrationService().orchestrate("xss", tasks, agents)
        html = render_plan_html(plan, tasks, agents)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)
        self.assertIn("\\u003cimg", html)


if __name__ == "__main__":
    unittest.main()
