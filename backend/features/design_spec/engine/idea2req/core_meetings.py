"""The structured discussion and independent review stages for new runs."""

import asyncio

from .artifacts import fingerprint, publish, require_current
from .data_assets import data_input_context, data_need_context
from .discussion import AgendaBudget, check_speech, is_objection
from .evaluation import (
    aggregate_issues, bind_issue_evidence, check_issue_review, check_issue_review_context, check_run_solution,
    issue_groups, issue_review_result, issue_review_verdict, normalized_issue, required_reviewers, review_material,
)
from .human import discussion_transcript, finish_agenda
from .issue_ledger import outstanding, record_review
from .loop_budget import assess, schedule
from .idea import build_agenda, check_agenda, effective_facts
from .model import DiscussionLimit
from .planning import proposal_sections
from .profile_router import discussion_policy
from .schemas import (
    ISSUE_REVIEWERS, AgendaDraft, ChallengeSpeech, IssueReviewDraft, IssueReviewResult, IssueReviewSubmission,
    IssueReviewWork, OpenIssue, OpenQuestion, ProposalSpeech, RemediationItem, Stage, Utterance,
)

DISCUSSION_ROLES = {
    "chair": "主持人", "proposer": "产品经理", "technical_expert": "技术专家", "user_advocate": "用户体验专家",
    "domain_expert": "领域专家", "test_expert": "测试专家", "security_reviewer": "安全专家",
}


def facts(state) -> dict:
    return {key: {"field": field, **fact.model_dump(mode="json")}
            for key, (field, fact) in effective_facts(state).items()}


def decisions(state) -> list[dict]:
    return [{"decision_id": row.decision_id, "agenda_id": row.agenda_id, "decision": row.decision,
             "rationale": row.rationale, "source_ids": next(
                 (item.source_ids for item in state.meeting.agenda if item.agenda_id == row.agenda_id), [])}
            for row in state.meeting.active_decisions]


