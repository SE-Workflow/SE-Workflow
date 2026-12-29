"""Stage handlers for the six-stage workflow, dispatched by Workflow.run."""

from functools import partial
from typing import Any, cast

from . import core_meetings
from .approval import spec_digest, spec_integrity_errors
from .artifacts import latest, publish, require_current
from .clarification import clarification_answers, clarification_rounds, compact_supplement, unresolved_blockers
from .design import build_design, design_errors, draft_design
from .data_assets import (
    asset_from_input, data_input_context, data_need_context, detect_initial_data, merge_data_needs,
    save_generated_asset, validate_sample_rows,
)
from .evaluation import (
    DOCUMENT_REVIEW_SECTIONS, FACT_MAPPING_FIELDS, allowed_review_ids, check_run_solution,
    index_section_evidence, issue_groups, passed_current_review,
)
from .idea import build_brief, complete
from .inputs import load_input
from .input_analysis import extract_documents, refresh_impact
from .issue_ledger import blocked, outstanding, record_checks
from .loop_budget import assess, schedule
from .model import ModelInvalidOutput, ModelOutputLimit
from .planning import (
    SolutionPatchEvidenceError, appendable_sections, apply_solution_patch, finalize_solution_patch,
    mapping_rows_from_evidence, proposal_sections,
)
from .schemas import (
    CoreNonfunctionalRequirement, CoreNonfunctionalRequirementContent, CoreProposalDraft, CoreProposalLinks,
    CoreRequirementPlanBatch, CoreRequirementsDraft, FunctionalRequirement, FunctionalRequirementBatch,
    FunctionalRequirementContent, GateAssessment, IdeaAnalysisDraft, IssueReviewResult,
    NonfunctionalRequirementBatch, RequirementPlan, RequirementDraft, RequirementsBody, RequirementsWork,
    RoutedIdeaAnalysisDraft, SolutionDraft,
    SolutionEvidenceLinks, SolutionOutline, SolutionPatch, SolutionProposal, Stage, DecisionLink, IssuePlan,
    ReviewResponse, SampleDataDraft, SourceLink,
)
from .specification import RequirementLink, index_requirement_links, resolve_requirement_links
from .traceability import build_spec, trace_sections
from .spec_v2 import review_design, set_status
from .profile_router import select_profile


async def _prepare_data_choices(flow) -> None:
    state = flow.state
    if not state.data_choices or not state.data_needs:
        return
    root = flow.store.path.parent
    latest = {choice.need_id: choice for choice in state.data_choices}
    needs = {need.need_id: need for need in state.data_needs}
    for need_id, choice in latest.items():
        need = needs.get(need_id)
        if need is None:
            continue
        current_need = need
        existing = next((asset for asset in state.data_assets if asset.need_id == need_id), None)
        if existing is not None:
            continue
        if choice.action == "provide":
            if not choice.input_id:
                raise ValueError("上传数据时缺少文件编号")
            ref, rows = load_input(root, choice.input_id)
            if ref.source != "document":
                raise ValueError("只能使用上传的文档作为数据文件")
            asset_from_input(state, ref, rows, origin="user", need_id=need_id, fields=current_need.fields)
        elif choice.action == "generate":
            if not current_need.fields:
                raise ValueError(f"数据需求“{current_need.name}”缺少字段，无法生成示例数据")
            def check_sample(sample: SampleDataDraft) -> None:
                validate_sample_rows(sample.rows, current_need)

            sample = await flow._ask("idea_clarifier", "core_data_sample", {
                "raw_idea": state.raw_idea,
                "need": current_need.model_dump(mode="json"),
            }, SampleDataDraft, check=check_sample)
            save_generated_asset(root, state, current_need, sample.rows)


