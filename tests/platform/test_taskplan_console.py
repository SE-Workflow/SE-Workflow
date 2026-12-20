"""独立任务分解与编排控制台：输入、生成、下载。"""

from __future__ import annotations

import io
import json
import re
import unittest

from backend.app.main import app

MARKDOWN_SPEC = (
    "# 账号服务设计规格\n\n"
    "## 需求\n\n"
    "- FR-001 系统必须支持邮箱登录。验收：正确密码返回 200，错误密码返回 401。\n"
    "- FR-002 系统必须记录登录审计日志。验收：审计日志包含用户、时间与结果。\n"
)

HANDOFF = {
    "workflow_id": "a" * 32,
    "run_mode": "mock",
    "requirements_version": 1,
    "design_version": 1,
    "design_digest": "digest",
    "project_name": "请假审批",
    "design_content": "## 总体设计\n\n登记与审批两个模块。\n",
    "design_modules": [
        {
            "design_id": "DES-001",
            "name": "登记",
            "requirement_ids": ["FR-001"],
            "responsibilities": ["登记申请"],
            "interfaces": ["审批服务"],
        },
        {
            "design_id": "DES-002",
            "name": "审批",
            "requirement_ids": ["FR-002"],
            "responsibilities": ["处理审批"],
            "interfaces": ["通知服务"],
        },
    ],
    "traceability": {"FR-001": ["DES-001"], "FR-002": ["DES-002"]},
}

SPEC = {
    "project_id": "a" * 32,
    "version": 1,
    "overview": {"product_name": "请假审批", "core_value": "让请假申请可追踪"},
    "requirements": [
        {
            "requirement_id": "FR-001",
            "details": {
                "name": "提交请假申请",
                "description": "员工填写起止时间并提交，系统校验时间冲突。",
                "priority": "P0",
                "module": "登记",
            },
            "tests": [{"test_id": "AC-FR-001-01", "criterion": "时间冲突时拒绝提交。"}],
        },
        {
            "requirement_id": "FR-002",
            "details": {
                "name": "主管审批",
                "description": "主管查看申请并给出结论。",
                "priority": "P1",
                "module": "审批",
            },
            "tests": [{"test_id": "AC-FR-002-01", "criterion": "审批结果对员工可见。"}],
        },
    ],
}

PLAN_ID_RE = re.compile(r"/tools/taskplan/([A-Za-z0-9_-]{4,40})/download/")

SDD_SPEC = (
    "# 软件设计规格 SDD-001\n\n依据需求 SRS-001 · Mock\n\n"
    "## 目标与实现约束\n\n- 必须离线可用\n\n"
    "## 模块划分\n\n"
    "### DES-001 录入课程\n\n**职责**\n\n- 校验时间冲突\n\n"
    "**接口**\n\n- 接收业务输入\n\n**依赖模块**\n\n暂无记录。\n\n"
    "**关联需求**\n\n- FR-001\n\n**验收**\n\n- 冲突时保留旧记录。\n\n"
    "### DES-002 安排考试提醒\n\n**职责**\n\n- 保存考试待办\n\n"
    "**接口**\n\n- 接收业务输入\n\n**依赖模块**\n\n暂无记录。\n\n"
    "**关联需求**\n\n- NFR-001\n\n**验收**\n\n- 关闭通知权限后仍保存待办。\n"
)


class TaskplanConsoleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()

    def test_planner_page_is_frontend_shell(self) -> None:
        response = self.client.get("/tools/planner")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', body)

    def test_planner_context_api(self) -> None:
        response = self.client.get("/api/planner/context")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["form"]["source_name"], "spec.md")
        self.assertEqual(payload["form"]["input_mode"], "auto")
        self.assertEqual(payload["form"]["granularity"], "medium")
        self.assertIn("spec_text", payload["form"])
        self.assertIn("acceptance_contract", payload["form"])
        self.assertIn("verification_plan", payload["form"])
        self.assertIn("scope_map", payload["form"])
        self.assertEqual(
            [item["value"] for item in payload["granularities"]],
            ["coarse", "medium", "fine"],
        )
        self.assertEqual(
            [item["value"] for item in payload["input_modes"]],
            ["auto", "markdown", "handoff"],
        )
        self.assertEqual(payload["max_chars"], 2_000_000)

    def test_planner_generate_api_returns_workbench_redirect(self) -> None:
        response = self.client.post(
            "/api/planner/generate",
            data={
                "spec_text": MARKDOWN_SPEC,
                "project_name": "账号服务",
                "source_name": "custom-spec.md",
                "input_mode": "auto",
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertTrue(payload["plan_id"])
        self.assertTrue(payload["redirect"].startswith("/result/"))
        self.assertIn("last_task_plan=", response.headers.get("Set-Cookie", ""))

    def test_planner_generate_api_reports_validation_errors(self) -> None:
        response = self.client.post("/api/planner/generate", data={"spec_text": "  "})
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "请把模块 1 输出的设计规格粘贴到输入框",
            response.get_json()["error"],
        )

    def test_legacy_console_page_redirects_to_unified_planner(self) -> None:
        response = self.client.get("/tools/taskplan")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/tools/planner"))

    def test_unified_planner_accepts_module1_and_opens_workbench(self) -> None:
        response = self.client.post(
            "/tools/planner",
            data={
                "spec_text": SDD_SPEC,
                "project_name": "学习助手",
                "source_name": "SDD-001.md",
                "input_mode": "auto",
            },
        )
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        location = response.headers["Location"]
        self.assertIn("/result/", location)
        result = self.client.get(location)
        self.assertEqual(result.status_code, 200)
        body = result.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', body)
        plan_id = location.split("#", 1)[0].rstrip("/").split("/")[-1]
        panel = self.client.get(
            f"/api/plan/{plan_id}/task-decomposition"
        ).get_json()
        self.assertIn("tasks_md", panel["downloads"])

    def test_unified_planner_accepts_custom_spec(self) -> None:
        response = self.client.post(
            "/tools/planner",
            data={
                "spec_text": MARKDOWN_SPEC,
                "project_name": "账号服务",
                "source_name": "custom-spec.md",
                "input_mode": "auto",
            },
        )
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        self.assertIn("/result/", response.headers["Location"])

    def test_markdown_spec_generates_and_downloads(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": MARKDOWN_SPEC,
                "project_name": "账号服务",
                "source_name": "design-spec.md",
                "input_mode": "auto",
                "granularity": "medium",
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn("任务分解文档", body)
        self.assertIn("任务编排文档", body)
        self.assertIn("设计规格 Markdown", body)
        match = PLAN_ID_RE.search(body)
        self.assertIsNotNone(match, "页面必须给出可下载的计划链接")
        assert match is not None
        plan_id = match.group(1)

        tasks = self.client.get(f"/tools/taskplan/{plan_id}/download/tasks")
        self.assertEqual(tasks.status_code, 200)
        self.assertIn("attachment", tasks.headers["Content-Disposition"])
        self.assertIn("任务分解", tasks.get_data(as_text=True))

        orchestration = self.client.get(
            f"/tools/taskplan/{plan_id}/download/orchestration"
        )
        self.assertEqual(orchestration.status_code, 200)
        self.assertIn("编排", orchestration.get_data(as_text=True))

        plan_json = self.client.get(f"/tools/taskplan/{plan_id}/download/json")
        self.assertEqual(plan_json.status_code, 200)
        payload = json.loads(plan_json.get_data(as_text=True))
        self.assertIn("tasks", payload)

        archive = self.client.get(f"/tools/taskplan/{plan_id}/download/zip")
        self.assertEqual(archive.status_code, 200)
        self.assertEqual(archive.mimetype, "application/zip")

    def test_module1_handoff_json_is_accepted(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": json.dumps({"handoff": HANDOFF, "spec": SPEC}, ensure_ascii=False),
                "input_mode": "auto",
                "granularity": "medium",
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn("模块 1 交接 JSON", body)

    def test_handoff_only_json_explains_missing_spec(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={"spec_text": json.dumps(HANDOFF, ensure_ascii=False), "input_mode": "auto"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("没有需求表", response.get_data(as_text=True))

    def test_module1_design_spec_keeps_module_acceptance(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": SDD_SPEC,
                "project_name": "学习助手",
                "source_name": "SDD-001.md",
                "input_mode": "auto",
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn("计划审计：有条件通过", body)
        self.assertIn("模块 1 SDD Markdown", body)
        match = PLAN_ID_RE.search(body)
        self.assertIsNotNone(match)
        assert match is not None
        plan_json = self.client.get(
            f"/tools/taskplan/{match.group(1)}/download/json"
        )
        payload = json.loads(plan_json.get_data(as_text=True))
        validation = payload["validation_result"]
        self.assertEqual(validation["requirements_total"], 2)
        self.assertEqual(validation["acceptance_total"], 2)
        self.assertEqual(validation["acceptance_covered"], 2)
        self.assertEqual(payload["source"]["document_id"], "SDD-001")
        self.assertEqual(payload["source"]["status"], "unknown")
        ids = {
            requirement_id
            for task in payload["tasks"]
            for requirement_id in (task.get("requirement_ids") or [])
        }
        self.assertNotIn("DES-001", ids)
        self.assertIn("FR-001", ids)

    def test_uploaded_module1_file_uses_filename_and_generates(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "project_name": "学习助手",
                "input_mode": "auto",
                "spec_file": (io.BytesIO(SDD_SPEC.encode("utf-8")), "SDD-001.md"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn("模块 1 SDD Markdown", body)
        match = PLAN_ID_RE.search(body)
        self.assertIsNotNone(match)
        assert match is not None
        payload = json.loads(
            self.client.get(f"/tools/taskplan/{match.group(1)}/download/json").get_data(
                as_text=True
            )
        )
        self.assertEqual(payload["source"]["filename"], "SDD-001.md")

    def test_empty_input_returns_error_page(self) -> None:
        response = self.client.post("/tools/taskplan", data={"spec_text": "  "})
        self.assertEqual(response.status_code, 400)
        self.assertIn("请把模块 1 输出的设计规格粘贴到输入框", response.get_data(as_text=True))

    def test_acceptance_contract_is_available_in_planner_context(self) -> None:
        response = self.client.get("/api/planner/context")
        self.assertEqual(response.status_code, 200)
        self.assertIn("acceptance_contract", response.get_json()["form"])

    def test_main_planner_acceptance_contract_enters_workbench(self) -> None:
        spec = "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n"
        response = self.client.post(
            "/tools/planner",
            data={
                "spec_text": spec,
                "project_name": "登录",
                "acceptance_contract": json.dumps(
                    {
                        "requirements": {
                            "FR-001": [
                                {
                                    "text": "登录成功返回 200 且包含会话 Cookie",
                                    "method": "Test",
                                    "commands": ["pytest tests/test_auth.py -q"],
                                }
                            ]
                        }
                    }
                ),
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', body)
        plan_id = response.request.path.rstrip("/").split("/")[-1]
        plan = self.client.get(f"/api/plan/{plan_id}").get_json()["plan"]
        serialized = json.dumps(plan, ensure_ascii=False)
        self.assertIn("登录成功返回 200 且包含会话 Cookie", serialized)
        self.assertIn("可作为发布基线", serialized)

    def test_acceptance_contract_from_console_reaches_taskplan(self) -> None:
        spec = "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n"
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": spec,
                "project_name": "登录",
                "acceptance_contract": json.dumps(
                    {
                        "requirements": {
                            "FR-001": [
                                {
                                    "text": "登录成功返回 200 且包含会话 Cookie",
                                    "method": "Test",
                                    "commands": ["pytest tests/test_auth.py -q"],
                                }
                            ]
                        }
                    }
                ),
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_data(as_text=True)
        self.assertIn("登录成功返回 200 且包含会话 Cookie", body)
        self.assertIn("可作为发布基线", body)

    def test_malformed_acceptance_contract_is_rejected(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": MARKDOWN_SPEC,
                "acceptance_contract": "{not json",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("人工验收契约 不是合法 JSON", response.get_data(as_text=True))

    def test_malformed_verification_plan_is_rejected(self) -> None:
        response = self.client.post(
            "/tools/taskplan",
            data={
                "spec_text": MARKDOWN_SPEC,
                "verification_plan": "{not json",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("人工验证计划 不是合法 JSON", response.get_data(as_text=True))

    def test_missing_plan_download_returns_message(self) -> None:
        response = self.client.get("/tools/taskplan/not-a-plan/download/tasks")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
