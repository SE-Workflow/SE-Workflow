"""P2 工业不变量回归：空依赖门禁、验收绑定、策略/等待数、密钥掩码。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[5]
VENDOR_ROOT = ROOT / "vendor"
MODULE_ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, MODULE_ROOT, VENDOR_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from backend.shared.config.settings import Settings  # noqa: E402
from backend.shared.engine.spec2plan_runtime import _ui_snapshot, resequence  # noqa: E402
from backend.shared.engine.taskplan_bridge import plan_from_taskplan  # noqa: E402
from taskplan_service import service  # noqa: E402
from taskplan_service.contracts import HandoffContext, RequirementFact  # noqa: E402
from taskplan_service.taskplan import _bind_acceptance_ids, _source_ref_is_grounded  # noqa: E402


class P2InvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = service.generate_from_spec(
            "# 登录规格\n\n系统必须支持邮箱登录。"
            "验收：正确密码可以登录；验收：连续五次错误后锁定十分钟。",
            project_name="登录规格",
            source_name="login-spec.md",
        )

    def test_acceptance_ids_are_distributed_not_copied_to_every_task(self) -> None:
        tasks = [
            {
                "task_id": "T1",
                "phase": "verification",
                "verification_gap": False,
                "requirement_ids": ["R1"],
                "acceptance_ids": [],
                "level": 1,
                "title": "登录验证",
                "full_title": "验证登录",
                "description": "验证登录",
                "verification_statement": "",
                "acceptance_criteria": [],
            },
            {
                "task_id": "T2",
                "phase": "verification",
                "verification_gap": False,
                "requirement_ids": ["R1"],
                "acceptance_ids": [],
                "level": 1,
                "title": "锁定验证",
                "full_title": "验证锁定",
                "description": "验证锁定",
                "verification_statement": "",
                "acceptance_criteria": [],
            },
        ]
        index = {
            "R1": [
                {"id": "AC-1", "requirement_id": "R1", "text": "正确密码可以登录"},
                {"id": "AC-2", "requirement_id": "R1", "text": "五次错误后锁定"},
            ]
        }
        _bind_acceptance_ids(tasks, index)
        first = set(tasks[0]["acceptance_ids"])
        second = set(tasks[1]["acceptance_ids"])
        self.assertFalse(first & second, "同一验收不能同时挂到多个验证任务")
        self.assertEqual(first | second, {"AC-1", "AC-2"})

    def test_wbs05_rejects_vacuous_empty_dependency_graph(self) -> None:
        task_plan = json.loads(json.dumps(self.bundle.task_plan))
        for task in task_plan["tasks"]:
            task["dependencies"] = []
        task_plan["dependencies"] = {"edges": [], "levels": {}, "critical": []}
        plan = plan_from_taskplan(task_plan, orchestrate=False)
        rebuilt = resequence(plan)
        validation = rebuilt["task_decomposition"]["validation_result"]
        check = next(item for item in validation["checks"] if item["id"] == "WBS-05")
        self.assertEqual(check["status"], "fail")
        self.assertFalse(validation["passed"])
        self.assertIn("没有任何依赖边", check["detail"])

    def test_policy_name_is_not_legacy_heft(self) -> None:
        orchestration = self.bundle.task_plan["orchestration"]
        self.assertEqual(orchestration["policy"], "spec2plan-resource-aware")
        self.assertNotIn("heft", json.dumps(orchestration).lower())

    def test_stage_waiting_counts_only_actual_wait(self) -> None:
        task_plan = {
            "created_at": "2026-12-11 00:00:00",
            "orchestration": {
                "engine": "spec2plan",
                "assignments": [
                    {
                        "task_id": "T1",
                        "agent": "a",
                        "start": 2.0,
                        "finish": 3.0,
                        "data_ready": 0.0,
                        "wait_kind": "resource",
                    },
                    {
                        "task_id": "T2",
                        "agent": "a",
                        "start": 0.0,
                        "finish": 1.0,
                        "data_ready": 0.0,
                        "wait_kind": "",
                    },
                ],
            },
            "dependencies": {"levels": {"T1": 0, "T2": 0}},
            "generator": {"pipeline_schema_version": "1.0.0"},
        }
        data = _ui_snapshot(task_plan, {"edges": []})
        self.assertEqual(data["stages"][0]["waiting"], 1)

    def test_settings_public_masks_do_not_overwrite_each_other(self) -> None:
        settings = Settings(
            api_key="sk-llm-12345678",
            api_access_key="api-access-87654321",
        )
        public = settings.public()
        self.assertEqual(public["api_key_masked"], public["llm_api_key_masked"])
        self.assertNotEqual(public["llm_api_key_masked"], public["api_access_key_masked"])
        self.assertTrue(public["llm_api_key_masked"])
        self.assertTrue(public["api_access_key_masked"])

    def test_unkeyed_acceptance_section_binds_only_when_unambiguous(self) -> None:
        one = service.generate_from_spec(
            "# 设备\n\n- 系统必须支持登录。\n\n## 验收\n\n- 正确密码可以登录。",
            project_name="设备",
            source_name="one.md",
        )
        self.assertEqual(one.task_plan["validation_result"]["acceptance_total"], 1)

        multiple = service.generate_from_spec(
            "# 设备\n\n- 巡检员必须扫码。\n- 管理员必须导出记录。\n\n## 验收\n\n- 漏扫时提示。",
            project_name="设备",
            source_name="multiple.md",
        )
        # 多需求 + 无子标题归属时不能把同一条验收复制给所有需求；显式留缺口。
        self.assertEqual(multiple.task_plan["validation_result"]["acceptance_total"], 0)

    def test_missing_acceptance_is_not_backfilled_with_template(self) -> None:
        bundle = service.generate_from_spec(
            "# 设备\n\n- 系统必须支持登录。",
            project_name="设备",
            source_name="device.md",
        )
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 0)
        self.assertFalse(validation["passed"])
        self.assertIn("没有验收条件", " ".join(validation["issues"]))

    def test_explicit_acceptance_on_separate_lines_is_bound(self) -> None:
        bundle = service.generate_from_spec(
            "# Demo\n\n## Requirements\n\n"
            "- The service MUST validate input.\n"
            "验收：返回 400。\n"
            "- The service MUST log requests.\n"
            "验收：日志包含 request_id。\n",
            project_name="demo",
            source_name="demo.md",
        )
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 2)
        self.assertEqual(validation["acceptance_coverage"], 100.0)
        requirements = bundle.task_plan["source"]["requirements"]
        self.assertEqual([len(item["acceptance"]) for item in requirements], [1, 1])

    def test_inline_acceptance_after_prose_requirements_is_bound(self) -> None:
        bundle = service.generate_from_spec(
            "# Design Spec\n\n## Requirement\n\n"
            "The system MUST expose a REST API for task plans.\n"
            "The system MUST reject malformed task plans with an error.\n"
            "验收：GET /api/v1/task-plans returns 200 with a JSON task plan.\n"
            "验收：POST /api/v1/task-plans with malformed input returns 400.\n",
            project_name="接口规格",
            source_name="api-spec.md",
        )
        validation = bundle.task_plan["validation_result"]
        self.assertEqual(validation["acceptance_total"], 2)
        requirements = bundle.task_plan["source"]["requirements"]
        self.assertEqual([len(item["acceptance"]) for item in requirements], [1, 1])
        self.assertIn(
            "GET /api/v1/task-plans",
            requirements[0]["acceptance"][0]["text"],
        )
        self.assertIn(
            "POST /api/v1/task-plans",
            requirements[1]["acceptance"][0]["text"],
        )

    def test_template_html_comments_do_not_become_requirements(self) -> None:
        bundle = service.generate_from_spec(
            "# Demo\n\n"
            "<!--\nEvery feature MUST be documented.\n"
            "Reviewers SHOULD fill this template.\n-->\n\n"
            "## Summary\n\n系统必须支持登录。\n",
            project_name="demo",
            source_name="demo.md",
        )
        requirements = bundle.task_plan["source"]["requirements"]
        joined = " ".join(str(item) for item in requirements)
        self.assertNotIn("Every feature MUST", joined)
        self.assertNotIn("Reviewers SHOULD", joined)

    def test_source_grounding_ignores_markdown_links_and_anchor_truncation(self) -> None:
        self.assertTrue(
            _source_ref_is_grounded(
                "see the semantic conventions for details",
                normalized_spec="see the [semantic conventions](https://example.com) for details",
                design_content="",
            )
        )
        self.assertTrue(
            _source_ref_is_grounded(
                'Field Name | Type | Description ---|:---:|--- <a name="x"></a>enum | [string]',
                normalized_spec=(
                    'Field Name | Type | Description\n---|:---:|---\n'
                    '<a name="x"></a>enum | [`string`]'
                ),
                design_content="",
            )
        )

    def test_duplicate_acceptance_ids_block_traceability(self) -> None:
        bundle = service.generate_from_spec(
            "# 设备\n\n- 巡检员必须扫码。\n- 管理员必须导出记录。\n\n"
            "## 验收\n\n### 巡检员\n\n- 漏扫时提示。\n\n### 管理员\n\n- 导出包含时间。",
            project_name="设备",
        )
        plan = plan_from_taskplan(json.loads(json.dumps(bundle.task_plan)), orchestrate=False)
        context = plan["task_decomposition"]["source"]["context"]
        requirements = context["requirements_context"]
        requirements[1]["acceptance"][0]["id"] = requirements[0]["acceptance"][0]["id"]
        rebuilt = resequence(plan)
        validation = rebuilt["task_decomposition"]["validation_result"]
        self.assertFalse(validation["passed"])
        self.assertTrue(validation["acceptance_id_collisions"])
        self.assertEqual(
            next(item for item in validation["checks"] if item["id"] == "WBS-02")["status"],
            "fail",
        )

    def test_acceptance_heading_aliases_are_recognized(self) -> None:
        bundle = service.generate_from_spec(
            "# 设备\n\n- 系统必须支持登录。\n\n## 验收要求\n\n- 正确密码可以登录。",
            project_name="设备",
            source_name="device-acceptance.md",
        )
        self.assertEqual(bundle.task_plan["validation_result"]["acceptance_total"], 1)

    def test_forged_source_quote_is_rejected(self) -> None:
        plan = plan_from_taskplan(json.loads(json.dumps(self.bundle.task_plan)))
        target = next(node for node in plan["nodes"] if node.get("source_refs"))
        target["source_refs"] = [
            {
                "section": target["source_refs"][0].get("section", ""),
                "path": target["source_refs"][0].get("path", ""),
                "line": 1,
                "quote": "这条摘录并不存在于输入规格中。",
                "derived": False,
            }
        ]
        rebuilt = resequence(plan)
        validation = rebuilt["task_decomposition"]["validation_result"]
        self.assertFalse(validation["passed"])
        self.assertTrue(validation["unverified_source_refs"])
        self.assertEqual(
            next(item for item in validation["checks"] if item["id"] == "WBS-03")["status"],
            "fail",
        )

    def test_verification_map_uses_one_primary_task_per_requirement(self) -> None:
        requirement = RequirementFact(
            requirement_id="R1",
            name="登录",
            acceptance=[{"id": "AC-1", "text": "正确密码可以登录"}],
        )
        context = HandoffContext(project_name="登录", requirements=[requirement])
        generated = SimpleNamespace(
            plan=SimpleNamespace(
                tasks=[
                    SimpleNamespace(
                        id="T1",
                        phase="verification",
                        tags=[],
                        requirement_ids=["R1"],
                        title="登录验证",
                        description="验证登录",
                        verification_statement="登录",
                        acceptance=[],
                    ),
                    SimpleNamespace(
                        id="T2",
                        phase="verification",
                        tags=[],
                        requirement_ids=["R1"],
                        title="锁定验证",
                        description="验证锁定",
                        verification_statement="锁定",
                        acceptance=[],
                    ),
                ]
            )
        )
        mapping = service._verification_map(generated, context)
        self.assertEqual(len(mapping["requirements"]["R1"]["task_ids"]), 1)


    def test_generic_spec_never_echoes_composed_design_tables_as_source(self) -> None:
        text = (
            "# 通用规格\n\n"
            "## Requirements\n"
            "- The service must keep audit records for every request.\n"
            "- The service must reject requests without a tenant id.\n"
        )
        bundle = service.generate_from_spec(text, project_name="通用规格", source_name="generic.md")
        normalized_source = " ".join(text.split())
        for task in bundle.task_plan["tasks"]:
            for ref in task.get("source_refs") or []:
                section = str(ref.get("section") or "")
                quote = " ".join(str(ref.get("quote") or "").split())
                self.assertNotIn("软件设计规格", section)
                if quote and not ref.get("derived"):
                    self.assertIn(quote, normalized_source)


if __name__ == "__main__":
    unittest.main()