async def discussion(flow) -> None:
    state, limits = flow.state, flow.settings.workflow
    idea = require_current(state, "idea")
    if state.discussion_seed_version != idea.version:
        source_facts = facts(state)
        low, high = discussion_policy(state, limits)
        agenda_limits = limits.model_copy(update={"target_min_topics": low, "target_max_topics": high})

        def check(draft):
            check_agenda(draft, agenda_limits)
            for item in draft.items:
                if set(item.source_ids) - source_facts.keys() or len(set(item.specialists)) != len(item.specialists):
                    raise ValueError("议题须使用有效的原文编号和不重复的专业角色")

        agenda = await flow._ask("chair", "core_agenda", {
            "facts": source_facts, "topic_checklist": ["goals", "user_needs", "scope", "feasibility",
                                                        "constraints", "cost", "risks", "acceptance"],
            "data_needs": data_need_context(state), "data_inputs": data_input_context(state),
            "topic_range": [low, high],
            "risk_signals": state.profile_history[-1].risks if state.profile_history else [],
            "allow_expansion": limits.allow_topic_expansion,
            "pending": [item.model_dump(mode="json") for item in state.brief.pending_items],
            "ruling": state.idea_ruling.note if state.idea_ruling else None,
        }, AgendaDraft, check=check)
        offset = len(state.meeting.agenda)
        state.agenda_index = offset
        state.meeting.agenda.extend(item.model_copy(update={"agenda_id": f"AG-{offset + i:03}"})
                                    for i, item in enumerate(build_agenda(agenda), 1))
        state.meeting.agenda_expansion_reason = agenda.expansion_reason
        state.meeting.open_issues.extend(OpenIssue(
            issue_id=state.meeting.next_issue_id(), agenda_id=state.brief.idea_id, summary=item.summary,
            source_ids=[state.brief.idea_id], status="open", decision_owner="项目负责人", critical=False,
        ) for item in state.brief.pending_items)
        state.discussion_seed_version = idea.version
        flow._save("agenda_saved", {"count": len(agenda.items), "idea": idea.artifact_id})

    item = state.agenda_item
    if item is None:
        approval = next((decision for decision in reversed(state.human_decisions)
                         if decision.action in {"decide", "defer"} and any(
                             artifact.artifact_id == decision.target and artifact.kind == "discussion"
                             and artifact.input_artifacts[0].version == idea.version for artifact in state.artifacts)), None)
        publish(state, "discussion", status="approved", approval=approval)
        flow._move(Stage.SOLUTION_GENERATION)
        return
    flow.active_agenda = item
    if not state.round_started:
        state.round_started = True
        item.status = "in_progress"
        item.rounds += 1
        flow._save("round_started", {"agenda_id": item.agenda_id, "round": item.rounds})

    history = discussion_transcript(state, item)
    budget = AgendaBudget(item, limits)
    objections = [turn for turn in history if turn.round < item.rounds and is_objection(turn)
                  and turn.utterance_id not in state.resolved_objections]
    active = decisions(state)
    recent = active[-2:]
    scoped = [entry for entry in active if set(item.source_ids).intersection(entry["source_ids"])]
    context = {"agenda": item.model_dump(mode="json"), "facts": facts(state),
               "related_decisions": scoped or recent, "feedback": state.round_notes}

    async def speak(role, phase, proposal=None, *, independent=False):
        existing = next((turn for turn in history if turn.round == item.rounds
                         and turn.speaker == role and turn.phase == phase), None)
        if existing:
            return existing
        if item.message_count >= limits.max_agenda_messages:
            raise DiscussionLimit("议题消息数量达到上限")
        previous = history if limits.full_discussion_context else (
            history[-limits.recent_discussion_turns:] if limits.recent_discussion_turns else [])
        visible = [] if independent else list({turn.utterance_id: turn for turn in (
            [*previous, *objections, *([proposal] if proposal else [])])}.values())
        allowed = [turn.utterance_id for turn in visible] + [row["decision_id"] for row in scoped or recent]
        respondable = [turn.utterance_id for turn in objections] if phase == "revise" else []
        confirmable = [turn.utterance_id for turn in objections if proposal and turn.speaker == role
                       and turn.utterance_id in proposal.responses]
        proposal_id = proposal.utterance_id if proposal else None
        schema = ChallengeSpeech if phase == "challenge" else ProposalSpeech
        body = await flow._ask(role, "core_discussion", context | {
            "phase": phase, "transcript": [turn.model_dump(mode="json") for turn in visible],
            "proposal_utterance_id": proposal_id, "allowed_ref_ids": allowed,
            "respondable_objection_ids": respondable, "confirmable_objection_ids": confirmable,
            "role_responsibility": DISCUSSION_ROLES[role],
        }, schema, remaining=budget.remaining,
            check=lambda answer: check_speech(answer, phase, proposal_id, allowed, respondable, confirmable))
        turn = Utterance(utterance_id=f"UT-{item.agenda_id[3:]}-{item.rounds:02}-{len(history) + 1:02}",
                         agenda_item=item.agenda_id, round=item.rounds, speaker=role, role=DISCUSSION_ROLES[role],
                         phase=phase, proposal_version=item.rounds, **body.model_dump())
        history.append(turn)
        state.meeting.transcript.append(turn)
        item.message_count += 1
        flow._save("utterance", turn.model_dump(mode="json"))
        return turn

    try:
        proposal = await speak("proposer", "propose" if item.rounds == 1 else "revise", independent=item.rounds == 1)
        for role in ("technical_expert", *item.specialists):
            if item.rounds == 1:
                position = await speak(role, "propose", independent=True)
                if position.claim == proposal.claim:
                    continue
            await speak(role, "challenge", proposal)
        budget.remaining()
    except DiscussionLimit as exc:
        item.stop_reason = str(exc)
    flow._move(Stage.CONSENSUS_CHECK, agenda_id=item.agenda_id, round=item.rounds)


