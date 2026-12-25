"""技能匹配与 Filter 链测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.filters import run_filters
from agent_orchestrator.models import AgentProfile, Priority, TaskSpec
from agent_orchestrator.ports import OrchestrationConfig
from agent_orchestrator.skills import infer_skills, skill_match


def make_task(**overrides) -> TaskSpec:
    base = dict(
        id="T01",
        name="支付与结算",
        module="基础研发",
        priority=Priority.P0,
        effort=4,
        suggested_agent="",
    )
    base.update(overrides)
    return TaskSpec(**base)


def make_agent(agent_id: str, **overrides) -> AgentProfile:
    base = dict(id=agent_id, name=agent_id, skills=[], capacity=4, enabled=True)
    base.update(overrides)
    return AgentProfile(**base)


class InferSkillsTest(unittest.TestCase):
    def test_explicit_skills_first(self):
        task = make_task(required_skills=["ml"])
        self.assertEqual(infer_skills(task), ["ml"])

    def test_keyword_inference(self):
        task = make_task(module="基础研发", name="支付接口")
        self.assertEqual(infer_skills(task)[0], "backend")

    def test_fallback(self):
        task = make_task(module="其他", name="未知")
        self.assertEqual(infer_skills(task), ["backend"])


class SkillMatchTest(unittest.TestCase):
    def test_full_match(self):
        task = make_task(required_skills=["backend"])
        agent = make_agent("backend", skills=["backend"])
        result = skill_match(task, agent)
        self.assertEqual(result.score, 1.0)

    def test_family_related_score(self):
        task = make_task(required_skills=["backend"])
        agent = make_agent("architect", skills=["architecture"])
        result = skill_match(task, agent)
        self.assertEqual(result.score, 0.55)

    def test_suggested_agent_without_skill_gets_no_floor(self):
        # 建议不能绕过硬过滤：无技能的建议 Agent 技能分为 0，
        # 其亲和性改由打分阶段的 locality 体现。
        task = make_task(suggested_agent="x99")
        agent = make_agent("x99", skills=[])
        result = skill_match(task, agent)
        self.assertEqual(result.score, 0.0)


class FilterChainTest(unittest.TestCase):
    def setUp(self):
        self.config = OrchestrationConfig(min_skill_score=0.35)
        self.agents = [
            make_agent("backend", skills=["backend"]),
            make_agent("qa", skills=["testing"]),
            make_agent("off", enabled=False),
        ]

    def test_feasible_and_rejections(self):
        task = make_task(required_skills=["backend"])
        outcome = run_filters(task, self.agents, self.config)
        self.assertEqual([a.id for a in outcome.feasible], ["backend"])
        self.assertIn("qa", outcome.rejections)
        self.assertIn("off", outcome.rejections)

    def test_fail_open_when_none_feasible(self):
        task = make_task(required_skills=["ml"])
        outcome = run_filters(task, self.agents, self.config)
        self.assertTrue(outcome.relaxed)
        self.assertEqual(len(outcome.feasible), 1)

    def test_no_fail_open_returns_empty(self):
        config = OrchestrationConfig(min_skill_score=0.99, fail_open=False)
        task = make_task(required_skills=["ml"])
        outcome = run_filters(task, self.agents, config)
        self.assertEqual(outcome.feasible, [])


if __name__ == "__main__":
    unittest.main()
