"""FR-003 前端提醒契约测试。

两层证据：
1. ``ReminderFrontendContractTests`` —— 静态契约检查（app.js / index.html / app.css 的关键钩子）。
2. ``ReminderFrontendBehaviourTests`` —— 用 Node.js 真实执行 ``static/app.js``，
   在最小 DOM 桩 + 内存版服务端下断言「到点只触发一次页内提醒并尝试浏览器通知」
   与「重新打开不补发过期提醒」。Node 不可用时自动跳过（不伪造结果）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(BASE_DIR, "tests", "js", "reminder_harness.js")


class ReminderFrontendContractTests(unittest.TestCase):
    """静态契约：前端必须实现 docs/design/02-api-contract.md §5 的提醒流程。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(BASE_DIR, "static", "app.js"), encoding="utf-8") as fh:
            cls.js = fh.read()
        with open(os.path.join(BASE_DIR, "templates", "index.html"), encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(BASE_DIR, "static", "app.css"), encoding="utf-8") as fh:
            cls.css = fh.read()

    def test_js_calls_reminder_endpoints(self):
        self.assertIn("'/api/reminders/due'", self.js)
        self.assertIn("'/api/reminders/consume-expired'", self.js)
        self.assertIn("request('GET', REMINDERS_DUE)", self.js)
        self.assertIn("request('POST', CONSUME_EXPIRED, {})", self.js)
        self.assertIn("'/remind-ack'", self.js)
        self.assertIn("request('POST', API + '/' + reminder.id + '/remind-ack', {})", self.js)

    def test_poll_interval_constant_is_configurable(self):
        self.assertIn("DEFAULT_REMINDER_POLL_MS = 5000", self.js)
        self.assertIn("window.__TODO_CONFIG__", self.js)
        self.assertIn("reminderPollMs", self.js)
        self.assertIn("setInterval(pollReminders, REMINDER_POLL_MS)", self.js)

    def test_js_shows_in_page_reminder_banner(self):
        self.assertIn("'提醒：' + reminder.title", self.js)
        self.assertIn("els.banner.textContent", self.js)
        self.assertIn("els.banner.hidden = false", self.js)
        self.assertIn("'reminding'", self.js)

    def test_js_attempts_browser_notification(self):
        self.assertIn("typeof Notification === 'undefined'", self.js)
        self.assertIn("Notification.permission !== 'granted'", self.js)
        self.assertIn("new Notification('提醒：' + reminder.title", self.js)
        self.assertIn("Notification.requestPermission", self.js)

    def test_js_consumes_expired_before_polling(self):
        """页面加载顺序：consume-expired → 列表 → 权限 → 轮询。"""
        init_body = self.js.split("function init()", 1)[1]
        self.assertIn("CONSUME_EXPIRED", init_body)
        self.assertIn("startReminderPolling()", init_body)
        self.assertLess(init_body.index("CONSUME_EXPIRED"),
                        init_body.index("startReminderPolling()"),
                        "必须先静默消费过期提醒，再启动轮询")

    def test_js_acks_after_showing_reminder(self):
        fire_body = self.js.split("function fireReminder", 1)[1].split("function pollReminders", 1)[0]
        self.assertIn("showBanner(", fire_body)
        self.assertIn("notifyBrowser(", fire_body)
        self.assertIn("remind-ack", fire_body)
        self.assertLess(fire_body.index("showBanner("), fire_body.index("remind-ack"),
                        "必须先展示提醒再 ack")

    def test_html_has_reminder_banner_hook(self):
        self.assertIn('id="reminder-banner"', self.html)
        self.assertIn('role="alert"', self.html)

    def test_css_styles_reminding_row(self):
        self.assertIn(".task-item.reminding", self.css)
        self.assertIn(".banner", self.css)


@unittest.skipUnless(shutil.which("node"), "需要 Node.js 才能执行前端行为测试")
class ReminderFrontendBehaviourTests(unittest.TestCase):
    """行为测试：真实执行 static/app.js，断言提醒触发与不补发。"""

    def test_reminder_harness_passes(self):
        proc = subprocess.run(
            ["node", HARNESS],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(proc.returncode, 0, f"提醒行为夹具失败：\n{output}")
        self.assertIn("失败 0 项", output, output)
        # 关键断言必须真实出现在输出中（防止夹具被清空后仍然「通过」）
        for expected in [
            "S1 页内横幅显示中文提醒文案",
            "S1 浏览器通知被调用一次",
            "S1 remind-ack 只调用一次",
            "S1 多轮轮询后通知仍只触发一次",
            "S3 过期提醒不弹横幅",
            "S3 过期提醒被静默消费",
        ]:
            self.assertIn(f"PASS | {expected}", output, output)


if __name__ == "__main__":
    unittest.main()
