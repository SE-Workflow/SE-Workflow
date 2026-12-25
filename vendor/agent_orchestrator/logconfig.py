"""统一日志配置：纯标准库实现，支持人类可读文本与单行 JSON 两种格式。

设计原则：
- 不劫持根 logger，只配置 ``agent_orchestrator`` 命名空间，避免干扰宿主应用；
- 不在导入时产生任何副作用，必须显式调用 :func:`configure_logging` 才输出；
- 零第三方依赖，JSON 由标准库 :mod:`json` 生成，便于接入 ELK / Loki 等日志平台。

典型用法::

    from agent_orchestrator.logconfig import configure_logging
    configure_logging(level="INFO", json_output=True)
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, IO, Optional

DEFAULT_LOGGER_NAME = "agent_orchestrator"
TEXT_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

_LEVELS = {
    "CRITICAL": logging.CRITICAL,
    "FATAL": logging.CRITICAL,
    "ERROR": logging.ERROR,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
    "NOTSET": logging.NOTSET,
}

# LogRecord 的标准属性，用于区分通过 ``extra=...`` 传入的自定义字段。
_RESERVED_RECORD_ATTRS = frozenset(
    {
        "name", "msg", "args", "created", "relativeCreated", "exc_info",
        "exc_text", "stack_info", "lineno", "funcName", "levelname",
        "levelno", "pathname", "filename", "module", "thread", "threadName",
        "processName", "process", "msecs", "taskName",
    }
)


def _coerce_level(level: Any) -> int:
    """把字符串或整数级别统一转换为标准库的整数级别。"""
    if isinstance(level, int):
        return level
    if isinstance(level, str):
        resolved = _LEVELS.get(level.upper())
        if resolved is not None:
            return resolved
    raise ValueError(f"无效的日志级别: {level!r}")


class JsonFormatter(logging.Formatter):
    """把每条日志记录渲染为单行 JSON。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        # 合并通过 extra={...} 传入的自定义字段。
        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_ATTRS and not key.startswith("_"):
                payload[key] = value

        return json.dumps(payload, ensure_ascii=False, default=str)


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """获取一个命名 logger；默认返回包顶层 logger。"""
    return logging.getLogger(name or DEFAULT_LOGGER_NAME)


def configure_logging(
    level: Any = logging.INFO,
    *,
    json_output: bool = False,
    stream: Optional[IO[str]] = None,
    propagate: bool = False,
    logger_name: str = DEFAULT_LOGGER_NAME,
) -> logging.Logger:
    """配置 ``agent_orchestrator`` 命名空间的日志输出。

    参数：
    - ``level``：日志级别，可传整数或 ``"INFO"`` / ``"DEBUG"`` 等字符串；
    - ``json_output``：为 True 时输出单行 JSON，否则输出人类可读文本；
    - ``stream``：输出流，默认标准错误（stderr）；
    - ``propagate``：是否向根 logger 继续传播，默认关闭以避免重复输出；
    - ``logger_name``：要配置的 logger 名，一般无需修改。

    重复调用是安全的：会先移除旧 handler，不会产生重复日志行。
    """
    logger = logging.getLogger(logger_name)

    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        existing.close()

    handler = logging.StreamHandler(stream or sys.stderr)
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(TEXT_FORMAT, datefmt=DATE_FORMAT))

    logger.addHandler(handler)
    logger.setLevel(_coerce_level(level))
    logger.propagate = propagate
    return logger
