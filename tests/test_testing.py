"""测试板块与 M2/M3/M4 参考实现冒烟测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for folder in ("02taskdoc_project", "03assignment_project", "04execution_project"):
    path = str(ROOT / folder)
    if path not in sys.path:
        sys.path.insert(0, path)

import assign  # noqa: E402
import executor  # noqa: E402
import taskdoc  # noqa: E402
from backend.app.main import app  # noqa: E402


class TestingPageTests(unittest.TestCase):
    def test_testing_page(self) -> None:
        client = app.test_client()
        response = client.get("/testing")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("测试与质量", html)
        self.assertIn("合计用例", html)
        self.assertIn("用例数为当前收集值", html)
        self.assertIn("run_tests.bat", html)

    def test_workspace_has_testing_entry(self) -> None:
        html = app.test_client().get("/").get_data(as_text=True)
        self.assertIn('href="/testing"', html)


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