async def idea(flow) -> None:
    state, limits = flow.state, flow.settings.workflow
    previous = state.brief
    if state.schema_version == 2 and previous is None:
        detect_initial_data(flow.store.path.parent, state)
    if state.document_ids:
        await extract_documents(flow)
    await _prepare_data_choices(flow)
    supplements = [compact_supplement(entry.note) for entry in state.human_decisions if entry.action == "clarify"]
    answers = clarification_answers(state)
    answered = {answer.field for answer in answers}
    rounds = clarification_rounds(state)
    previous_needs = merge_data_needs([], state.data_needs, state.data_assets, state.data_choices)
    draft = await flow._ask("idea_clarifier", "core_idea", {
        **({"analysis_profile": state.profile} if state.profile_history else {}),
        "raw_idea": state.raw_idea, "supplements": supplements, "required_core_fields": limits.required_core_fields,
        "previous_fields": previous.model_dump(mode="json")["fields"] if previous else {},
        "previous_pending": [item.model_dump(mode="json") for item in unresolved_blockers(previous, answered)],
        "clarification_answers": [answer.model_dump(mode="json") for answer in answers],
        "data_inputs": data_input_context(state),
        "previous_data_needs": [need.model_dump(mode="json") for need in previous_needs],
    }, RoutedIdeaAnalysisDraft if state.profile_history else IdeaAnalysisDraft)
    if previous is None:
        for citation in state.document_citations:
            if citation.fact not in draft.fields.setdefault(citation.field, []):
                draft.fields[citation.field].append(citation.fact)
    quotes = [entry.fact.quote for entry in state.document_citations]
    state.data_needs = merge_data_needs(draft.data_needs, previous_needs, state.data_assets, state.data_choices)
    state.brief = build_brief(draft, [state.raw_idea, *supplements], previous=previous,
                              settings=limits, document_quotes=quotes,
                              clarification_answers=answers, clarification_rounds=rounds)
    refresh_impact(flow.store.path.parent, state, supplements)
    if state.profile_history:
        select_profile(state, limits, draft.suggested_profile)
    ready = complete(state.brief, limits, state.data_needs)
    publish(state, "idea", status="approved" if ready else "draft")
    flow._move(Stage.DISCUSSION if ready else Stage.WAITING_FOR_USER, questions=list(state.brief.questions.values()))


def proposal_candidate(state, draft: SolutionDraft) -> SolutionProposal:
    if len(draft.options) != 1 or draft.options[0].option_id != draft.recommended_option_id:
        raise ValueError("请提交一份完整方案，取舍写入 comparison")
    facts = core_meetings.facts(state)
    context = {field: [fact["value"] for fact in facts.values() if fact["field"] == field]
               for field in ("title", "background", "target_users", "scenarios")}
    if state.idea_ruling:
        context["ruling"] = [state.idea_ruling.note]
    number = len(state.proposals) + 1
    proposal = SolutionProposal(proposal_id=f"SP-{number:03}", version=number,
                                revision_reason=state.solution_reason, project_context=context, **draft.model_dump())
    if errors := check_run_solution(state, proposal):
        raise ValueError("。".join(errors))
    return proposal


def save_proposal(state, candidate: SolutionProposal) -> None:
    state.proposals.append(candidate)
    publish(state, "proposal")


def review_response_context(prior: SolutionProposal | None, remediation: dict[str, Any],
                            allowed_ids: set[str]) -> tuple[list[ReviewResponse], set[str], list[dict[str, Any]]]:
    inherited = [row for row in (prior.review_responses if prior else []) if row.review_id in allowed_ids]
    pending = set(remediation) - {row.review_id for row in inherited}
    return inherited, pending, [row for row in remediation.values() if row["review_id"] in pending]


def merge_review_responses(inherited: list[ReviewResponse], replies: list[ReviewResponse],
                           pending_ids: set[str]) -> list[ReviewResponse]:
    responses = {row.review_id: row for row in inherited}
    responses.update({row.review_id: row for row in replies if row.review_id in pending_ids})
    return list(responses.values())


