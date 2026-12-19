"""执行交付契约：写域、验证证据和固定三件套的哈希。"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
VENDOR_ROOT = ROOT / "vendor"
MODULE_ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, MODULE_ROOT, VENDOR_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from backend.features.task_execution.engine.execution_runtime import ExecutionGateError, ExecutionManager  # noqa: E402
from backend.shared.engine.spec2plan_runtime import resequence  # noqa: E402
from backend.shared.engine.taskplan_bridge import plan_from_taskplan  # noqa: E402
from spec2plan.pipeline import GenerationOptions  # noqa: E402
from taskplan_service import service  # noqa: E402
from taskplan_service.taskplan import (  # noqa: E402
    approve_taskplan,
    verify_delivery_manifest,
)

HANDOFF = {
    "workflow_id": "b" * 32,
    "run_mode": "mock",
    "requirements_artifact_id": "req-auth",
    "requirements_version": 1,
    "design_artifact_id": "des-auth",
    "design_version": 1,
    "design_digest": "digest-auth",
    "design_content": (
        "## 总体设计\n\n认证模块负责登录校验。\n\n"
        "## 认证实现\n\n实现登录接口并进行单元测试。\n"
    ),
    "design_modules": [
        {
            "design_id": "DES-001",
            "name": "认证",
            "requirement_ids": ["FR-001"],
            "responsibilities": ["实现登录接口"],
            "interfaces": ["POST /login"],
            "scope_paths": ["src/auth/login.py", "tests/auth/"],
        }
    ],
    "requirement_ids": ["FR-001"],
    "traceability": {"FR-001": ["DES-001"]},
    "acceptance_criteria": ["正确密码可以登录"],
}

SPEC = {
    "project_id": "b" * 32,
    "version": 1,
    "run_mode": "mock",
    "overview": {
        "product_name": "登录服务",
        "core_value": "让用户安全登录",
        "scope_in": ["登录"],
        "scope_out": ["注册"],
    },
    "requirements": [
        {
            "requirement_id": "FR-001",
            "details": {
                "name": "邮箱登录",
                "description": "用户用邮箱和密码登录。",
                "priority": "P0",
                "module": "认证",
                "kind": "functional",
            },
            "tests": [
                {
                    "test_id": "AC-FR-001-01",
                    "criterion": "正确密码可以登录",
                    "commands": ["pytest tests/auth/test_login.py::test_ok"],
                    "probes": ["tests/auth/test_login.py::test_ok"],
                    "environment": "本地测试环境",
                }
            ],
        }
    ],
}


class ExecutionDeliveryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = service.generate_from_handoff(
            handoff=HANDOFF, spec=SPEC, project_name="登录服务", run_id="b" * 32
        )
        cls.tasks = {task["task_id"]: task for task in cls.bundle.task_plan["tasks"]}

    def test_design_scope_is_bound_to_implementation_not_leaked_to_all_tasks(self) -> None:
        implementation = next(
            task for task in self.tasks.values() if task["phase"] == "implementation"
        )
        design = next(task for task in self.tasks.values() if task["phase"] == "design")
        self.assertEqual(implementation["scope_paths"], ["src/auth/login.py", "tests/auth/"])
        self.assertTrue(implementation["scope_known"])
        self.assertEqual(design["scope_paths"], [])

    def test_explicit_acceptance_commands_and_probes_are_preserved(self) -> None:
        verification = next(
            task for task in self.tasks.values() if task["phase"] == "verification"
        )
        self.assertEqual(
            verification["verification_commands"],
            ["pytest tests/auth/test_login.py::test_ok"],
        )
        self.assertEqual(
            verification["verification_probes"],
            ["tests/auth/test_login.py::test_ok"],
        )
        self.assertTrue(
            any("AC-FR-001-01" in item for item in verification["evidence_required"])
        )

    def test_delivery_manifest_hashes_three_required_artifacts(self) -> None:
        delivery = self.bundle.task_plan["delivery"]
        self.assertTrue(delivery["complete"])
        self.assertEqual(
            delivery["required"], ["taskplan_json", "tasks_md", "orchestration_md"]
        )
        self.assertTrue(verify_delivery_manifest(self.bundle.task_plan)["valid"])

    def test_delivery_manifest_rejects_tampered_document(self) -> None:
        tampered = copy.deepcopy(self.bundle.task_plan)
        tampered["documents"]["tasks_md"] += "\n篡改内容"
        result = verify_delivery_manifest(tampered)
        self.assertFalse(result["valid"])
        self.assertTrue(any("tasks_md" in error for error in result["errors"]))

    def test_edit_resequence_keeps_scope_and_verification_contract(self) -> None:
        plan = plan_from_taskplan(
            json.loads(json.dumps(self.bundle.task_plan)), orchestrate=False
        )
        implementation = next(
            node for node in plan["nodes"] if node.get("phase") == "implementation"
        )
        verification = next(
            node for node in plan["nodes"] if node.get("phase") == "verification"
        )
        implementation["name"] = "编辑后的实现任务"
        verification["name"] = "编辑后的验证任务"
        rebuilt = resequence(plan)
        rebuilt_impl = next(
            node for node in rebuilt["nodes"] if node["id"] == implementation["id"]
        )
        rebuilt_verify = next(
            node for node in rebuilt["nodes"] if node["id"] == verification["id"]
        )
        self.assertEqual(
            rebuilt_impl["scope_paths"], ["src/auth/login.py", "tests/auth/"]
        )
        self.assertEqual(
            rebuilt_verify["verification_commands"],
            ["pytest tests/auth/test_login.py::test_ok"],
        )
        self.assertTrue(
            any("AC-FR-001-01" in item for item in rebuilt_verify["evidence_required"])
        )

    def test_execution_manager_blocks_unready_taskplan_and_allows_approved(self) -> None:
        blocked = plan_from_taskplan(
            json.loads(json.dumps(self.bundle.task_plan)), orchestrate=False
        )
        # 模拟执行只验证结构：conditional 计划可以演示推进。
        simulated_state = ExecutionManager().start("simulated-plan", blocked)
        self.assertEqual(simulated_state["status"], "running")
        # 真实 HTTP 执行（executor 非 None）必须通过就绪门禁。
        with self.assertRaises(ExecutionGateError):
            ExecutionManager(executor=object()).start("blocked-plan", blocked)

        contract_bundle = service.generate_from_spec(
            "# 登录规格\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
            project_name="登录门禁",
            source_name="login-gate.md",
            options=GenerationOptions(
                acceptance_contract={
                    "requirements": {
                        "FR-001": [
                            {
                                "text": "登录成功返回 200",
                                "method": "Test",
                                "commands": ["pytest tests/test_auth.py -q"],
                                "probes": ["harness/login.ok"],
                            }
                        ]
                    }
                }
            ),
        )
        approved = copy.deepcopy(contract_bundle.task_plan)
        approve_taskplan(
            approved,
            reviewer="release-manager",
            scope="预发环境单批次",
        )
        execution_plan = plan_from_taskplan(approved, orchestrate=False)
        state = ExecutionManager().start("approved-plan", execution_plan)
        self.assertEqual(state["status"], "running")
        self.assertTrue(execution_plan["meta"]["execution_ready"])


if __name__ == "__main__":
    unittest.main()
