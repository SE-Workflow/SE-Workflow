"""M5 服务层回归：真实交接形状、通用规格输入、编辑后重排。"""

from __future__ import annotations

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

from backend.shared.engine.taskplan_bridge import plan_from_taskplan  # noqa: E402
from backend.shared.engine.spec2plan_runtime import resequence  # noqa: E402
from taskplan_service import service  # noqa: E402

HANDOFF = {
    "workflow_id": "a" * 32,
    "run_mode": "mock",
    "requirements_artifact_id": "req-1",
    "requirements_version": 1,
    "design_artifact_id": "des-1",
    "design_version": 1,
    "design_digest": "digest",
    "design_content": (
        "## 总体设计\n\n系统由登记、审批、通知三部分组成。\n\n"
        "### DES-001 登记\n\n**关联需求** - FR-001\n\n登记申请并校验必填项。\n\n"
        "### DES-002 审批\n\n**关联需求** - FR-002\n\n审批人处理申请并留痕。\n"
    ),
    "design_modules": [
        {
            "design_id": "DES-001",
            "name": "登记",
            "requirement_ids": ["FR-001"],
            "responsibilities": ["登记申请"],
            "interfaces": ["审批服务"],
            "acceptance": ["必填项缺失时拒绝提交"],
        },
        {
            "design_id": "DES-002",
            "name": "审批",
            "requirement_ids": ["FR-002"],
            "responsibilities": ["处理审批"],
            "acceptance": ["审批结果可追溯"],
        },
    ],
    "requirement_ids": ["FR-001", "FR-002"],
    "traceability": {"FR-001": ["DES-001"], "FR-002": ["DES-002"]},
    "constraints": ["所有审批动作必须留痕"],
    "acceptance_criteria": ["提交后 1 秒内返回结果"],
}