async def proposal(flow) -> None:
    state = flow.state
    require_current(state, "discussion")
    version = len(state.proposals) + 1
    prior = state.proposals[-1] if state.proposals else None
    history = [card for card in state.scorecards if card.proposal_version < version]
    pending = [item.model_dump(mode="json") for item in state.meeting.open_issues]
    remediation = {item.review_id: item.model_dump(mode="json") for card in history for item in card.remediation}
    review_ids = allowed_review_ids(history)
    inherited_responses, pending_review_ids, pending_remediation = review_response_context(
        prior, remediation, review_ids
    )
    facts = core_meetings.facts(state)
    decisions = core_meetings.decisions(state)
    decision_ids = {row["decision_id"] for row in decisions}
    required_fields = FACT_MAPPING_FIELDS.union(flow.settings.workflow.required_core_fields)
    context = {
        "facts": facts, "decisions": decisions, "open_issues": pending,
        "data_needs": data_need_context(state), "data_inputs": data_input_context(state),
        "required_source_ids": [key for key, fact in facts.items() if fact["field"] in required_fields],
        "feedback": state.proposal_feedback, "remediation": list(remediation.values()),
    }
    draft = state.core_proposal_draft
    if draft is None:
        draft = await flow._ask("solution_architect", "core_proposal", context | {
            "assumptions": state.brief.assumptions,
            "idea_ruling": state.idea_ruling.note if state.idea_ruling else None,
            "prior": prior.model_dump(mode="json", include={"options"}) if prior else None,
        }, CoreProposalDraft, ignore_extra_fields=True)
        state.core_proposal_draft = draft
        flow._save("proposal_draft_saved", {"version": version})

    body = draft.model_dump(exclude={"option"}) | {
        "options": [draft.option], "recommended_option_id": draft.option.option_id,
    }
    outline = SolutionOutline(decision_links=[], **body)
    _, evidence = index_section_evidence(outline.sections(mode="json"))
    candidate = None

    def check_links(reply: CoreProposalLinks) -> None:
        nonlocal candidate
        linked = SolutionDraft(
            **body,
            decision_links=cast(list[DecisionLink], mapping_rows_from_evidence(
                reply.decision_evidence or {}, evidence, "decision_id", decision_ids
            )),
            source_links=cast(list[SourceLink], mapping_rows_from_evidence(
                reply.source_evidence or {}, evidence, "source_id", set(facts)
            )),
            issue_plans=cast(list[IssuePlan], reply.issue_plans),
            review_responses=merge_review_responses(
                inherited_responses, reply.review_responses, pending_review_ids
            ),
        )
        candidate = proposal_candidate(state, linked)

    try:
        await flow._ask("solution_architect", "core_proposal_links", {
            "facts": facts,
            "decisions": decisions,
            "open_issues": pending,
            "required_source_ids": context["required_source_ids"],
            "remediation": pending_remediation,
            "review_ids": sorted(pending_review_ids),
            "option_id": draft.option.option_id,
            "section_evidence": {key: item.model_dump(mode="json") for key, item in evidence.items()},
            "document_sections": {key: getattr(outline, key) for key in DOCUMENT_REVIEW_SECTIONS},
        }, CoreProposalLinks, check=check_links)
    except ModelInvalidOutput:
        # A draft that lacks supporting text can be regenerated on the next retry.
        state.core_proposal_draft = None
        raise

    assert candidate is not None
    save_proposal(state, candidate)
    state.core_proposal_draft = None
    flow._move(Stage.SOLUTION_VALIDATION, version=version)


