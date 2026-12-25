"""成本计算与 Pareto 多目标优化测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.adapters import (
    agents_from_catalog,
    tasks_from_decomposition,
)
from agent_orchestrator.multiobjective import (
    ObjectivePoint,
    explore_tradeoffs,
    pareto_front,
)
from agent_orchestrator.service import OrchestrationService


class ParetoDominanceTest(unittest.TestCase):
    def test_dominated_point_excluded(self):
        points = [
            ObjectivePoint("fast-expensive", makespan=10, cost=100),
            ObjectivePoint("slow-cheap", makespan=12, cost=80),
            # 工期更长且成本更高，被第一点支配
            ObjectivePoint("worst", makespan=14, cost=120),
        ]
        labels = {point.label for point in pareto_front(points)}
        self.assertEqual(labels, {"fast-expensive", "slow-cheap"})

    def test_front_sorted(self):
        points = [
            ObjectivePoint("b", makespan=12, cost=80),
            ObjectivePoint("a", makespan=10, cost=100),
        ]
        front = pareto_front(points)
        self.assertEqual([p.label for p in front], ["a", "b"])


class CostMetricsTest(unittest.TestCase):
    def test_execution_cost_uses_weight(self):
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T1", "name": "x", "module": "M",
             "effort": 4, "agent": "CHEAP"},
        ]})
        agents = agents_from_catalog({
            "CHEAP": {"name": "c", "role": "x", "cost_weight": 1,
                      "skills": ["backend"]},
            "PRICEY": {"name": "p", "role": "x", "cost_weight": 5,
                       "skills": ["backend"]},
        })
        plan = OrchestrationService().orchestrate("r", tasks, agents)
        # 任务落在 CHEAP：duration 4 × 单位成本 1 = 4
        self.assertEqual(plan.metrics["cost"]["total"], 4)
        self.assertEqual(plan.metrics["cost"]["by_agent"]["CHEAP"], 4)


class TradeoffExplorationTest(unittest.TestCase):
    def test_returns_points_and_front(self):
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T1", "name": "x", "effort": 4, "agent": "A"},
            {"id": "T2", "name": "y", "effort": 2, "agent": "B"},
        ]})
        agents = agents_from_catalog({
            "A": {"name": "A", "role": "x", "cost_weight": 1,
                  "skills": ["backend"]},
            "B": {"name": "B", "role": "x", "cost_weight": 4,
                  "skills": ["backend"]},
        })
        all_points, front = explore_tradeoffs("r", tasks, agents)
        self.assertEqual(len(all_points), 3)
        self.assertTrue(front)
        for point in all_points:
            self.assertIsNotNone(point.plan)
            self.assertIn("cost", point.weights)


class CostWeightDrivesChoiceTest(unittest.TestCase):
    def test_cost_weight_changes_selection(self):
        # FAST 效率高但贵，CHEAP 慢但便宜；无先验强制时权重应改变选择
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T1", "name": "x", "effort": 4},
        ]})
        agents = agents_from_catalog({
            "FAST": {"name": "f", "role": "x", "cost_weight": 5,
                     "efficiency": 2.0, "skills": ["backend"]},
            "CHEAP": {"name": "c", "role": "x", "cost_weight": 1,
                      "efficiency": 1.0, "skills": ["backend"]},
        })
        all_points, _ = explore_tradeoffs("r", tasks, agents)
        # 成本集合必须有差异，证明成本权重真正主导了部分方案
        costs = {round(p.cost, 2) for p in all_points}
        makespans = {round(p.makespan, 2) for p in all_points}
        self.assertGreater(len(costs), 1)
        self.assertGreater(len(makespans), 1)


if __name__ == "__main__":
    unittest.main()
