"""Version metadata and dependency validation for the existing SQLite snapshots."""

import json
from hashlib import sha256
from typing import Any, cast

from .approval import approval_record, frozen_spec_errors, spec_digest
from .schemas import (
    ArtifactKind, ArtifactRecord, ArtifactRef, ArtifactStatus, DesignHandoff, DesignHandoffV2,
    DesignHandoffV2WithData, DesignHandoffWithData, DesignModule, DesignSpec, DesignSpecV2, FlowState,
    HumanDecision, IncrementalHandoff, IncrementalHandoffWithData, RequirementsSpec, RequirementsSpecV2,
)

PREFIXES = {
    "idea": "IDEA", "discussion": "DISC", "proposal": "SP", "review": "SC",
    "requirements": "SRS", "requirements_review": "SRS-CHECK", "design": "SDD", "handoff": "HANDOFF",
}
INPUTS = {
    "idea": (), "discussion": ("idea",), "proposal": ("idea", "discussion"), "review": ("proposal",),
    "requirements": ("idea", "discussion", "proposal", "review"), "requirements_review": ("requirements",),
    "design": ("requirements", "proposal"), "handoff": ("requirements", "design"),
}
LIVE = {"draft", "active", "approved"}


def latest(state: FlowState, kind: str) -> ArtifactRecord | None:
    return next((item for item in reversed(state.artifacts) if item.kind == kind), None)


def artifact_at(state: FlowState, kind: str, version: int) -> ArtifactRecord:
    for item in state.artifacts:
        if item.kind == kind and item.version == version:
            return item
    raise LookupError("找不到该工件版本")