async def _repair_proposal_evidence(flow, previous: SolutionProposal, pending: SolutionPatchEvidenceError,
                                    remediation: dict[str, set[str]], explanation: str) -> SolutionProposal:
    state, proposal = flow.state, pending.candidate
    affected = {link.section_id for link in (*pending.decision_links, *pending.source_links)}
    contents = {key: value for key, value in proposal.sections().items() if key in affected}
    indexed, catalog = index_section_evidence(contents, prefix=f"E-{proposal.proposal_id}-")
    decision_ids = {link.decision_id for link in pending.decision_links}
    source_ids = {link.source_id for link in pending.source_links}

    def rebind(current, missing, selected, key_name):
        targets = {(getattr(link, key_name), link.section_id) for link in missing}
        rows = mapping_rows_from_evidence(selected or {}, catalog, key_name, {key for key, _ in targets})
        quotes = {(row[key_name], row["section_id"]): row["implementation"] for row in rows}
        if quotes.keys() != targets:
            pairs = "、".join(f"{key} → {section}" for key, section in sorted(targets))
            raise ValueError(f"{key_name} 须为每条待修复映射选择对应章节的证据。待修复映射 {pairs}")
        rebound = []
        for link in current:
            pair = getattr(link, key_name), link.section_id
            rebound.append(link.model_copy(update={"implementation": quotes[pair]}) if pair in quotes else link)
        return rebound

    corrected = proposal

    def check(selection):
        nonlocal corrected
        candidate = proposal.model_copy(update={
            "decision_links": rebind(proposal.decision_links, pending.decision_links,
                                     selection.decision_evidence, "decision_id"),
            "source_links": rebind(proposal.source_links, pending.source_links,
                                   selection.source_evidence, "source_id"),
        })
        finalize_solution_patch(previous, candidate, remediation, explanation)
        if errors := check_run_solution(state, candidate):
            raise ValueError("。".join(errors))
        corrected = candidate

    await flow._ask("solution_architect", "core_proposal_evidence", {
        "section_evidence": indexed,
        "decision_links": [row.model_dump(mode="json") for row in pending.decision_links],
        "source_links": [row.model_dump(mode="json") for row in pending.source_links],
        "decisions": [row for row in core_meetings.decisions(state) if row["decision_id"] in decision_ids],
        "facts": {key: value for key, value in core_meetings.facts(state).items() if key in source_ids},
    }, SolutionEvidenceLinks, check=check)
    return corrected


async def revise_proposal(flow) -> None:
    state = flow.state
    previous = state.proposals[-1]
    review = state.scorecards[-1] if state.scorecards else None
    remediation = {item.review_id: set(item.section_ids) for item in review.remediation} if review else {}
    local = (review and review.proposal_version == previous.version and remediation and flow.settings.review.partial_revision
             and not any(issue.change_request for issue in review.open_review_issues))
    if not local:
        await proposal(flow)
        return

    assert review is not None
    allowed = set().union(*remediation.values())
    original = proposal_sections(previous)
    indexed, evidence = index_section_evidence(original)
    by_issue = [issue.model_dump(mode="json") for issue, _, ids in issue_groups(review.reviews)
                if set(ids).intersection(remediation)]
    selected = {key: value for key, value in original.items() if key in allowed}
    section_evidence = {key: indexed[key] for key in selected}
    replaceable_evidence = {key: item.section_id for key, item in evidence.items() if item.section_id in selected}
    single_text_sections = {section: key for key, section in replaceable_evidence.items()
                            if isinstance(original[section], str)}
    candidate = None
    pending_evidence = None

    def check(patch):
        nonlocal candidate, pending_evidence
        replacements = {}
        for key, text in patch.replacements.items():
            # A string section is indexed as one complete text item.
            identifier = single_text_sections.get(key, key)
            if identifier in replacements and replacements[identifier] != text:
                raise ValueError(f"replacements 为同一条正文 {identifier} 提交了不同的替换内容")
            replacements[identifier] = text
        patch = patch.model_copy(update={"replacements": replacements})
        try:
            candidate = apply_solution_patch(state, previous, patch, allowed, remediation, accept_indexed_sections=True)
        except SolutionPatchEvidenceError as error:
            pending_evidence = error
            return
        if candidate is None:
            raise ValueError("评审局部整改须提交受影响章节的有效补丁")

    try:
        patch = await flow._ask("solution_architect", "core_proposal_patch", {
            "sections": selected, "section_evidence": section_evidence,
            "issues": by_issue, "feedback": state.proposal_feedback,
            "editable_section_ids": list(selected), "appendable_sections": appendable_sections(selected),
            "replaceable_evidence": replaceable_evidence,
            "facts": core_meetings.facts(state), "decisions": core_meetings.decisions(state),
            "decision_links": [row.model_dump(mode="json") for row in previous.decision_links
                               if row.section_id in selected],
            "source_links": [row.model_dump(mode="json") for row in previous.source_links
                             if row.section_id in selected],
        }, SolutionPatch, check=check)
        if pending_evidence is not None:
            candidate = await _repair_proposal_evidence(flow, previous, pending_evidence, remediation, patch.explanation)
    except ModelInvalidOutput as exc:
        # The review stays available for manual feedback when a bounded patch cannot be validated.
        entry = latest(state, "review")
        if entry and entry.status == "active":
            state.loop_usage.stop_reason = str(exc)
            assess(state, "review", len(state.issue_ledger), previous.version)
            flow._move(Stage.REVIEW_APPROVAL, reason=str(exc))
            return
        raise
    assert candidate is not None
    save_proposal(state, candidate)
    flow._move(Stage.SOLUTION_VALIDATION, version=candidate.version, sections=candidate.revised_sections)


