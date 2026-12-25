"""Bounded local graph revisions. Intermediate drafts are never persisted as reviewed graphs."""

from __future__ import annotations

import math
import os
from collections import deque

from spec2plan.plugins.model_review.client import LLMError
from .graph_contract import dag, estimates, trace, parse
from .design_input import require
from .task_refinement import local_context, local_patch, merge, LocalSplit, restore_bindings

MAX_REQUESTS = 12
RETRYABLE = {"model_truncated", "invalid_model_json", "invalid_model_response"}


def max_refinement_requests() -> int:
    raw = os.environ.get("M5_MAX_REFINE_REQUESTS", "").strip()
    if not raw:
        return MAX_REQUESTS
    try:
        value = int(raw)
    except ValueError:
        return MAX_REQUESTS
    return max(1, min(value, 64))


def batches(graph, report, budget):
    """Estimate output size from child count. Keep large acceptance packages separate."""
    ids = {f["task_id"] for f in report["findings"] if f["eligible"]}
    rule = report["limits"]
    group = []
    size = 0
    for t in graph["tasks"]:
        if t["task_id"] not in ids:
            continue
        n = max(
            2,
            math.ceil(t["estimated_effort_person_days"] / rule["maximum"]),
            math.ceil(len(t["requirement_ids"]) / rule["requirements"]),
        )
        cost = n * 1250 + len(t["acceptance_ids"]) * 60
        if group and (len(group) == 2 or size + cost > budget * 0.8):
            yield group
            group = []
            size = 0
        group.append(t["task_id"])
        size += cost
    if group:
        yield group


def refine_round(graph, report, reserved, state, model, save, requests):
    """Commit only a fully validated round. A retry never resubmits a successful sibling."""
    budget = model.refinement_budget() if hasattr(model, "refinement_budget") else 8192
    queue = deque((group, "") for group in batches(graph, report, budget))
    limit = max_refinement_requests()
    require(
        len(queue) + len(requests) <= limit,
        f"本轮至少需 {len(queue)} 批，超过剩余请求预算，请缩小范围或调整粒度",
    )
    changes = []
    start = len(requests)

    def context(ids):
        subset = dict(report, findings=[x for x in report["findings"] if x["task_id"] in ids])
        return local_context(graph, subset, reserved)

    def validate(candidate):
        dag(candidate)
        trace(candidate, state["source"])
        estimates(candidate, state["agents"], source=state["source"])

    def retry(ids, error, feedback):
        if feedback or (isinstance(error, LLMError) and error.code not in RETRYABLE):
            raise error
        detail = str(error)[:900]
        state["attempts"].append(
            dict(
                stage="estimate",
                targets=ids,
                error=detail,
                request_id=state["calls"][-1]["request_id"],
            )
        )
        for tid in reversed(ids):
            queue.appendleft(
                ([tid], f"上次返回未通过校验，请只修订 {tid}，精简说明和引文。{detail}")
            )

    while queue:
        ids, feedback = queue.popleft()
        require(
            len(requests) < limit,
            f"局部拆分达到 {limit} 次请求上限，请缩小范围或手工修订",
        )
        ctx = context(ids)
        record = dict(targets=ids, retry=bool(feedback), round=len(report["rounds"]) + 1)
        requests.append(record)
        report.update(execution_status="executed", skip_reason=None)
        try:
            raw = model.request(
                state, "task_graph_revision", refinement=ctx, feedback=feedback, progress=save
            )
        except LLMError as exc:
            record["error"] = exc.code
            retry(ids, exc, feedback)
            continue
        finally:
            if state["calls"]:
                record["request_id"] = state["calls"][-1]["request_id"]
        # Older integrations provide a complete patch including external edges.
        if "dependencies" in raw:
            candidate, rows = merge(graph, ctx, raw)
            validate(candidate)
            graph = candidate
            changes.extend(rows)
            reserved.update(t["task_id"] for t in graph["tasks"])
            continue
        items = raw.get("splits")
        if (
            set(raw) != {"splits"}
            or not isinstance(items, list)
            or any(not isinstance(s, dict) or s.get("original_task_id") not in ids for s in items)
        ):
            retry(ids, ValueError("响应必须仅含目标任务的 splits"), feedback)
            continue
        for tid in ids:
            parts = [s for s in items if s["original_task_id"] == tid]
            try:
                require(len(parts) == 1, f"缺少或重复拆分 {tid}")
                draft = parse(LocalSplit, parts[0])
                fixes = restore_bindings(draft["tasks"], state["source"])
                candidate, rows = local_patch(graph, context([tid]), draft)
                rows[0]["repairs"] = fixes
                validate(candidate)
            except ValueError as exc:
                retry([tid], exc, feedback)
                continue
            graph = candidate
            changes.extend(rows)
            reserved.update(rows[0]["child_ids"])
    return graph, changes, requests[start:]
