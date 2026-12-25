from collections import Counter, defaultdict
from typing import Any, cast

from .evaluation import recommended_sections
from .idea import effective_facts
from .schemas import (
    AcceptanceTest, CoreRequirementsDraft, FlowState, IssueReviewResult, RemediationTrace, Requirement, RequirementsDraft, RequirementsSpec,
    RequirementsSpecV2, TraceabilityMatrix, TraceRow,
)


def build_spec(state: FlowState, draft: RequirementsDraft | CoreRequirementsDraft) -> RequirementsSpec:
    from .input_analysis import evidence

    proposal = state.proposals[-1]
    scorecard = state.scorecards[-1]
    version = len(state.specs) + 1
    counts = Counter()
    core = isinstance(draft, CoreRequirementsDraft)
    prior_ids = {}
    if core:
        for spec in state.specs:
            for entry in spec.requirements:
                kind = entry.details.kind
                counts[kind] = max(counts[kind], int(entry.requirement_id.split("-")[1]))
                prior_ids[kind, entry.details.name.casefold()] = entry.requirement_id
    requirements: list[Requirement] = []
    for details in draft.requirements:
        identifier = prior_ids.get((details.kind, details.name.casefold()))
        if identifier is None:
            counts[details.kind] += 1
            identifier = f"{details.kind}-{counts[details.kind]:03}"
        requirements.append(Requirement(
            requirement_id=identifier, details=details,
            tests=[AcceptanceTest(test_id=f"AC-{identifier}-{i:02}", criterion=criterion)
                   for i, criterion in enumerate(details.acceptance, 1)],
        ))
    matrix = build_matrix(state, requirements, version)
    responded = {item.review_id for item in proposal.review_responses}
    dissent = [
        item.model_copy(update={"status": "addressed"}) if item.source_id in responded else item
        for card in state.scorecards for item in card.dissent
    ]
    chosen = next(option for option in proposal.options if option.option_id == proposal.recommended_option_id)
    cls: type[RequirementsSpec] = RequirementsSpec
    extra: dict[str, Any] = {}
    if state.schema_version == 2:
        from .spec_v2 import requirement_v2

        requirements = cast(list[Requirement], [
            requirement_v2(entry, row, version, "pending_validation")
            for entry, row in zip(requirements, matrix.rows, strict=True)
        ])
        cls, extra = RequirementsSpecV2, {"schema_version": 2}
    sources = {key: fact for key, (_, fact) in effective_facts(state).items()} if proposal.source_links else {}
    return cast(Any, cls)(
        **extra,
        version=version, proposal_version=scorecard.proposal_version, run_mode=state.mode, run_id=state.run_id,
        requirements=requirements,
        status="pending_validation", traceability=matrix, open_issues=state.meeting.open_issues,
        dissent=[*state.meeting.dissent, *dissent], risks=chosen.risks,
        human_decisions=list(state.human_decisions),
        confirmed_sources=sources,
        document_sources=[entry for entry in evidence(state) if entry["source_id"] in sources],
        workflow_profile="core" if core else None,
        **draft.model_dump(exclude={"requirements"}),
    )


def trace_sections(state: FlowState) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    proposal = state.proposals[-1]
    card = state.scorecards[-1]
    human = {item.decision_id for item in state.human_decisions if item.action in {"decide", "defer"}}
    mapping = defaultdict(set)
    for link in proposal.decision_links:
        mapping[link.decision_id].add(link.section_id)
    for link in proposal.source_links:
        mapping[link.source_id].add(link.section_id)
    for decision in state.meeting.active_decisions:
        if decision.human_decision_id:
            mapping[decision.human_decision_id].update(mapping[decision.decision_id])
    issues = {item.issue_id: item for item in state.meeting.open_issues}
    for plan in proposal.issue_plans:
        for source_id in issues[plan.issue_id].source_ids:
            if source_id in human:
                mapping[source_id].add(plan.section_id)

    response_sections = {item.review_id: set(item.section_ids) for item in proposal.review_responses}
    review_sections = response_sections | {
        review.review_id: {item.section_id for item in review.evidence} for review in card.reviews
    }
    for review in card.reviews:
        if isinstance(review, IssueReviewResult):
            for issue in review.issues:
                if issue.status == "open":
                    review_sections[issue.issue_id] = {item.section_id for item in issue.evidence}
    return dict(mapping), review_sections


