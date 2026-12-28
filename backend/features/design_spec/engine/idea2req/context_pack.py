"""Build rework inputs from saved artifacts. Never truncate protected fields."""
from .core_meetings import facts
from .loop_budget import budget


def context_pack(state, stage, limits, *, include_issues=True):
    usage = state.loop_usage
    legacy_feedback = state.spec_feedback or state.design_feedback or state.proposal_feedback
    if not (usage.pending_stage or legacy_feedback or any(row.status != "closed" for row in state.issue_ledger)):
        return None
    versions = {"proposal": state.proposals, "review": state.proposals,
                "requirements": state.specs, "design": state.designs}.get(stage, [])
    if not versions and usage.reopens and stage != "design":
        versions = state.designs or state.specs or state.proposals
    current = versions[-1].model_dump(mode="json") if versions else {}
    prior = versions[-2].model_dump(mode="json") if len(versions) > 1 else {}
    changes = sorted(k for k in current.keys() | prior.keys() if current.get(k) != prior.get(k))
    if stage in {"requirements", "design"}:
        # These calls already carry their current input and item context; duplicating
        # whole specs or designs makes large projects exceed the request budget.
        current, prior, changes = {}, {}, []
    spec = state.specs[-1] if state.specs else None
    return {
        "raw_idea": state.raw_idea, "facts": facts(state) if state.brief else {},
        "human_decisions": [row.model_dump(mode="json") for row in state.human_decisions],
        "decisions": [row.model_dump(mode="json") for row in state.meeting.consensus],
        "open_issues": [row.model_dump(mode="json") for row in state.issue_ledger
                        if row.status != "closed"] if include_issues else [],
        "discussion_issues": [row.model_dump(mode="json") for row in state.meeting.open_issues]
                             if include_issues else [],
        "closed_issues": [{"id": row.issue_id, "description": row.description, "proof": row.closure_evidence}
                          for row in state.issue_ledger if row.status == "closed"] if include_issues else [],
        "current": current, "previous": prior, "changed_fields": changes,
        "failures": usage.failures, "budget": budget(state, limits),
        "constraints": spec.constraints if spec else (state.brief.confirmed_constraints if state.brief else []),
        "proposal_acceptance": {opt.option_id: opt.acceptance for opt in state.proposals[-1].options}
                               if state.proposals else {},
        "acceptance": {row.requirement_id: row.details.acceptance for row in spec.requirements} if spec else {},
        "history_refs": [row.utterance_id for row in state.meeting.transcript],
        "history": [row.model_dump(mode="json") for row in state.meeting.transcript[-4:]],
    }