def fingerprint(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def issue_ledger(card) -> list[dict]:
    """Group the same grounded concern from independent reviewers for presentation."""
    from .evaluation import issue_groups

    return [issue.model_dump(mode="json") | {"reviewers": reviewers, "related_issue_ids": ids}
            for issue, reviewers, ids in issue_groups(card.reviews)]


def decision_ledger(meeting) -> list[dict]:
    from .reports import decision_rows

    return decision_rows(meeting)


def handoff_data(state: FlowState) -> DesignHandoff:
    from .reports import design_markdown

    requirements = require_current(state, "requirements")
    design = require_current(state, "design")
    spec = state.specs[requirements.version - 1]
    sdd = state.designs[design.version - 1]
    if (frozen_spec_errors(spec, state.run_id, allow_mock=True) or sdd.requirements_version != spec.version
            or requirements.approval_info != approval_record(spec) or requirements.approval_info not in state.human_decisions
            or design.approval_info is None or design.approval_info.target != design.artifact_id
            or design.approval_info.spec_digest != design.digest or design.approval_info not in state.human_decisions):
        raise ValueError("任务交接需要内容与审批一致的需求和设计版本")
    cls: type[DesignHandoff] = DesignHandoff
    extra: dict[str, Any] = {}
    if state.project_kind == "existing":
        impact = state.project_impact
        if not impact or impact.status != "assessed" or not state.project_id:
            raise ValueError("设计与项目基线或影响分析不一致")
        if state.schema_version == 2:
            assert isinstance(sdd, DesignSpecV2)
            if impact != sdd.project_impact:
                raise ValueError("设计与项目基线或影响分析不一致")
        elif state.schema_version == 1 and not set(impact.baseline + impact.impact).issubset(
                sdd.implementation_constraints):
            raise ValueError("设计与项目基线或影响分析不一致")
        cls, extra = IncrementalHandoff, {"project_impact": impact}
    if state.schema_version == 2:
        from .design import design_errors
        from .issue_ledger import blocked

        assert isinstance(spec, RequirementsSpecV2)
        assert isinstance(sdd, DesignSpecV2)
        review = state.design_reviews.get(design.digest)
        if (review is None or review.findings or design_errors(sdd, spec)
                or any(blocked(state, stage) for stage in ("proposal", "review", "requirements", "design"))):
            raise ValueError("v2 交接需要通过设计复核且无阻断问题")
        cls = DesignHandoffV2
        extra = dict(schema_version=2, requirements_digest=requirements.digest, requirements_approval_id=spec.approval_id,
                     design_contracts=sdd, verification_plan=sdd.verification_plan, project_impact=sdd.project_impact,
                     risks_and_open_items=sdd.concerns,
                     requirement_acceptance={req.requirement_id: [t.test_id for t in req.tests] for req in spec.requirements},
                     evidence_refs={req.requirement_id: req.details.source_ids for req in spec.requirements})
    if state.data_assets:
        if cls is DesignHandoffV2:
            cls = DesignHandoffV2WithData
        elif cls is IncrementalHandoff:
            cls = IncrementalHandoffWithData
        else:
            cls = DesignHandoffWithData
        extra["data_assets"] = list(state.data_assets)
    return cls(
        **extra,
        workflow_id=state.run_id, run_mode=state.mode,
        requirements_artifact_id=requirements.artifact_id, requirements_version=spec.version,
        design_artifact_id=design.artifact_id, design_version=sdd.version, design_digest=design.digest,
        design_approval_id=design.approval_info.decision_id, design_content=design_markdown(sdd, mode=state.mode),
        design_modules=cast(list[DesignModule], sdd.modules),
        requirement_ids=[entry.requirement_id for entry in spec.requirements],
        traceability=sdd.traceability,
        constraints=list(dict.fromkeys([*spec.constraints, *sdd.implementation_constraints])),
        acceptance_criteria={entry.requirement_id: entry.details.acceptance for entry in spec.requirements},
    )


def structured_data(state: FlowState, item: ArtifactRecord) -> dict:
    kind, index = item.kind, item.version - 1
    if kind == "idea":
        from .input_analysis import evidence

        inputs = {"inputs": [i.model_dump(mode="json") for i in state.inputs],
                  "document_sources": evidence(state),
                  "project_impact": state.project_impact.model_dump(mode="json") if state.project_impact else None}
        card = (inputs if state.inputs else {}) | {
            "raw_idea": state.raw_idea,
            "brief": state.brief.model_dump(mode="json") if state.brief is not None else None,
            "supplements": [d.note for d in state.human_decisions if d.action == "clarify"],
            "ruling": state.idea_ruling.model_dump(mode="json") if state.idea_ruling else None,
        }
        if state.data_needs:
            card["data_needs"] = [need.model_dump(mode="json") for need in state.data_needs]
        if state.data_assets:
            card["data_assets"] = [asset.model_dump(mode="json") for asset in state.data_assets]
        return card
    if kind == "discussion":
        return state.meeting.model_dump(mode="json") | {"decisions": decision_ledger(state.meeting)}
    if kind == "review":
        card = state.scorecards[index]
        return card.model_dump(mode="json") | {"issues": issue_ledger(card)}
    if kind == "requirements_review":
        # A check has exactly one SRS input, which may have a different version number.
        ref, = item.input_artifacts
        spec = state.specs[ref.version - 1]
        return {"version": spec.version, "valid": not spec.validation_errors, "errors": spec.validation_errors,
                "traceability": spec.traceability.model_dump(mode="json")}
    if kind == "handoff":
        return handoff_data(state).model_dump(mode="json")
    records = {"proposal": state.proposals, "requirements": state.specs, "design": state.designs}
    return records[kind][index].model_dump(mode="json")


def content_digest(state: FlowState, artifact: ArtifactRecord) -> str:
    if artifact.kind == "requirements":
        return spec_digest(state.specs[artifact.version - 1])
    data = structured_data(state, artifact)
    if artifact.kind == "discussion":
        for item in data["agenda"]:
            item.pop("active_seconds", None)
    return fingerprint(data)


def invalidate(state: FlowState, item: ArtifactRecord, status: ArtifactStatus = "stale") -> None:
    """Invalidate by exact version references. Keep approval receipts on historical versions."""
    item.status = status
    affected = {item.artifact_id}
    for other in state.artifacts:
        if any(ref.artifact_id in affected for ref in other.input_artifacts):
            affected.add(other.artifact_id)
            if other.status in LIVE:
                other.status = "stale"


def publish(state: FlowState, kind: ArtifactKind, *, status: ArtifactStatus = "draft",
            errors: list[str] | None = None, approval: HumanDecision | None = None) -> ArtifactRecord:
    prior = latest(state, kind)
    number = prior.version + 1 if prior else 1
    refs = []
    for upstream in INPUTS[kind]:
        parent = require_current(state, upstream, approved=kind != "requirements_review")
        refs.append(ArtifactRef(artifact_id=parent.artifact_id, kind=parent.kind, version=parent.version))
    if prior and prior.status in LIVE:
        invalidate(state, prior, "superseded")
    item = ArtifactRecord(artifact_id=f"{PREFIXES[kind]}-{number:03}", kind=kind, version=number,
                          workflow_id=state.run_id, source_revision=state.revision + 1, status=status,
                          input_artifacts=refs, digest="pending", validation_result=errors or [], approval_info=approval)
    item.digest = content_digest(state, item)
    state.artifacts.append(item)
    return item


def require_current(state: FlowState, kind: str, *, approved: bool = True) -> ArtifactRecord:
    return _verify_current(state, kind, approved, {}, set())


def _verify_current(state, kind, approved, verified, visiting):
    # Cache only during this traversal. A later call must detect any intervening edit.
    key = (kind, approved)
    if key in verified:
        return verified[key]
    if kind in visiting:
        raise ValueError("工件输入存在循环引用")
    visiting.add(kind)
    item = latest(state, kind)
    statuses = {"approved"} if approved else LIVE
    if item is None or item.status not in statuses or (approved and item.validation_result):
        raise ValueError(f"当前阶段需要有效的 {kind} 工件")
    # Follow the stored inputs, including intermediate gates, before releasing downstream work.
    for ref in item.input_artifacts:
        parent = _verify_current(state, ref.kind, kind != "requirements_review", verified, visiting)
        if (parent.artifact_id, parent.version) != (ref.artifact_id, ref.version):
            raise ValueError(f"{item.artifact_id} 的上游版本已变化")
    if item.digest != content_digest(state, item):
        raise ValueError(f"{item.artifact_id} 内容已变化，须重新校验")
    visiting.remove(kind)
    verified[key] = item
    return item
