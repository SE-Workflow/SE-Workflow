"""FR-005 文档交付物测试：项目根目录 README 必须存在且提供可执行的启动步骤。

对应验收标准：「README 提供启动步骤」。
本文件只做静态断言（不启动服务、不联网），保证 README 不会在后续改动中被删空或
丢失关键启动信息。
"""

from __future__ import annotations

import os
import re
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README_PATH = os.path.join(BASE_DIR, "README.md")


class ReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.exists(README_PATH):
            raise AssertionError("项目根目录缺少 README.md（FR-005 交付物）")
        with open(README_PATH, encoding="utf-8") as fh:
            cls.text = fh.read()

    # ---------------- 存在性与基本形态 ----------------
    def test_readme_exists_at_project_root(self):
        self.assertTrue(os.path.isfile(README_PATH))
        self.assertGreater(os.path.getsize(README_PATH), 500, "README 内容过短，疑似占位")

    def test_readme_is_not_the_design_index(self):
        """根 README 必须是项目说明，而不是 T01 设计工作包索引。"""
        self.assertNotIn("设计工作包（T01）", self.text)
        self.assertIn("每日待办", self.text)

    # ---------------- 启动步骤 ----------------
    def test_readme_has_install_step(self):
        self.assertIn("pip install -r requirements.txt", self.text)
        self.assertIn("requirements.txt", self.text)

    def test_readme_has_start_command(self):
        self.assertIn("python app.py", self.text)

    def test_readme_states_fixed_address(self):
        self.assertIn("http://127.0.0.1:5050", self.text)

    def test_readme_has_start_section_heading(self):
        headings = re.findall(r"^#{1,3} .*$", self.text, flags=re.MULTILINE)
        self.assertTrue(
            any("启动" in h for h in headings),
            f"README 缺少「启动」章节标题，实际标题：{headings}",
        )

    def test_readme_documents_environment_variables(self):
        for name in ("TODO_DB_PATH", "TODO_HOST", "TODO_PORT"):
            self.assertIn(name, self.text, f"README 未说明环境变量 {name}")

    def test_readme_documents_default_db_file(self):
        self.assertIn("data/todo.db", self.text)

    # ---------------- 测试运行方式 ----------------
    def test_readme_documents_pytest_command(self):
        self.assertIn("python -m pytest -q", self.text)

    def test_readme_documents_smoke_script(self):
        self.assertIn("python tests/smoke_server.py", self.text)

    # ---------------- 需求覆盖说明 ----------------
    def test_readme_covers_all_requirements(self):
        for req in ("FR-001", "FR-002", "FR-003", "FR-004", "FR-005", "NFR-001"):
            self.assertIn(req, self.text, f"README 未提及需求 {req}")

    def test_readme_lists_test_evidence_files(self):
        for path in (
            "tests/test_tasks_api.py",
            "tests/test_completion.py",
            "tests/test_persistence.py",
            "tests/test_reminder_frontend.py",
        ):
            self.assertIn(path, self.text, f"README 未列出测试文件 {path}")

    def test_readme_mentions_reminder_one_shot_semantics(self):
        self.assertIn("一次性", self.text)
        self.assertIn("不补发", self.text)

    # ---------------- 文档中引用的路径真实存在 ----------------
    def test_referenced_paths_exist(self):
        """README 中出现的仓库内路径必须真实存在（防止文档与代码脱节）。"""
        candidates = [
            "app.py",
            "requirements.txt",
            "todo/db.py",
            "todo/schema.sql",
            "todo/service.py",
            "templates/index.html",
            "static/app.js",
            "static/app.css",
            "tests/support.py",
            "tests/test_tasks_api.py",
            "tests/test_completion.py",
            "tests/test_reminders.py",
            "tests/test_reminder_frontend.py",
            "tests/test_persistence.py",
            "tests/test_fr004_persistence.py",
            "tests/test_nfr001_stack.py",
            "tests/test_page.py",
            "tests/test_readme.py",
            "tests/smoke_server.py",
            "tests/js/reminder_harness.js",
            "docs/design/README.md",
            "docs/design/01-architecture.md",
            "docs/design/02-api-contract.md",
            "docs/design/03-data-and-state.md",
        ]
        for rel in candidates:
            # 目录树里用 `├── ` 前缀书写，因此只断言文件名出现在 README 中
            self.assertIn(os.path.basename(rel), self.text, f"README 未引用 {rel}")
            self.assertTrue(
                os.path.exists(os.path.join(BASE_DIR, rel)),
                f"README 引用的路径不存在：{rel}",
            )


if __name__ == "__main__":
    unittest.main()