async def validate_proposal(flow) -> None:
    state = flow.state
    proposal = state.proposals[-1]
    record = require_current(state, "proposal", approved=False)
    errors = check_run_solution(state, proposal)
    record_checks(state, flow.settings.workflow, "proposal", record, errors)
    record.validation_result = errors
    if errors:
        flow._fail("。".join(errors), recoverable=True)
        return
    record.status = "active" if flow.settings.workflow.proposal_confirmation else "approved"
    flow._move(Stage.PROPOSAL_APPROVAL if record.status == "active" else Stage.INDEPENDENT_REVIEW,
               version=record.version)


def check_requirement_links(mapped, requirements) -> None:
    names = [(item.kind, item.name.casefold()) for item in requirements]
    if len(set(names)) != len(names):
        raise ValueError("同类需求名称重复，须合并后提交")
    for item in requirements:
        if not item.source_ids or not item.solution_sections:
            raise ValueError(f"{item.name} 缺少原文或决策来源及对应的方案章节")
        if len(set(item.source_ids)) != len(item.source_ids) or len(set(item.solution_sections)) != len(item.solution_sections):
            raise ValueError(f"{item.name} 的来源或方案章节存在重复引用")
        if any(not set(item.solution_sections).intersection(mapped.get(key, ())) for key in item.source_ids):
            raise ValueError(f"{item.name} 引用了未知来源或未连接的方案章节")
        if any(not any(section in mapped.get(key, ()) for key in item.source_ids) for section in item.solution_sections):
            raise ValueError(f"{item.name} 有方案章节未关联有效来源")


def check_requirements(state, requirements) -> None:
    mapped, _ = trace_sections(state)
    check_requirement_links(mapped, requirements)
    for item in requirements:
        if not (item.preconditions and item.normal_flow and item.error_handling):
            raise ValueError(f"{item.name} 缺少前置条件、正常行为或异常行为")


def save_requirements(state, draft: CoreRequirementsDraft) -> None:
    check_requirements(state, draft.requirements)
    draft.constraints = list(dict.fromkeys([*state.brief.confirmed_constraints, *draft.constraints]))
    draft.assumptions = list(dict.fromkeys([*state.brief.assumptions, *draft.assumptions]))
    state.specs.append(build_spec(state, draft))
    publish(state, "requirements")


