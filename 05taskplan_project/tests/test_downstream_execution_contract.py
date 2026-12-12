"""M5 → 模块3 执行契约回归：文档必须交代执行入口，TaskPlan 必须能被严格解析。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import taskplan_m5  # noqa: E402,F401
from agent_orchestrator.upstream import (  # noqa: E402
    orchestrate_taskplan,
    parse_taskplan,
)
from taskplan_service import service  # noqa: E402

SPEC = """# 登录规格

系统必须支持邮箱登录。
验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。
"""


class DownstreamExecutionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = service.generate_from_spec(
            SPEC, project_name="登录规格", source_name="login-spec.md"
        )

    def test_orchestration_doc_declares_execution_artifacts_and_index(self) -> None:
        markdown = self.bundle.documents["orchestration_md"]
        self.assertIn("## 附录 A. 执行工件与逐任务执行包", markdown)
        self.assertIn("TaskPlan JSON", markdown)
        self.assertIn("`tasks_md` 第 6 章", markdown)
        self.assertIn("规格验收基线 2 条", markdown)
        for task in self.bundle.task_plan["tasks"]:
            self.assertIn(f"`tasks_md` §6 / {task['task_id']}", markdown)

    def test_taskplan_is_accepted_by_downstream_strict_parser(self) -> None:
        taskplan = parse_taskplan(self.bundle.task_plan)
        self.assertFalse(taskplan.issues)

    def test_downstream_scheduler_assigns_every_m5_task(self) -> None:
        output = orchestrate_taskplan(self.bundle.task_plan)
        coverage = output.meta.get("orchestration_coverage") or {}
        self.assertTrue(coverage.get("passed"), coverage.get("issues"))
        self.assertEqual(len(output.assignments), len(self.bundle.task_plan["tasks"]))


if __name__ == "__main__":
    unittest.main()
