"""Persistent rework accounting, independent of model retries and discussion rounds."""
from .issue_ledger import observe, outstanding

REOPEN = {
    "reject-proposal": "proposal", "reject-review": "review", "reject-solution": "proposal",
    "reject-spec": "requirements", "revise-spec": "requirements",
    "reject-design": "design", "revise-design": "design",
    "return-discussion": "discussion", "return-idea": "idea",
}


def budget(state, limits):
    usage = state.loop_usage
    used = dict(usage.automatic)
    used.setdefault("design", 0)
    for key, legacy in (("review", state.review_revisions), ("requirements", state.spec_revisions)):
        used[key] = max(used.get(key, 0), legacy)
    caps = {"review": limits.max_review_revisions, "requirements": limits.max_validation_revisions,
            "design": limits.max_design_revisions}
    return {"automatic": used, "limits": caps,
            "remaining": {k: max(0, v - used.get(k, 0)) for k, v in caps.items()},
            "total_limit": limits.max_auto_revisions,
            "total_remaining": max(0, limits.max_auto_revisions - sum(used.values())),
            "human_limit": limits.max_human_reopens, "human": dict(usage.human),
            "human_remaining": {k: max(0, limits.max_human_reopens - usage.human.get(k, 0))
                                for k in sorted(set(REOPEN.values()))},
            "stalled_limit": limits.max_stalled_revisions, "stalled": usage.stalled,
            "open_count": sum(row.status != "closed" for row in state.issue_ledger),
            "stop_reason": usage.stop_reason}


def assess(state, stage, before, version):
    usage = state.loop_usage
    usage.last_added = len(state.issue_ledger) - before
    closed = [row.issue_id for row in state.issue_ledger if row.stage == stage and row.closed_version == version]
    usage.last_closed = len(closed)
    if closed:
        usage.stalled = 0
        usage.stop_reason = None
        usage.last_progress = f"{stage} v{version} 已验证关闭 {', '.join(closed)}"
    if usage.pending_stage == stage:
        if not closed:
            usage.stalled += 1
            usage.failures.append({"stage": stage, "version": version,
                                   "unresolved": [row.issue_id for row in outstanding(state, stage)],
                                   "reason": "复核未验证任何问题关闭"})
        usage.pending_stage = None


def schedule(state, stage, limits, rows):
    usage = state.loop_usage
    view = budget(state, limits)
    if not rows:
        return False
    if usage.stalled >= limits.max_stalled_revisions:
        reason = "连续返工无有效进展"
    elif not view["total_remaining"]:
        reason = "全流程自动返工预算已用尽"
    elif not view["remaining"][stage]:
        reason = f"{stage} 自动返工预算已用尽"
    elif any(row.attempts >= min(limits.max_issue_attempts, row.max_attempts) for row in rows):
        reason = "单个问题自动修复预算已用尽"
    else:
        usage.stop_reason = None
        usage.pending_stage = stage
        usage.automatic = view["automatic"]
        usage.automatic[stage] = usage.automatic.get(stage, 0) + 1
        state.review_revisions = usage.automatic["review"]
        state.spec_revisions = usage.automatic["requirements"]
        for row in rows:
            row.status = "fixing"
            row.attempts += 1
        return True
    usage.stop_reason = reason
    for row in rows:
        row.status = "blocked"
    return False


def reopen(state, limits, stage, item, record):
    usage = state.loop_usage
    remaining = limits.max_human_reopens - usage.human.get(stage, 0)
    if remaining <= 0:
        raise ValueError(f"{stage} 人工重开预算已用尽，请调整范围或配置")
    usage.human[stage] = usage.human.get(stage, 0) + 1
    audit = {"stage": stage, "decision_id": record.decision_id, "reason": record.note,
             "action": record.action, "before": remaining, "after": remaining - 1}
    usage.reopens.append(audit)
    observe(state, limits, stage, item, "human", record.decision_id, record.note,
            [record.decision_id], "non_blocking")
    return audit
