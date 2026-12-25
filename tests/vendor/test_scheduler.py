"""HEFT 调度器测试：并行压缩、建议容忍、覆盖与策略对照。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.dag import DAG
from agent_orchestrator.models import (
    AgentProfile,
    Priority,
    SchedulingPolicy,
    TaskSpec,
)
from agent_orchestrator.ports import OrchestrationConfig
from agent_orchestrator.scheduler import Scheduler


def task(task_id, skills, *, effort=4, suggested=""):
    return TaskSpec(
        id=task_id, name=task_id, module="M", priority=Priority.P0,
        effort=effort, required_skills=skills, suggested_agent=suggested,
    )


def agent(agent_id, skills, *, capacity=4, efficiency=1.0):
    return AgentProfile(
        id=agent_id, name=agent_id, skills=skills,
        capacity=capacity, efficiency=efficiency,
    )


# 菱形 DAG：T01 → (T02, T03) → T04
DIAMOND_EDGES = [("T01", "T02"), ("T01", "T03"), ("T02", "T04"), ("T03", "T04")]
DIAMOND_IDS = ["T01", "T02", "T03", "T04"]


class HEFTParallelTest(unittest.TestCase):
    def setUp(self):
        self.tasks = [
            task("T01", ["backend"]),
            task("T02", ["frontend"]),
            task("T03", ["mobile"]),
            task("T04", ["testing"]),
        ]
        self.agents = [
            agent("backend", ["backend"]),
            agent("frontend", ["frontend"]),
            agent("mobile", ["mobile"]),
            agent("qa", ["testing"]),
        ]
        self.dag = DAG(DIAMOND_IDS, DIAMOND_EDGES)

    def test_parallel_branches_overlap(self):
        result = Scheduler(OrchestrationConfig()).run(
            self.tasks, self.agents, self.dag
        )
        scheduled = result.scheduled
        self.assertEqual(scheduled["T02"].start, scheduled["T03"].start)
        self.assertEqual(scheduled["T02"].agent_id, "frontend")
        self.assertEqual(scheduled["T03"].agent_id, "mobile")
        # 执行时长 4+4+4=12；3 次跨 Agent 交接各加 0.5 通信，工期 13
        self.assertEqual(scheduled["T04"].finish, 13)

    def test_efficiency_affects_duration(self):
        # mobile agent 效率 2，T03 执行时长减半
        self.agents[2] = agent("mobile", ["mobile"], efficiency=2.0)
        result = Scheduler(OrchestrationConfig()).run(
            self.tasks, self.agents, self.dag
        )
        t03 = result.scheduled["T03"]
        self.assertEqual(t03.finish - t03.start, 2)


class SuggestionToleranceTest(unittest.TestCase):
    def test_respects_suggested_agent_when_close(self):
        # T02 建议 backend（虽技能 frontend 更匹配），EFT 容忍内沿用
        t02 = task("T02", ["frontend"], suggested="backend")
        tasks = [
            task("T01", ["backend"]),
            t02,
            task("T03", ["mobile"]),
            task("T04", ["testing"]),
        ]
        agents = [
            agent("backend", ["backend", "frontend"]),
            agent("frontend", ["frontend"]),
            agent("mobile", ["mobile"]),
            agent("qa", ["testing"]),
        ]
        dag = DAG(DIAMOND_IDS, DIAMOND_EDGES)
        result = Scheduler(OrchestrationConfig()).run(tasks, agents, dag)
        self.assertEqual(result.scheduled["T02"].agent_id, "backend")

    def test_overrides_when_suggested_unqualified(self):
        # T02 建议 qa，但 qa 无 frontend 技能 → 被过滤，覆盖
        t02 = task("T02", ["frontend"], suggested="qa")
        tasks = [
            task("T01", ["backend"]),
            t02,
            task("T03", ["mobile"]),
            task("T04", ["testing"]),
        ]
        agents = [
            agent("backend", ["backend"]),
            agent("frontend", ["frontend"]),
            agent("mobile", ["mobile"]),
            agent("qa", ["testing"]),
        ]
        dag = DAG(DIAMOND_IDS, DIAMOND_EDGES)
        result = Scheduler(OrchestrationConfig()).run(tasks, agents, dag)
        assignment = result.scheduled["T02"]
        self.assertEqual(assignment.agent_id, "frontend")
        self.assertTrue(assignment.overridden)
        self.assertNotEqual(assignment.override_reason, "")


class SoftPriorTest(unittest.TestCase):
    """验证业务先验的软保底：推断技能可保底，显式硬技能不绕过。"""

    def test_inferred_skill_prior_gets_soft_floor(self):
        # 无显式 required_skills，名称推断出 [architecture, devops]
        t = TaskSpec(
            id="T01", name="集成与交付", module="平台集成",
            priority=Priority.P0, effort=4, suggested_agent="devops",
        )
        agents = [
            agent("architect", ["architecture"]),
            agent("devops", ["devops"]),
        ]
        dag = DAG(["T01"], [])
        result = Scheduler(OrchestrationConfig()).run([t], agents, dag)
        # devops 仅命中 1/2=0.5，靠软保底 0.6 胜过 architect 的 0.5
        self.assertEqual(result.scheduled["T01"].agent_id, "devops")

    def test_explicit_skill_denies_prior_floor(self):
        # 显式硬技能 backend，建议 devops 不匹配 → 不享受保底，被覆盖
        t = TaskSpec(
            id="T01", name="x", required_skills=["backend"],
            suggested_agent="devops", effort=4,
        )
        agents = [
            agent("backend", ["backend"]),
            agent("devops", ["devops"]),
        ]
        dag = DAG(["T01"], [])
        result = Scheduler(OrchestrationConfig()).run([t], agents, dag)
        self.assertEqual(result.scheduled["T01"].agent_id, "backend")


class PolicyTest(unittest.TestCase):
    def test_round_robin_rotates_agents(self):
        tasks = [task(f"T{i:02d}", ["backend"], effort=2) for i in range(1, 5)]
        agents = [
            agent("backend", ["backend"]),
            agent("frontend", ["backend", "frontend"]),
        ]
        dag = DAG([t.id for t in tasks], [])  # 无边，独立任务
        result = Scheduler(OrchestrationConfig()).run(
            tasks, agents, dag, SchedulingPolicy.ROUND_ROBIN
        )
        owners = [a.agent_id for a in result.assignments]
        self.assertEqual(owners, ["backend", "frontend", "backend", "frontend"])

    def test_critical_path_policy_runs(self):
        tasks = [
            task("T01", ["backend"]),
            task("T02", ["frontend"]),
            task("T03", ["mobile"]),
            task("T04", ["testing"]),
        ]
        agents = [
            agent("backend", ["backend"]),
            agent("frontend", ["frontend"]),
            agent("mobile", ["mobile"]),
            agent("qa", ["testing"]),
        ]
        dag = DAG(DIAMOND_IDS, DIAMOND_EDGES)
        result = Scheduler(OrchestrationConfig()).run(
            tasks, agents, dag, SchedulingPolicy.CRITICAL_PATH
        )
        self.assertEqual(len(result.assignments), 4)
        self.assertEqual(result.critical_path[0], "T01")
        self.assertEqual(result.critical_path[-1], "T04")


if __name__ == "__main__":
    unittest.main()
