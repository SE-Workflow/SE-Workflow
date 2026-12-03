from collections import Counter, defaultdict

from .evaluation import recommended_sections
from .schemas import (
    AcceptanceTest, FlowState, RemediationTrace, Requirement, RequirementsDraft, RequirementsSpec,
    TraceabilityMatrix, TraceRow,
)


def build_spec(state: FlowState, draft: RequirementsDraft) -> RequirementsSpec:
    proposal = state.proposals[-1]
    scorecard = state.scorecards[-1]
    version = len(state.specs) + 1
    counts = Counter()
    requirements = []
    for details in draft.requirements:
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
    return RequirementsSpec(
        version=version, proposal_version=scorecard.proposal_version, run_mode=state.mode, requirements=requirements,
        status="pending_validation", traceability=matrix, open_issues=state.meeting.open_issues,
        dissent=[*state.meeting.dissent, *dissent], risks=chosen.risks,
        human_decisions=list(state.human_decisions),
        **draft.model_dump(exclude={"requirements"}),
    )


def trace_sections(state: FlowState) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    proposal = state.proposals[-1]
    card = state.scorecards[-1]
    human = {item.decision_id for item in state.human_decisions if item.action in {"decide", "defer"}}
    mapping = defaultdict(set)
    for link in proposal.decision_links:
        mapping[link.decision_id].add(link.section_id)
    for decision in state.meeting.consensus:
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
    return dict(mapping), review_sections


def build_matrix(state: FlowState, requirements: list[Requirement], spec_version: int) -> TraceabilityMatrix:
    proposal = state.proposals[-1]
    card = state.scorecards[-1]
    decisions = {item.decision_id: item for item in state.meeting.consensus}
    human = {item.decision_id: item for item in state.human_decisions if item.action in {"decide", "defer"}}
    mapping, review_sections = trace_sections(state)
    historical_reviews = {review.review_id: review for prior in state.scorecards for review in prior.reviews}
    remediations = [
        RemediationTrace(review_id=item.review_id, prior_version=historical_reviews[item.review_id].proposal_version,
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
        linked_decisions = explicit_decisions | {
            key for key, item in decisions.items() if item.human_decision_id in human_ids
        }
        reviews = req_sources & review_sections.keys()
        row_errors = []
        if not explicit_decisions and not human_ids:
            row_errors.append("缺少共识或人工裁决来源")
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
                      | {human[item].target for item in human_ids})
        reviews.update(review_id for review_id, refs in review_sections.items() if req_sections & refs)
        row = TraceRow(
            requirement_id=req_id, idea_id=state.meeting.idea_id, agenda_ids=sorted(agenda_ids),
            decision_ids=sorted(linked_decisions), human_decision_ids=sorted(human_ids),
            proposal_id=proposal.proposal_id, section_ids=sorted(req_sections), scorecard_id=card.scorecard_id,
            review_ids=sorted(reviews), test_ids=[test.test_id for test in requirement.tests],
        )
        rows.append(row)
        keys = {row.idea_id, row.proposal_id, row.scorecard_id, *row.agenda_ids, *row.decision_ids,
                *row.human_decision_ids, *row.review_ids, *row.test_ids}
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
