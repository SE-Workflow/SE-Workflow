"""测试板块与 M2/M3/M4 参考实现冒烟测试。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
REFERENCE_ROOT = ROOT / "reference" / "m2_m4"
if str(REFERENCE_ROOT) not in sys.path:
    sys.path.insert(0, str(REFERENCE_ROOT))

import assign  # noqa: E402
import executor  # noqa: E402
import taskdoc  # noqa: E402
import backend.app.main as app_module  # noqa: E402
from backend.app.main import app  # noqa: E402


class TestingPageTests(unittest.TestCase):
    def test_testing_page(self) -> None:
        client = app.test_client()
        response = client.get("/testing")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', html)
        self.assertIn("SE Workflow Studio", html)

    def test_workspace_serves_frontend_shell(self) -> None:
        html = app.test_client().get("/").get_data(as_text=True)
        self.assertIn('<div id="root"></div>', html)

    def test_demo_cases_api(self) -> None:
        response = app.test_client().get("/api/demo-cases")
        self.assertEqual(response.status_code, 200)
        cases = response.get_json()["cases"]
        self.assertIn("daily-todo", {case["id"] for case in cases})
        case = next(case for case in cases if case["id"] == "daily-todo")
        self.assertTrue(case["title"])
        self.assertTrue(case["summary"])
        self.assertTrue(case["steps"])
        self.assertNotIn("directory", case)
        self.assertNotIn("workspace", case)

    def test_demo_case_handoff_routes_to_m5_v2_planner(self) -> None:
        client = app.test_client()
        entry = client.get("/demo/daily-todo")
        self.assertEqual(entry.status_code, 302)
        run_id = "e5957a3d3d765ac39ff282445eae9153"
        snap = client.get(f"/api/requirements/runs/{run_id}")
        self.assertEqual(snap.status_code, 200)
        handoff = snap.get_json()["handoff"]
        self.assertEqual(handoff["kind"], "demo_case")
        self.assertEqual(
            handoff["url"],
            f"/tools/planner?run={run_id}&version=1&design=1",
        )
        self.assertIsNone(handoff["plan_id"])
        planner_resp = client.get(handoff["url"])
        self.assertEqual(planner_resp.status_code, 302)
        self.assertIn("/tools/decomposition?", planner_resp.headers["Location"])

    def test_testing_summary_api_without_data(self) -> None:
        missing = ROOT / "data" / "_test_quality_summary_missing.json"
        with patch.object(app_module, "QUALITY_SUMMARY_FILE", missing):
            payload = app.test_client().get("/api/testing/summary").get_json()
        self.assertFalse(payload["available"])

    def test_testing_summary_api_with_data(self) -> None:
        summary_path = ROOT / "data" / "_test_quality_summary.json"
        summary = {
            "schema_version": 1,
            "generated_at": "2026-12-18T15:00:00+08:00",
            "suites": [
                {"name": "平台", "label": "平台与 V5 引擎", "collected": 329, "passed": 329}
            ],
            "total_collected": 329,
            "total_passed": 329,
            "skipped": 0,
            "failed": False,
        }
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary), encoding="utf-8")
        try:
            with patch.object(app_module, "QUALITY_SUMMARY_FILE", summary_path):
                payload = app.test_client().get("/api/testing/summary").get_json()
        finally:
            summary_path.unlink(missing_ok=True)
        self.assertTrue(payload["available"])
        self.assertEqual(payload["total_collected"], 329)
        self.assertEqual(payload["suites"][0]["label"], "平台与 V5 引擎")


class ReferenceModulesSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from backend.shared.engine import generate
        from backend.shared.config import load_settings

        cls.plan = generate("我要做一个小红书", settings=load_settings(), force_mock=True)

    def test_taskdoc_assignment_execution_chain(self) -> None:
        docs = taskdoc.build_task_docs(self.plan)
        self.assertEqual(len(docs["docs"]), len(self.plan["nodes"]))
        self.assertTrue(taskdoc.render_markdown(docs).startswith("# 任务文档"))

        assignment = assign.assign(self.plan)
        self.assertEqual(len(assignment["assignments"]), len(self.plan["nodes"]))
        self.assertGreaterEqual(assignment["waves"], 1)

        result = executor.run(self.plan, assignment)
        self.assertEqual(len(result["tasks"]), len(self.plan["nodes"]))
        self.assertGreaterEqual(result["counts"]["succeeded"], 1)
        timeline = executor.build_timeline(result)
        self.assertIn("rows", timeline)


if __name__ == "__main__":
    unittest.main()