async def _draft_requirements_batch(
    flow,
    work: RequirementsWork,
    data: dict,
    links: dict[str, RequirementLink],
) -> list[RequirementDraft]:
    state, kind = flow.state, data["kind"]
    if kind == "FR":
        batch_schema, item_schema = FunctionalRequirementBatch, FunctionalRequirement
        content_schema = FunctionalRequirementContent
    else:
        batch_schema, item_schema = NonfunctionalRequirementBatch, CoreNonfunctionalRequirement
        content_schema = CoreNonfunctionalRequirementContent

    def bind(rows, schema):
        return [schema(kind=kind, **row.model_dump(exclude={"link_ids"}),
                       **resolve_requirement_links(row.link_ids, links, row.name)) for row in rows]

    if kind not in work.core_plans:
        try:
            batch = await flow._ask("requirements_engineer", "core_srs_items", data, batch_schema,
                                    check=lambda reply: check_requirements(state, bind(reply.requirements, item_schema)),
                                    retry_output_limits=False)
        except (ModelOutputLimit, ModelInvalidOutput):
            mapped, _ = trace_sections(state)

            def check_plan(reply):
                check_requirement_links(mapped, bind(reply.items, RequirementPlan))

            planned = await flow._ask("requirements_engineer", "core_srs_plan", data, CoreRequirementPlanBatch,
                                      check=check_plan)
            work.core_plans[kind] = bind(planned.items, RequirementPlan)
            flow._save("requirements_plan_saved", {"version": work.version, "kind": kind, "total": len(planned.items)})
        else:
            return cast(list[RequirementDraft], bind(batch.requirements, item_schema))

    plan = work.core_plans[kind]
    completed = work.core_batches.setdefault(kind, [])
    for item in plan[len(completed):]:
        sections = set(item.solution_sections)
        options = {section.partition(".")[0] for section in sections}
        visible = sections | {f"{option}.{field}" for option in options for field in ("scope_in", "scope_out")}
        payload = {key: data[key] for key in ("kind", "facts", "decisions", "open_issues", "confirmed_feedback",
                                             "assumptions", "feedback")}
        payload.update({
            "item": item.model_dump(mode="json"),
            "proposal": {key: value for key, value in data["proposal"].items() if key in visible},
            "prior_requirement": next((row for row in data["prior_requirements"]
                                       if row["details"]["name"].casefold() == item.name.casefold()), None),
        })

        content = await flow._ask("requirements_engineer", "core_srs_item", payload, content_schema, retry_as_fields=True)
        draft = cast(Any, item_schema)(**content.model_dump(), kind=kind, name=item.name,
                            source_ids=item.source_ids, solution_sections=item.solution_sections)
        check_requirements(state, [draft])
        completed.append(draft)
        if len(completed) < len(plan):
            flow._save("requirements_batch_saved", {"version": work.version, "kind": kind,
                                                    "completed": len(completed), "total": len(plan)})
    del work.core_plans[kind]
    return completed


