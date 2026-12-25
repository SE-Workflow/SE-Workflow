"""WBS 质量校验器测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator.models import TaskSpec
from agent_orchestrator.wbs_quality import validate_wbs


def good_task(tid, **overrides):
    data = dict(
        id=tid, name=f"任务{tid}", suggested_agent="agent_a",
        effort=4, acceptance="测试通过，覆盖率≥80%",
    )
    data.update(overrides)
    return TaskSpec(**data)


class PassingWbsTest(unittest.TestCase):
    def test_clean_wbs_passes(self):
        report = validate_wbs(
            [good_task("T1"), good_task("T2")]
        )
        self.assertTrue(report.passed)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.score, 100)


class ResponsibilityTest(unittest.TestCase):
    def test_missing_owner_is_error(self):
        report = validate_wbs(
            [good_task("T1", suggested_agent="")]
        )
        self.assertFalse(report.passed)
        self.assertTrue(
            any(i.rule == "单一责任人" for i in report.errors)
        )

    def test_team_owner_is_error(self):
        report = validate_wbs(
            [good_task("T1", suggested_agent="团队")]
        )
        self.assertTrue(
            any(i.rule == "单一责任人" for i in report.errors)
        )


class ExclusionTest(unittest.TestCase):
    def test_duplicate_wbs_code_is_error(self):
        report = validate_wbs([
            good_task("T1", wbs_code="1.1"),
            good_task("T2", wbs_code="1.1"),
        ])
        self.assertTrue(
            any(i.rule == "互斥" and i.severity == "error"
                for i in report.issues)
        )


class GranularityAndAcceptanceTest(unittest.TestCase):
    def test_oversized_effort_warns(self):
        report = validate_wbs(
            [good_task("T1", effort=20)]
        )
        self.assertTrue(
            any(i.rule == "分解粒度" for i in report.warnings)
        )

    def test_subjective_acceptance_warns(self):
        report = validate_wbs(
            [good_task("T1", acceptance="让客户满意")]
        )
        self.assertTrue(
            any(i.rule == "可度量验收" for i in report.warnings)
        )


class HundredPercentRuleTest(unittest.TestCase):
    def test_count_mismatch_is_error(self):
        report = validate_wbs(
            [good_task("T1")], expected_count=3
        )
        self.assertTrue(
            any(i.rule == "100%规则" for i in report.errors)
        )


if __name__ == "__main__":
    unittest.main()
