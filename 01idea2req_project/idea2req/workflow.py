import asyncio
import json
import re
from collections import deque
from collections.abc import Callable
from hashlib import sha256
from importlib.metadata import version
from math import isfinite
from time import monotonic
from uuid import uuid4

from .config import Settings
from .discussion import (
    AgendaBudget, check_consensus, ground_assessment, is_objection, resolution_candidates, run_round,
)
from .evaluation import (
    DOCUMENT_REVIEW_SECTIONS, aggregate, check_review_evidence, check_solution, recommended_sections, review_material,
)
from .human import discussion_transcript, finish_agenda
from .idea import build_agenda, build_brief, check_agenda, complete
from .model import DiscussionLimit, ModelFailure, ModelGateway, ModelTimeout, prompt_for
from .planning import (
    PARALLEL_BATCHES, check_directions, check_issue_batch, editable_mapping_sections, issue_batches, issue_input,
    mapping_batches, mapping_repair_targets, mapping_validation_requests, planning_meeting, repair_mapping,
    split_mapping_batch,
)
from .schemas import (
    REVIEWERS, SOLUTION_SECTIONS, AgendaDraft, ConsensusAssessment, ExpertAdvice, FlowState, FunctionalRequirement,
    FunctionalRequirementContent, GateAssessment, IdeaDraft, IssuePlan, IssuePlanBatch, MappingRepair,
    MappingValidationWork, NonfunctionalRequirement, NonfunctionalRequirementContent, OpenIssue, OptionDirection,
    RequirementsDraft, RequirementsPlan, RequirementsSpec, RequirementsWork, ReviewDraft, ReviewResult, ReviewSummary,
    SolutionDirections, SolutionDraft, SolutionLinks, SolutionOption, SolutionOptionDetails,
    SolutionOutline, SolutionProposal, SolutionWork, SpecPoints, SpecSections, SpecValidationWork, Stage, Utterance,
)
from .specification import (
    SPEC_BODY_PARTS, check_requirements_plan, referenced_open_issues, requirement_feedback, requirements_chapter_context,
    requirements_context, requirements_item_context, reuse_requirements_plan, spec_validation_requests,
)
from .state_machine import TERMINAL, WAITING, move
from .store import StateStore
from .traceability import build_spec


def create_run(store: StateStore, raw_idea: str, mode: str, settings: Settings) -> FlowState:
    state = FlowState(
        run_id=uuid4().hex, raw_idea=raw_idea, mode=mode, configuration=settings.model_dump(mode="json"),
        libraries={package: version(package) for package in
                   ("autogen-agentchat", "autogen-core", "autogen-ext", "openai", "pydantic")},
    )
    store.create(state)
    return state


def retry_failed(store: StateStore, state: FlowState, *, agenda_time_limit: float | None = None,
                 model_timeout: float | None = None) -> None:
    if state.stage != Stage.FAILED or state.failed_stage is None:
        raise ValueError("当前流程没有可重试的失败步骤")
    target = state.failed_stage
    repair_ids = []
    data = {}
    if not state.recoverable:
        if state.failed_stage != Stage.SOLUTION_VALIDATION or not state.proposals:
            raise ValueError("当前流程没有可重试的失败步骤")
        proposal = state.proposals[-1]
        if errors := check_solution(proposal, state.meeting, state.scorecards):
            raise ValueError("当前方案仍有映射错误。" + "。".join(errors))
        repair_ids = mapping_repair_targets(proposal.validation_errors, state.meeting)
        if repair_ids:
            target = Stage.SOLUTION_GENERATION
            data["repair_proposal_version"] = proposal.version
            data["decision_ids"] = [key for key in repair_ids if key.startswith("DEC-")]
            data["issue_ids"] = [key for key in repair_ids if key.startswith("OI-")]
        else:
            data["recheck_proposal_version"] = proposal.version
    if model_timeout is not None and (not isfinite(model_timeout) or model_timeout <= 0):
        raise ValueError("模型请求时限须为正数，单位为秒")
    if agenda_time_limit is not None:
        item = state.agenda_item
        if item is None or state.failed_stage not in {Stage.DISCUSSION, Stage.CONSENSUS_CHECK}:
            raise ValueError("只有重试讨论或共识检查时可以调整当前议题的时间上限")
        if not isfinite(agenda_time_limit) or agenda_time_limit <= 0:
            raise ValueError("议题时间上限须为正数，单位为秒")
        item.time_limit_seconds = agenda_time_limit
        data = {"agenda_id": item.agenda_id, "time_limit_seconds": agenda_time_limit,
                "active_seconds": item.active_seconds}
    if model_timeout is not None:
        settings = Settings.model_validate(state.configuration)
        settings.model.timeout_seconds = model_timeout
        state.configuration = settings.model_dump(mode="json")
        data["model_timeout_seconds"] = model_timeout
    if repair_ids:
        state.mapping_repair_ids = repair_ids
        state.solution_reason = "局部修复方案映射"
        if state.mapping_validation_work is None and state.revision > 0:
            # Older failed snapshots cleared the cache just before recording the failure.
            previous = store.load(state.run_id, state.revision - 1)
            if previous.stage == Stage.SOLUTION_VALIDATION:
                state.mapping_validation_work = previous.mapping_validation_work
    work = state.mapping_validation_work
    if target == Stage.SOLUTION_VALIDATION and work is not None:
        saved_errors = [error for assessment in work.results.values() for error in assessment.errors]
        work.repair_on_resume = bool(mapping_repair_targets(saved_errors, state.meeting))
        # Snapshots from before adaptive splitting only recorded the timed-out batch in the error.
        label, _, failure = (state.error or "").partition("。")
        prefix = "语义复核批次 "
        if label.startswith(prefix) and failure.endswith(("(TimeoutError)", "(APITimeoutError)")):
            batch_id = label.removeprefix(prefix)
            requests = mapping_validation_requests(state.proposals[-1], state.meeting,
                                                   required_issue_ids=work.required_issue_ids)
            if batch_id in requests and split_mapping_batch(requests[batch_id]):
                work.split_batches.add(batch_id)
                data["split_mapping_batch"] = batch_id
    state.stage = target
    state.failed_stage, state.error, state.recoverable = None, None, False
    store.save(state, "retry_failed", data)


