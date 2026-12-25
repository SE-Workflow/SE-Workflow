"""Shared constants and pure state helpers for the M5 V2 workflow state machine."""

from __future__ import annotations

from spec2plan.plugins.model_review.client import LLMError
from .design_input import digest, require
from .granularity import inspect_tasks
from .graph_diagnostics import REVISION_BLOCKERS, qa_evidence
from .graph_model import now
from .review_verifier import revision_items

STAGES = {
    "input": "设计规格输入",
    "design": "SDD 规格验证",
    "semantics": "需求与设计语义审查",
    "generate": "模型任务图生成",
    "structure": "结构验证",
    "dag": "依赖与交接验证",
    "trace": "需求追溯与逐字引用",
    "estimate": "人日与角色审查",
    "review": "独立模型审查",
    "confirm": "人工确认任务图",
    "schedule": "资源调度与编排",
    "tasks": "任务分解文档",
    "orchestration": "任务编排文档",
    "quality": "整体质量审查",
    "approve": "人工发布审批",
}
ACTION_LABELS = {
    "new": "验证规格",
    "validate": "重新验证输入",
    "generate": "生成任务图",
    "revise": "重新调用模型",
    "refine": "继续拆分超限任务",
    "edit": "提交修订并重审",
    "adjudicate": "人工裁决审查意见",
    "rollback": "确认回退",
    "confirm": "确认任务图并排期",
    "approve": "审批发布",
    "cancel": "取消本次任务",
    "regenerate": "重新生成文档",
    "repair": "请求模型修复",
    "repair_answer": "提交回答并继续",
    "repair_reject": "打回重新修改",
    "repair_confirm": "确认修复并继续",
    "repair_cancel": "取消本次修复",
}
ACTIONS = set(ACTION_LABELS)
LOCAL_ACTIONS = frozenset({"confirm", "approve", "adjudicate", "cancel", "repair_cancel"})
MODEL_ACTIONS = frozenset(ACTIONS - LOCAL_ACTIONS)
REPAIR_ACTIONS = {"repair", "repair_answer", "repair_reject", "repair_confirm", "repair_cancel"}
REPAIR_WAIT = {"awaiting_repair_input", "awaiting_repair_confirmation"}
REPAIR_SDD_STAGES = {"input", "design", "semantics"}
MAX_REPAIR_TURNS = 6
HUMAN = ACTIONS - {"new", "generate"} - REPAIR_ACTIONS
MAX_AUTO_DIAGNOSTIC_REVISIONS = 1
AUTO_REVISION_ACTIONS = {"new", "generate", "validate", "revise"}


def repair_target(stage_id):
    return "sdd" if stage_id in REPAIR_SDD_STAGES else "graph"


def revision_evidence(state):
    """Select only confirmed defects. A structural warning alone cannot become a hard gate."""
    report = state["diagnostics"]
    blockers = [i for i in report["blockers"] if i["code"] in REVISION_BLOCKERS]
    items = list(revision_items(state["review"], state["graph"]))
    reasons = [i["code"] for i in blockers] + [i["type"] for i in items]
    qa = qa_evidence(state["graph"], state["stage_flow"])
    low = [i for i in report["warnings"] if i["code"] == "LOW_QA_EFFORT_RATIO"]
    if low and report["metrics"]["task_count"] >= 6 and not qa["covered"]:
        reasons.append("LOW_QA_EFFORT_RATIO")
    if not reasons:
        return None
    warnings = [i for i in report["warnings"] if i["code"] == "MICRO_TASK_CHAIN"]
    if low:
        warnings.extend(low)
    gaps = [set(i["nodes"]) for i in items if i["type"] == "logic_gap"]
    warnings.extend(
        w
        for w in report["warnings"]
        if w["code"] == "HANDOFF_UNEXPLAINED" and any(set(w["nodes"]) <= nodes for nodes in gaps)
    )
    return dict(
        reasons=list(dict.fromkeys(reasons)),
        diagnostics=dict(blockers=blockers, warnings=warnings, metrics=report["metrics"]),
        review_items=items,
        qa_evidence=qa,
    )


class ReferenceBlock(ValueError):
    """Include every outstanding owner and ref index even on large graphs."""


def _reference_block(errors, reason):
    lines = []
    for item in errors["tasks"] + errors["edges"]:
        edge = f"dependencies[{item['edge_index']}]." if item["owner_type"] == "edge" else ""
        lines.append(f"{edge}source_refs[{item['ref_index']}] {item['error']}")
    return ReferenceBlock(" / ".join([str(reason), *lines]))


def _error_detail(exc):
    if isinstance(exc, ReferenceBlock):
        return str(exc)
    if isinstance(exc, (ValueError, LLMError)) or hasattr(exc, "code"):
        return str(exc)[:3200]
    return f"{type(exc).__name__}，请核查输入结构和服务配置"


def _stage(key, revision, version):
    return dict(
        stage_id=key,
        stage_name=STAGES[key],
        status="pending",
        started_at=None,
        completed_at=None,
        validation_result={},
        errors=[],
        warnings=[],
        reviewer="system",
        revision=revision,
        source_version=version,
    )


def _decision(request, revision):
    return dict(
        revision=revision,
        actor=request["actor"].strip(),
        reason=request["reason"].strip(),
        at=now(),
    )


def _record_changes(state, base):
    """Keep the generation trail and explain role and effort changes on the affected revision."""
    record = state["history"][-1]
    record["after"] = digest(state["graph"])
    previous = (base or {}).get("graph")
    if not isinstance(previous, dict) or not isinstance(previous.get("tasks"), list):
        return
    record.update(parent_sequence=base["sequence"], before=digest(previous))
    fields = (
        "owner_role",
        "suggested_agent",
        "eligible_agents",
        "mandatory_skills",
        "preferred_skills",
        "role_assignment_reason",
        "estimated_effort_person_days",
        "optimistic_effort",
        "most_likely_effort",
        "pessimistic_effort",
        "estimate_confidence",
        "estimate_basis",
    )

    def values(graph):
        return {
            t["task_id"]: {k: t.get(k) for k in fields}
            for t in graph["tasks"]
            if isinstance(t, dict) and isinstance(t.get("task_id"), str)
        }

    before, after = values(previous), values(state["graph"])
    record["task_changes"] = [
        {"task_id": tid, "before": before.get(tid), "after": after.get(tid)}
        for tid in sorted(before.keys() | after.keys())
        if before.get(tid) != after.get(tid)
    ]


def _size_decision(state, request):
    """Recompute against the reviewed graph, including parents ineligible for splitting."""
    report = inspect_tasks(state["graph"], state["source"]["options"])
    ids = [x["task_id"] for x in report["findings"] if x["oversized"]]
    if not ids or report["granularity_mode"] == "advisory":
        return {}
    if report["granularity_mode"] == "auto":
        require(request.get("oversized_confirmed") is True, "请明确确认保留超限任务后再排期")
        return dict(oversized_confirmed=True)
    waived = request.get("waived_tasks")
    reason = request.get("waiver_reason")
    require(
        isinstance(waived, list)
        and all(isinstance(t, str) for t in waived)
        and sorted(waived) == sorted(ids),
        "严格模式需逐项豁免全部超限任务：" + "、".join(ids),
    )
    require(
        isinstance(reason, str) and 0 < len(reason.strip()) <= 1000,
        "请填写豁免理由（最多 1000 字）",
    )
    return dict(waived_tasks=ids, waiver_reason=reason.strip())
