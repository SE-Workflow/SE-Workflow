"""统一 /api/v1 入口测试。"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app import app

FIXTURE = (
    Path(__file__).resolve().parent.parent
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

    def test_task_backend_proxy(self) -> None:
        with patch("api_gateway.ensure_task_backend"), patch(
            "api_gateway.task_call", return_value={"status": "ok"}
        ):
            response = self.client.get("/api/v1/task-plans/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])

    def test_task_plan_import(self) -> None:
        task_plan = json.loads(FIXTURE.read_text(encoding="utf-8"))
        with patch("api_gateway.ensure_task_backend"), patch(
            "api_gateway.task_call", return_value=task_plan
        ):
            response = self.client.post(
                "/api/v1/task-plans/import",
                json={"task_plan_id": task_plan["plan_id"]},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()["data"]
        self.assertTrue(payload["plan_id"])
        self.assertEqual(payload["task_plan_id"], task_plan["plan_id"])


if __name__ == "__main__":
    unittest.main()