def mapping_fingerprint(settings: Settings, requests: dict[str, dict]) -> str:
    model_identity = settings.model.model_dump(include={"name", "base_url", "version", "seed"})
    identity = json.dumps([prompt_for("technical_expert"), model_identity, requests],
                          ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(identity.encode("utf-8")).hexdigest()


def prepare_mapping_revision(state: FlowState, repaired: SolutionProposal) -> dict:
    proposal = state.proposals[-1]
    affected = state.mapping_repair_ids
    decision_ids = [key for key in affected if key.startswith("DEC-")]
    issue_ids = [key for key in affected if key.startswith("OI-")]
    previous = state.mapping_validation_work
    required = (previous.required_issue_ids if previous else set()) | set(issue_ids)
    requests = mapping_validation_requests(repaired, state.meeting, required_issue_ids=required)
    settings = Settings.model_validate(state.configuration)
    work = MappingValidationWork(fingerprint=mapping_fingerprint(settings, requests), required_issue_ids=required)

    # An issue-only edit can reuse successful reviews of checks with identical material.
    if previous and not decision_ids:
        prior = mapping_validation_requests(proposal, state.meeting, required_issue_ids=previous.required_issue_ids)
        if previous.fingerprint == mapping_fingerprint(settings, prior):
            work.split_batches = previous.split_batches.copy()
            reviewed = mapping_batches(prior, previous.split_batches)
            for key, request in mapping_batches(requests, work.split_batches).items():
                result = previous.results.get(key)
                prior_request = reviewed.get(key)
                if (result is not None and not result.errors and prior_request is not None
                        and prior_request["checks"] == request["checks"]):
                    work.results[key] = result

    state.mapping_validation_work = work
    state.proposals.append(repaired)
    state.solution_work = None
    state.mapping_repair_ids = []
    state.solution_reason = repaired.revision_reason
    return {"version": repaired.version, "repaired_from": proposal.proposal_id,
            "decision_ids": decision_ids, "issue_ids": issue_ids, "reused_batches": len(work.results)}


class Workflow:
    def __init__(self, store: StateStore, state: FlowState, gateway: ModelGateway,
                 on_event: Callable[[str, dict], None] | None = None):
        self.store = store
        self.state = state
        self.gateway = gateway
        self.settings = Settings.model_validate(state.configuration)
        self.on_event = on_event
        self.active_stage: Stage | None = None
        self.active_agenda = None
        self.last_tick = 0.0

    def _save(self, kind: str, data: dict | None = None) -> None:
        if self.active_stage:
            now = monotonic()
            elapsed = now - self.last_tick
            durations = self.state.metrics.stage_seconds
            durations[self.active_stage] = durations.get(self.active_stage, 0) + elapsed
            if self.active_agenda:
                self.active_agenda.active_seconds += elapsed
            self.last_tick = now
        self.store.save(self.state, kind, data)
        if self.on_event:
            self.on_event(kind, data or {})

    def _move(self, target: Stage, **data) -> None:
        source = self.state.stage
        move(self.state, target)
        self._save("transition", {"from": source, "to": target, **data})

    def _fail(self, error: str, recoverable: bool = False, **details) -> None:
        self.state.error, self.state.failed_stage, self.state.recoverable = error, self.state.stage, recoverable
        self._move(Stage.FAILED, error=error, recoverable=recoverable, **details)

    def _record_call(self, event: dict) -> None:
        metrics = self.state.metrics
        metrics.prompt_tokens += event["prompt_tokens"]
        metrics.completion_tokens += event["completion_tokens"]
        metrics.model_calls += 1
        metrics.model_failures += event["outcome"] == "api_error"
        metrics.invalid_outputs += event["outcome"] == "invalid"
        if self.active_agenda:
            self.active_agenda.tokens += event["prompt_tokens"] + event["completion_tokens"]
            event = event | {"agenda_id": self.active_agenda.agenda_id, "round": self.active_agenda.rounds}
        self._save("model_call", event)

    async def _ask(self, role, job, data, schema, **options):
        return await self.gateway.ask(role, job, data, schema, on_call=self._record_call, **options)

    async def run(self) -> FlowState:
        handlers = {
            Stage.INITIALIZED: self._initialize,
            Stage.IDEA_CLARIFICATION: self._idea,
            Stage.DISCUSSION: self._discussion,
            Stage.CONSENSUS_CHECK: self._consensus,
            Stage.SOLUTION_GENERATION: self._solution,
            Stage.SOLUTION_VALIDATION: self._solution_validation,
            Stage.INDEPENDENT_REVIEW: self._independent_reviews,
            Stage.REVIEW_AGGREGATION: self._review_aggregation,
            Stage.SOLUTION_REVISION: self._revise_solution,
            Stage.REQUIREMENTS_GENERATION: self._requirements,
            Stage.REQUIREMENTS_VALIDATION: self._requirements_validation,
        }
        while self.state.stage not in WAITING | TERMINAL:
            self.active_stage = self.state.stage
            if self.active_stage in {Stage.DISCUSSION, Stage.CONSENSUS_CHECK}:
                self.active_agenda = self.state.agenda_item
            self.last_tick = monotonic()
            try:
                await handlers[self.active_stage]()
            except ModelFailure as exc:
                self._fail(str(exc), recoverable=True)
            finally:
                self.active_stage = self.active_agenda = None
        return self.state

    async def _initialize(self) -> None:
        self._move(Stage.IDEA_CLARIFICATION)

    async def _idea(self) -> None:
        state = self.state
        supplements = [entry.note for entry in state.human_decisions if entry.action == "clarify"]
        previous = state.brief
        draft = await self._ask("idea_clarifier", "idea", {
            "raw_idea": state.raw_idea, "supplements": supplements,
            "previous_fields": previous.model_dump(mode="json", include={"fields"})["fields"] if previous else {},
        }, IdeaDraft)
        state.brief = build_brief(draft, [state.raw_idea, *supplements], previous=previous)
        if not complete(state.brief, self.settings.workflow):
            self._move(Stage.WAITING_FOR_USER, completeness=state.brief.completeness)
            return
        agenda = await self._ask("chair", "agenda", {
            "brief": state.brief.model_dump(mode="json"),
        }, AgendaDraft, check=check_agenda)
        state.meeting.agenda = build_agenda(agenda)
        self._move(Stage.DISCUSSION, agenda_count=len(state.meeting.agenda),
                   completeness=state.brief.completeness)

    async def _discussion(self) -> None:
        state, limits = self.state, self.settings.workflow
        item = state.agenda_item
        if item is None:
            self._move(Stage.SOLUTION_GENERATION)
            return
        if not state.round_started:
            item.rounds += 1
            item.status = "in_progress"
            state.round_started = True
            self._save("round_started", {"agenda_id": item.agenda_id, "title": item.title, "round": item.rounds})
        history = discussion_transcript(state, item)
        pending = [
            turn.utterance_id for turn in history if turn.round < item.rounds
            and is_objection(turn) and turn.utterance_id not in state.resolved_objections
        ]
        decisions = [entry.model_dump(mode="json") for entry in state.meeting.consensus]
        payload = {
            "brief": state.brief.model_dump(mode="json"), "agenda": item.model_dump(mode="json"),
            "pending_objections": pending, "previous_feedback": state.round_notes, "previous_decisions": decisions,
            "decision_ids": [entry["decision_id"] for entry in decisions],
        }
        budget = AgendaBudget(item, limits)

        async def ask(*arguments, **options):
            return await self._ask(*arguments, **options, remaining=budget.remaining)

        def accept(turn: Utterance) -> None:
            state.meeting.transcript.append(turn)
            item.message_count += 1
            self._save("utterance", turn.model_dump(mode="json"))

        def save_team(team_state: dict) -> None:
            self._save("team_snapshot", {"agenda_id": item.agenda_id, "round": item.rounds, "team": team_state})

        item.stop_reason = await run_round(self.gateway, item, history, payload, ask, accept, save_team, limits)
        self._move(Stage.CONSENSUS_CHECK, agenda_id=item.agenda_id, round=item.rounds)

    def _escalate_discussion(self, reason: str) -> None:
        state = self.state
        state.agenda_item.stop_reason = reason
        state.agenda_item.termination_reason = reason
        state.escalation = "discussion"
        self._move(Stage.HUMAN_ESCALATION, agenda_id=state.agenda_item.agenda_id, reason=reason)

    async def _consensus(self) -> None:
        state, limits = self.state, self.settings.workflow
        item = state.agenda_item
        if item.stop_reason:
            self._escalate_discussion(item.stop_reason)
            return
        turns = discussion_transcript(state, item)
        pending = [t for t in turns if is_objection(t) and t.utterance_id not in state.resolved_objections]
        current = [turn for turn in turns if turn.round == item.rounds and turn.proposal_version == item.rounds]
        proposal_id = next((turn.utterance_id for turn in current if turn.speaker == "proposer"), None)
        synthesis_id = next((turn.utterance_id for turn in current if turn.phase == "synthesize"), None)
        required_basis = [ref for ref in (proposal_id, synthesis_id) if ref is not None]
        revision_reasons = [turn.utterance_id for turn in current if turn.position in {"block", "accept_with_change"}]
        budget = AgendaBudget(item, limits)
        candidates = resolution_candidates(item.rounds, turns)
        try:
            budget.remaining()
            if limits.decision_mode == "consensus" and revision_reasons and not candidates:
                assessment = ConsensusAssessment(decision=None, remaining_constraints=list(state.round_constraints))
                self._save("consensus_requires_revision", {"agenda_id": item.agenda_id, "round": item.rounds,
                                                          "utterance_ids": revision_reasons})
            else:
                assessment = await self._ask("consensus_checker", "consensus", {
                    "agenda": item.model_dump(mode="json"), "brief": state.brief.model_dump(mode="json"),
                    "proposal_utterance_id": proposal_id, "synthesis_utterance_id": synthesis_id,
                    "current_utterance_ids": [turn.utterance_id for turn in current],
                    "position_utterance_ids": [turn.utterance_id for turn in current if turn.position is not None],
                    "current_turns": [turn.model_dump(mode="json") for turn in current],
                    "prior_unresolved": [t.model_dump(mode="json") for t in pending if t.round < item.rounds],
                    "resolution_candidates": sorted(candidates),
                    "previous_open_questions": [entry.model_dump(mode="json") for entry in state.round_open_questions],
                }, ConsensusAssessment, remaining=budget.remaining)
            budget.remaining()
        except DiscussionLimit as exc:
            self._escalate_discussion(str(exc))
            return
        ground_assessment(assessment, current, required_basis, candidates)
        final_round = item.rounds >= limits.max_discussion_rounds
        result = check_consensus(item, turns, assessment, set(state.resolved_objections), limits, final_round)
        state.round_notes = result.notes
        state.round_constraints = assessment.remaining_constraints
        questions = {entry.summary: entry for entry in [*state.round_open_questions, *assessment.open_questions]}
        state.round_open_questions = list(questions.values())
        state.resolved_objections = sorted(result.resolved)
        if result.mode:
            finish_agenda(state, item, result.mode, result.decision, assessment.basis)
            self._move(Stage.DISCUSSION, agenda_id=item.agenda_id, decision_mode=result.mode, decision=result.decision)
        elif final_round or item.message_count >= limits.max_agenda_messages:
            self._escalate_discussion("议题达到最大讨论轮数" if final_round else "议题消息数量达到上限")
        else:
            state.round_started = False
            self._move(Stage.DISCUSSION, agenda_id=item.agenda_id, result="需要修订", notes=result.notes)

    def _solution_payload(self) -> dict:
        state = self.state
        return {
            "brief": state.brief.model_dump(mode="json"),
            "meeting": planning_meeting(state.meeting, examples_per_agenda=1),
            "human_decisions": [entry.model_dump(mode="json", exclude={"actor", "at"})
                                for entry in state.human_decisions if entry.action in {"revise-review", "reject-solution"}],
            "previous_proposal": (state.proposals[-1].model_dump(mode="json", exclude={"issue_plans"})
                                  if state.proposals else None),
            "required_remediation": [item.model_dump(mode="json") for card in state.scorecards for item in card.remediation],
            "revision_reason": state.solution_reason,
            "available_sections": list(SOLUTION_SECTIONS),
        }

    async def _solution(self) -> None:
        state = self.state
        if state.mapping_repair_ids:
            await self._repair_solution_mapping()
            return
        number = len(state.proposals) + 1
        work = state.solution_work
        if work is None or work.version != number:
            work = state.solution_work = SolutionWork(version=number)
            self._save("solution_started", {"version": number, "issue_count": len(state.meeting.open_issues)})
        roles = ("technical_expert", "business_expert")
        payload = self._solution_payload()

        async def collect_advice(role: str) -> None:
            work.advice[role] = await self._ask(role, "solution_advice", payload, ExpertAdvice)
            self._save("solution_advice_saved", {"version": number, "agent": role})

        results = await asyncio.gather(
            *(collect_advice(role) for role in roles if role not in work.advice),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        if work.outline is None:
            work.outline = await self._draft_solution_outline(work, payload)
            work.directions = None
            work.options.clear()
            self._save("solution_outline_saved", {"version": number})

        recommended = next((option for option in work.outline.options
                            if option.option_id == work.outline.recommended_option_id), None)
        if recommended is not None:
            await self._plan_solution_issues(work, recommended)
        # An invalid recommendation is recorded and rejected by the existing mapping gate.
        draft = SolutionDraft(**work.outline.model_dump(), issue_plans=[
            work.issue_plans[item.issue_id] for item in state.meeting.open_issues
            if item.issue_id in work.issue_plans
        ])
        state.proposals.append(SolutionProposal(
            version=number, proposal_id=f"SP-{number:03}", revision_reason=state.solution_reason,
            **draft.model_dump(),
        ))
        state.solution_work = None
        self._move(Stage.SOLUTION_VALIDATION, version=number,
                   options={option.option_id: option.name for option in draft.options},
                   recommendation=draft.recommended_option_id)

    async def _repair_solution_mapping(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        affected = state.mapping_repair_ids
        decisions = [entry for entry in state.meeting.consensus if entry.decision_id in affected]
        issues = [entry for entry in state.meeting.open_issues if entry.issue_id in affected]
        issue_ids = {entry.issue_id for entry in issues}
        issue_plans = [plan for plan in proposal.issue_plans if plan.issue_id in issue_ids]
        section_text = proposal.sections(mode="json")
        linked_sections = {plan.section_id for plan in issue_plans}
        if issues:
            cited_sections = set(re.findall(r"[A-Z][A-Z0-9_-]*\.[a-z_]+", "\n".join(proposal.validation_errors)))
            linked_sections.update(cited_sections & recommended_sections(proposal))
        issue_sections = {identifier: section_text[identifier] for identifier in sorted(linked_sections)}
        sections: dict[str, dict[str, str]] = {}
        if decisions:
            sections = {identifier: {} for identifier in section_text}
            for identifier, evidence in review_material(proposal)[1].items():
                if evidence.section_id in sections:
                    sections[evidence.section_id][identifier] = evidence.quote
        repaired = None

        def check_patch(patch: MappingRepair) -> None:
            nonlocal repaired
            prefix = proposal.recommended_option_id + "."
            if invalid := [key for key, details in patch.issue_plans.items()
                           if prefix + details.section.removeprefix(prefix) not in issue_sections]:
                raise ValueError("未决事项须关联 issue_sections 中提供的方案章节 " + "、".join(invalid))
            repaired = repair_mapping(proposal, patch, affected, state.meeting, state.scorecards)

        await self._ask("solution_architect", "solution_mapping_repair", {
            "proposal_id": proposal.proposal_id, "recommended_option_id": proposal.recommended_option_id,
            "decisions": [entry.model_dump(mode="json") for entry in decisions],
            "decision_links": [link.model_dump(mode="json") for link in proposal.decision_links
                               if link.decision_id in affected],
            "open_issues": [issue_input(entry) for entry in issues],
            "current_issue_plans": [plan.model_dump(mode="json") for plan in issue_plans],
            "issue_sections": issue_sections,
            "validation_errors": proposal.validation_errors,
            "sections": sections,
            "editable_sections": editable_mapping_sections(proposal) if decisions else [],
        }, MappingRepair, check=check_patch)
        assert repaired is not None
        self._move(Stage.SOLUTION_VALIDATION, **prepare_mapping_revision(state, repaired))

    async def _draft_solution_outline(self, work: SolutionWork, payload: dict) -> SolutionOutline:
        previous = payload["previous_proposal"] or {}
        previous_options = {option["option_id"]: option for option in previous.get("options", [])}
        context = {key: value for key, value in payload.items() if key != "previous_proposal"} | {
            "proposal_version": work.version,
            "expert_advice": {role: note.findings for role, note in work.advice.items()},
            "previous_validation_errors": previous.get("validation_errors", []),
        }
        if work.directions is None:
            work.directions = await self._ask("solution_architect", "solution_directions", context | {
                "previous_directions": [{key: option[key] for key in ("option_id", "name", "architecture")}
                                        for option in previous_options.values()],
                "previous_document_sections": {key: previous[key] for key in DOCUMENT_REVIEW_SECTIONS if key in previous},
            }, SolutionDirections, check=check_directions)
            self._save("solution_directions_saved", {"version": work.version})
        directions = work.directions

        async def draft_option(direction: OptionDirection) -> None:
            details = await self._ask("solution_architect", "solution_option", context | {
                "direction": direction.model_dump(mode="json"),
                "previous_option": previous_options.get(direction.option_id),
                "is_recommended": direction.option_id == directions.recommended_option_id,
            }, SolutionOptionDetails)
            work.options[direction.option_id] = SolutionOption(
                option_id=direction.option_id, name=direction.name, **details.model_dump(),
            )
            self._save("solution_option_saved", {"version": work.version, "option_id": direction.option_id})

        results = await asyncio.gather(
            *(draft_option(direction) for direction in directions.options if direction.option_id not in work.options),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        options = [work.options[direction.option_id] for direction in directions.options]
        links = await self._ask("solution_architect", "solution_links", {
            "proposal_version": work.version,
            "options": [option.model_dump(mode="json") for option in options],
            "recommended_option_id": directions.recommended_option_id,
            "document_sections": {key: getattr(directions, key) for key in DOCUMENT_REVIEW_SECTIONS},
            "meeting": {key: payload["meeting"][key] for key in ("agenda", "consensus")},
            "required_remediation": payload["required_remediation"],
            "previous_validation_errors": context["previous_validation_errors"],
            "available_sections": payload["available_sections"],
        }, SolutionLinks)
        return SolutionOutline(options=options, **directions.model_dump(exclude={"options"}), **links.model_dump())

    async def _plan_solution_issues(self, work: SolutionWork, option: SolutionOption) -> None:
        issues = self.state.meeting.open_issues
        pending = [item for item in issues if item.issue_id not in work.issue_plans]
        batches = list(issue_batches(pending))
        payload = {
            "proposal_version": work.version,
            "recommended_option": option.model_dump(mode="json"),
            "available_sections": list(SOLUTION_SECTIONS),
        }

        async def plan_batch(batch: list[OpenIssue]) -> None:
            issue_ids = [item.issue_id for item in batch]
            try:
                result = await self._ask("solution_architect", "solution_issues", payload | {
                    "open_issues": [issue_input(item) for item in batch],
                }, IssuePlanBatch, check=lambda reply: check_issue_batch(reply, batch, option.option_id))
            except ModelFailure as error:
                raise ModelFailure(f"未决事项 {', '.join(issue_ids)}。{error}") from error
            for item in batch:
                details = result.plans[item.issue_id]
                work.issue_plans[item.issue_id] = IssuePlan(
                    issue_id=item.issue_id, section_id=f"{option.option_id}.{details.section}",
                    decision_owner=item.decision_owner, status=item.status, **details.model_dump(exclude={"section"}),
                )
            self._save("solution_issue_batch", {"version": work.version, "completed": len(work.issue_plans),
                                               "total": len(issues), "issue_ids": issue_ids})

        for start in range(0, len(batches), PARALLEL_BATCHES):
            results = await asyncio.gather(*(plan_batch(batch) for batch in batches[start:start + PARALLEL_BATCHES]),
                                           return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result

    async def _solution_validation(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        structural_errors = check_solution(proposal, state.meeting, state.scorecards)
        if structural_errors:
            proposal.validation_errors = structural_errors
        else:
            proposal.validation_errors = await self._validate_mapping_content(proposal)
        work = state.mapping_validation_work
        state.mapping_repair_ids = [] if structural_errors else mapping_repair_targets(
            proposal.validation_errors, state.meeting)
        if not state.mapping_repair_ids:
            state.mapping_validation_work = None
        if proposal.validation_errors:
            within_budget = state.mapping_revisions < self.settings.workflow.max_validation_revisions
            # An explicit retry can include one scoped repair for already recorded feedback.
            resumed_repair = work is not None and work.repair_on_resume and bool(state.mapping_repair_ids)
            if not within_budget and not resumed_repair:
                self._fail("方案映射校验超过有限重写次数", version=proposal.version,
                           errors=proposal.validation_errors)
                return
            if within_budget:
                state.mapping_revisions += 1
            state.solution_reason = "局部修复方案映射" if state.mapping_repair_ids else "方案映射校验退回"
            self._move(Stage.SOLUTION_REVISION, errors=proposal.validation_errors, version=proposal.version)
            return
        state.mapping_revisions = 0
        self._move(Stage.INDEPENDENT_REVIEW, version=proposal.version)

    async def _validate_mapping_content(self, proposal: SolutionProposal) -> list[str]:
        state = self.state
        work = state.mapping_validation_work
        required = work.required_issue_ids if work else set()
        requests = mapping_validation_requests(proposal, state.meeting, required_issue_ids=required)
        if not requests:
            return []
        fingerprint = mapping_fingerprint(self.settings, requests)
        started = work is None or work.fingerprint != fingerprint
        if started:
            work = state.mapping_validation_work = MappingValidationWork(
                fingerprint=fingerprint, required_issue_ids=required)
        assert work is not None
        active = mapping_batches(requests, work.split_batches)
        total = len(active)
        pending = deque((key, payload) for key, payload in active.items() if key not in work.results)
        progress = {"version": proposal.version, "total": total, "completed": len(work.results)}
        event = "solution_mapping_resumed" if work.results or work.split_batches else "solution_mapping_started"
        self._save(event, progress)

        async def check_batch(identifier: str, payload: dict) -> None:
            nonlocal total
            children = split_mapping_batch(payload)
            issues_only = all(check["kind"] == "issues" for check in payload["checks"])
            try:
                result = await self._ask("technical_expert", "solution_mapping", payload, GateAssessment,
                                         thinking_budget=768 if issues_only else None, retry_timeouts=not children)
            except ModelFailure as error:
                if not isinstance(error, ModelTimeout) or not children:
                    raise ModelFailure(f"语义复核批次 {identifier}。{error}") from error
                work.split_batches.add(identifier)
                total += len(children) - 1
                pending.extend(children.items())
                self._save("solution_mapping_split", {"version": proposal.version, "check_id": identifier,
                                                      "pending_ids": list(children), "total": total})
                return
            work.results[identifier] = result
            self._save("solution_mapping_checked", {"version": proposal.version, "check_id": identifier,
                                                  "completed": len(work.results), "total": total,
                                                  "errors": result.errors})

        while pending:
            wave = [pending.popleft() for _ in range(min(PARALLEL_BATCHES, len(pending)))]
            results = await asyncio.gather(*(check_batch(identifier, payload)
                                             for identifier, payload in wave),
                                           return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        return list(dict.fromkeys(error for identifier in mapping_batches(requests, work.split_batches)
                                  for error in work.results[identifier].errors))

    async def _revise_solution(self) -> None:
        self._move(Stage.SOLUTION_GENERATION, reason=self.state.solution_reason)

    async def _independent_reviews(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        material, catalog = review_material(proposal)
        accepted_sections = recommended_sections(proposal).union(DOCUMENT_REVIEW_SECTIONS)
        payload = {
            "proposal": material,
            "consensus": [entry.model_dump(mode="json") for entry in state.meeting.consensus],
        }
        completed = {review.dimension for review in state.pending_reviews}

        async def assess(dimension, role):
            result = await self._ask(role, "review", payload | {"dimension": dimension}, ReviewDraft,
                                     check=lambda draft: check_review_evidence(draft, catalog, accepted_sections))
            review = ReviewResult(
                review_id=f"RV-{proposal.version:03}-{dimension}", reviewer=role, proposal_version=proposal.version,
                dimension=dimension, weight=self.settings.review.weights[dimension],
                evidence=[catalog[identifier] for identifier in dict.fromkeys(result.evidence_ids)],
                **result.model_dump(exclude={"evidence_ids"}),
            )
            state.pending_reviews.append(review)
            self._save("independent_review", review.model_dump(mode="json"))

        results = await asyncio.gather(
            *(assess(dimension, role) for dimension, role in REVIEWERS.items() if dimension not in completed),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        self._move(Stage.REVIEW_AGGREGATION, version=proposal.version)

    async def _review_aggregation(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        card = aggregate(state.pending_reviews, proposal, self.settings.review,
                         check_solution(proposal, state.meeting, state.scorecards))
        summary = await self._ask("review_chair", "review_summary", {"scorecard": card.model_dump(mode="json")},
                                  ReviewSummary)
        card.summary = summary.summary
        state.scorecards.append(card)
        state.pending_reviews = []
        result = {"version": card.proposal_version, "score": card.weighted_score, "passed": card.passed,
                  "reasons": card.reasons}
        if card.passed:
            state.spec_revisions = 0
            self._move(Stage.REQUIREMENTS_GENERATION, **result)
        elif state.review_revisions >= self.settings.workflow.max_review_revisions:
            state.escalation = "review"
            self._move(Stage.HUMAN_ESCALATION, **result)
        else:
            state.review_revisions += 1
            state.solution_reason = f"评审 {card.scorecard_id} 要求整改"
            self._move(Stage.SOLUTION_REVISION, **result)

    async def _requirements(self) -> None:
        state = self.state
        card = state.scorecards[-1]
        if not card.passed or card.proposal_version != state.proposals[-1].version:
            self._fail("需求规格需要已通过评审的当前方案")
            return
        version = len(state.specs) + 1
        work = state.requirements_work
        if work is None or work.version != version or work.proposal_version != card.proposal_version:
            work = state.requirements_work = RequirementsWork(version=version, proposal_version=card.proposal_version)
            self._save("requirements_started", {"version": version, "proposal_version": card.proposal_version})
        material, sections = requirements_context(state)
        previous = state.specs[-1] if state.specs else None
        reused_plan = reuse_requirements_plan(previous, material) if previous else None
        if work.plan is None:
            event = {"version": version}
            if reused_plan is not None:
                work.plan = reused_plan
                event["reused_from"] = previous.version
            else:
                plan_context = material | {"sections": sections}
                if state.spec_feedback and previous:
                    plan_context["previous_requirements"] = [
                        {"requirement_id": entry.requirement_id, **entry.details.model_dump(
                            mode="json", include={"kind", "name", "description", "source_ids", "solution_sections"},
                        )}
                        for entry in previous.requirements
                    ]
                work.plan = await self._ask("requirements_engineer", "requirements_plan", plan_context, RequirementsPlan,
                                            check=lambda plan: check_requirements_plan(plan, material),
                                            thinking_budget=1536, max_tokens=4096, json_mode=True)
            self._save("requirements_plan_saved", event | {"total": len(work.plan.items)})
        baseline = previous if work.plan == reused_plan else None
        body = await self._draft_spec_body(work, material, sections, baseline)
        await self._draft_requirement_items(work, material, sections, baseline)
        draft = RequirementsDraft(**body.model_dump(),
                                  requirements=[work.requirements[index] for index in range(len(work.plan.items))])
        draft.constraints = list(dict.fromkeys([*state.brief.confirmed_constraints, *draft.constraints]))
        draft.assumptions = list(dict.fromkeys([*state.brief.assumptions, *draft.assumptions]))
        spec = build_spec(state, draft)
        state.specs.append(spec)
        state.requirements_work = None
        self._move(Stage.REQUIREMENTS_VALIDATION, version=spec.version, coverage=spec.traceability.coverage)

    async def _draft_spec_body(self, work: RequirementsWork, material: dict, sections: dict,
                               previous: RequirementsSpec | None) -> SpecSections:
        if work.sections is not None:
            return work.sections

        # Prior versions saved two larger sections. Both can still be reused as-is.
        completed = work.body.model_dump(exclude_none=True)
        for cached in (work.scope, work.design):
            if cached is not None:
                completed.update(cached.model_dump())
        for part, (schema, label, _) in SPEC_BODY_PARTS.items():
            if part in completed:
                continue
            context = requirements_chapter_context(material, sections, part)
            if part in {"overview", "interaction", "technical"}:
                relevant = set(context["sections"])
                context["requirements"] = [item.name for item in work.plan.items
                                           if relevant.intersection(item.solution_sections)]
            if previous:
                context["previous_chapter"] = previous.model_dump(mode="json", include={part})[part]
            context["open_issues"] = referenced_open_issues(self.state.meeting.open_issues, context)
            try:
                result = await self._ask("requirements_engineer", "requirements_chapter", context, schema,
                                         thinking_budget=512, max_tokens=3072, json_mode=True)
            except ModelFailure as error:
                raise ModelFailure(f"需求规格正文「{label}」未完成。{error}") from error
            value = result.items if isinstance(result, SpecPoints) else result
            setattr(work.body, part, value)
            completed[part] = value
            self._save("requirements_sections_saved", {"version": work.version, "part": label})
        return SpecSections.model_validate(completed)

    async def _draft_requirement_items(self, work: RequirementsWork, material: dict, sections: dict,
                                       previous: RequirementsSpec | None) -> None:
        plan = work.plan.items

        async def draft(index: int) -> None:
            item = plan[index]
            payload = requirements_item_context(material, sections, set(item.source_ids), set(item.solution_sections)) | {
                "item": item.model_dump(mode="json"),
                "feedback": material["feedback"],
            }
            if previous:
                original = previous.requirements[index]
                payload["previous_requirement"] = original.model_dump(mode="json", exclude={"tests"})
                payload["feedback"] = requirement_feedback(material["feedback"], original.requirement_id)
            payload["open_issues"] = referenced_open_issues(self.state.meeting.open_issues, payload)
            if item.kind == "FR":
                content_schema, requirement_schema = FunctionalRequirementContent, FunctionalRequirement
            else:
                content_schema, requirement_schema = NonfunctionalRequirementContent, NonfunctionalRequirement
            try:
                result = await self._ask("requirements_engineer", "requirements", payload, content_schema,
                                         thinking_budget=768, max_tokens=3072, json_mode=True, ignore_extra_fields=True,
                                         retry_as_fields=True)
            except ModelFailure as error:
                raise ModelFailure(f"需求条目「{item.name}」未完成。{error}") from error
            work.requirements[index] = requirement_schema(
                **result.model_dump(), kind=item.kind, name=item.name,
                source_ids=item.source_ids, solution_sections=item.solution_sections,
            )
            self._save("requirements_batch_saved", {"version": work.version, "completed": len(work.requirements),
                                                    "total": len(plan), "items": [item.name]})

        pending = [index for index in range(len(plan)) if index not in work.requirements]
        for start in range(0, len(pending), PARALLEL_BATCHES):
            results = await asyncio.gather(*(draft(index) for index in pending[start:start + PARALLEL_BATCHES]),
                                           return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result

    async def _requirements_validation(self) -> None:
        state = self.state
        spec = state.specs[-1]
        errors = list(spec.traceability.errors)
        if not errors:
            errors = await self._validate_spec_content(spec.version)
        state.spec_validation_work = None
        spec.validation_errors = errors
        if errors:
            spec.status = "invalid"
            state.spec_feedback = errors
            if state.spec_revisions >= self.settings.workflow.max_validation_revisions:
                self._fail("需求已达到允许的校验修订次数")
                return
            state.spec_revisions += 1
            self._move(Stage.REQUIREMENTS_GENERATION, version=spec.version, errors=errors)
        else:
            spec.status = "draft"
            self._move(Stage.HUMAN_APPROVAL, version=spec.version, coverage=spec.traceability.coverage)

    async def _validate_spec_content(self, version: int) -> list[str]:
        state = self.state
        material, sections = requirements_context(state)
        requests = spec_validation_requests(state, material, sections)
        work = state.spec_validation_work
        if work is None or work.version != version:
            work = state.spec_validation_work = SpecValidationWork(version=version)

        async def validate(label: str, payload: dict) -> None:
            try:
                result = await self._ask("requirements_validator", "spec_validation", payload, GateAssessment,
                                         thinking_budget=1536, max_tokens=2048, json_mode=True)
            except ModelFailure as error:
                raise ModelFailure(f"需求语义复核 {label}。{error}") from error
            work.results[label] = result
            self._save("spec_validation_batch_saved", {"version": version, "completed": len(work.results),
                                                       "total": len(requests), "batch": label})

        pending = [(label, payload) for label, payload in requests.items() if label not in work.results]
        for start in range(0, len(pending), PARALLEL_BATCHES):
            wave = pending[start:start + PARALLEL_BATCHES]
            results = await asyncio.gather(*(validate(label, payload) for label, payload in wave), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        return list(dict.fromkeys(error for label in requests for error in work.results[label].errors))
