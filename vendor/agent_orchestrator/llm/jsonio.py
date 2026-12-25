"""LLM 输出的 JSON 容错解析（模块自包含，不依赖宿主工具）。

处理大模型常见的脏输出：代码围栏、前后多余文字、尾逗号、中文引号、
BOM 等。通过字符串感知的平衡括号扫描提取第一个完整 JSON，再做低风险
修复；无法解析时抛出 ``JSONParseError`` 触发上层纠错重试。
"""

from __future__ import annotations

import json
import re
from typing import Any


class JSONParseError(ValueError):
    """无法从文本中解析出 JSON。"""

    def __init__(self, message: str, *, snippet: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.snippet = snippet


_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _strip_fences(text: str) -> str:
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    return re.sub(r"^```(?:json|JSON)?\s*", "", text.strip()).strip()


def _find_balanced(text: str, opener: str, closer: str) -> str | None:
    """从第一个 opener 开始，找到字符串感知的配对 closer。"""
    start = text.find(opener)
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _repair(candidate: str) -> str:
    repaired = candidate.replace("﻿", "").strip()
    repaired = repaired.replace("“", '"').replace("”", '"')
    return _TRAILING_COMMA_RE.sub(r"\1", repaired)


def extract_json(text: str) -> Any:
    """从模型输出中提取并解析 JSON 对象或数组。"""
    if not text or not str(text).strip():
        raise JSONParseError("模型返回为空")

    stripped = _strip_fences(str(text))
    candidates: list[str] = [stripped]
    for opener, closer in (("{", "}"), ("[", "]")):
        balanced = _find_balanced(stripped, opener, closer)
        if balanced:
            candidates.append(balanced)

    last_detail = ""
    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            last_detail = f"{exc.msg}（第 {exc.lineno} 行第 {exc.colno} 列）"
            try:
                return json.loads(_repair(candidate))
            except json.JSONDecodeError:
                continue

    raise JSONParseError(
        f"无法解析模型返回的 JSON：{last_detail or '未找到合法 JSON'}",
        snippet=stripped[:280].replace("\n", " "),
    )


def dumps_compact(value: Any) -> str:
    """紧凑 JSON，用于放进 Prompt。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
