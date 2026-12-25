"""统一结构化日志配置测试。"""

from __future__ import annotations

import io
import json
import logging
import unittest

from agent_orchestrator.logconfig import (
    JsonFormatter,
    configure_logging,
)

TEST_LOGGER = "agent_orchestrator.test_logconfig"


class TextLoggingTest(unittest.TestCase):
    def setUp(self):
        self.stream = io.StringIO()
        self.logger = configure_logging(
            "DEBUG", stream=self.stream, logger_name=TEST_LOGGER
        )

    def tearDown(self):
        for handler in list(self.logger.handlers):
            self.logger.removeHandler(handler)
            handler.close()

    def test_text_output_contains_level_and_message(self):
        self.logger.info("hello %s", "world")
        line = self.stream.getvalue().strip()
        self.assertIn("INFO", line)
        self.assertIn(TEST_LOGGER, line)
        self.assertIn("hello world", line)

    def test_reconfigure_does_not_duplicate_handlers(self):
        configure_logging("INFO", stream=self.stream, logger_name=TEST_LOGGER)
        self.assertEqual(len(self.logger.handlers), 1)

    def test_invalid_level_raises(self):
        with self.assertRaises(ValueError):
            configure_logging("NOT_A_LEVEL", stream=self.stream, logger_name=TEST_LOGGER)


class JsonLoggingTest(unittest.TestCase):
    def setUp(self):
        self.stream = io.StringIO()
        self.logger = configure_logging(
            logging.INFO,
            json_output=True,
            stream=self.stream,
            logger_name=TEST_LOGGER,
        )

    def tearDown(self):
        for handler in list(self.logger.handlers):
            self.logger.removeHandler(handler)
            handler.close()

    def test_json_line_is_parseable(self):
        self.logger.warning("something happened")
        payload = json.loads(self.stream.getvalue().strip())
        self.assertEqual(payload["level"], "WARNING")
        self.assertEqual(payload["logger"], TEST_LOGGER)
        self.assertEqual(payload["message"], "something happened")
        self.assertIn("timestamp", payload)

    def test_extra_fields_are_merged(self):
        self.logger.info("with extra", extra={"task_id": "T01", "attempt": 2})
        payload = json.loads(self.stream.getvalue().strip())
        self.assertEqual(payload["task_id"], "T01")
        self.assertEqual(payload["attempt"], 2)

    def test_exception_is_included(self):
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            self.logger.exception("failed")
        payload = json.loads(self.stream.getvalue().strip())
        self.assertIn("exception", payload)
        self.assertIn("RuntimeError: boom", payload["exception"])


class JsonFormatterUnitTest(unittest.TestCase):
    def test_formatter_directly(self):
        formatter = JsonFormatter()
        record = logging.LogRecord(
            name="x", level=logging.INFO, pathname="", lineno=1,
            msg="direct", args=(), exc_info=None,
        )
        payload = json.loads(formatter.format(record))
        self.assertEqual(payload["message"], "direct")
        self.assertEqual(payload["level"], "INFO")


if __name__ == "__main__":
    unittest.main()
