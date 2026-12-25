"""多维资源、时间窗与截止期约束测试。"""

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
from agent_orchestrator.filters import run_filters
from agent_orchestrator.models import AgentProfile, Priority, TaskSpec
from agent_orchestrator.ports import OrchestrationConfig
from agent_orchestrator.scheduler import Scheduler
from agent_orchestrator.service import OrchestrationService


def make_task(tid, *, effort=2, resources=None, release=0.0, deadline=None):
    return TaskSpec(
        id=tid, name=tid, module="M", priority=Priority.P0,
        effort=effort, resources=resources or {},
        release_time=release, deadline=deadline,
    )


def make_agent(aid, *, capacity=4, rc=None, efficiency=1.0):
    return AgentProfile(
        id=aid, name=aid, skills=["backend"], capacity=capacity,
        efficiency=efficiency, resource_capacity=rc or {},
    )


class ResourceFilterTest(unittest.TestCase):
    def test_agent_with_insufficient_capacity_rejected(self):
        agents = [
            make_agent("SMALL", rc={"cpu": 2}),
            make_agent("BIG", rc={"cpu": 8}),
        ]
        outcome = run_filters(
            make_task("T1", resources={"cpu": 6}), agents, OrchestrationConfig()
        )
        self.assertEqual([x.id for x in outcome.feasible], ["BIG"])
        self.assertIn("SMALL", outcome.rejections)

    def test_missing_resource_dimension_rejected(self):
        agents = [make_agent("A", rc={"cpu": 8})]  # 不提供 gpu
        cfg = OrchestrationConfig(fail_open=False)
        outcome = run_filters(
            make_task("T1", resources={"gpu": 2}), agents, cfg
        )
        self.assertEqual(outcome.feasible, [])
        self.assertIn("gpu", outcome.rejections["A"])


class ResourceTimelineTest(unittest.TestCase):
    def test_overlapping_demand_is_serialized(self):
        # 单 Agent cpu 容量 4，两个任务各需 cpu 3，同时跑会超 → 必须错开
        agents = [make_agent("A", rc={"cpu": 4})]
        dag = DAG(["T1", "T2"], [])
        result = Scheduler(OrchestrationConfig()).run(
            [
                make_task("T1", resources={"cpu": 3}),
                make_task("T2", resources={"cpu": 3}),
            ],
            agents, dag,
        )
        self.assertEqual(result.scheduled["T1"].start, 0)
        self.assertEqual(result.scheduled["T2"].start, 2)

    def test_release_time_delays_start(self):
        agents = [make_agent("A")]
        dag = DAG(["T1"], [])
        result = Scheduler(OrchestrationConfig()).run(
            [make_task("T1", release=5)], agents, dag
        )
        self.assertEqual(result.scheduled["T1"].start, 5)


class DeadlineTest(unittest.TestCase):
    def test_soft_deadline_warns_when_late(self):
        agents = [make_agent("A")]
        dag = DAG(["T1"], [])
        result = Scheduler(OrchestrationConfig()).run(
            [make_task("T1", effort=4, deadline=1)], agents, dag
        )
        self.assertTrue(any("晚于截止期" in w for w in result.warnings))

    def test_hard_deadline_prefers_feasible_agent(self):
        agents = [
            make_agent("FAST", rc={"cpu": 8}, efficiency=1.0),
            make_agent("SLOW", rc={"cpu": 8}, efficiency=0.5),
        ]
        dag = DAG(["T1"], [])
        cfg = OrchestrationConfig(enforce_deadline=True)
        result = Scheduler(cfg).run(
            [make_task("T1", effort=4, deadline=5,
                       resources={"cpu": 2})],
            agents, dag,
        )
        self.assertEqual(result.scheduled["T1"].agent_id, "FAST")

    def test_metrics_track_late_deadline(self):
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T1", "name": "x", "module": "M",
             "effort": 4, "agent": "A", "deadline": 1},
        ]})
        agents = agents_from_catalog(
            {"A": {"name": "A", "role": "x", "resource_capacity": {}}}
        )
        plan = OrchestrationService().orchestrate("r", tasks, agents)
        self.assertEqual(plan.metrics["deadlines"]["late"], 1)
        self.assertFalse(
            plan.metrics["deadlines"]["details"][0]["on_time"]
        )


if __name__ == "__main__":
    unittest.main()
