"""统一 /api/v1 入口测试。"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from backend.app.main import app

FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "backend"
    / "integrations"
    / "se_workflow_studio"
    / "fixtures"
    / "course-demo"
    / "TaskPlan.json"
)


class ApiV1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()
        self.old_key = os.environ.get("API_ACCESS_KEY")

    def tearDown(self) -> None:
        if self.old_key is None:
            os.environ.pop("API_ACCESS_KEY", None)
        else:
            os.environ["API_ACCESS_KEY"] = self.old_key

    def test_catalog_openapi_and_docs(self) -> None:
        catalog = self.client.get("/api/v1")
        self.assertEqual(catalog.status_code, 200)
        payload = catalog.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("endpoints", payload["data"])
        self.assertIn("/api/v1/plans/analyze", {item["path"] for item in payload["data"]["endpoints"]})

        spec = self.client.get("/api/v1/openapi.json")
        self.assertEqual(spec.status_code, 200)
        data = spec.get_json()
        self.assertEqual(data["openapi"], "3.1.0")
        self.assertIn("/plans/analyze", data["paths"])

        docs = self.client.get("/api/v1/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("SE Workflow Studio API", docs.get_data(as_text=True))

    def test_analyze_returns_unified_envelope(self) -> None:
        response = self.client.post(
            "/api/v1/plans/analyze",
            json={"requirement": "我要做一个小红书", "mock": True},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("plan_id", payload["data"])
        self.assertIn("plan", payload["data"])

    def test_api_key_auth(self) -> None:
        os.environ["API_ACCESS_KEY"] = "v1-test-key"
        unauthorized = self.client.post(
            "/api/v1/plans/analyze",
            json={"requirement": "我要做一个小红书", "mock": True},
        )
        self.assertEqual(unauthorized.status_code, 401)
        self.assertFalse(unauthorized.get_json()["ok"])

        authorized = self.client.post(
            "/api/v1/plans/analyze",
            headers={"X-API-Key": "v1-test-key"},
            json={"requirement": "我要做一个小红书", "mock": True},
        )
        self.assertEqual(authorized.status_code, 200)
        self.assertTrue(authorized.get_json()["ok"])
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)

    def test_task_backend_health(self) -> None:
        response = self.client.get("/api/v1/task-plans/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()["data"]
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["engine"], "spec2plan")
        self.assertEqual(payload["taskplan_schema_version"], "1.0.0")
        self.assertIn("spec2plan-taskplan@", payload["generator"])

    def test_task_plan_from_spec_accepts_verification_plan(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": (
                    "# 登录设计\n\n## 需求\n\n"
                    "- FR-001 系统必须支持邮箱登录。"
                    "验收：登录成功返回 200，错误密码返回 401。\n"
                    "- FR-002 系统必须记录登录审计日志。"
                    "验收：审计日志包含用户、时间、结果。\n"
                ),
                "project_name": "登录",
                "verification_plan": {
                    "requirements": {
                        "FR-001": {
                            "method": "Test",
                            "statement": "登录成功返回 200，错误密码返回 401。",
                            "commands": ["pytest tests/test_login.py"],
                        },
                        "FR-002": {
                            "method": "Inspection",
                            "statement": "审计日志包含用户、时间、结果。",
                        },
                    }
                },
                "scope_map": {"FR-001": ["src/auth/"]},
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()["data"]
        validation = payload["task_plan"]["validation_result"]
        self.assertGreaterEqual(validation["acceptance_total"], 2)
        tasks = payload["task_plan"]["tasks"]
        automated = [
            task for task in tasks
            if task["phase"] == "verification" and task.get("verification_commands")
        ]
        self.assertTrue(automated)
        implementation = [
            task for task in tasks
            if "FR-001" in (task.get("requirement_ids") or [])
            and task["phase"] == "implementation"
        ]
        self.assertTrue(implementation)
        self.assertTrue(
            any("src/auth/" in task.get("scope_paths", []) for task in implementation)
        )

    def test_task_plan_from_spec_rejects_malformed_verification_plan(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": "# 登录设计\n\n- FR-001 系统必须支持邮箱登录。",
                "verification_plan": {
                    "requirements": {
                        "FR-001": {
                            "method": "Test",
                            "statement": "登录成功。",
                            "unsupported": "runner",
                        }
                    }
                },
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("不支持", response.get_json()["error"])

    def test_task_plan_from_spec_accepts_acceptance_contract(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": (
                    "# 登录设计\n\n## 需求\n\n"
                    "- FR-001 系统必须支持邮箱登录，并在成功后返回会话 Cookie。\n"
                ),
                "project_name": "登录",
                "acceptance_contract": {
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
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()["data"]
        validation = payload["task_plan"]["validation_result"]
        self.assertEqual(validation["acceptance_total"], 1)
        self.assertEqual(validation["release_baseline"]["status"], "ready")
        source = payload["task_plan"]["source"]["requirements"][0]
        self.assertEqual(
            source["acceptance"][0]["text"],
            "登录成功返回 200 且包含会话 Cookie",
        )

    def test_task_plan_from_spec_rejects_malformed_acceptance_contract(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": "# 登录设计\n\n- FR-001 系统必须支持邮箱登录。",
                "acceptance_contract": {
                    "requirements": {"FR-001": [{"text": "", "method": "Test"}]}
                },
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("验收", response.get_json()["error"])

    def test_task_plan_from_spec_rejects_unknown_acceptance_requirement(self) -> None:
        response = self.client.post(
            "/api/v1/task-plans/from-spec",
            json={
                "spec_text": "# 登录设计\n\n## 需求\n\n- FR-001 系统必须支持邮箱登录。\n",
                "acceptance_contract": {
                    "requirements": {"FR-999": ["不存在的验收"]}
                },
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("未知需求 ID", response.get_json()["error"])

    def test_task_plan_import(self) -> None:
        task_plan = json.loads(FIXTURE.read_text(encoding="utf-8"))
        response = self.client.post(
            "/api/v1/task-plans/import",
            json={"task_plan": task_plan},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()["data"]
        self.assertTrue(payload["plan_id"])
        self.assertEqual(payload["task_plan_id"], task_plan["plan_id"])
        fetched = self.client.get(f"/api/v1/task-plans/{payload['plan_id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(len(fetched.get_json()["data"]["tasks"]), len(task_plan["tasks"]))


if __name__ == "__main__":
    unittest.main()
