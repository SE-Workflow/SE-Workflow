"""项目内展示案例的轻量注册表。

每个案例是一个目录：``demo_cases/<case_id>/case.json``。注册表只读取元数据，
不导入需求/任务/执行模块，避免应用启动时触发重型依赖。真正的案例数据由
应用在访问示例入口时按需灌入既有存储。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from backend.shared.config import ROOT

DEMO_CASES_DIR = ROOT / "demo_cases"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _safe_case_id(case_id: str) -> str:
    value = str(case_id or "").strip()
    return value if _ID_RE.fullmatch(value) else ""


def _load_case_file(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("id"):
        return None
    return data


def list_demo_cases() -> list[dict[str, Any]]:
    """列出可用案例；没有目录或元数据损坏时返回空列表。"""
    if not DEMO_CASES_DIR.is_dir():
        return []
    cases = []
    for path in sorted(DEMO_CASES_DIR.glob("*/case.json")):
        case = _load_case_file(path)
        if not case:
            continue
        case_id = _safe_case_id(str(case.get("id") or ""))
        if not case_id:
            continue
        case = {**case, "id": case_id, "directory": path.parent.as_posix()}
        cases.append(case)
    return cases


def get_demo_case(case_id: str) -> dict[str, Any] | None:
    safe = _safe_case_id(case_id)
    if not safe:
        return None
    return next((case for case in list_demo_cases() if case["id"] == safe), None)


def case_for_requirement_run(run_id: str) -> dict[str, Any] | None:
    return next(
        (case for case in list_demo_cases() if case.get("requirement_run_id") == run_id),
        None,
    )


def case_for_plan(plan_id: str) -> dict[str, Any] | None:
    return next(
        (case for case in list_demo_cases() if case.get("plan_id") == plan_id),
        None,
    )


def is_demo_requirement_run(run_id: str) -> bool:
    return case_for_requirement_run(run_id) is not None


def is_demo_plan(plan: dict | None) -> bool:
    meta = (plan or {}).get("meta") if isinstance(plan, dict) else None
    return bool(isinstance(meta, dict) and meta.get("demo_case"))


def demo_case_for_plan(plan: dict | None) -> dict[str, Any] | None:
    meta = (plan or {}).get("meta") if isinstance(plan, dict) else None
    case_id = meta.get("demo_case") if isinstance(meta, dict) else ""
    return get_demo_case(case_id) if case_id else None
