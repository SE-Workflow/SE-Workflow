"""可选工作日历映射：把“第 N 个人日”投影为项目日历日期。

这不是资源排期算法，也不改变 makespan；它只把已经算好的零起点偏移映射到
工作日，避免把“人日”直接当作自然日。未提供日历时，模块仍按零起点排期。
"""

from __future__ import annotations

import math
from datetime import date, timedelta


def normalize_calendar(payload: dict) -> dict:
    """校验并归一化日历配置。失败时抛 ValueError，调用方决定错误码。"""
    if not isinstance(payload, dict):
        raise ValueError("日历配置必须是对象。")
    raw_start = str(payload.get("start_date") or "").strip()
    if not raw_start:
        raise ValueError("日历配置缺少 start_date（YYYY-MM-DD）。")
    try:
        start = date.fromisoformat(raw_start)
    except ValueError as exc:
        raise ValueError(f"start_date 不是合法日期：{exc}") from exc

    raw_workdays = payload.get("workdays", [0, 1, 2, 3, 4])
    if not isinstance(raw_workdays, list) or not raw_workdays:
        raise ValueError("workdays 必须是非空数组，0=周一，6=周日。")
    try:
        workdays = sorted({int(value) for value in raw_workdays})
    except (TypeError, ValueError) as exc:
        raise ValueError(f"workdays 含非法值：{exc}") from exc
    if any(value < 0 or value > 6 for value in workdays):
        raise ValueError("workdays 的取值必须在 0–6 之间。")

    raw_holidays = payload.get("holidays", [])
    if not isinstance(raw_holidays, list):
        raise ValueError("holidays 必须是日期字符串数组。")
    holidays: list[str] = []
    for value in raw_holidays:
        text = str(value).strip()
        try:
            holidays.append(date.fromisoformat(text).isoformat())
        except ValueError as exc:
            raise ValueError(f"holidays 含非法日期 {text}：{exc}") from exc
    return {
        "start_date": start.isoformat(),
        "workdays": workdays,
        "holidays": sorted(set(holidays)),
    }


def _calendar_state(calendar: dict) -> tuple[date, set[int], set[date]]:
    start = date.fromisoformat(calendar["start_date"])
    workdays = set(calendar["workdays"])
    holidays = {date.fromisoformat(value) for value in calendar["holidays"]}
    return start, workdays, holidays


def first_workday(calendar: dict) -> date:
    """返回 start_date 当天或之后第一个工作日。"""
    start, workdays, holidays = _calendar_state(calendar)
    current = start
    for _ in range(3700):
        if current.weekday() in workdays and current not in holidays:
            return current
        current += timedelta(days=1)
    raise ValueError("日历范围内找不到工作日，请检查 workdays/holidays。")


def date_for_offset(calendar: dict, offset: float, *, finish: bool = False) -> date:
    """把零起点的人日偏移映射为工作日日期。

    start 使用向下取整，finish 使用向上取整；例如 0.5 的起止都落在第 1 个
    工作日，1.0 的完成落在第 1 个工作日结束、下一任务从第 2 个工作日开始。
    这是展示口径，不改变排期数值。
    """
    if not math.isfinite(offset) or offset < 0:
        raise ValueError("offset 必须是非负有限数。")
    start, workdays, holidays = _calendar_state(calendar)
    day_index = math.ceil(offset - 1e-9) - 1 if finish else math.floor(offset + 1e-9)
    day_index = max(0, day_index)
    current = start
    found = 0
    for _ in range(3700):
        if current.weekday() in workdays and current not in holidays:
            if found == day_index:
                return current
            found += 1
        current += timedelta(days=1)
    raise ValueError("日历范围内找不到足够的工作日，请检查 start_date/holidays。")


def calendar_span(calendar: dict, makespan: float) -> tuple[date, date]:
    """返回项目首个工作日和 makespan 对应的工作日日期。"""
    first = first_workday(calendar)
    finish = date_for_offset(calendar, max(0.0, makespan), finish=True)
    return first, finish