async def requirements(flow) -> None:
    state = flow.state
    require_current(state, "review")
    if (blocked(state, "review") or not passed_current_review(state)
            or any(issue.critical for issue in state.meeting.open_issues)):
        flow._fail("需求规格需要通过评审且无阻断的建设方案")
        return
    proposal = state.proposals[-1]
    version = len(state.specs) + 1
    work = state.requirements_work
    if work is None or work.version != version or work.proposal_version != proposal.version:
        work = state.requirements_work = RequirementsWork(version=version, proposal_version=proposal.version)
    previous = state.specs[-1] if state.specs else None
    sources, review_sections = trace_sections(state)
    sections = proposal.sections(mode="json")
    resolved_issues = {}
    for review in state.scorecards[-1].reviews:
        if not isinstance(review, IssueReviewResult):
            continue
        for issue in review.issues:
            if issue.status == "resolved":
                related = {issue.target_section, *issue.affected_sections}
                related.update(review_sections.get(issue.issue_id, ()))
                resolved_issues[issue.issue_id] = sorted(related.intersection(sections))

    context = {
        "facts": core_meetings.facts(state), "decisions": core_meetings.decisions(state),
        "data_needs": data_need_context(state), "data_inputs": data_input_context(state),
        "proposal": sections, "proposal_version": proposal.version,
        "open_issues": [item.model_dump(mode="json") for item in state.meeting.open_issues],
        "resolved_issues": resolved_issues,
        "confirmed_feedback": [entry.note for entry in state.accepted_feedback],
        "assumptions": state.brief.assumptions, "feedback": state.spec_feedback,
    }
    if work.core_body is None:
        work.core_body = await flow._ask("requirements_engineer", "core_srs_body", context | {
            "previous": previous.model_dump(mode="json", include=set(RequirementsBody.model_fields)) if previous else None,
        }, RequirementsBody)
        flow._save("requirements_sections_saved", {"version": version, "part": "正文"})
    links = index_requirement_links({key: sorted(section_ids & sections.keys()) for key, section_ids in sorted(sources.items())})
    if not links:
        raise ValueError("需求生成缺少与当前方案关联的已批准来源")
    link_options = {key: {"source_id": link.source_id, "section_id": link.section_id} for key, link in links.items()}
    for kind in ("FR", "NFR"):
        if kind in work.core_batches and kind not in work.core_plans:
            continue

        prior = []
        if previous:
            for entry in previous.requirements:
                item = entry.details
                if item.kind != kind:
                    continue
                details = item.model_dump(mode="json", exclude={"kind", "source_ids", "solution_sections"})
                details["link_ids"] = [key for key, link in links.items()
                                       if link.source_id in item.source_ids and link.section_id in item.solution_sections]
                prior.append({"requirement_id": entry.requirement_id, "details": details})
        items = await _draft_requirements_batch(flow, work, context | {
            "kind": kind, "link_options": link_options, "prior_requirements": prior,
            "already_covered": sorted({ref for items in work.core_batches.values() for entry in items
                                       for ref in entry.source_ids}),
        }, links)
        work.core_batches[kind] = items
        flow._save("requirements_batch_saved", {"version": version, "kind": kind, "count": len(items),
                                                "completed": len(items), "total": len(items)})

    save_requirements(state, CoreRequirementsDraft(**work.core_body.model_dump(),
                                                   requirements=work.core_batches["FR"] + work.core_batches["NFR"]))
    state.requirements_work = None
    flow._move(Stage.REQUIREMENTS_VALIDATION, version=version)


async def validate_requirements(flow) -> None:
    state = flow.state
    require_current(state, "review")
    item = require_current(state, "requirements", approved=False)
    spec = state.specs[-1]
    before = len(state.issue_ledger)
    limits = flow.settings.workflow
    host_errors = spec_integrity_errors(spec)
    errors = host_errors
    semantic_checked = not host_errors and (limits.requirements_semantic_review or state.profile == "rigorous")
    if semantic_checked:
        result = await flow._ask("requirements_validator", "core_srs_check", {
            "decisions": core_meetings.decisions(state), "facts": core_meetings.facts(state),
            "data_needs": data_need_context(state), "data_inputs": data_input_context(state),
            "requirements": [entry.model_dump(mode="json") for entry in spec.requirements],
            "body": spec.model_dump(mode="json", include=set(RequirementsBody.model_fields)),
        }, GateAssessment)
        errors = result.errors
    item.validation_result = errors
    spec.validation_errors = errors
    set_status(spec, "invalid" if errors else "draft")
    item.source_revision = state.revision + 1
    item.digest = spec.validation_digest = spec_digest(spec)
    record_checks(state, limits, "requirements", item, host_errors)
    if semantic_checked:
        record_checks(state, limits, "requirements", item, errors, "semantic")
    if not errors and blocked(state, "requirements"):
        errors = [f"{row.issue_id} 缺少原检查通过的证据：{row.description}"
                  for row in outstanding(state, "requirements") if row.origin != "human"]
        item.validation_result = spec.validation_errors = errors
        set_status(spec, "invalid")
        item.digest = spec.validation_digest = spec_digest(spec)
    publish(state, "requirements_review", status="active", errors=errors)
    assess(state, "requirements", before, item.version)
    rows = [row for row in outstanding(state, "requirements") if row.status == "open" and row.origin != "human"]
    if errors and schedule(state, "requirements", limits, rows):
        state.spec_feedback = errors
        if all(error.startswith("缺少可追溯需求的共识") for error in errors):
            # A coverage-only failure requires another FR pass. Keep the checked body and NFRs.
            state.requirements_work = RequirementsWork(version=spec.version + 1, proposal_version=spec.proposal_version,
                core_body=RequirementsBody.model_validate(spec.model_dump(include=set(RequirementsBody.model_fields))),
                core_batches={"NFR": [row.details for row in spec.requirements if row.details.kind == "NFR"]})
        flow._move(Stage.REQUIREMENTS_GENERATION, version=item.version, errors=errors)
    else:
        flow._move(Stage.HUMAN_APPROVAL, version=item.version, errors=errors)


