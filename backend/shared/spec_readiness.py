"""Shared specification readiness checks used by both M1 (design_spec) and M5 (task_planning).

Kept in ``backend/shared`` so feature modules do not import each other's internals.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

VAGUE_PLACEHOLDER_PATTERN = (
    r"(?i)\b(TBD|TODO|TBC|as appropriate)\b|待定|待补充|视情况而定|酌情处理|尽可能快|适当优化"
)
_VAGUE_RE = re.compile(VAGUE_PLACEHOLDER_PATTERN)


def find_vague_placeholder(text: str) -> str | None:
    """Return the first unmeasurable placeholder token found in *text*, or ``None``."""
    match = _VAGUE_RE.search(str(text or ""))
    return match.group(0) if match else None


def check_requirement_readiness(
    requirement_id: str,
    statement: str,
    acceptance: Iterable[str],
) -> list[str]:
    """Validate a single requirement's statement and acceptance criteria for M5 readiness."""
    errors: list[str] = []
    criteria = [str(item).strip() for item in acceptance if str(item).strip()]
    if not criteria:
        errors.append(f"{requirement_id} 缺少验收条件，请补充可执行验收后再进入任务分解")
    combined = f"{statement or ''}\n" + "\n".join(criteria)
    hit = find_vague_placeholder(combined)
    if hit:
        errors.append(f"{requirement_id} 包含无法验证的占位或模糊描述（{hit}）")
    return errors


def check_design_module_readiness(
    design_id: str,
    responsibilities: Iterable[str],
    acceptance: Iterable[str],
) -> list[str]:
    """Validate a design module's responsibilities and acceptance criteria before M5 handoff."""
    errors: list[str] = []
    resp_items = [str(item).strip() for item in responsibilities if str(item).strip()]
    acc_items = [str(item).strip() for item in acceptance if str(item).strip()]
    if not acc_items:
        errors.append(f"{design_id} 缺少模块验收条件，进入任务分解将被门禁拦截")
    hit = find_vague_placeholder("\n".join([*resp_items, *acc_items]))
    if hit:
        errors.append(
            f"{design_id} 包含无法验证的占位或模糊描述（{hit}），进入任务分解将被门禁拦截"
        )
    return errors
