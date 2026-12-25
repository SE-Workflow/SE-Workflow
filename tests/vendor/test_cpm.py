"""完整 CPM 测试：正推 / 逆推、总浮动 TF、自由浮动 FF 与关键活动。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.adapters import (
    agents_from_catalog,
    tasks_from_decomposition,
)
from agent_orchestrator.dag import DAG
from agent_orchestrator.models import Priority, TaskSpec
from agent_orchestrator.ranks import schedule_analysis
from agent_orchestrator.service import OrchestrationService


def make_task(task_id, effort):
    return TaskSpec(
        id=task_id, name=task_id, module="M",
        priority=Priority.P0, effort=effort,
    )


class SerialChainTest(unittest.TestCase):
    def test_all_activities_critical_with_zero_float(self):
        dag = DAG(["T01", "T02", "T03"],
                  [("T01", "T02"), ("T02", "T03")])
        tasks = {tid: make_task(tid, 3) for tid in ("T01", "T02", "T03")}
        analysis = schedule_analysis(dag, tasks)

        for item in analysis.values():
            self.assertTrue(item.is_critical)
            self.assertEqual(item.tf, 0)
            self.assertEqual(item.ff, 0)
        # 正推时间链
        self.assertEqual(analysis["T02"].es, 3)
        self.assertEqual(analysis["T03"].ef, 9)


class UnbalancedDiamondTest(unittest.TestCase):
    """T01→(T02 长分支 5, T03 短分支 2)→T04，短分支应出现浮动。"""

    def setUp(self):
        self.dag = DAG(
            ["T01", "T02", "T03", "T04"],
            [("T01", "T02"), ("T01", "T03"),
             ("T02", "T04"), ("T03", "T04")],
        )
        self.tasks = {
            "T01": make_task("T01", 2),
            "T02": make_task("T02", 5),
            "T03": make_task("T03", 2),
            "T04": make_task("T04", 1),
        }
        self.analysis = schedule_analysis(self.dag, self.tasks)

    def test_short_branch_has_float(self):
        short = self.analysis["T03"]
        self.assertFalse(short.is_critical)
        self.assertEqual(short.tf, 3)
        self.assertEqual(short.ff, 3)

    def test_long_branch_is_critical(self):
        for tid in ("T01", "T02", "T04"):
            self.assertTrue(self.analysis[tid].is_critical, msg=tid)
            self.assertEqual(self.analysis[tid].tf, 0)

    def test_latest_times_backward_pass(self):
        # T03 最晚开始被推迟到 5（ES=2，TF=3）
        self.assertEqual(self.analysis["T03"].ls, 5)
        self.assertEqual(self.analysis["T03"].lf, 7)
        # 项目工期 = 关键路径 2+5+1 = 8
        self.assertEqual(self.analysis["T04"].ef, 8)


class PlanIntegrationTest(unittest.TestCase):
    def test_plan_exposes_float_analysis(self):
        payload = [
            {"id": "T01", "name": "a", "module": "M", "effort": 2, "agent": "backend"},
            {"id": "T02", "name": "b", "module": "M", "effort": 3, "agent": "backend"},
        ]
        tasks = tasks_from_decomposition({"tasks": payload})
        agents = agents_from_catalog({"backend": {"name": "BE", "role": "x"}})
        plan = OrchestrationService().orchestrate("req", tasks, agents)
        self.assertIn("T01", plan.float_analysis)
        self.assertIn("tf", plan.float_analysis["T01"])
        self.assertTrue(plan.to_dict()["float_analysis"]["T02"]["is_critical"])


if __name__ == "__main__":
    unittest.main()
