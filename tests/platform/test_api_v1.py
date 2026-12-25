"""统一 /api/v1 入口测试（M5 V2 为唯一任务分解入口）。"""

from __future__ import annotations

import os
import unittest

from backend.app.main import app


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
        paths = {item["path"] for item in payload["data"]["endpoints"]}
        self.assertIn("/api/v1/task-plans/workflows", paths)

        spec = self.client.get("/api/v1/openapi.json")
        self.assertEqual(spec.status_code, 200)
        data = spec.get_json()
        self.assertEqual(data["openapi"], "3.1.0")
        self.assertIn("/task-plans/workflows", data["paths"])
        self.assertNotIn("/task-plans/from-spec", data["paths"])
        self.assertNotIn("/task-plans/generate", data["paths"])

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

    def test_task_backend_health_is_m5_only(self) -> None:
        response = self.client.get("/api/v1/task-plans/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()["data"]
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["engine"], "spec2plan-m5-v2")
        self.assertEqual(payload["taskplan_schema_version"], "2.0.0")
        self.assertEqual(payload["generator"], "graph_workflow@2")

    def test_model_routing_read_endpoint(self) -> None:
        response = self.client.get("/api/v1/model-routing")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("purposes", payload["data"])

    def test_legacy_task_plan_endpoints_are_gone(self) -> None:
        for path in (
            "/api/v1/task-plans/from-spec",
            "/api/v1/task-plans/generate",
            "/api/v1/task-plans/import",
        ):
            response = self.client.post(path, json={"spec_text": "- FR-001 必须登录。"})
            self.assertIn(response.status_code, (404, 405), path)


if __name__ == "__main__":
    unittest.main()