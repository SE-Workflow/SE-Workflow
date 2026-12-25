import asyncio
import json
import re
from collections import defaultdict, deque
from collections.abc import Callable
from hashlib import sha256
from importlib.metadata import version
from math import isfinite
from time import monotonic
from typing import Any, Literal, cast
from uuid import uuid4

from .approval import spec_digest, spec_integrity_errors
from .clarification import clarification_answers, clarification_rounds, compact_supplement, unresolved_blockers
from .config import Settings
from .discussion import (
    AgendaBudget, check_consensus, ground_assessment, is_objection, resolution_candidates, run_round,
)
from .evaluation import (
    DOCUMENT_REVIEW_SECTIONS, FACT_MAPPING_FIELDS, aggregate, aggregate_issues, bind_issue_evidence,
    check_issue_review, check_issue_review_context, check_review_evidence, check_run_solution, index_section_evidence,
    issue_evidence_section, issue_review_result, issue_review_verdict, passed_current_review, recommended_sections,
    required_reviewers, review_material,
)
from .human import discussion_transcript, finish_agenda
from .idea import brief_context, build_agenda, build_brief, check_agenda, complete, effective_facts
from .model import (
    MAPPING_REVIEW_INSTRUCTIONS, PREVIOUS_MAPPING_REVIEW_INSTRUCTIONS, DiscussionLimit, ModelFailure, ModelGateway,
    ModelInvalidOutput, ModelOutputLimit, ModelServerError, ModelTimeout, prompt_for,
)
from .planning import (
    PARALLEL_BATCHES, apply_solution_patch, check_directions, check_issue_batch, compact_mapping_request,
    editable_mapping_sections, issue_batches, issue_input, mapping_batch_feedback, mapping_batches, mapping_finding_errors,
    mapping_repair_links, mapping_repair_targets,
    mapping_rows_from_evidence, planning_meeting, proposal_sections, related_sections, repair_mapping,
    run_mapping_requests, split_mapping_batch,
)
from .schemas import (
    ISSUE_REVIEWERS, REVIEWERS, SOLUTION_SECTIONS, AgendaDraft, ConsensusAssessment, DecisionLink,
    ExpertAdvice, FlowState,
    FunctionalRequirement, FunctionalRequirementContent, GateAssessment, IdeaDraft, IssuePlan, IssuePlanBatch,
    IssueDraft, IssueEvidenceSelection, IssueEvidenceTarget, IssueReviewDraft, IssueReviewResult,
    IssueReviewSubmission, IssueReviewWork,
    IssueSubmission, MappingAssessment, MappingEvidenceAssessment, MappingEvidenceFinding, MappingLinkRelevance,
    MappingRepair, MappingRepairById, MappingRepairSelection,
    MappingValidationWork, NonfunctionalRequirement, NonfunctionalRequirementContent, OpenIssue, OpenQuestion, OptionDirection,
    RequirementPlan, RequirementPlanBatch, RequirementsDraft, RequirementsOutlineWork, RequirementsPlan, RequirementsSpec,
    RequirementsWork, ReviewDraft, ReviewEvidence, Reviewer,
    ReviewResult, ReviewSummary,
    SolutionDirections, SolutionDraft, SolutionLinks, SolutionLinkSelections, SolutionOption, SolutionOptionDetails,
    SolutionOutline, SolutionPatch, SolutionProposal, SolutionTextPatch, SolutionWork, SpecPoints, SpecSections, SpecValidationWork,
    SourceLink, Stage, StageUsage, Utterance,
)
from .specification import (
    SPEC_BODY_PARTS, check_requirements_plan, merge_requirements_outline, referenced_open_issues, requirement_feedback,
    requirements_chapter_context, requirements_context, requirements_item_context, requirements_outline_batches,
    requirements_outline_context, requirements_outline_links, resolve_requirements_outline, reuse_requirements_plan,
    spec_validation_requests, split_requirements_outline,
)
from .state_machine import TERMINAL, WAITING, check_inputs, is_core, move, stage_group
from .store import ConcurrentUpdate, StateStore
from .traceability import build_spec


def create_run(
    store: StateStore,
    raw_idea: str,
    mode: Literal["model", "mock"],
    settings: Settings,
    *,
    run_id: str | None = None,
    document_ids: list[str] | None = None,
    project_id: str | None = None,
) -> FlowState:
    if settings.workflow.project_kind == "existing" and not project_id:
        raise ValueError("已有项目必须先导入并完成只读基线分析")
    if project_id or document_ids:
        if settings.workflow.mode != "core":
            raise ValueError("导入资料需要六阶段流程")
        if len(document_ids or []) > 10 or len(set(document_ids or [])) != len(document_ids or []):
            raise ValueError("最多可使用 10 份不同的文档")
        settings = settings.model_copy(deep=True)
        settings.workflow.project_kind = "existing" if project_id else "new"
    if settings.workflow.mode != "core":
        # Legacy engines only write v1, even when using a copy of the Studio defaults.
        settings = settings.model_copy(deep=True)
        settings.workflow.spec_schema_version = 1
    state = FlowState(
        document_ids=document_ids or [], project_id=project_id, project_kind=settings.workflow.project_kind,
        schema_version=settings.workflow.spec_schema_version,
        run_id=run_id or uuid4().hex, raw_idea=raw_idea, mode=mode, configuration=settings.model_dump(mode="json"),
        libraries={package: version(package) for package in
                   ("autogen-agentchat", "autogen-core", "autogen-ext", "openai", "pydantic")},
    )
    if is_core(state):
        from .data_assets import detect_initial_data
        from .input_analysis import bind_inputs
        from .profile_router import select_profile

        bind_inputs(store.path.parent, state)
        detect_initial_data(store.path.parent, state)
        select_profile(state, settings.workflow)
    store.create(state)
    return state


def retry_failed(store: StateStore, state: FlowState, *, agenda_time_limit: float | None = None,
                 model_timeout: float | None = None, max_stage_calls: int | None = None,
                 max_context_chars: int | None = None) -> None:
    if state.stage != Stage.FAILED or state.failed_stage is None:
        raise ValueError("当前流程没有可重试的失败步骤")
    target = state.failed_stage
    settings = Settings.for_run(state.configuration)
    if is_core(state):
        if not state.recoverable:
            raise ValueError("当前失败节点不可直接重试")
        model = settings.model.model_dump()
        limits = settings.workflow.model_dump()
        if model_timeout is not None:
            model["timeout_seconds"] = model_timeout
        if max_stage_calls is not None:
            limits["max_stage_calls"] = max_stage_calls
        if max_context_chars is not None:
            limits["max_context_chars"] = max_context_chars
        updated = Settings.for_run(settings.model_dump() | {"model": model, "workflow": limits})
        group = stage_group(state, target)
        assert group is not None
        usage = state.metrics.stage_usage.get(group)
        if usage and usage.calls >= max(settings.workflow.max_stage_calls, updated.workflow.max_stage_calls):
            raise ValueError(f"{group} 已用 {usage.calls} 次模型调用。max_stage_calls 须大于 {usage.calls}")
        if agenda_time_limit is not None:
            if target not in {Stage.DISCUSSION, Stage.CONSENSUS_CHECK} or state.agenda_item is None:
                raise ValueError("仅讨论失败时可以修改当前议题时限")
            if not isfinite(agenda_time_limit) or agenda_time_limit <= 0:
                raise ValueError("议题时限须为有限正数")
            state.agenda_item.time_limit_seconds = agenda_time_limit
        state.configuration = updated.model_dump(mode="json") | {"model": state.configuration.get("model", {}) | model}
        move(state, target, retry=True)
        state.failed_stage, state.error, state.recoverable = None, None, False
        store.save(state, "retry_failed", {"node": target})
        return
    lightweight = settings.workflow.mode == "lightweight"
    source_ids = set(effective_facts(state)) if lightweight else set()
    repair_ids = []
    data = {}
    recheck = (_stale_mapping_feedback(state, settings)
               if target in {Stage.SOLUTION_GENERATION, Stage.SOLUTION_REVISION, Stage.SOLUTION_VALIDATION} else None)
    if recheck is not None:
        target = Stage.SOLUTION_VALIDATION
    elif not state.recoverable:
        if state.failed_stage != Stage.SOLUTION_VALIDATION or not state.proposals:
            raise ValueError("当前流程没有可重试的失败步骤")
        proposal = state.proposals[-1]
        if errors := check_run_solution(state, proposal):
            raise ValueError("当前方案仍有映射错误。" + "。".join(errors))
        repair_ids = mapping_repair_targets(proposal.validation_errors, state.meeting, source_ids)
        if repair_ids:
            target = Stage.SOLUTION_GENERATION
            data["repair_proposal_version"] = proposal.version
            data["decision_ids"] = [key for key in repair_ids if key.startswith("DEC-")]
            data["issue_ids"] = [key for key in repair_ids if key.startswith("OI-")]
            data["source_ids"] = [key for key in repair_ids if key in source_ids]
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
        settings.model.timeout_seconds = model_timeout
        state.configuration = settings.model_dump(mode="json")
        data["model_timeout_seconds"] = model_timeout
    if recheck is not None:
        data.update(_start_mapping_recheck(state, recheck))
    elif repair_ids:
        state.mapping_repair_ids = repair_ids
        state.solution_reason = "局部修复方案映射"
        if state.mapping_validation_work is None and state.revision > 0:
            # Older failed snapshots cleared the cache just before recording the failure.
            previous = store.load(state.run_id, state.revision - 1)
            if previous.stage == Stage.SOLUTION_VALIDATION:
                state.mapping_validation_work = previous.mapping_validation_work
    work = state.mapping_validation_work
    if target == Stage.SOLUTION_VALIDATION and work is not None and state.proposals:
        proposal = state.proposals[-1]
        if not check_run_solution(state, proposal):
            requests = run_mapping_requests(state, proposal, work.required_issue_ids)
            active = mapping_batches(requests, work.split_batches, split_decisions=lightweight)
            saved_errors = [error for batch_id, payload in active.items() if batch_id in work.results
                            for error in mapping_batch_feedback(payload, work.results[batch_id].errors)]
            work.repair_on_resume |= bool(mapping_repair_targets(saved_errors, state.meeting, source_ids))
            # Older snapshots may record the failed batch only in the top-level error.
            failures = work.failures.copy()
            message = state.error or ""
            label, _, _ = message.partition("。")
            prefix = "语义复核批次 "
            if label.startswith(prefix):
                failures[label.removeprefix(prefix)] = message
            split_ids = [batch_id for batch_id, payload in active.items()
                         if batch_id not in work.results and (failure := failures.get(batch_id)) and (
                             failure.endswith(("(TimeoutError)", "(APITimeoutError)", "(InternalServerError)"))
                             or re.search(r", HTTP 5[0-9]{2}\)$", failure)
                         ) and split_mapping_batch(payload, split_decisions=lightweight)]
            if split_ids:
                work.split_batches.update(split_ids)
                data["split_mapping_batch"] = split_ids[0] if len(split_ids) == 1 else split_ids
                work.batch_ids = list(mapping_batches(requests, work.split_batches, split_decisions=lightweight))
                for batch_id in split_ids:
                    work.failures.pop(batch_id, None)
        else:
            work.repair_on_resume = False
    move(state, target, retry=True)
    state.failed_stage, state.error, state.recoverable = None, None, False
    store.save(state, "retry_failed", data)


