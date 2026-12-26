"""平台层任务分解入口回归：只保留 M5 V2，旧 V1 入口已下线。"""

from __future__ import annotations

import unittest

from backend.app.main import app


class TaskPlanPlatformTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()

    def test_planner_context_is_v2_only(self) -> None:
        response = self.client.get("/api/planner/context")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIn("form", payload)
        self.assertNotIn("input_mode", payload["form"])
        self.assertNotIn("input_modes", payload)
        self.assertIn("granularities", payload)
        self.assertIsInstance(payload["plans"], list)
        self.assertTrue(all(row.get("kind") == "m5_v2" for row in payload["plans"]))

    def test_planner_and_decomposition_pages_render_react_shell(self) -> None:
        for path in ("/tools/planner", "/tools/decomposition"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn('<div id="root"></div>', response.get_data(as_text=True))

    def test_legacy_v1_http_entries_are_gone(self) -> None:
        for path, expected in (
            ("/api/planner/generate", 404),
            ("/api/planner/decomposition", 404),
            ("/tools/planner/from-spec", 404),
            ("/tools/planner/decomposition", 404),
            ("/tools/planner", 405),
        ):
            response = self.client.post(path, json={"spec_text": "- FR-001 必须登录。"})
            self.assertEqual(response.status_code, expected, path)

        imported = self.client.get("/tools/taskplan/course-demo/import")
        self.assertEqual(imported.status_code, 404)

    def test_legacy_result_url_renders_offline_page_and_task_decomposition_api_is_gone(self) -> None:
        legacy_id = "a" * 32
        page = self.client.get(f"/result/{legacy_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn('<div id="root"></div>', page.get_data(as_text=True))
        api = self.client.get(f"/api/plan/{legacy_id}/task-decomposition")
        self.assertEqual(api.status_code, 404)

    def test_planner_context_has_no_legacy_generate_url(self) -> None:
        # context 接口仍服务于 V2 设计交接，但不再暴露旧同步生成入口。
        response = self.client.get("/api/planner/decomposition/context?run=not-a-run&version=1")
        self.assertEqual(response.status_code, 409)

    def test_v2_workflow_api_is_mounted_in_studio(self) -> None:
        contract = self.client.get("/api/v1/task-plans/workflows/contract")
        self.assertEqual(contract.status_code, 200, contract.get_data(as_text=True))
        payload = contract.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("actions", payload["data"])


if __name__ == "__main__":
    unittest.main()