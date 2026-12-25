"""可视化 HTML 生成器测试：结构、注入、兼容、落盘与脚本转义。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent_orchestrator import (  # noqa: E402
    OrchestrationService,
    agents_from_catalog,
    render_plan_html,
    save_plan_html,
    tasks_from_decomposition,
)


def build():
    tasks = tasks_from_decomposition({"tasks": [
        {"id": "T01", "name": "接口", "agent": "backend", "effort": 2},
        {"id": "T02", "name": "页面", "agent": "frontend", "effort": 3},
    ]})
    agents = agents_from_catalog({
        "backend": {"name": "后端", "role": "be"},
        "frontend": {"name": "前端", "role": "fe"},
    })
    plan = OrchestrationService().orchestrate("需求", tasks, agents)
    return plan, tasks, agents


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.plan, self.tasks, self.agents = build()

    def test_contains_all_views(self):
        html = render_plan_html(self.plan, self.tasks, self.agents)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        for marker in ("dagSvg", "编排流程图", "执行甘特图", "阶段波次", "质量指标",
                       "必要依赖", "essential-only", "显示未分配角色"):
            self.assertIn(marker, html)

    def test_data_injected(self):
        html = render_plan_html(self.plan, self.tasks, self.agents)
        self.assertIn('"plan"', html)
        self.assertIn('"tasks"', html)
        self.assertIn('"agents"', html)

    def test_render_without_optional_inputs(self):
        # 向后兼容：不传 tasks/agents 也能渲染
        html = render_plan_html(self.plan)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))

    def test_save_writes_file(self):
        path = os.path.join(tempfile.gettempdir(), "orch_visual_test.html")
        try:
            save_plan_html(self.plan, path, self.tasks, self.agents)
            self.assertTrue(os.path.exists(path))
            with open(path, encoding="utf-8") as fh:
                self.assertIn("dagSvg", fh.read())
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_script_tag_is_escaped(self):
        tasks = tasks_from_decomposition({"tasks": [
            {"id": "T01", "name": "</script><script>alert(1)</script>",
             "agent": "backend", "effort": 2},
        ]})
        agents = agents_from_catalog({"backend": {"name": "后端"}})
        plan = OrchestrationService().orchestrate("需求", tasks, agents)
        html = render_plan_html(plan, tasks, agents)
        self.assertNotIn("</script><script>alert", html)
        # 转义形式存在
        self.assertIn("\\u003c/script", html)


if __name__ == "__main__":
    unittest.main()