def build_matrix(state: FlowState, requirements: list[Requirement], spec_version: int) -> TraceabilityMatrix:
    proposal = state.proposals[-1]
    card = state.scorecards[-1]
    decisions = {item.decision_id: item for item in state.meeting.active_decisions}
    human = {item.decision_id: item for item in state.human_decisions if item.action in {"decide", "defer", "decide-review"}}
    original_sources = set(effective_facts(state)) if proposal.source_links else set()
    mapping, review_sections = trace_sections(state)
    historical_reviews = {}
    for prior in state.scorecards:
        for review in prior.reviews:
            historical_reviews[review.review_id] = review.proposal_version
            if isinstance(review, IssueReviewResult):
                for issue in review.issues:
                    historical_reviews.setdefault(issue.issue_id, review.proposal_version)
    remediations = [
        RemediationTrace(review_id=item.review_id, prior_version=historical_reviews[item.review_id],
                         addressed_in=proposal.proposal_id, section_ids=item.section_ids, change=item.change)
        for item in proposal.review_responses
    ]
    sections = recommended_sections(proposal)
    source_sections = mapping | review_sections
    reverse = defaultdict(list)
    covered_decisions = set()
    errors = []
    rows = []
    valid = 0
    for requirement in requirements:
        req_id, details = requirement.requirement_id, requirement.details
        req_sources = set(details.source_ids)
        req_sections = set(details.solution_sections)
        explicit_decisions = req_sources & decisions.keys()
        human_ids = req_sources & human.keys()
        direct_ids = req_sources & original_sources
        linked_decisions = explicit_decisions | {
            key for key, item in decisions.items() if item.human_decision_id in human_ids
        }
        human_ids.update(
            decision_id
            for key in linked_decisions
            if (decision_id := decisions[key].human_decision_id) is not None
            and decision_id in human
        )
        reviews = req_sources & review_sections.keys()
        row_errors = []
        if not (explicit_decisions or human_ids or direct_ids):
            row_errors.append("缺少共识、人工裁决或有效用户原文")
        if not req_sections or req_sections - sections:
            row_errors.append("未引用有效的推荐方案章节")
        if unknown := req_sources - source_sections.keys():
            row_errors.append("未知或无映射的来源 " + ", ".join(sorted(unknown)))
        for item in sorted(req_sources & source_sections.keys()):
            if not req_sections.intersection(source_sections[item]):
                row_errors.append(f"来源 {item} 与引用的方案章节不相连")
        for section in sorted(req_sections & sections):
            if not any(section in source_sections.get(source_id, ()) for source_id in req_sources):
                row_errors.append(f"章节 {section} 缺少来源映射")
        if row_errors:
            errors.extend(f"{req_id} {error}" for error in row_errors)
        else:
            valid += 1
            covered_decisions.update(linked_decisions)
        agenda_ids = ({decisions[item].agenda_id for item in linked_decisions}
                      | {human[item].subject_id or human[item].target for item in human_ids
                         if human[item].action != "decide-review"})
        reviews.update(review_id for review_id, refs in review_sections.items() if req_sections & refs)
        row = TraceRow(
            requirement_id=req_id, idea_id=state.meeting.idea_id, agenda_ids=sorted(agenda_ids),
            decision_ids=sorted(linked_decisions), human_decision_ids=sorted(human_ids),
            proposal_id=proposal.proposal_id, section_ids=sorted(req_sections), scorecard_id=card.scorecard_id,
            review_ids=sorted(reviews), test_ids=[test.test_id for test in requirement.tests],
            input_source_ids=sorted(direct_ids),
        )
        rows.append(row)
        keys = {row.idea_id, row.proposal_id, row.scorecard_id, *row.agenda_ids, *row.decision_ids,
                *row.human_decision_ids, *row.review_ids, *row.test_ids, *row.input_source_ids}
        keys.update(f"{row.proposal_id}/{section}" for section in row.section_ids)
        for key in sorted(keys):
            reverse[key].append(req_id)
    if missing := decisions.keys() - covered_decisions:
        errors.append("缺少可追溯需求的共识 " + ", ".join(sorted(missing)))
    if {requirement.details.kind for requirement in requirements} != {"FR", "NFR"}:
        errors.append("需求规格须至少包含一条 FR 和一条 NFR")
    return TraceabilityMatrix(
        spec_version=spec_version, rows=rows, reverse=dict(reverse), remediations=remediations,
        coverage=valid / len(requirements) if requirements else 0, errors=errors,
    )


def lookup(spec: RequirementsSpec, identifier: str) -> dict:
    requirement_ids = spec.traceability.reverse.get(identifier, [])
    return {
        "spec_version": spec.version,
        "status": spec.status,
        "rows": [row.model_dump(mode="json") for row in spec.traceability.rows
                 if row.requirement_id == identifier or row.requirement_id in requirement_ids],
        "requirements": [req.model_dump(mode="json") for req in spec.requirements
                         if req.requirement_id == identifier or req.requirement_id in requirement_ids],
        "remediations": [item.model_dump(mode="json") for item in spec.traceability.remediations
                        if item.review_id == identifier],
    }
