"""页面与静态资源测试：中文界面、本地资源、前端交互钩子（FR-001 界面层证据）。"""

from __future__ import annotations

import os
import re
import unittest

from tests.support import AppTestCase

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PageTests(AppTestCase):
    def test_index_page_is_chinese(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('lang="zh-CN"', html)
        self.assertIn("每日待办", html)
        self.assertIn("任务列表", html)

    def test_index_page_has_form_and_list_hooks(self):
        html = self.client.get("/").get_data(as_text=True)
        for hook in ['id="task-form"', 'id="title"', 'id="note"', 'id="remind_at"', 'id="task-list"']:
            self.assertIn(hook, html, f"页面缺少交互钩子 {hook}")

    def test_static_assets_are_served(self):
        for path in ["/static/app.js", "/static/app.css"]:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200, path)
            res.close()

    def test_no_external_resources_in_templates_and_static(self):
        pattern = re.compile(r"https?://")
        for folder in ["templates", "static"]:
            for name in os.listdir(os.path.join(BASE_DIR, folder)):
                path = os.path.join(BASE_DIR, folder, name)
                if not os.path.isfile(path):
                    continue
                with open(path, encoding="utf-8") as fh:
                    content = fh.read()
                self.assertIsNone(
                    pattern.search(content), f"{folder}/{name} 不应引用外部资源"
                )


class FrontendContractTests(unittest.TestCase):
    """前端脚本必须实现 FR-001 的四个交互动作（静态契约检查）。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(BASE_DIR, "static", "app.js"), encoding="utf-8") as fh:
            cls.js = fh.read()

    def test_js_calls_task_endpoints(self):
        self.assertIn("'/api/tasks'", self.js)
        self.assertIn("request('GET', API)", self.js)
        self.assertIn("request('POST', API, payload)", self.js)
        self.assertIn("request('PUT', API + '/' + state.editingId, payload)", self.js)
        self.assertIn("request('DELETE', API + '/' + task.id)", self.js)

    def test_js_renders_list_and_edit_delete_buttons(self):
        self.assertIn("task-list", self.js)
        self.assertIn("'编辑'", self.js)
        self.assertIn("'删除'", self.js)
        self.assertIn("'添加任务'", self.js)
        self.assertIn("'保存修改'", self.js)

    def test_js_uses_text_content_for_user_data(self):
        """用户输入必须用 textContent 渲染，避免 HTML 注入。"""
        self.assertIn("textContent", self.js)
        self.assertNotIn("innerHTML", self.js)


class CompletionFrontendContractTests(unittest.TestCase):
    """FR-002 界面层契约：复选框勾选 → PATCH completion → 回读刷新。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(BASE_DIR, "static", "app.js"), encoding="utf-8") as fh:
            cls.js = fh.read()
        with open(os.path.join(BASE_DIR, "static", "app.css"), encoding="utf-8") as fh:
            cls.css = fh.read()

    def test_js_renders_checkbox_bound_to_completed(self):
        self.assertIn("checkbox.type = 'checkbox'", self.js)
        self.assertIn("checkbox.checked = !!task.completed", self.js)
        self.assertIn("checkbox.addEventListener('change'", self.js)

    def test_js_calls_completion_endpoint(self):
        self.assertIn("'/completion'", self.js)
        self.assertIn("request('PATCH', API + '/' + task.id + '/completion'", self.js)
        self.assertIn("{ completed: completed }", self.js)

    def test_js_shows_completed_status_text(self):
        """勾选完成后任务显示「已完成」，恢复后显示「未完成」。"""
        self.assertIn("'已完成'", self.js)
        self.assertIn("'未完成'", self.js)
        self.assertIn("task-status", self.js)

    def test_js_marks_done_row_and_reloads_after_toggle(self):
        self.assertIn("' done'", self.js)
        self.assertIn("function toggleCompleted", self.js)
        # 切换后必须回读服务端状态（刷新后状态保持的界面层保证）
        toggle_body = self.js.split("function toggleCompleted", 1)[1]
        self.assertIn("loadTasks()", toggle_body)

    def test_css_styles_done_state(self):
        self.assertIn(".task-item.done", self.css)
        self.assertIn("line-through", self.css)
        self.assertIn(".task-status", self.css)


if __name__ == "__main__":
    unittest.main()
