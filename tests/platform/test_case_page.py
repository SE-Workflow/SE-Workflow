"""案例过程嵌入页的路由测试。"""

from __future__ import annotations

import unittest

from backend.app.main import app


class CasePageTests(unittest.TestCase):
    def test_case_page_serves_frontend_shell(self) -> None:
        client = app.test_client()
        response = client.get("/case")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('<div id="root"></div>', html)
        self.assertIn("SE Workflow Studio", html)


if __name__ == "__main__":
    unittest.main()