async def consensus(flow) -> None:
    state, limits = flow.state, flow.settings.workflow
    item = state.agenda_item
    turns = discussion_transcript(state, item)
    current = [row for row in turns if row.round == item.rounds]
    proposal = next((row for row in current if row.speaker == "proposer"), None)
    positions = {row.speaker: row for row in current if row.speaker != "proposer"}
    seen = set(state.resolved_objections)
    for turn in positions.values():
        seen.update(turn.confirmed_objections)
    state.resolved_objections = sorted(seen)
    pending = [turn for turn in turns if is_objection(turn) and turn.utterance_id not in seen]
    missing = [turn for turn in positions.values() if turn.position == "needs_information"]
    if (not item.stop_reason and proposal and not pending
            and positions.keys() == {"technical_expert", *item.specialists}
            and all(turn.position == "accept" for turn in positions.values())):
        finish_agenda(state, item, "consensus", proposal.claim, [row.utterance_id for row in current])
        flow._move(Stage.DISCUSSION, agenda_id=item.agenda_id, decision=proposal.claim)
        return

    state.round_notes = list(dict.fromkeys(turn.proposed_change or turn.claim for turn in pending))
    state.round_open_questions = [OpenQuestion(summary=turn.claim, decision_owner="项目负责人", critical=True,
                                            refs=[turn.utterance_id]) for turn in missing]
    signature = fingerprint({
        "proposal": normalized_issue(proposal.claim) if proposal else "",
        "pending": sorted({(turn.speaker, normalized_issue(turn.proposed_change or turn.claim)) for turn in pending}),
        "positions": sorted((role, turn.position) for role, turn in positions.items()),
    })
    item.unchanged_rounds = item.unchanged_rounds + 1 if signature == item.round_fingerprint else 0
    item.round_fingerprint = signature
    reason = item.stop_reason
    if not reason:
        if missing:
            reason = "缺少裁决所需信息"
        elif item.unchanged_rounds >= limits.max_unchanged_rounds:
            reason = "连续讨论未出现新的候选或异议"
        elif item.rounds >= limits.max_discussion_rounds:
            reason = "达到讨论轮次上限，仍有未解决意见"
    if reason:
        item.stop_reason = reason
        state.escalation = "discussion"
        publish(state, "discussion", status="active")
        flow._move(Stage.HUMAN_ESCALATION, agenda_id=item.agenda_id, reason=reason)
    else:
        state.round_started = False
        flow._move(Stage.DISCUSSION, agenda_id=item.agenda_id, reason="根据异议修订候选")