SPEC = {
    "project_id": "a" * 32,
    "version": 1,
    "run_mode": "mock",
    "overview": {
        "product_name": "请假审批",
        "core_value": "让请假申请可追踪",
        "target_users": ["员工", "主管"],
        "scope_in": ["提交申请", "审批"],
        "scope_out": ["薪资计算"],
    },
    "constraints": ["审批记录不得被覆盖"],
    "requirements": [
        {
            "requirement_id": "FR-001",
            "details": {
                "name": "提交请假申请",
                "description": "员工填写起止时间并提交，系统校验时间冲突。",
                "priority": "P0",
                "module": "登记",
                "kind": "functional",
            },
            "tests": [
                {"test_id": "AC-FR-001-01", "criterion": "时间冲突时拒绝提交并提示冲突区间。"}
            ],
        },
        {
            "requirement_id": "FR-002",
            "details": {
                "name": "主管审批",
                "description": "主管查看申请并给出通过或驳回结论。",
                "priority": "P1",
                "module": "审批",
                "kind": "functional",
            },
            "tests": [
                {"test_id": "AC-FR-002-01", "criterion": "审批后状态与意见对员工可见。"}
            ],
        },
    ],
}


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = service.generate_from_handoff(
            handoff=HANDOFF, spec=SPEC, project_name="请假审批", run_id="a" * 32
        )
        cls.task_plan = cls.bundle.task_plan

    def test_taskplan_documents_and_coverage(self) -> None:
        plan = self.task_plan
        self.assertEqual(plan["orchestration"]["engine"], "spec2plan")
        self.assertGreaterEqual(len(plan["tasks"]), 4)
        self.assertIn("#", plan["documents"]["tasks_md"][:400])
        self.assertIn("FR-001", plan["documents"]["tasks_md"])
        self.assertIn("任务编排", plan["documents"]["orchestration_md"])
        validation = plan["validation_result"]
        self.assertEqual(validation["requirement_coverage"], 100.0)
        self.assertEqual(validation["acceptance_coverage"], 100.0)
        self.assertEqual(validation["acceptance_total"], 2)
        self.assertTrue(any(plan["design_traceability"].values()))

    def test_taskplan_exposes_topology_advice(self) -> None:
        topology = self.task_plan["orchestration"]["topology"]
        self.assertEqual(topology["schema"], "spec2plan-topology/v1")
        self.assertTrue(topology["advisory"])
        self.assertTrue(topology["does_not_change_plan"])
        self.assertIn("organization", topology)
        self.assertIn("contract", topology["blocks"][0])
        self.assertIn("区块边界", self.task_plan["documents"]["orchestration_md"])

    def test_generic_spec_runs_without_handoff(self) -> None:
        text = (
            "# 设备巡检系统设计规格\n\n"
            "## 需求\n\n- 巡检员必须按路线扫码并上传照片。\n"
            "- 管理员必须能导出巡检记录。\n\n"
            "## 验收\n\n### 巡检员\n\n- 漏扫时提示缺失点位。\n"
        )
        bundle = service.generate_from_spec(text, project_name="设备巡检")
        self.assertGreaterEqual(len(bundle.task_plan["tasks"]), 2)
        self.assertGreaterEqual(
            bundle.task_plan["validation_result"]["acceptance_total"], 1
        )
        self.assertTrue(bundle.documents["orchestration_md"])

    def test_edit_resequence_keeps_traceability(self) -> None:
        plan = plan_from_taskplan(json.loads(json.dumps(self.task_plan)))
        target = next(node for node in plan["nodes"] if node["requirement_ids"])
        target_id = target["id"]
        target["name"] = "编辑后的任务"
        rebuilt = resequence(plan)
        node = next(item for item in rebuilt["nodes"] if item["id"] == target_id)
        self.assertEqual(node["name"], "编辑后的任务")
        self.assertTrue(node["requirement_ids"])
        self.assertTrue(rebuilt["meta"]["edited"])
        self.assertEqual(
            rebuilt["task_decomposition"]["validation_result"]["requirement_coverage"], 100.0
        )
        self.assertFalse(rebuilt["orchestration"]["stale"])
        self.assertTrue(rebuilt["orchestration"].get("topology"))
        self.assertIn("T01", rebuilt["task_decomposition"]["documents"]["tasks_md"])

    def test_effort_conversion_keeps_real_hours(self) -> None:
        task_plan = json.loads(json.dumps(self.task_plan))
        task_plan["tasks"][0]["estimated_effort"] = 0.5
        task_plan["tasks"][1]["estimated_effort"] = 200
        plan = plan_from_taskplan(task_plan, orchestrate=False)
        self.assertAlmostEqual(plan["nodes"][0]["effort"], 0.0625, places=4)
        self.assertAlmostEqual(plan["nodes"][1]["effort"], 25.0, places=4)

    def test_edit_only_title_keeps_audit_and_readiness(self) -> None:
        bundle = service.generate_from_spec(
            "# 邮箱登录\n\n系统必须支持邮箱登录。"
            "验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。",
            project_name="邮箱登录",
            source_name="email-spec.md",
        )
        before = bundle.task_plan["validation_result"]
        plan = plan_from_taskplan(json.loads(json.dumps(bundle.task_plan)), orchestrate=False)
        plan["nodes"][0]["name"] = str(plan["nodes"][0]["name"]) + "（编辑）"
        rebuilt = resequence(plan)
        after = rebuilt["task_decomposition"]["validation_result"]
        self.assertEqual(before["audit_status"], after["audit_status"])
        self.assertEqual(before["audit_score"], after["audit_score"])
        self.assertEqual(before["readiness_status"], after["readiness_status"])
        self.assertEqual(before["readiness_score"], after["readiness_score"])
        self.assertEqual(
            len(rebuilt["task_decomposition"]["source"]["context"]["requirements_context"]),
            len(bundle.task_plan["source"]["context"]["requirements_context"]),
        )

    def test_clearing_source_refs_cannot_pass_audit(self) -> None:
        plan = plan_from_taskplan(json.loads(json.dumps(self.task_plan)))
        for node in plan["nodes"]:
            node["source_refs"] = []
        rebuilt = resequence(plan)
        validation = rebuilt["task_decomposition"]["validation_result"]
        self.assertFalse(validation["passed"])
        self.assertFalse(validation["execution_ready"])
        self.assertEqual(validation["audit_status"], "blocked")
        self.assertEqual(
            next(item for item in validation["checks"] if item["id"] == "WBS-03")["status"],
            "fail",
        )

    def test_explicit_acceptance_is_not_lost_in_generic_spec(self) -> None:
        bundle = service.generate_from_spec(
            "# 简单规格\n\n系统必须支持邮箱登录。"
            "验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。",
            project_name="简单规格",
            source_name="generic-spec.md",
        )
        plan = bundle.task_plan
        validation = plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 2)
        self.assertEqual(validation["acceptance_coverage"], 100.0)
        self.assertTrue(validation["passed"])
        self.assertFalse(validation["execution_ready"])
        self.assertNotEqual(plan["source"]["document_id"], "SDD-001")
        self.assertNotEqual(plan["source"]["status"], "approved")
        self.assertTrue(plan["source_requirement_hash"])
        self.assertTrue(plan["source"]["source_requirement_hash"])


    def test_acceptance_contract_adds_explicit_acceptance_and_evidence(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录，并在成功后返回会话 Cookie。\n",
            project_name="登录",
            source_name="login.md",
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
        plan = bundle.task_plan
        validation = plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 1)
        self.assertEqual(validation["acceptance_coverage"], 100.0)
        self.assertEqual(
            plan["source"]["requirements"][0]["acceptance"][0]["text"],
            "登录成功返回 200 且包含会话 Cookie",
        )
        contract_meta = plan["source"]["context"]["source_metadata"]["acceptance_contract"]
        self.assertEqual(contract_meta["requirements"], ["FR-001"])
        self.assertEqual(contract_meta["entries"], 1)
        self.assertTrue(contract_meta["digest"])
        implementation = [
            task for task in plan["tasks"]
            if task["phase"] == "implementation"
            and "FR-001" in (task.get("requirement_ids") or [])
        ]
        self.assertTrue(implementation)
        self.assertIn(
            "登录成功返回 200 且包含会话 Cookie",
            implementation[0]["completion_criteria"],
        )
        verification = [
            task for task in plan["tasks"]
            if task["phase"] == "verification"
            and "FR-001" in (task.get("requirement_ids") or [])
        ]
        self.assertTrue(verification)
        self.assertIn(
            "pytest tests/test_auth.py -q", verification[0]["verification_commands"]
        )
        self.assertEqual(validation["release_baseline"]["status"], "ready")
        self.assertEqual(validation["release_baseline"]["acceptance_total"], 1)

    def test_acceptance_contract_applies_to_module1_handoff(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_handoff(
            handoff=json.loads(json.dumps(HANDOFF)),
            spec=json.loads(json.dumps(SPEC)),
            project_name="请假审批",
            run_id="a" * 32,
            options=GenerationOptions(
                acceptance_contract={
                    "requirements": {
                        "FR-001": [
                            {
                                "text": "时间冲突时拒绝提交并返回 409",
                                "method": "Test",
                                "commands": ["pytest tests/test_leave.py -q"],
                            }
                        ]
                    }
                }
            ),
        )
        source = next(
            item for item in bundle.task_plan["source"]["requirements"]
            if item["id"] == "FR-001"
        )
        self.assertTrue(
            any(
                entry["text"] == "时间冲突时拒绝提交并返回 409"
                for entry in source["acceptance"]
            )
        )
        implementation = [
            task for task in bundle.task_plan["tasks"]
            if task["phase"] == "implementation"
            and "FR-001" in (task.get("requirement_ids") or [])
        ]
        self.assertTrue(
            any(
                "时间冲突时拒绝提交并返回 409" in task["completion_criteria"]
                for task in implementation
            )
        )
        self.assertIn(
            "acceptance_contract",
            bundle.task_plan["source"]["context"]["source_metadata"],
        )

    def test_acceptance_contract_survives_editor_resequence(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
            project_name="登录",
            options=GenerationOptions(
                acceptance_contract={
                    "requirements": {
                        "FR-001": [
                            {
                                "text": "登录成功返回 200",
                                "method": "Test",
                                "commands": ["pytest tests/test_auth.py -q"],
                            }
                        ]
                    }
                }
            ),
        )
        plan = plan_from_taskplan(json.loads(json.dumps(bundle.task_plan)))
        plan["nodes"][0]["title"] = "编辑后的任务标题"
        rebuilt = resequence(plan)
        task_plan = rebuilt["task_decomposition"]
        self.assertEqual(task_plan["validation_result"]["acceptance_total"], 1)
        self.assertEqual(
            task_plan["source"]["requirements"][0]["acceptance"][0]["text"],
            "登录成功返回 200",
        )
        self.assertEqual(
            task_plan["source"]["context"]["source_metadata"][
                "acceptance_contract"
            ]["requirements"],
            ["FR-001"],
        )

    def test_test_plan_does_not_become_acceptance_without_contract(self) -> None:
        bundle = service.generate_from_spec(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n\n"
            "## Test Plan\n\n- 运行 pytest tests/test_auth.py 验证登录。\n",
            project_name="登录",
        )
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 0)
        self.assertEqual(validation["release_baseline"]["status"], "blocked")
        self.assertEqual(
            bundle.task_plan["source"]["requirements"][0]["acceptance"], []
        )

    def test_acceptance_contract_unknown_requirement_id_is_rejected(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        with self.assertRaisesRegex(ValueError, "未知需求 ID"):
            service.generate_from_spec(
                "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
                project_name="登录",
                options=GenerationOptions(
                    acceptance_contract={"requirements": {"FR-999": ["不存在的验收"]}}
                ),
            )

    def test_acceptance_contract_does_not_copy_acceptance_to_design_tasks(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
            project_name="登录",
            options=GenerationOptions(
                acceptance_contract={"requirements": {"FR-001": ["登录成功返回 200"]}}
            ),
        )
        design = [
            task for task in bundle.task_plan["tasks"]
            if task["phase"] == "design"
        ]
        self.assertTrue(design)
        for task in design:
            self.assertFalse(task["completion_criteria"])

    def test_verification_plan_creates_real_verification_contract(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。"
            "验收：登录成功返回 200，错误密码返回 401。\n"
            "- FR-002 系统必须记录登录审计日志。"
            "验收：审计日志包含用户、时间、结果。\n",
            project_name="登录",
            options=GenerationOptions(
                verification_plan={
                    "requirements": {
                        "FR-001": {
                            "method": "Test",
                            "statement": "登录成功返回 200，错误密码返回 401。",
                            "commands": ["pytest tests/test_login.py"],
                            "probes": ["tests/test_login.py#test_login"],
                        },
                        "FR-002": {
                            "method": "Inspection",
                            "statement": "审计日志包含用户、时间、结果。",
                        },
                    }
                }
            ),
        )
        validation = bundle.task_plan["validation_result"]
        self.assertGreaterEqual(validation["acceptance_total"], 2)
        self.assertEqual(validation["verification_gap_tasks"], [])
        tasks = bundle.task_plan["tasks"]
        automated = [
            task for task in tasks
            if task["phase"] == "verification" and task.get("verification_commands")
        ]
        self.assertTrue(automated)
        self.assertIn("pytest tests/test_login.py", automated[0]["verification_commands"])

    def test_verification_plan_survives_requirement_fallback(self) -> None:
        from spec2plan.pipeline import GenerationOptions

        bundle = service.generate_from_spec(
            "# 登录\n\n系统必须支持邮箱登录。"
            "验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。",
            project_name="登录",
            options=GenerationOptions(
                verification_plan={
                    "requirements": {
                        "REQ-001": {
                            "method": "Test",
                            "statement": "正确密码可以登录。",
                            "commands": ["pytest tests/test_login.py"],
                        }
                    }
                }
            ),
        )
        self.assertEqual(bundle.task_plan["validation_result"]["acceptance_total"], 2)
        automated = [
            task for task in bundle.task_plan["tasks"]
            if task["phase"] == "verification" and task.get("verification_commands")
        ]
        self.assertTrue(automated)
        self.assertIn("pytest tests/test_login.py", automated[0]["verification_commands"])

    def test_public_pipeline_reports_explicit_acceptance_baseline(self) -> None:
        from spec2plan.pipeline import generate_plan

        generated = generate_plan(
            "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。"
            "验收：登录成功返回 200，错误密码返回 401。\n",
            source_name="login.md",
        )
        self.assertEqual(generated.analysis.requirements[0].acceptance, [
            "登录成功返回 200，错误密码返回 401。"
        ])
        self.assertIn("规格验收基线 1 条", generated.documents["orchestration_md"])

    def test_handoff_module_scope_reaches_execution_tasks(self) -> None:
        handoff = json.loads(json.dumps(HANDOFF))
        handoff["design_modules"].append(
            {
                "design_id": "DES-003",
                "name": "通知",
                "requirement_ids": ["FR-001"],
                "responsibilities": ["发送结果通知"],
                "scope_paths": ["src/notification/"],
            }
        )
        handoff["traceability"]["FR-001"].append("DES-003")
        bundle = service.generate_from_handoff(
            handoff=handoff, spec=SPEC, project_name="请假审批", run_id="a" * 32
        )
        tasks = [
            task for task in bundle.task_plan["tasks"]
            if "FR-001" in (task.get("requirement_ids") or [])
        ]
        self.assertTrue(tasks)
        self.assertTrue(all("src/notification/" in task["scope_paths"] for task in tasks))
        self.assertTrue(all(task["scope_known"] for task in tasks))

    def test_orchestration_document_has_execution_pack_index(self) -> None:
        text = self.task_plan["documents"]["orchestration_md"]
        self.assertIn("附录 A. 执行工件与逐任务执行包", text)
        self.assertIn("逐任务执行包索引", text)
        self.assertIn("`tasks_md` §6", text)

    def test_module1_sdd_markdown_is_parsed_as_design_not_requirements(self) -> None:
        spec_text = (
            "# 软件设计规格 SDD-001\n\n依据需求 SRS-001 · Mock\n\n"
            "## 目标与实现约束\n\n- 必须离线可用\n\n"
            "## 系统架构与技术选型\n\n移动端 → 本地 SQLite\n\n"
            "## 模块划分\n\n"
            "### DES-001 录入课程\n\n"
            "**职责**\n\n- 校验时间冲突\n\n"
            "**接口**\n\n- 接收业务输入\n\n"
            "**依赖模块**\n\n暂无记录。\n\n"
            "**关联需求**\n\n- FR-001\n\n"
            "**验收**\n\n- 冲突时保留旧记录。\n\n"
            "### DES-002 安排考试提醒\n\n"
            "**职责**\n\n- 保存考试待办\n\n"
            "**接口**\n\n- 接收业务输入\n\n"
            "**依赖模块**\n\n暂无记录。\n\n"
            "**关联需求**\n\n- NFR-001\n\n"
            "**验收**\n\n- 关闭通知权限后仍保存待办。\n"
        )
        bundle = service.generate_from_spec(
            spec_text, project_name="学习助手", source_name="SDD-001.md"
        )
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["requirements_total"], 2)
        self.assertEqual(validation["acceptance_total"], 2)
        self.assertEqual(validation["acceptance_covered"], 2)
        self.assertEqual(bundle.task_plan["source"]["document_id"], "SDD-001")
        self.assertEqual(bundle.task_plan["source"]["status"], "unknown")
        requirement_ids = {
            requirement_id
            for task in bundle.task_plan["tasks"]
            for requirement_id in (task.get("requirement_ids") or [])
        }
        self.assertNotIn("DES-001", requirement_ids)
        self.assertIn("FR-001", requirement_ids)

    def test_module1_traceability_only_requirement_keeps_explicit_gap(self) -> None:
        spec_text = (
            "# 软件设计规格 SDD-002\n\n"
            "## 模块划分\n\n"
            "### DES-001 录入课程\n\n**职责**\n\n- 校验时间冲突\n\n"
            "**接口**\n\n- 接收业务输入\n\n**依赖模块**\n\n暂无记录。\n\n"
            "**关联需求**\n\n- FR-001\n\n**验收**\n\n- 冲突时保留旧记录。\n\n"
            "## 需求与设计追溯\n\n"
            "| 需求 | 设计模块 | 无需软件设计的原因 |\n"
            "| --- | --- | --- |\n"
            "| FR-001 | DES-001 |  |\n"
            "| NFR-002 |  | 只涉及组织流程 |\n"
        )
        bundle = service.generate_from_spec(spec_text, project_name="课程助手")
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["requirements_total"], 2)
        self.assertEqual(validation["acceptance_total"], 1)
        self.assertEqual(validation["requirements_without_acceptance"], ["NFR-002"])
        self.assertFalse(validation["passed"])


if __name__ == "__main__":
    unittest.main()
