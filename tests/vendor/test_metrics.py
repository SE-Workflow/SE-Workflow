"""调度质量指标测试：利用率、负载均衡、并行度与健康度。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.dag import DAG
from agent_orchestrator.metrics import _gini, compute_metrics
from agent_orchestrator.models import (
    AgentProfile, Priority, SchedulingPolicy, TaskSpec,
)
from agent_orchestrator.ports import OrchestrationConfig
from agent_orchestrator.scheduler import Scheduler


def task(tid, effort=4):
    return TaskSpec(id=tid, name=tid, module="M", priority=Priority.P0,
                    effort=effort, required_skills=["backend"])


def agent(aid):
    return AgentProfile(id=aid, name=aid, skills=["backend"], capacity=4)


class GiniTest(unittest.TestCase):
    def test_perfect_equality(self):
        self.assertEqual(_gini([5, 5, 5]), 0.0)

    def test_max_inequality(self):
        gini = _gini([0, 0, 10])
        self.assertAlmostEqual(gini, 0.6667, places=3)

    def test_empty(self):
        self.assertEqual(_gini([]), 0.0)


class MetricsTest(unittest.TestCase):
    def test_balanced_independent_tasks(self):
        tasks = [task("T01"), task("T02"), task("T03"), task("T04")]
        agents = [agent("a1"), agent("a2")]
        dag = DAG([t.id for t in tasks], [])  # 无边，可全并行
        result = Scheduler(OrchestrationConfig()).run(
            tasks, agents, dag, SchedulingPolicy.HEFT
        )
        from agent_orchestrator.stages import build_stages
        stages = build_stages(dag, {t.id: t for t in tasks})
        metrics = compute_metrics(result, {t.id: t for t in tasks}, agents, stages)

        # 容量 4 且无依赖：4 任务在 2 个 Agent 上同时开工，makespan=4
        self.assertEqual(metrics["makespan"], 4)
        self.assertEqual(metrics["parallelism"]["avg_parallelism"], 4.0)
        self.assertEqual(metrics["load_balance"]["cv"], 0.0)
        self.assertEqual(metrics["utilization"]["mean"], 1.0)
        self.assertEqual(metrics["health_score"], 1.0)

    def test_agent_stats_counts(self):
        tasks = [task("T01", effort=2), task("T02", effort=6)]
        agents = [agent("a1"), agent("a2")]
        dag = DAG(["T01", "T02"], [])
        result = Scheduler(OrchestrationConfig()).run(tasks, agents, dag)
        from agent_orchestrator.stages import build_stages
        stages = build_stages(dag, {t.id: t for t in tasks})
        metrics = compute_metrics(result, {t.id: t for t in tasks}, agents, stages)
        stats = metrics["agent_stats"]
        counts = sorted(v["tasks"] for v in stats.values())
        self.assertEqual(counts, [1, 1])


if __name__ == "__main__":
    unittest.main()