def mapping_fingerprint(settings: Settings, requests: dict[str, dict], *,
                        historical: bool = False, previous_review: bool = False) -> str:
    model_identity = settings.model.model_dump(include={"name", "base_url", "version", "seed"})
    protocol = prompt_for("technical_expert")
    if settings.workflow.mode == "lightweight" and not historical:
        protocol = ([PREVIOUS_MAPPING_REVIEW_INSTRUCTIONS, MappingAssessment.model_json_schema()] if previous_review
                    else [MAPPING_REVIEW_INSTRUCTIONS, MappingEvidenceAssessment.model_json_schema()])
    identity = json.dumps([protocol, model_identity, requests], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(identity.encode("utf-8")).hexdigest()


def mapping_check_fingerprint(settings: Settings, key: str, request: dict) -> str:
    material = {
        "checks": request["checks"], "recommended_option_id": request["proposal"]["recommended_option_id"],
    }
    if "source_context" in request:
        material["source_context"] = request["source_context"]
    return mapping_fingerprint(settings, {key: material})


def _upgrade_mapping_review(state: FlowState, proposal: SolutionProposal, settings: Settings,
                            requests: dict[str, dict], fingerprint: str) -> MappingValidationWork | None:
    previous = state.mapping_validation_work
    if (previous is None or previous.fingerprint == fingerprint or settings.workflow.mode != "lightweight"
            or previous.proposal_version not in {None, proposal.version}):
        return None
    original = requests
    if previous.fingerprint != mapping_fingerprint(settings, requests, previous_review=True):
        original = run_mapping_requests(state, proposal, previous.required_issue_ids, same_field_only=True)
        if previous.fingerprint != mapping_fingerprint(settings, original, historical=True):
            original = run_mapping_requests(state, proposal, previous.required_issue_ids, include_source_context=False)
            if previous.fingerprint not in {
                mapping_fingerprint(settings, original, historical=True), mapping_fingerprint(settings, original),
                mapping_fingerprint(settings, original, previous_review=True),
            }:
                return None
    batches = mapping_batches(requests, previous.split_batches, split_decisions=True)
    old_batches = mapping_batches(original, previous.split_batches, split_decisions=True)
    work = MappingValidationWork(fingerprint=fingerprint, proposal_version=proposal.version,
                                 required_issue_ids=previous.required_issue_ids.copy(),
                                 split_batches=previous.split_batches.copy(), batch_ids=list(batches),
                                 repair_on_resume=previous.repair_on_resume)
    for key, request in batches.items():
        result = previous.results.get(key)
        # Previously passing checks keep their results when their reviewed evidence is still the same.
        if result is not None and not result.errors and key in old_batches:
            work.results[key] = result
            work.check_fingerprints[key] = mapping_check_fingerprint(settings, key, request)
        if key in previous.failures and key not in work.results:
            work.failures[key] = previous.failures[key]
    return work


def _stale_mapping_feedback(state: FlowState, settings: Settings) -> MappingValidationWork | None:
    previous = state.mapping_validation_work
    if settings.workflow.mode != "lightweight" or previous is None or not state.proposals:
        return None
    proposal = state.proposals[-1]
    if not proposal.validation_errors or check_run_solution(state, proposal):
        return None
    requests = run_mapping_requests(state, proposal, previous.required_issue_ids)
    upgraded = _upgrade_mapping_review(state, proposal, settings, requests, mapping_fingerprint(settings, requests))
    if upgraded is not None and previous.results.keys() - upgraded.results.keys():
        return upgraded
    return None


def _start_mapping_recheck(state: FlowState, work: MappingValidationWork) -> dict:
    proposal = state.proposals[-1]
    proposal.validation_errors = []
    state.mapping_validation_work = work
    state.mapping_repair_ids = []
    work.repair_on_resume = True
    return {"recheck_proposal_version": proposal.version, "reused_batches": len(work.results),
            "recheck_batches": [key for key in work.batch_ids if key not in work.results]}


def prepare_mapping_revision(state: FlowState, repaired: SolutionProposal) -> dict:
    proposal = state.proposals[-1]
    affected = state.mapping_repair_ids
    decision_ids = [key for key in affected if key.startswith("DEC-")]
    issue_ids = [key for key in affected if key.startswith("OI-")]
    source_ids = [key for key in affected if key.startswith("IDEA-")]
    previous = state.mapping_validation_work
    required = (previous.required_issue_ids if previous else set()) | set(issue_ids)
    requests = run_mapping_requests(state, repaired, required)
    settings = Settings.for_run(state.configuration)
    lightweight = settings.workflow.mode == "lightweight"
    work = MappingValidationWork(fingerprint=mapping_fingerprint(settings, requests), proposal_version=repaired.version,
                                 required_issue_ids=required)

    if previous and (settings.review.partial_recheck if lightweight else not decision_ids):
        prior = run_mapping_requests(state, proposal, previous.required_issue_ids)
        if previous.fingerprint == mapping_fingerprint(settings, prior):
            work.split_batches = previous.split_batches.copy()
            reviewed = mapping_batches(prior, previous.split_batches, split_decisions=lightweight)
            for key, request in mapping_batches(requests, work.split_batches, split_decisions=lightweight).items():
                result = previous.results.get(key)
                prior_request = reviewed.get(key)
                if (result is not None and not result.errors and prior_request is not None
                        and prior_request["checks"] == request["checks"]
                        and prior_request.get("source_context") == request.get("source_context")
                        and prior_request["proposal"]["recommended_option_id"] == request["proposal"]["recommended_option_id"]):
                    work.results[key] = result
                    work.check_fingerprints[key] = mapping_check_fingerprint(settings, key, request)

    work.batch_ids = list(mapping_batches(requests, work.split_batches, split_decisions=lightweight))
    state.mapping_validation_work = work
    state.proposals.append(repaired)
    state.solution_work = None
    state.mapping_repair_ids = []
    state.solution_reason = repaired.revision_reason
    return {"version": repaired.version, "repaired_from": proposal.proposal_id,
            "decision_ids": decision_ids, "issue_ids": issue_ids, "source_ids": source_ids,
            "reused_batches": len(work.results)}


class Workflow:
    def __init__(self, store: StateStore, state: FlowState, gateway: ModelGateway,
                 on_event: Callable[[str, dict], None] | None = None):
        self.store = store
        self.state = state
        self.gateway = gateway
        self.settings = Settings.for_run(state.configuration)
        self.on_event = on_event
        self.active_stage: Stage | None = None
        self.active_agenda = None
        self.last_tick = 0.0
        self.in_flight = 0

    def _save(self, kind: str, data: dict | None = None) -> None:
        if self.active_stage:
            now = monotonic()
            elapsed = now - self.last_tick
            durations = self.state.metrics.stage_seconds
            durations[self.active_stage] = durations.get(self.active_stage, 0) + elapsed
            if is_core(self.state):
                group = stage_group(self.state, self.active_stage)
                assert group is not None
                self.state.metrics.stage_usage.setdefault(group, StageUsage()).seconds += elapsed
            if self.active_agenda:
                self.active_agenda.active_seconds += elapsed
            self.last_tick = now
        self.store.save(self.state, kind, data)
        if self.on_event:
            self.on_event(kind, data or {})

    def _move(self, target: Stage, **data) -> None:
        source = self.state.stage
        if is_core(self.state) and self.state.issue_ledger:
            from .loop_budget import budget

            for row in self.state.issue_ledger:
                if row.status == "fixing" and (row.stage, target) in {
                    ("review", Stage.SOLUTION_VALIDATION), ("requirements", Stage.REQUIREMENTS_VALIDATION),
                    ("design", Stage.DESIGN_VALIDATION),
                }:
                    row.status = "pending_verification"
            data["loop_budget"] = budget(self.state, self.settings.workflow)
            data["last_closed"] = self.state.loop_usage.last_closed
            data["last_added"] = self.state.loop_usage.last_added
        move(self.state, target)
        self._save("transition", {"from": source, "to": target, **data})

    def _fail(self, error: str, recoverable: bool = False, **details) -> None:
        if is_core(self.state) and self.state.loop_usage.pending_stage:
            usage = self.state.loop_usage
            usage.failures.append({"stage": usage.pending_stage, "node": self.state.stage.value,
                                   "revision": self.state.revision, "reason": error})
            usage.stop_reason = error
        self.state.error, self.state.failed_stage, self.state.recoverable = error, self.state.stage, recoverable
        self._move(Stage.FAILED, error=error, recoverable=recoverable, **details)

    def _record_call(self, event: dict) -> None:
        metrics = self.state.metrics
        metrics.prompt_tokens += event["prompt_tokens"]
        metrics.completion_tokens += event["completion_tokens"]
        metrics.model_calls += 1
        metrics.model_failures += event["outcome"] == "api_error"
        metrics.invalid_outputs += event["outcome"] == "invalid"
        if is_core(self.state):
            self.in_flight -= 1
            group = stage_group(self.state, self.active_stage)
            assert group is not None
            usage = metrics.stage_usage.setdefault(group, StageUsage())
            usage.calls += 1
            usage.prompt_tokens += event["prompt_tokens"]
            usage.completion_tokens += event["completion_tokens"]
            event = event | {"business_stage": group}
        if self.active_agenda:
            self.active_agenda.tokens += event["prompt_tokens"] + event["completion_tokens"]
            event = event | {"agenda_id": self.active_agenda.agenda_id, "round": self.active_agenda.rounds}
        self._save("model_call", event)

    def _before_call(self, event: dict) -> None:
        limits = self.settings.workflow
        group = stage_group(self.state, self.active_stage)
        assert group is not None
        usage = self.state.metrics.stage_usage.setdefault(group, StageUsage())
        if usage.calls + self.in_flight >= limits.max_stage_calls:
            raise ModelFailure(f"{group} 达到阶段模型调用预算，可调整 max_stage_calls 后重试")
        if event["input_characters"] > limits.max_context_chars:
            raise ModelFailure(f"{group} 请求超出上下文字符预算，可调整 max_context_chars 后重试")
        self.in_flight += 1

    async def _ask(self, role, job, data, schema, **options):
        if is_core(self.state):
            from .context_pack import context_pack

            if self.state.project_impact and job not in ("core_document", "core_idea"):
                data = data | {"existing_project": self.state.project_impact.model_dump(mode="json")}
            pack = None if job == "core_document" else context_pack(self.state, stage_group(self.state), self.settings.workflow)
            if pack:
                data = data | {"rework_context": pack}
                options["context_limit"] = self.settings.workflow.max_context_chars
            options = {"before_call": self._before_call, "json_mode": True,
                       "max_tokens": self.settings.workflow.max_output_tokens} | options
        return await self.gateway.ask(role, job, data, schema, on_call=self._record_call, **options)

    async def run(self) -> FlowState:
        with self.store.claim(self.state.run_id):
            if self.store.load(self.state.run_id).revision != self.state.revision:
                raise ConcurrentUpdate("流程状态已变化，请重新读取后运行")
            try:
                return await self._run()
            except ConcurrentUpdate:
                current = self.store.load(self.state.run_id)
                if current.stage == Stage.CANCELLED:
                    return current
                raise

    async def _run(self) -> FlowState:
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
        core_mode = is_core(self.state)
        if core_mode:
            from .core import handlers as core_handlers

            handlers.update(core_handlers(self))
        while self.state.stage not in WAITING | TERMINAL:
            self.active_stage = self.state.stage
            if self.active_stage in {Stage.DISCUSSION, Stage.CONSENSUS_CHECK}:
                self.active_agenda = self.state.agenda_item
            self.last_tick = monotonic()
            try:
                check_inputs(self.state, self.active_stage)
                await handlers[self.active_stage]()
            except ModelFailure as exc:
                self._fail(str(exc), recoverable=True)
            except ValueError as exc:
                if not core_mode:
                    raise
                self._fail(str(exc), recoverable=True)
            finally:
                self.active_stage = self.active_agenda = None
        return self.state

    async def _initialize(self) -> None:
        self._move(Stage.IDEA_CLARIFICATION)

    async def _idea(self) -> None:
        state = self.state
        limits = self.settings.workflow
        supplements = [compact_supplement(entry.note) for entry in state.human_decisions if entry.action == "clarify"]
        previous = state.brief
        answers = clarification_answers(state)
        answered = {answer.field for answer in answers}
        rounds = clarification_rounds(state)
        draft = await self._ask("idea_clarifier", "idea", {
            "raw_idea": state.raw_idea, "supplements": supplements,
            "mode": limits.mode, "required_core_fields": limits.required_core_fields,
            "previous_fields": previous.model_dump(mode="json", include={"fields"})["fields"] if previous else {},
            "previous_pending": [item.model_dump(mode="json") for item in unresolved_blockers(previous, answered)],
            "clarification_answers": [answer.model_dump(mode="json") for answer in answers],
        }, IdeaDraft)
        state.brief = build_brief(draft, [state.raw_idea, *supplements], previous=previous, settings=limits,
                                  clarification_answers=answers, clarification_rounds=rounds)
        if not complete(state.brief, limits):
            self._move(Stage.WAITING_FOR_USER, completeness=state.brief.completeness,
                       questions=list(state.brief.questions.values()))
            return
        agenda = await self._ask("chair", "agenda", {
            "brief": state.brief.model_dump(mode="json"),
            "mode": self.settings.workflow.mode,
            "topic_settings": self.settings.workflow.model_dump(include={
                "target_min_topics", "target_max_topics", "allow_topic_expansion",
            }),
        }, AgendaDraft, check=lambda draft: check_agenda(draft, self.settings.workflow))
        state.meeting.agenda = build_agenda(agenda)
        state.meeting.agenda_expansion_reason = agenda.expansion_reason
        for pending in state.brief.pending_items:
            state.meeting.open_issues.append(OpenIssue(
                issue_id=f"OI-{len(state.meeting.open_issues) + 1:03}", agenda_id=state.brief.idea_id,
                summary=pending.summary, source_ids=[state.brief.idea_id], status="open",
                decision_owner="项目负责人", critical=bool(pending.blocking_reason),
            ))
        self._move(Stage.DISCUSSION, agenda_count=len(state.meeting.agenda),
                   completeness=state.brief.completeness)

    async def _discussion(self) -> None:
        state, limits = self.state, self.settings.workflow
        item = state.agenda_item
        if item is None:
            self._move(Stage.SOLUTION_GENERATION)
            return
        assert state.brief is not None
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
        decisions = [entry.model_dump(mode="json") for entry in state.meeting.active_decisions]
        payload = {
            "brief": state.brief.model_dump(mode="json"), "agenda": item.model_dump(mode="json"),
            "pending_objections": pending, "previous_feedback": state.round_notes, "previous_decisions": decisions,
            "decision_ids": [entry["decision_id"] for entry in decisions],
            "mode": limits.mode,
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
        item = state.agenda_item
        assert item is not None
        item.stop_reason = reason
        item.termination_reason = reason
        state.escalation = "discussion"
        self._move(Stage.HUMAN_ESCALATION, agenda_id=item.agenda_id, reason=reason)

    async def _consensus(self) -> None:
        state, limits = self.state, self.settings.workflow
        item = state.agenda_item
        assert item is not None
        assert state.brief is not None
        if item.stop_reason:
            self._escalate_discussion(item.stop_reason)
            return
        turns = discussion_transcript(state, item)
        pending = [t for t in turns if is_objection(t) and t.utterance_id not in state.resolved_objections]
        current = [turn for turn in turns if turn.round == item.rounds and turn.proposal_version == item.rounds]
        lightweight = limits.mode == "lightweight"
        proposal_id = next((turn.utterance_id for turn in current if turn.speaker == "proposer"), None)
        synthesis_id = next((turn.utterance_id for turn in current if turn.phase == "synthesize"), None)
        required_basis = ([turn.utterance_id for turn in current if turn.position is not None]
                          if lightweight else [ref for ref in (proposal_id, synthesis_id) if ref is not None])
        revision_reasons = [turn.utterance_id for turn in current if turn.position in {"block", "accept_with_change"}]
        budget = AgendaBudget(item, limits)
        candidates = resolution_candidates(item.rounds, turns)
        try:
            budget.remaining()
            information_gaps = [turn for turn in current if turn.position == "needs_information"]
            if lightweight and information_gaps:
                state.round_open_questions = [
                    OpenQuestion(summary=turn.proposed_change or turn.claim, refs=[turn.utterance_id],
                                 decision_owner="项目负责人", critical=True) for turn in information_gaps
                ]
                self._escalate_discussion("缺少决定所必需的信息")
                return
            if (lightweight or limits.decision_mode == "consensus") and revision_reasons and not candidates:
                assessment = ConsensusAssessment(decision=None, remaining_constraints=list(state.round_constraints))
                self._save("consensus_requires_revision", {"agenda_id": item.agenda_id, "round": item.rounds,
                                                          "utterance_ids": revision_reasons})
            else:
                assessment = await self._ask("consensus_checker", "consensus", {
                    "agenda": item.model_dump(mode="json"), "brief": state.brief.model_dump(mode="json"),
                    "mode": limits.mode,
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
        ground_assessment(assessment, current, required_basis, candidates, lightweight=lightweight)
        final_round = item.rounds >= limits.max_discussion_rounds
        result = check_consensus(item, turns, assessment, set(state.resolved_objections), limits, final_round)
        state.round_notes = result.notes
        state.round_constraints = assessment.remaining_constraints
        questions = {entry.summary: entry for entry in (
            assessment.open_questions if lightweight else [*state.round_open_questions, *assessment.open_questions]
        )}
        state.round_open_questions = list(questions.values())
        state.resolved_objections = sorted(result.resolved)
        if result.mode:
            finish_agenda(state, item, result.mode, result.decision, assessment.basis, assessment=assessment)
            self._move(Stage.DISCUSSION, agenda_id=item.agenda_id, decision_mode=result.mode, decision=result.decision)
        elif lightweight and (assessment.remaining_constraints or any(entry.critical for entry in questions.values())):
            self._escalate_discussion("关键约束或验收信息待确认")
        elif lightweight and questions and not result.pending and not result.notes:
            finish_agenda(state, item, "deferred", None, assessment.basis)
            self._move(Stage.DISCUSSION, agenda_id=item.agenda_id, result="已登记待确认事项")
        elif lightweight and not result.pending and not assessment.unverified_positions:
            self._escalate_discussion("当前议题缺少可确认的结论或必要表态")
        elif final_round or item.message_count >= limits.max_agenda_messages:
            self._escalate_discussion("议题达到最大讨论轮数" if final_round else "议题消息数量达到上限")
        else:
            state.round_started = False
            self._move(Stage.DISCUSSION, agenda_id=item.agenda_id, result="需要修订", notes=result.notes)

    def _solution_payload(self) -> dict:
        state = self.state
        return {
            "brief": brief_context(state),
            "source_facts": {key: fact.model_dump(mode="json") for key, (_, fact) in effective_facts(state).items()}
            if self.settings.workflow.mode == "lightweight" else {},
            "mode": self.settings.workflow.mode,
            "meeting": planning_meeting(state.meeting, examples_per_agenda=1),
            "human_decisions": [entry.model_dump(mode="json", exclude={"actor", "at"})
                                for entry in state.human_decisions
                                if entry.action in {"revise-review", "decide-review", "reject-solution"}],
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
        roles = ("technical_expert", "business_expert") if self.settings.workflow.mode == "legacy" else ()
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
        if recheck := _stale_mapping_feedback(state, self.settings):
            self._move(Stage.SOLUTION_VALIDATION, version=proposal.version, **_start_mapping_recheck(state, recheck))
            return
        affected = state.mapping_repair_ids
        decisions = [entry for entry in state.meeting.active_decisions if entry.decision_id in affected]
        issues = [entry for entry in state.meeting.open_issues if entry.issue_id in affected]
        lightweight = self.settings.workflow.mode == "lightweight"
        work = state.mapping_validation_work
        link_additions = defaultdict(list)
        removable = defaultdict(set)
        resolved_by_link = set()
        feedback = set(proposal.validation_errors)
        if lightweight and work and work.proposal_version == proposal.version and work.link_findings:
            requests = run_mapping_requests(state, proposal, work.required_issue_ids)
            if work.fingerprint == mapping_fingerprint(self.settings, requests):
                for findings in work.link_findings.values():
                    for finding in findings:
                        source_id = finding.check_id.rsplit("/", 1)[0]
                        message = f"{finding.check_id}：{finding.detail}"
                        if source_id not in affected or message not in feedback:
                            continue
                        if finding.kind == "missing_link":
                            link_additions[source_id].extend(finding.evidence_ids)
                            resolved_by_link.add(message)
                        elif finding.kind == "irrelevant_evidence":
                            removable[source_id].update(finding.evidence_ids)
        remaining_feedback = [message for message in proposal.validation_errors if message not in resolved_by_link]
        if link_additions and not remaining_feedback:
            patch = MappingRepairById(repairs={key: MappingRepairSelection(evidence_ids=ids)
                                              for key, ids in link_additions.items()})
            repaired = repair_mapping(state, proposal, patch, affected)
            self._move(Stage.SOLUTION_VALIDATION, **prepare_mapping_revision(state, repaired))
            return
        facts = effective_facts(state)
        sources = {key: fact.model_dump(mode="json") for key, (_, fact) in facts.items()
                   if lightweight and key in affected}
        issue_ids = {entry.issue_id for entry in issues}
        issue_plans = [plan for plan in proposal.issue_plans if plan.issue_id in issue_ids]
        section_text = proposal.sections(mode="json")
        cited_sections = set(re.findall(r"[A-Z][A-Z0-9_-]*\.[a-z_]+", "\n".join(proposal.validation_errors)))
        linked_sections = {plan.section_id for plan in issue_plans}
        if issues:
            linked_sections.update(cited_sections & recommended_sections(proposal))
        issue_sections = {identifier: section_text[identifier] for identifier in sorted(linked_sections)}
        sections: dict[str, dict[str, str]] = {}
        replaceable = set()
        if decisions or sources:
            sections = {identifier: {} for identifier in section_text}
            for identifier, evidence in review_material(proposal)[1].items():
                if evidence.section_id in sections:
                    sections[evidence.section_id][identifier] = evidence.quote
            replaceable = cited_sections & sections.keys()
        repaired = None

        def check_patch(patch: MappingRepair | MappingRepairById) -> None:
            nonlocal repaired
            if isinstance(patch, MappingRepairById):
                for key, selection in patch.repairs.items():
                    if set(selection.remove_evidence_ids) - removable.get(key, set()):
                        raise ValueError(f"{key} 须从 removable_evidence 中选择可移除的证据")
                selections = patch.repairs.copy()
                for key, ids in link_additions.items():
                    selection = selections.get(key, MappingRepairSelection())
                    selections[key] = selection.model_copy(update={"evidence_ids": [*ids, *selection.evidence_ids]})
                patch = patch.model_copy(update={"repairs": selections})
            prefix = proposal.recommended_option_id + "."
            if invalid := [key for key, details in patch.issue_plans.items()
                           if prefix + details.section.removeprefix(prefix) not in issue_sections]:
                raise ValueError("未决事项须关联 issue_sections 中提供的方案章节 " + "、".join(invalid))
            repaired = repair_mapping(state, proposal, patch, affected, replacement_sections=replaceable)

        decision_links = [link for link in proposal.decision_links if link.decision_id in affected]
        source_links = [link for link in proposal.source_links if link.source_id in sources]
        repair_input = {
            "proposal_id": proposal.proposal_id, "recommended_option_id": proposal.recommended_option_id,
            "decisions": [entry.model_dump(mode="json") for entry in decisions],
            "decision_links": mapping_repair_links(decision_links, sections) if lightweight
                              else [link.model_dump(mode="json") for link in decision_links],
            "source_facts": sources,
            "source_links": mapping_repair_links(source_links, sections),
            "open_issues": [issue_input(entry) for entry in issues],
            "current_issue_plans": [plan.model_dump(mode="json") for plan in issue_plans],
            "issue_sections": issue_sections,
            "validation_errors": remaining_feedback,
            "sections": sections,
            "editable_sections": editable_mapping_sections(proposal) if decisions or sources else [],
        }
        if lightweight:
            repair_input["repair_targets"] = {entry.decision_id: "decision" for entry in decisions} | dict.fromkeys(sources, "source")
            repair_input["replaceable_sections"] = sorted(replaceable)
            repair_input["removable_evidence"] = {key: sorted(ids) for key, ids in removable.items()}
            if link_additions:
                repair_input["confirmed_link_additions"] = dict(link_additions)
            if sources:
                checks = (check for request in run_mapping_requests(state, proposal, set()).values()
                          for check in request["checks"] if check.get("source_id") in sources)
                related_facts = set()
                related_decisions = set()
                for check in checks:
                    related_facts.update(check["related_source_ids"])
                    related_decisions.update(check["related_decision_ids"])
                repair_input["related_source_facts"] = {key: facts[key][1].model_dump(mode="json")
                                                        for key in sorted(related_facts - sources.keys())}
                repair_input["related_decisions"] = {entry.decision_id: entry.decision for entry in state.meeting.active_decisions
                                                      if entry.decision_id in related_decisions and entry.decision_id not in affected}
        await self._ask("solution_architect", "solution_mapping_repair", repair_input,
                        MappingRepairById if lightweight else MappingRepair, check=check_patch, max_tokens=4096,
            thinking_budget=1536 if lightweight else None, json_mode=lightweight)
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
            legacy = self.settings.workflow.mode == "legacy"
            max_options = self.settings.proposal.max_option_count
            work.directions = await self._ask("solution_architect", "solution_directions", context | {
                "max_option_count": 2 if legacy else max_options,
                "previous_directions": [{key: option[key] for key in ("option_id", "name", "architecture")}
                                        for option in previous_options.values()],
                "previous_document_sections": {key: previous[key] for key in DOCUMENT_REVIEW_SECTIONS if key in previous},
            }, SolutionDirections, check=lambda draft: check_directions(
                draft, legacy=legacy, max_options=max_options,
                alternative_requested=bool(
                    self.state.brief.alternative_request if self.state.brief else None
                ),
            ))
            self._save("solution_directions_saved", {"version": work.version})
        directions = work.directions
        assert directions is not None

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
        outline = SolutionOutline(options=options, decision_links=[], **directions.model_dump(exclude={"options"}))
        link_input = {
            "proposal_version": work.version,
            "recommended_option_id": directions.recommended_option_id,
            "document_sections": {key: getattr(directions, key) for key in DOCUMENT_REVIEW_SECTIONS},
            "meeting": {key: payload["meeting"][key] for key in ("agenda", "consensus")},
            "source_facts": payload["source_facts"],
            "mode": payload["mode"],
            "required_remediation": payload["required_remediation"],
            "previous_validation_errors": context["previous_validation_errors"],
            "available_sections": payload["available_sections"],
        }
        if payload["mode"] == "legacy":
            links = await self._ask("solution_architect", "solution_links", link_input | {
                "options": [option.model_dump(mode="json") for option in options],
            }, SolutionLinks, max_tokens=4096)
        else:
            _, catalog = index_section_evidence(outline.sections(mode="json"))
            decisions = {item.decision_id for item in self.state.meeting.active_decisions}
            source_facts = effective_facts(self.state)
            required_fields = FACT_MAPPING_FIELDS | set(self.settings.workflow.required_core_fields)
            links = None

            def check_selections(selection: SolutionLinkSelections) -> None:
                nonlocal links
                links = SolutionLinks(
                    decision_links=cast(list[DecisionLink], mapping_rows_from_evidence(
                        selection.decision_evidence or {}, catalog, "decision_id", decisions
                    )),
                    source_links=cast(list[SourceLink], mapping_rows_from_evidence(
                        selection.source_evidence or {}, catalog, "source_id", set(source_facts)
                    )),
                    review_responses=selection.review_responses,
                )

            await self._ask("solution_architect", "solution_links", link_input | {
                "options": [option.model_dump(mode="json", include={"option_id", "name"}) for option in options],
                "section_evidence": {key: item.model_dump(mode="json") for key, item in catalog.items()},
                "required_source_ids": [key for key, (field, _) in source_facts.items() if field in required_fields],
            }, SolutionLinkSelections, check=check_selections, max_tokens=4096, json_mode=True)
            assert links is not None
        return outline.model_copy(update={key: getattr(links, key) for key in SolutionLinks.model_fields})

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
        structural_errors = check_run_solution(state, proposal)
        if structural_errors:
            proposal.validation_errors = structural_errors
        else:
            proposal.validation_errors = await self._validate_mapping_content(proposal)
        work = state.mapping_validation_work
        source_ids = set(effective_facts(state)) if self.settings.workflow.mode == "lightweight" else set()
        state.mapping_repair_ids = [] if structural_errors else mapping_repair_targets(
            proposal.validation_errors, state.meeting, source_ids)
        if not state.mapping_repair_ids and (self.settings.workflow.mode == "legacy" or proposal.validation_errors):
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
        lightweight = self.settings.workflow.mode == "lightweight"
        work = state.mapping_validation_work
        required = work.required_issue_ids if work else set()
        requests = run_mapping_requests(state, proposal, required)
        if not requests:
            return []
        fingerprint = mapping_fingerprint(self.settings, requests)
        started = work is None or work.fingerprint != fingerprint
        if started:
            previous = work
            work = _upgrade_mapping_review(state, proposal, self.settings, requests, fingerprint)
            if work is None:
                work = MappingValidationWork(fingerprint=fingerprint, proposal_version=proposal.version,
                                             required_issue_ids=required)
                if previous and proposal.revised_sections and self.settings.review.partial_recheck:
                    work.split_batches = previous.split_batches.copy()
                    for key, request in mapping_batches(requests, work.split_batches, split_decisions=lightweight).items():
                        digest = mapping_check_fingerprint(self.settings, key, request)
                        if previous.check_fingerprints.get(key) == digest and key in previous.results:
                            if not previous.results[key].errors:
                                work.results[key] = previous.results[key]
                                work.check_fingerprints[key] = digest
            state.mapping_validation_work = work
        assert work is not None
        active = mapping_batches(requests, work.split_batches, split_decisions=lightweight)
        material, evidence = review_material(proposal) if lightweight else ({"sections": {}}, {})
        evidence_ids = {(item.section_id, item.quote): key for key, item in evidence.items()}
        work.proposal_version = proposal.version
        work.batch_ids = list(active)
        work.failures = {key: error for key, error in work.failures.items() if key in active and key not in work.results}
        pending = deque((key, payload) for key, payload in active.items() if key not in work.results)
        progress = {"version": proposal.version, "total": len(work.batch_ids), "completed": len(work.results)}
        event = "solution_mapping_resumed" if work.results or work.split_batches else "solution_mapping_started"
        self._save(event, progress)

        def enqueue_children(identifier: str, children: dict[str, dict], reason: str) -> None:
            work.split_batches.add(identifier)
            work.failures.pop(identifier, None)
            del active[identifier]
            active.update(children)
            position = work.batch_ids.index(identifier)
            work.batch_ids[position:position + 1] = list(children)
            pending.extend(children.items())
            self._save("solution_mapping_split", {"version": proposal.version, "check_id": identifier,
                                                 "pending_ids": list(children), "total": len(work.batch_ids),
                                                 "reason": reason})

        async def check_batch(identifier: str, payload: dict) -> None:
            children = split_mapping_batch(payload, split_decisions=lightweight)
            if children and len(payload["checks"]) == 1 and payload["checks"][0]["kind"] == "decision":
                enqueue_children(identifier, children, "decision_clauses")
                return
            issues_only = all(check["kind"] == "issues" for check in payload["checks"])
            request = compact_mapping_request(payload, material["sections"], evidence_ids) if lightweight else payload
            errors = []

            def check_findings(assessment: MappingEvidenceAssessment) -> None:
                nonlocal errors
                errors = mapping_finding_errors(request, assessment, evidence)

            try:
                assessment = await self._ask(
                    "technical_expert", "solution_mapping", request, MappingEvidenceAssessment if lightweight else GateAssessment,
                    check=check_findings if lightweight else None, thinking_budget=768 if lightweight or issues_only else None,
                    max_tokens=2048 if lightweight else 1024, json_mode=lightweight,
                    retry_timeouts=not children and not lightweight,
                )
                if lightweight and "decision_context" in payload["checks"][0]:
                    assessment = await self._confirm_split_link_findings(payload["checks"][0], assessment, evidence)
                    errors = mapping_finding_errors(request, assessment, evidence)
            except ModelFailure as error:
                timeout = isinstance(error, ModelTimeout)
                server_error = isinstance(error, ModelServerError)
                if children and (timeout or server_error):
                    enqueue_children(identifier, children, "timeout" if timeout else "server_error")
                    return
                message = f"语义复核批次 {identifier}。{error}"
                work.failures[identifier] = message
                self._save("solution_mapping_failed", {"version": proposal.version, "check_id": identifier,
                                                      "timeout": timeout, "error": message})
                if not (timeout or server_error):
                    raise ModelFailure(message) from error
                return
            work.failures.pop(identifier, None)
            if lightweight:
                assert isinstance(assessment, MappingEvidenceAssessment)
                result = GateAssessment(errors=errors)
                link_findings = [finding for finding in assessment.findings
                                 if finding.kind in {"missing_link", "irrelevant_evidence"}]
                if link_findings:
                    work.link_findings[identifier] = link_findings
                else:
                    work.link_findings.pop(identifier, None)
            else:
                assert isinstance(assessment, GateAssessment)
                result = assessment
            work.results[identifier] = result
            work.check_fingerprints[identifier] = mapping_check_fingerprint(self.settings, identifier, payload)
            self._save("solution_mapping_checked", {"version": proposal.version, "check_id": identifier,
                                                  "completed": len(work.results), "total": len(work.batch_ids),
                                                  "errors": result.errors})

        while pending:
            wave = [pending.popleft() for _ in range(min(PARALLEL_BATCHES, len(pending)))]
            results = await asyncio.gather(*(check_batch(identifier, payload)
                                             for identifier, payload in wave),
                                           return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        if work.failures:
            raise ModelFailure("；".join(work.failures[key] for key in work.batch_ids if key in work.failures))
        return list(dict.fromkeys(error for identifier in work.batch_ids
                                  for error in mapping_batch_feedback(active[identifier], work.results[identifier].errors)))

    async def _confirm_split_link_findings(self, check: dict, assessment: MappingEvidenceAssessment,
                                          catalog: dict[str, ReviewEvidence]) -> MappingEvidenceAssessment:
        questioned = {key for finding in assessment.findings if finding.kind == "irrelevant_evidence"
                      for key in finding.evidence_ids}
        if not questioned:
            return assessment

        def check_selection(result: MappingLinkRelevance) -> None:
            if set(result.irrelevant_evidence_ids) - questioned:
                raise ValueError("请使用本次提交确认的引用编号")

        result = await self._ask("technical_expert", "solution_mapping_link_relevance", {
            "check_id": check["check_id"], "decision": check["decision_context"],
            "evidence": {key: catalog[key].model_dump(mode="json") for key in sorted(questioned)},
        }, MappingLinkRelevance, check=check_selection, thinking_budget=512, max_tokens=1024, json_mode=True)
        findings = [finding for finding in assessment.findings if finding.kind != "irrelevant_evidence"]
        if confirmed := sorted(set(result.irrelevant_evidence_ids)):
            locations = "、".join(f"{catalog[key].section_id}/{key}" for key in confirmed)
            findings.append(MappingEvidenceFinding(
                check_id=check["check_id"], kind="irrelevant_evidence", evidence_ids=confirmed,
                detail=f"引用 {locations} 与完整决定的各分项均无关，应移除这些引用。",
            ))
        return MappingEvidenceAssessment(findings=findings)

    async def _revise_solution(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        if self.settings.workflow.mode == "legacy" or state.mapping_repair_ids:
            self._move(Stage.SOLUTION_GENERATION, reason=state.solution_reason)
            return
        if not self.settings.review.partial_revision:
            state.solution_reason = f"整版整改 {proposal.proposal_id} · 配置使用整版整改"
            self._move(Stage.SOLUTION_GENERATION, reason=state.solution_reason)
            return
        card = state.scorecards[-1] if state.scorecards else None
        prior_responses = ({item.review_id for item in proposal.review_responses}
                           if card and proposal.version > card.proposal_version else set())
        pending = [item for item in (card.remediation if card else []) if item.review_id not in prior_responses]
        remediation = {item.review_id: set(item.section_ids) for item in pending}
        targets = {section for sections in remediation.values() for section in sections}
        sections = proposal_sections(proposal)
        issues = card.open_review_issues if card else []
        blockers = {issue.issue_id: issue for issue in issues if issue.severity == "blocking"}
        text_revision = (card is not None and state.solution_reason == f"评审 {card.scorecard_id} 要求整改"
                         and bool(remediation) and remediation.keys() <= blockers.keys() and targets <= sections.keys()
                         and not proposal.validation_errors
                         and not any(issue.change_request or issue.arbitration_reason for issue in issues))
        allowed = targets
        if not text_revision:
            decisions = {key for issue in issues for key in [*issue.related_decisions,
                         *(issue.change_request.source_ids if issue.change_request else [])]}
            allowed = related_sections(proposal, targets, decisions) if targets else set(sections)
        if proposal.validation_errors and not targets:
            # Error messages can identify a scoped link or chapter. The patch still
            # has to preserve coverage of all confirmed decisions and source facts.
            invalid_sections = set(re.findall(r"[A-Z][A-Z0-9_-]*\.[a-z_]+", "\n".join(proposal.validation_errors)))
            if invalid_sections & sections.keys():
                allowed = related_sections(proposal, invalid_sections & sections.keys(), set())
        candidate = None
        if proposal.validation_errors and not remediation and check_run_solution(state, proposal):
            try:
                candidate = apply_solution_patch(state, proposal, SolutionPatch(explanation="清理无效章节及重复映射"),
                                                 allowed, remediation)
            except ValueError:
                # Missing evidence or coverage needs a content-aware patch.
                pass

        def check_patch(patch: SolutionTextPatch) -> None:
            nonlocal candidate
            candidate = apply_solution_patch(state, proposal, patch, allowed, remediation)

        patch = None
        if text_revision:
            material, _ = review_material(proposal)
            relevant_decisions = {key for review_id in remediation for key in blockers[review_id].related_decisions}
            relevant_decisions.update(link.decision_id for link in proposal.decision_links if link.section_id in allowed)
            relevant_sources = {link.source_id for link in proposal.source_links if link.section_id in allowed}
            patch = await self._ask("solution_architect", "solution_revision", {
                "revision_mode": "text_edits",
                "recommended_option_id": proposal.recommended_option_id,
                "required_remediation": [item.model_dump(mode="json") | {
                    "description": blockers[item.review_id].description,
                    "target_section": blockers[item.review_id].target_section,
                    "related_decisions": blockers[item.review_id].related_decisions,
                } for item in pending],
                "confirmed_decisions": {item.decision_id: item.decision for item in state.meeting.active_decisions
                                        if item.decision_id in relevant_decisions},
                "source_facts": {key: fact.value for key, (_, fact) in effective_facts(state).items()
                                 if key in relevant_sources},
                "sections": {key: material["sections"][key] for key in sorted(allowed)},
                "appendable_sections": [key for key in (*editable_mapping_sections(proposal), *DOCUMENT_REVIEW_SECTIONS)
                                        if key in allowed],
            }, SolutionTextPatch, check=check_patch, thinking_budget=1024, max_tokens=4096, json_mode=True)
        elif candidate is None:
            payload = self._solution_payload()
            _, catalog = index_section_evidence(proposal.sections(mode="json"))
            patch = await self._ask("solution_architect", "solution_revision", {
                "brief": payload["brief"], "source_facts": payload["source_facts"], "meeting": payload["meeting"],
                "human_decisions": payload["human_decisions"], "revision_reason": state.solution_reason,
                "required_remediation": [item.model_dump(mode="json") for item in pending],
                "review_issues": [issue.model_dump(mode="json") for issue in issues],
                "recommended_option_id": proposal.recommended_option_id,
                "validation_errors": proposal.validation_errors,
                "sections": {key: sections[key] for key in sorted(allowed)},
                "section_evidence": {key: item.model_dump(mode="json") for key, item in catalog.items()
                                     if item.section_id in allowed},
                "decision_links": [item.model_dump(mode="json") for item in proposal.decision_links
                                   if item.section_id in allowed],
                "source_links": [item.model_dump(mode="json") for item in proposal.source_links
                                 if item.section_id in allowed],
            }, SolutionPatch, check=check_patch, max_tokens=4096, json_mode=True)
        if patch is not None and patch.full_revision_reason:
            state.solution_reason = f"整版整改 {proposal.proposal_id} · {patch.full_revision_reason}"
            self._move(Stage.SOLUTION_GENERATION, reason=state.solution_reason)
            return
        assert candidate is not None
        state.proposals.append(candidate)
        self._move(Stage.SOLUTION_VALIDATION, version=candidate.version, revised_sections=candidate.revised_sections,
                   reason=candidate.revision_reason)

    async def _independent_reviews(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        if self.settings.workflow.mode == "lightweight":
            await self._issue_reviews(proposal)
            self._move(Stage.REVIEW_AGGREGATION, version=proposal.version)
            return
        material, catalog = review_material(proposal)
        accepted_sections = recommended_sections(proposal).union(DOCUMENT_REVIEW_SECTIONS)
        payload = {
            "proposal": material,
            "consensus": [entry.model_dump(mode="json") for entry in state.meeting.consensus],
        }
        completed = {
            review.dimension
            for review in state.pending_reviews
            if isinstance(review, ReviewResult)
        }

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

    async def _issue_reviews(self, proposal: SolutionProposal) -> None:
        state = self.state
        material, catalog = review_material(proposal, evidence_prefix=f"E-{state.run_id}-v{proposal.version}-")
        sections = set(material["sections"])
        prior_card = state.scorecards[-1] if state.scorecards else None
        prior = {review.reviewer: review for review in prior_card.reviews
                 if isinstance(review, IssueReviewResult)} if prior_card else {}
        affected = set(proposal.revised_sections) if self.settings.review.partial_recheck else set()
        if affected and prior_card:
            affected.update(issue.target_section for issue in prior_card.open_review_issues
                            if issue.severity == "blocking")
        decisions = state.meeting.active_decisions
        active_ids = {entry.decision_id for entry in decisions}
        facts = effective_facts(state)
        payload = {
            "brief": brief_context(state),
            "source_facts": {key: fact.model_dump(mode="json") for key, (_, fact) in facts.items()},
            "consensus": [entry.model_dump(mode="json") for entry in decisions],
            "open_issues": [issue_input(issue) for issue in state.meeting.open_issues],
            "known_sections": sorted(sections),
            "triggered_specialists": proposal.required_specialists,
        }

        async def assess(role):
            previous = prior.get(role)
            scope = (sections.intersection(affected) or sections) if previous else sections
            scoped = scope != sections
            recheck = {issue.issue_id: issue for issue in previous.issues
                       if issue.status == "open" and issue.target_section in scope} if previous else {}
            visible = {key: value for key, value in material["sections"].items() if key in scope}
            work = state.issue_review_work.get(role)
            if work is None or work.proposal_version != proposal.version:
                submission = await self._ask(ISSUE_REVIEWERS[role], "issue_review", payload | {
                    "reviewer": role, "scoped": scoped,
                    "proposal": material | {"sections": visible},
                    "open_review_issues": [issue.model_dump(mode="json") for issue in recheck.values()],
                    "resolved_issue_ids": [issue.issue_id for issue in previous.issues if issue.status == "resolved"]
                    if previous else [],
                }, IssueReviewSubmission, check=lambda reply: check_issue_review_context(
                    reply, sections, active_ids, set(facts), recheck,
                ), max_tokens=4096, json_mode=True)
                work = IssueReviewWork(proposal_version=proposal.version, submission=submission)
                state.issue_review_work[role] = work
                self._save("issue_review_submitted", {"version": proposal.version, "reviewer": role})

            issues = await self._resolve_review_findings(role, work, catalog, scope)
            draft = IssueReviewDraft(verdict=issue_review_verdict(work.submission, recheck), issues=issues,
                                     issue_checks=work.submission.issue_checks,
                                     required_specialists=work.submission.required_specialists)
            try:
                check_issue_review(draft, catalog, scope, sections, active_ids, set(facts), recheck)
            except ValueError as error:
                state.issue_review_work.pop(role, None)
                raise ModelFailure(f"{role} 的独立评审无法保存。{error}") from error
            review = issue_review_result(draft, proposal.version, role, scope, catalog, previous, scoped=scoped)
            state.issue_review_work.pop(role, None)
            state.pending_reviews.append(review)
            self._save("independent_review", review.model_dump(mode="json"))

        while True:
            required = required_reviewers(self.settings.review, proposal, state.pending_reviews, prior_card)
            completed = {entry.reviewer for entry in state.pending_reviews if entry.proposal_version == proposal.version}
            pending = [role for role in required if role not in completed]
            if not pending:
                return
            results = await asyncio.gather(*(assess(role) for role in pending), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result

    async def _resolve_review_findings(self, role: Reviewer, work: IssueReviewWork, catalog: dict[str, ReviewEvidence],
                                       scope: set[str], *, prefer_primary_section: bool = False) -> list[IssueDraft]:
        resolved = []
        for number, submission in enumerate(work.submission.issues, start=1):
            try:
                issue = bind_issue_evidence(submission, catalog, scope)
            except ValueError as error:
                details = {"version": work.proposal_version, "reviewer": role, "issue_number": number}
                work.pending_evidence[number] = str(error)
                self._save("issue_review_evidence_pending", details | {"error": str(error)})
                try:
                    submission.evidence_ids = await self._select_issue_evidence(
                        role, submission, catalog, scope, str(error), prefer_primary_section=prefer_primary_section,
                    )
                except ModelFailure as failure:
                    work.pending_evidence[number] = str(failure)
                    self._save("issue_review_evidence_failed", details | {"error": str(failure)})
                    continue
                issue = bind_issue_evidence(submission, catalog, scope)
                work.pending_evidence.pop(number, None)
                self._save("issue_review_evidence_resolved", details | {"section": issue.target_section})
            work.pending_evidence.pop(number, None)
            resolved.append(issue)
        if work.pending_evidence:
            detail = "。".join(f"第 {number} 条：{error}" for number, error in work.pending_evidence.items())
            raise ModelFailure(f"{role} 的独立评审有待复核证据。{detail}")
        return resolved

    async def _select_issue_evidence(self, role: Reviewer, issue: IssueSubmission, catalog: dict[str, ReviewEvidence],
                                     scope: set[str], reason: str, *, prefer_primary_section: bool = False) -> list[str]:
        referenced = {catalog[key].section_id for key in issue.evidence_ids if key in catalog} & scope
        affected = set(issue.affected_sections) & scope
        related = (referenced | affected) if prefer_primary_section else (referenced or affected)
        candidates = related or scope
        choices: dict[str, dict[str, str]] = {}
        for key, evidence in catalog.items():
            if evidence.section_id in candidates:
                choices.setdefault(evidence.section_id, {})[key] = evidence.quote
        if not choices:
            raise ModelFailure("本轮可见章节中缺少可供复核的证据")

        payload = {"reviewer": role, "issue": issue.model_dump(mode="json")}
        if prefer_primary_section and issue.related_decisions:
            payload["related_decisions"] = {
                row.decision_id: row.decision for row in self.state.meeting.active_decisions
                if row.decision_id in issue.related_decisions
            }

        def context_for(sections: set[str]) -> dict[str, list[str]]:
            return {section: list(entries.values()) for section, entries in choices.items() if section not in sections}

        async def select(options: dict[str, dict[str, str]], feedback: str) -> list[str]:
            sections = set(options)

            def check_selection(selection: IssueEvidenceSelection) -> None:
                if selection.evidence_ids:
                    issue_evidence_section(selection.evidence_ids, catalog, sections)

            data = payload | {"feedback": feedback, "evidence_options": options}
            if context := context_for(sections):
                data["context_sections"] = context
            selection = await self._ask(
                ISSUE_REVIEWERS[role], "issue_evidence", data, IssueEvidenceSelection,
                check=check_selection, thinking_budget=512, max_tokens=1024, json_mode=True,
            )
            return selection.evidence_ids

        options = choices
        if prefer_primary_section and len(choices) > 1:
            primary = catalog.get(issue.evidence_ids[0]) if issue.evidence_ids else None
            remaining = set(choices)
            if primary and primary.section_id in choices:
                anchor = primary.section_id
                if selected := await select({anchor: choices[anchor]}, reason):
                    return selected
                remaining.remove(anchor)
                reason = f"在原主证据章节 {anchor} 未找到足够依据。请核查其余候选章节"

            if len(remaining) == 1:
                section = next(iter(remaining))
            else:
                def check_target(target: IssueEvidenceTarget) -> None:
                    if target.section_id is not None and target.section_id not in remaining:
                        raise ValueError("section_id 须从 data.candidate_sections 的键选择")

                target = await self._ask(ISSUE_REVIEWERS[role], "issue_evidence_target", payload | {
                    "feedback": reason,
                    "candidate_sections": {key: list(entries.values()) for key, entries in choices.items()
                                           if key in remaining},
                    "context_sections": context_for(remaining),
                }, IssueEvidenceTarget, check=check_target, thinking_budget=512, max_tokens=1024, json_mode=True)
                section = target.section_id
                if section is None:
                    raise ModelFailure("评审未找到可核实的证据")

            options = {section: choices[section]}
            reason = f"已选定 {section}。在该章节内确认能够支撑意见的正文证据"

        selected = await select(options, reason)
        if not selected:
            raise ModelFailure("评审未找到可核实的证据")
        return selected

    async def _review_aggregation(self) -> None:
        state = self.state
        proposal = state.proposals[-1]
        mapping_errors = check_run_solution(state, proposal)
        lightweight = self.settings.workflow.mode == "lightweight"
        if lightweight:
            required = required_reviewers(self.settings.review, proposal, state.pending_reviews,
                                          state.scorecards[-1] if state.scorecards else None)
            card = aggregate_issues(state.pending_reviews, proposal, required, mapping_errors)
        else:
            reviews = [
                review
                for review in state.pending_reviews
                if isinstance(review, ReviewResult)
            ]
            card = aggregate(reviews, proposal, self.settings.review, mapping_errors)
            summary = await self._ask("review_chair", "review_summary", {"scorecard": card.model_dump(mode="json")},
                                      ReviewSummary)
            card.summary = summary.summary
        state.scorecards.append(card)
        state.pending_reviews = []
        state.issue_review_work.clear()
        result = {"version": card.proposal_version, "passed": card.passed, "reasons": card.reasons}
        if not lightweight:
            result["score"] = card.weighted_score
        requires_human = lightweight and (not card.remediation or any(
            issue.change_request or issue.arbitration_reason for issue in card.open_review_issues
        ))
        if card.passed:
            state.spec_revisions = 0
            self._move(Stage.REQUIREMENTS_GENERATION, **result)
        elif requires_human or state.review_revisions >= self.settings.workflow.max_review_revisions:
            state.escalation = "review"
            self._move(Stage.HUMAN_ESCALATION, **result)
        else:
            state.review_revisions += 1
            state.solution_reason = f"评审 {card.scorecard_id} 要求整改"
            self._move(Stage.SOLUTION_REVISION, **result)

    async def _requirements(self) -> None:
        state = self.state
        if not passed_current_review(state):
            self._fail("需求规格需要已通过评审的当前方案")
            return
        card = state.scorecards[-1]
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
                assert previous is not None
                work.plan = reused_plan
                event["reused_from"] = previous.version
            elif self.settings.workflow.mode == "legacy" and work.outline is None:
                plan_context = material | {"sections": sections}
                if state.spec_feedback and previous:
                    plan_context["previous_requirements"] = [
                        {"requirement_id": entry.requirement_id, **entry.details.model_dump(
                            mode="json", include={"kind", "name", "description", "source_ids", "solution_sections"},
                        )}
                        for entry in previous.requirements
                    ]
                try:
                    work.plan = await self._ask("requirements_engineer", "requirements_plan", plan_context, RequirementsPlan,
                                                check=lambda plan: check_requirements_plan(plan, material),
                                                thinking_budget=1536, max_tokens=4096, json_mode=True, retry_output_limits=False)
                except (ModelOutputLimit, ModelInvalidOutput):
                    work.plan = await self._draft_requirements_outline(work, material, sections, previous)
            else:
                work.plan = await self._draft_requirements_outline(work, material, sections, previous)
            work.outline = None
            plan = work.plan
            assert plan is not None
            self._save("requirements_plan_saved", event | {"total": len(plan.items)})
        plan = work.plan
        assert plan is not None
        baseline = previous if plan == reused_plan else None
        body = await self._draft_spec_body(work, material, sections, baseline)
        await self._draft_requirement_items(work, material, sections, baseline)
        assert state.brief is not None
        draft = RequirementsDraft(**body.model_dump(),
                                  requirements=[work.requirements[index] for index in range(len(plan.items))])
        draft.constraints = list(dict.fromkeys([*material["brief"]["confirmed_constraints"], *draft.constraints]))
        draft.assumptions = list(dict.fromkeys([*state.brief.assumptions, *draft.assumptions]))
        spec = build_spec(state, draft)
        state.specs.append(spec)
        state.requirements_work = None
        self._move(Stage.REQUIREMENTS_VALIDATION, version=spec.version, coverage=spec.traceability.coverage)

    async def _draft_requirements_outline(self, work: RequirementsWork, material: dict, sections: dict,
                                          previous: RequirementsSpec | None) -> RequirementsPlan:
        links = requirements_outline_links(self.state, material)
        if not links:
            raise ModelFailure("需求提纲缺少已映射到推荐方案的来源")
        if work.outline is None:
            work.outline = RequirementsOutlineWork()
        outline = work.outline

        async def draft(keys: list[str], required_kind: str | None = None) -> list[RequirementPlan]:
            batch = required_kind or "、".join(keys)
            splittable = len(keys) > 1 and required_kind is None
            if batch in outline.batches:
                return outline.batches[batch]
            if splittable and batch in outline.split_batches:
                left, right = split_requirements_outline(keys, links)
                return await draft(left) + await draft(right)

            available = {key: links[key] for key in keys}
            request = requirements_outline_context(material, sections, available, batch, previous)
            if required_kind:
                request["required_kind"] = required_kind
            items = []

            def check(reply: RequirementPlanBatch) -> None:
                nonlocal items
                items = resolve_requirements_outline(reply, available, request)

            try:
                await self._ask("requirements_engineer", "requirements_plan", request, RequirementPlanBatch,
                                check=check, thinking_budget=768, max_tokens=3072, json_mode=True,
                                retry_output_limits=not splittable, retry_timeouts=not splittable)
            except ModelFailure as error:
                if splittable and isinstance(error, (ModelOutputLimit, ModelInvalidOutput, ModelTimeout, ModelServerError)):
                    outline.split_batches.add(batch)
                    self._save("requirements_plan_batch_split", {"version": work.version, "batch": batch})
                    left, right = split_requirements_outline(keys, links)
                    return await draft(left) + await draft(right)
                raise ModelFailure(f"需求提纲批次 {batch} 未完成。{error}") from error
            outline.batches[batch] = items
            self._save("requirements_plan_batch_saved", {"version": work.version, "batch": batch, "items": len(items)})
            return items

        completed = []
        batches = requirements_outline_batches(links)
        for start in range(0, len(batches), PARALLEL_BATCHES):
            wave = await asyncio.gather(*(draft(keys) for keys in batches[start:start + PARALLEL_BATCHES]),
                                        return_exceptions=True)
            for result in wave:
                if isinstance(result, BaseException):
                    raise result
                completed.append(result)

        kinds = {item.kind for batch in completed for item in batch}
        fallback_link = next(iter(links))
        for kind, chapters in (("FR", {"scope_in", "core_functions", "process"}),
                               ("NFR", {"acceptance", "risks", "dependencies", "technology"})):
            if kind not in kinds:
                key = next((key for key, link in links.items() if link.section_id.split(".", 1)[1] in chapters), fallback_link)
                completed.append(await draft([key], required_kind=kind))
        plan = RequirementsPlan(items=merge_requirements_outline(completed))
        check_requirements_plan(plan, material)
        return plan

    async def _draft_spec_body(self, work: RequirementsWork, material: dict, sections: dict,
                               previous: RequirementsSpec | None) -> SpecSections:
        if work.sections is not None:
            return work.sections
        plan = work.plan
        assert plan is not None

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
                context["requirements"] = [item.name for item in plan.items
                                           if relevant.intersection(item.solution_sections)]
            if previous:
                context["previous_chapter"] = previous.model_dump(mode="json", include={part})[part]
            context["open_issues"] = referenced_open_issues(self.state.meeting.open_issues, context)
            try:
                result = await self._ask(
                    "requirements_engineer", "requirements_chapter", context, schema,
                    thinking_budget=512, max_tokens=3072, json_mode=True, ignore_extra_fields=True,
                    fields_first=schema is SpecPoints, retry_as_fields=True,
                )
            except ModelFailure as error:
                raise ModelFailure(f"需求规格正文「{label}」未完成。{error}") from error
            value = result.items if isinstance(result, SpecPoints) else result
            setattr(work.body, part, value)
            completed[part] = value
            self._save("requirements_sections_saved", {"version": work.version, "part": label})
        return SpecSections.model_validate(completed)

    async def _draft_requirement_items(self, work: RequirementsWork, material: dict, sections: dict,
                                       previous: RequirementsSpec | None) -> None:
        plan_model = work.plan
        assert plan_model is not None
        plan = plan_model.items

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
            work.requirements[index] = cast(Any, requirement_schema)(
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
        errors = spec_integrity_errors(spec)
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
            spec.validation_digest = spec_digest(spec)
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
