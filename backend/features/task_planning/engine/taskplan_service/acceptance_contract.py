"""人工验收契约（acceptance contract）的输入、校验与合并。

与 ``verification_plan`` 的区别：
- ``verification_plan`` 描述“怎么验证”，用于生成验证任务和命令/探针；
- 本契约描述“需求算完成的验收条件”，是发布门禁的唯一人工来源。

契约只接受人写的内容，不读取 Test Plan、Summary 或模型猜测来补条目。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

CONTRACT_VERSION = "1.0"
_MAX_TEXT = 2000
_MAX_METHOD = 80
_MAX_ENTRIES_PER_REQUIREMENT = 12
_MAX_COMMANDS = 6
_MAX_PROBES = 8

_ENTRY_FIELDS = {"id", "text", "statement", "method", "environment", "commands", "probes"}
_TOP_FIELDS = {"source", "version", "requirements", "entries", "digest"}


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def _clean_list(value: Any, field_name: str, limit: int) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"验收契约的 {field_name} 必须是字符串数组。")
    cleaned: list[str] = []
    for item in value:
        text = _clean_text(item)
        if not text:
            raise ValueError(f"验收契约的 {field_name} 不能包含空字符串。")
        if len(text) > 2000:
            raise ValueError(f"验收契约的 {field_name} 单项超过 2000 字符。")
        if text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > limit:
        raise ValueError(f"验收契约的 {field_name} 最多 {limit} 项。")
    return cleaned


def _normalize_entry(payload: Any, *, req_id: str, index: int) -> dict[str, Any]:
    if isinstance(payload, str):
        payload = {"text": payload}
    if not isinstance(payload, dict):
        raise ValueError(f"{req_id} 的第 {index} 条验收必须是字符串或对象。")
    unknown = set(payload) - _ENTRY_FIELDS
    if unknown:
        raise ValueError(f"{req_id} 的验收包含不支持字段：{sorted(unknown)}。")
    text = _clean_text(payload.get("text") or payload.get("statement"))
    if not text:
        raise ValueError(f"{req_id} 的第 {index} 条验收缺少 text/statement。")
    if len(text) > _MAX_TEXT:
        raise ValueError(f"{req_id} 的第 {index} 条验收超过 {_MAX_TEXT} 字符。")
    method = _clean_text(payload.get("method"))
    if len(method) > _MAX_METHOD:
        raise ValueError(f"{req_id} 的验收 method 超过 {_MAX_METHOD} 字符。")
    entry: dict[str, Any] = {"text": text}
    identifier = _clean_text(payload.get("id"))
    if identifier:
        entry["id"] = identifier
    if method:
        entry["method"] = method
    environment = _clean_text(payload.get("environment"))
    if environment:
        entry["environment"] = environment
    commands = _clean_list(payload.get("commands"), "commands", _MAX_COMMANDS)
    probes = _clean_list(payload.get("probes"), "probes", _MAX_PROBES)
    if commands:
        entry["commands"] = commands
    if probes:
        entry["probes"] = probes
    return entry


def _normalize_row(payload: Any, *, req_id: str) -> list[dict[str, Any]]:
    if isinstance(payload, (str, dict)):
        if isinstance(payload, dict) and "acceptance" in payload:
            unknown = set(payload) - {"acceptance"}
            if unknown:
                raise ValueError(f"{req_id} 的 acceptance 行包含多余字段：{sorted(unknown)}。")
            payload = payload.get("acceptance")
        else:
            payload = [payload]
    if not isinstance(payload, list):
        raise ValueError(f"{req_id} 的验收必须是字符串、对象或数组。")
    if not payload:
        raise ValueError(f"{req_id} 的验收不能为空。")
    if len(payload) > _MAX_ENTRIES_PER_REQUIREMENT:
        raise ValueError(f"{req_id} 的验收最多 {_MAX_ENTRIES_PER_REQUIREMENT} 条。")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(payload, start=1):
        entry = _normalize_entry(item, req_id=req_id, index=index)
        if entry["text"] in seen:
            raise ValueError(f"{req_id} 存在重复验收文本：{entry['text']}")
        seen.add(entry["text"])
        entries.append(entry)
    return entries


def validate_acceptance_contract(payload: Any) -> dict[str, Any]:
    """校验并归一化人工验收契约。

    支持两种等价输入形态：

    ``{"requirements": {"REQ-001": [{"text": "...", "commands": [...]}]}}``
    或直接 ``{"REQ-001": ["..."]}`；每条验收可带 text/statement、
    method、environment、commands、probes。
    """
    if not isinstance(payload, dict):
        raise ValueError("验收契约必须是 JSON 对象。")
    if "requirements" in payload:
        rows = payload.get("requirements")
        source = _clean_text(payload.get("source"))
        version = _clean_text(payload.get("version")) or CONTRACT_VERSION
        unknown = set(payload) - _TOP_FIELDS
        if unknown:
            raise ValueError(f"验收契约包含不支持字段：{sorted(unknown)}。")
    else:
        rows = {
            key: value
            for key, value in payload.items()
            if key not in {"source", "version"}
        }
        source = _clean_text(payload.get("source"))
        version = _clean_text(payload.get("version")) or CONTRACT_VERSION
    if not isinstance(rows, dict) or not rows:
        raise ValueError("验收契约必须包含非空 requirements 对象。")
    normalized: dict[str, list[dict[str, Any]]] = {}
    for raw_id, row in rows.items():
        req_id = _clean_text(raw_id)
        if not req_id:
            raise ValueError("验收契约的 requirement_id 不能为空。")
        normalized[req_id] = _normalize_row(row, req_id=req_id)
    digest = hashlib.sha256(
        json.dumps(normalized, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "version": version,
        "source": source,
        "requirements": normalized,
        "entries": sum(len(items) for items in normalized.values()),
        "digest": digest,
    }


def merge_into_requirements(requirements: list[Any], contract: dict[str, Any]) -> dict[str, Any]:
    """把契约合并到 ``RequirementFact.acceptance``，未知需求 ID 显式报错。

    同一文本已由规格显式给出时只补 method/environment/commands/probes，
    不重复计数；契约新增文本则追加，并分配稳定 AC ID。
    """
    normalized = validate_acceptance_contract(contract)
    req_by_id = {str(getattr(item, "requirement_id", "") or ""): item for item in requirements}
    missing = sorted(set(normalized["requirements"]) - set(req_by_id))
    if missing:
        available = "、".join(sorted(req_by_id)[:12]) or "（无需求）"
        raise ValueError(
            "验收契约引用未知需求 ID："
            + "、".join(missing)
            + f"；当前需求 ID：{available}"
        )
    applied: list[str] = []
    for req_id, entries in normalized["requirements"].items():
        requirement = req_by_id[req_id]
        existing = list(getattr(requirement, "acceptance", []) or [])
        by_text = {
            _clean_text(item.get("text")): item
            for item in existing
            if isinstance(item, dict) and _clean_text(item.get("text"))
        }
        used_ids = {
            _clean_text(item.get("id"))
            for item in existing
            if isinstance(item, dict) and _clean_text(item.get("id"))
        }
        for entry in entries:
            text = entry["text"]
            if text in by_text:
                target = by_text[text]
                for field_name in ("method", "environment", "commands", "probes"):
                    if entry.get(field_name) and not target.get(field_name):
                        target[field_name] = entry[field_name]
                continue
            candidate = str(entry.get("id") or "").strip()
            if not candidate or candidate in used_ids:
                offset = len(existing) + 1
                candidate = f"AC-{req_id}-{offset:02d}"
                while candidate in used_ids:
                    offset += 1
                    candidate = f"AC-{req_id}-{offset:02d}"
            item = {
                key: value
                for key, value in entry.items()
                if key != "id"
            }
            item["id"] = candidate
            existing.append(item)
            used_ids.add(candidate)
            by_text[text] = item
        requirement.acceptance = existing
        applied.append(req_id)
    return {
        "version": normalized["version"],
        "source": normalized["source"],
        "digest": normalized["digest"],
        "entries": normalized["entries"],
        "requirements": applied,
    }


def to_verification_plan(contract: dict[str, Any]) -> dict[str, Any]:
    """把验收契约转成验证计划，用于生成直接验证任务。

    这是同一份人工输入的两个投影，不是另外生成验收：statement 仍是人写的
    验收文本；method 缺省为 Manual，只表示人工执行入口。
    """
    normalized = validate_acceptance_contract(contract)
    rows: dict[str, dict[str, Any]] = {}
    for req_id, entries in normalized["requirements"].items():
        texts = [entry["text"] for entry in entries]
        methods = [entry.get("method") for entry in entries if entry.get("method")]
        commands: list[str] = []
        probes: list[str] = []
        environments = [entry.get("environment") for entry in entries if entry.get("environment")]
        for entry in entries:
            for command in entry.get("commands") or []:
                if command not in commands:
                    commands.append(command)
            for probe in entry.get("probes") or []:
                if probe not in probes:
                    probes.append(probe)
        rows[req_id] = {
            "method": methods[0] if methods else "Manual",
            "statement": "；".join(texts),
            "environment": environments[0] if environments else "",
            "commands": commands,
            "probes": probes,
        }
        if len(commands) > _MAX_COMMANDS:
            raise ValueError(
                f"{req_id} 的验收合并后 commands 超过 {_MAX_COMMANDS} 项；"
                "请合并为可复现的验证入口。"
            )
        if len(probes) > _MAX_PROBES:
            raise ValueError(
                f"{req_id} 的验收合并后 probes 超过 {_MAX_PROBES} 项；"
                "请合并为可复现的验证入口。"
            )
    return {"source": normalized["source"], "requirements": rows}


def validate_verification_plan(payload: Any) -> dict[str, Any]:
    """校验人工验证计划的结构；M5 V2 入口与服务层共用同一契约。"""
    if not isinstance(payload, dict):
        raise ValueError("验证计划必须是 JSON 对象。")
    rows = payload.get("requirements", payload)
    if not isinstance(rows, dict):
        raise ValueError("验证计划必须包含 requirements 对象，或本身就是需求映射对象。")
    allowed = {"method", "statement", "environment", "commands", "probes"}
    for req_id, row in rows.items():
        if not isinstance(req_id, str) or not req_id.strip():
            raise ValueError("验证计划的 requirement_id 必须是非空字符串。")
        if not isinstance(row, dict):
            raise ValueError(f"{req_id} 的验证计划必须是对象。")
        unknown = set(row) - allowed
        if unknown:
            raise ValueError(f"{req_id} 包含不支持的验证计划字段：{sorted(unknown)}。")
        method = str(row.get("method") or "").strip()
        statement = str(row.get("statement") or "").strip()
        if not method or not statement:
            raise ValueError(f"{req_id} 必须同时提供 method 和 statement。")
        for field_name in ("commands", "probes"):
            values = row.get(field_name, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item.strip() for item in values
            ):
                raise ValueError(f"{req_id} 的 {field_name} 必须是非空字符串数组。")
        environment = row.get("environment", "")
        if not isinstance(environment, str):
            raise ValueError(f"{req_id} 的 environment 必须是字符串。")
    return {
        "source": str(payload.get("source") or "").strip(),
        "requirements": {
            str(req_id).strip(): dict(row) for req_id, row in rows.items()
        },
    }

