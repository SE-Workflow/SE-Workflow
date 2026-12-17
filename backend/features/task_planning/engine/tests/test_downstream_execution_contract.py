"""M5 → 模块3 执行契约回归：文档必须交代执行入口，TaskPlan 必须能被严格解析。"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
VENDOR_ROOT = ROOT / "vendor"
MODULE_ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, MODULE_ROOT, VENDOR_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agent_orchestrator.upstream import (  # noqa: E402
    orchestrate_taskplan,
    parse_taskplan,
)
from spec2plan.pipeline import GenerationOptions  # noqa: E402
from taskplan_service import service  # noqa: E402
from taskplan_service.taskplan import approve_taskplan  # noqa: E402

SPEC = """# 登录规格

系统必须支持邮箱登录。
验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。
"""

CONTRACT_SPEC = """# 登录规格

## 需求

- FR-001 系统必须支持邮箱登录，并在成功后返回会话 Cookie。
"""


class DownstreamExecutionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = service.generate_from_spec(
            SPEC, project_name="登录规格", source_name="login-spec.md"
        )
        cls.contract_bundle = service.generate_from_spec(
            CONTRACT_SPEC,
            project_name="登录契约",
            source_name="login-contract.md",
            options=GenerationOptions(
                acceptance_contract={
                    "requirements": {
                        "FR-001": [
                            {
                                "text": "登录成功返回 200 且包含会话 Cookie",
                                "method": "Test",
                                "commands": ["pytest tests/test_auth.py -q"],
                                "probes": ["harness/login.ok"],
                            }
                        ]
                    }
                }
            ),
        )
        cls.approved_plan = copy.deepcopy(cls.contract_bundle.task_plan)
        approve_taskplan(
            cls.approved_plan,
            reviewer="qa-lead",
            scope="内部预发环境第一批次",
            note="结构通过；审计条件项已在评审会逐条确认",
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

    def test_blocked_taskplan_is_not_reported_as_executable(self) -> None:
        output = orchestrate_taskplan(self.bundle.task_plan)
        coverage = output.meta.get("orchestration_coverage") or {}
        self.assertFalse(coverage.get("passed"), coverage.get("issues"))
        self.assertEqual(coverage.get("upstream_acceptance_total"), 2)
        self.assertEqual(coverage.get("acceptance_refs_carried"), 2)
        self.assertIn("execution_ready", " ".join(coverage.get("gate_issues") or []))
        self.assertEqual(len(output.assignments), len(self.bundle.task_plan["tasks"]))

    def test_approved_taskplan_is_orchestratable(self) -> None:
        output = orchestrate_taskplan(self.approved_plan)
        coverage = output.meta.get("orchestration_coverage") or {}
        self.assertTrue(coverage.get("passed"), coverage.get("issues"))
        self.assertTrue(coverage.get("upstream_execution_ready"))
        self.assertEqual(len(output.assignments), len(self.approved_plan["tasks"]))


if __name__ == "__main__":
    unittest.main()
