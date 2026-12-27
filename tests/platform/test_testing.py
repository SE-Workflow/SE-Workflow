"""测试板块回归测试。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]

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


if __name__ == "__main__":
    unittest.main()