async def reviews(flow) -> None:
    state = flow.state
    require_current(state, "proposal")
    proposal = state.proposals[-1]
    prior = state.scorecards[-1] if state.scorecards else None
    previous = next((row for row in state.proposals if prior and row.version == prior.proposal_version), None)
    material, catalog = review_material(proposal)
    all_sections = set(material["sections"])
    decision_ids = {row.decision_id for row in state.meeting.active_decisions}
    source_facts = facts(state)
    source_ids = set(source_facts)
    active_sources = decision_ids | source_ids
    changed_sections = set()
    if previous is not None:
        before_sections = proposal_sections(previous)
        current_sections = proposal_sections(proposal)
        changed_sections = {key for key in before_sections.keys() | current_sections.keys()
                            if before_sections.get(key) != current_sections.get(key)}
    revised_sections = set(proposal.revised_sections)
    scoped = bool(previous and revised_sections and flow.settings.review.partial_recheck)

    async def review(role):
        before = next((row for row in prior.reviews if isinstance(row, IssueReviewResult) and row.reviewer == role),
                      None) if prior else None
        recheck = {issue.issue_id: issue for issue in before.issues if issue.status == "open"} if before else {}
        resolvable_issue_ids = set()
        for key, issue in recheck.items():
            related = {issue.target_section, *issue.affected_sections}
            request_sources = set(issue.change_request.source_ids) if issue.change_request else set()
            changed = related & changed_sections & all_sections
            if issue.target_section in all_sections and (changed or request_sources - active_sources):
                resolvable_issue_ids.add(key)
        scope = (revised_sections | changed_sections | {issue.target_section for issue in recheck.values()}) & all_sections
        if not (scoped and before and scope):
            scope = all_sections
        payload = {**material, "sections": {key: value for key, value in material["sections"].items() if key in scope}}
        result = None

        def finish(response, issues):
            draft = IssueReviewDraft(verdict=issue_review_verdict(response, recheck), issues=issues,
                                     issue_checks=response.issue_checks, required_specialists=response.required_specialists)
            check_issue_review(draft, catalog, scope, all_sections, decision_ids, source_ids, recheck)
            return issue_review_result(draft, proposal.version, role, scope, catalog, before, scoped=scoped)

        def check(response):
            nonlocal result
            if any(issue.severity not in {"blocker", "major", "minor", "suggestion"} for issue in response.issues):
                raise ValueError("severity 须为 blocker、major、minor 或 suggestion")
            # Keep the same normalized statuses if evidence repair resumes from a checkpoint.
            response.issue_checks = {
                key: "resolved" if key in resolvable_issue_ids and response.issue_checks.get(key) == "resolved" else "open"
                for key in recheck
            }
            check_issue_review_context(response, all_sections, decision_ids, source_ids, recheck)
            try:
                issues = [bind_issue_evidence(issue, catalog, scope) for issue in response.issues]
            except ValueError:
                # Let the evidence-only repair handle an otherwise valid submission.
                return
            result = finish(response, issues)

        work = state.issue_review_work.get(role)
        if work is None or work.proposal_version != proposal.version:
            submission = await flow._ask(ISSUE_REVIEWERS[role], "core_review", {
                "proposal": payload, "reviewer": role, "facts": source_facts, "decisions": decisions(state),
                "recheck": {key: item.model_dump(mode="json") for key, item in recheck.items()},
                "scope": sorted(scope), "changed_sections": sorted(changed_sections),
                "resolvable_issue_ids": sorted(resolvable_issue_ids),
            }, IssueReviewSubmission, check=check)
            if result is None:
                work = IssueReviewWork(proposal_version=proposal.version, submission=submission)
                state.issue_review_work[role] = work
                flow._save("issue_review_submitted", {"version": proposal.version, "reviewer": role})

        if result is None:
            assert work is not None
            issues = await flow._resolve_review_findings(role, work, catalog, scope, prefer_primary_section=True)
            try:
                result = finish(work.submission, issues)
            except ValueError:
                state.issue_review_work.pop(role, None)
                raise
        for issue in result.issues:
            if issue.target_version is None:
                issue.reviewer, issue.target_artifact, issue.target_version = role, proposal.proposal_id, proposal.version
        state.pending_reviews.append(result)
        state.issue_review_work.pop(role, None)
        flow._save("independent_review_saved", {"version": proposal.version, "reviewer": role})

    while True:
        required = required_reviewers(flow.settings.review, proposal, state.pending_reviews, prior)
        done = {row.reviewer for row in state.pending_reviews}
        pending = [role for role in required if role not in done]
        if not pending:
            break
        results = await asyncio.gather(*(review(role) for role in pending), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
    flow._move(Stage.REVIEW_AGGREGATION, version=proposal.version)


async def aggregate(flow) -> None:
    state = flow.state
    require_current(state, "proposal")
    proposal = state.proposals[-1]
    prior = state.scorecards[-1] if state.scorecards else None
    required = required_reviewers(flow.settings.review, proposal, state.pending_reviews, prior)
    card = aggregate_issues(state.pending_reviews, proposal, required, check_run_solution(state, proposal))
    issues = [issue for issue, _, _ in issue_groups(card.reviews) if issue.status == "open"]
    minor = any(issue.severity == "minor" for issue in issues)
    card.verdict = ("rejected" if not card.passed else "conditional_approval" if minor else "approved")
    auto = (flow.settings.review.partial_revision
            and not any(issue.change_request or issue.arbitration_reason for issue in issues))
    if auto and minor and not card.remediation:
        card.remediation = [RemediationItem(remediation_id=f"RM-{issue.issue_id}", review_id=issue.issue_id,
                                            action=issue.suggested_fix, blocker=False,
                                            section_ids=list(dict.fromkeys([issue.target_section, *issue.affected_sections])))
                            for issue in issues if issue.severity == "minor"]
    state.scorecards.append(card)
    state.pending_reviews = []
    state.issue_review_work.clear()
    publish(state, "review", status="active")

    limits = flow.settings.workflow
    before = len(state.issue_ledger)
    record_review(state, limits, card)
    assess(state, "review", before, proposal.version)
    targets = {item.review_id for item in card.remediation}
    rows = [row for row in outstanding(state, "review") if targets.intersection(row.evidence_refs)]
    if auto and card.remediation and schedule(state, "review", limits, rows):
        flow._move(Stage.SOLUTION_REVISION, version=proposal.version, verdict=card.verdict,
                   reworks=state.review_revisions)
    else:
        flow._move(Stage.REVIEW_APPROVAL, version=proposal.version, verdict=card.verdict)