async def design(flow) -> None:
    state = flow.state
    requirements = require_current(state, "requirements")
    draft = await draft_design(flow, requirements.digest)
    state.designs.append(build_design(state, draft))
    publish(state, "design")
    state.design_work = None
    flow._move(Stage.DESIGN_VALIDATION, version=state.designs[-1].version)


async def validate_design(flow) -> None:
    state = flow.state
    item = require_current(state, "design", approved=False)
    design, spec = state.designs[-1], state.specs[-1]
    errors = design_errors(design, spec)
    review = None
    if state.schema_version == 2 and not errors:
        review = await review_design(flow, design, spec)
        state.design_reviews[item.digest] = review
    item.validation_result = list(errors)
    item.status = "active"
    before = len(state.issue_ledger)
    limits = flow.settings.workflow
    record_checks(state, limits, "design", item, errors)
    if review is not None:
        findings = [f"{row.design_id} {row.requirement_id} {row.description}" for row in review.findings]
        refs = {message: f"DesignReviews.json#{item.digest}/findings/{index}"
                for index, message in enumerate(findings)}
        record_checks(state, limits, "design", item, findings, "semantic", evidence=refs)
        item.validation_result.extend(findings)
        if not findings and blocked(state, "design"):
            item.validation_result.extend(f"{row.issue_id} 缺少修复证据：{row.description}"
                                          for row in outstanding(state, "design") if row.origin != "human")
    assess(state, "design", before, item.version)
    rows = [row for row in outstanding(state, "design") if row.description in item.validation_result]
    conflict = review and any(row.kind == "conflict" for row in review.findings)
    if (item.validation_result and not conflict and not design.change_requests and design.requirements_version == spec.version
            and schedule(state, "design", limits, rows)):
        state.design_feedback = list(item.validation_result)
        flow._move(Stage.DESIGN_GENERATION, version=item.version, errors=item.validation_result)
        return
    flow._move(Stage.DESIGN_APPROVAL, version=item.version, errors=item.validation_result)


def handlers(flow) -> dict:
    return {stage: partial(handler, flow) for stage, handler in {
        Stage.IDEA_CLARIFICATION: idea, Stage.DISCUSSION: core_meetings.discussion,
        Stage.CONSENSUS_CHECK: core_meetings.consensus, Stage.SOLUTION_GENERATION: proposal,
        Stage.SOLUTION_REVISION: revise_proposal, Stage.SOLUTION_VALIDATION: validate_proposal,
        Stage.INDEPENDENT_REVIEW: core_meetings.reviews, Stage.REVIEW_AGGREGATION: core_meetings.aggregate,
        Stage.REQUIREMENTS_GENERATION: requirements, Stage.REQUIREMENTS_VALIDATION: validate_requirements,
        Stage.DESIGN_GENERATION: design, Stage.DESIGN_VALIDATION: validate_design,
    }.items()}
