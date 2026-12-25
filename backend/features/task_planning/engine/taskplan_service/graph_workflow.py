"""State transitions for formal M5 plans. Only the provider can create the first graph."""

from __future__ import annotations

import copy
from datetime import date
from uuid import uuid4

from spec2plan.plugins.model_review.client import LLMError
from spec2plan.work_calendar import normalize_calendar
from .design_input import digest, prepare, require, semantic_checks, validate_input
from .granularity import MAX_ROUNDS, inspect_tasks, mode_for
from .graph_contract import Graph, dag, estimates, parse, structure, trace
from .graph_diagnostics import REVISION_BLOCKERS, diagnose_graph, qa_evidence
from .graph_documents import render, verify
from .graph_model import GraphModel, WorkflowCancelled, now
from .graph_schedule import GENERATOR, directory, schedule
from .refinement_batches import MAX_REQUESTS, max_refinement_requests, refine_round
from .review_verifier import check_decisions, review_context, verify_graph_review
from .stage_flow import build_stage_flow
from .staged_generation import generate_staged_graph
from .workflow_common import (
    ACTION_LABELS,
    ACTIONS,
    AUTO_REVISION_ACTIONS,
    HUMAN,
    LOCAL_ACTIONS,
    MAX_AUTO_DIAGNOSTIC_REVISIONS,
    MAX_REPAIR_TURNS,
    MODEL_ACTIONS,
    REPAIR_ACTIONS,
    REPAIR_SDD_STAGES,
    REPAIR_WAIT,
    STAGES,
    ReferenceBlock,
    _decision,
    _error_detail,
    _record_changes,
    _reference_block,
    _size_decision,
    _stage,
    repair_target,
    revision_evidence,
)
from .workflow_publish import WorkflowPublishMixin
from .workflow_refinement import WorkflowRefinementMixin
from .workflow_repair import WorkflowRepairMixin

__all__ = [
    "ACTION_LABELS",
    "ACTIONS",
    "AUTO_REVISION_ACTIONS",
    "HUMAN",
    "LOCAL_ACTIONS",
    "MAX_AUTO_DIAGNOSTIC_REVISIONS",
    "MAX_REPAIR_TURNS",
    "MAX_REQUESTS",
    "MAX_ROUNDS",
    "MODEL_ACTIONS",
    "REPAIR_ACTIONS",
    "REPAIR_SDD_STAGES",
    "REPAIR_WAIT",
    "STAGES",
    "ReferenceBlock",
    "Workflow",
    "check_action",
    "initial",
    "repair_target",
    "revision_evidence",
]


def check_action(old, request, restore=None):
    action = request.get("action")
    require(action in ACTIONS, "未知操作")
    if old is None:
        require(action == "new", "请先建立输入版本")
        return
    require(action != "new", "不能覆盖已有版本")
    if action in HUMAN:
        for k in ("actor", "reason"):
            require(
                isinstance(request.get(k), str) and 0 < len(request[k].strip()) <= 1000,
                "请填写操作人和理由",
            )
    if action in {"confirm", "approve", "rollback", "cancel", "adjudicate"}:
        require(request.get("confirmed") is True, "请明确确认本次操作")
    if old.get("status") in REPAIR_WAIT and action not in REPAIR_ACTIONS | {"cancel"}:
        require(False, "请先确认、打回、回答或取消当前模型修复")
    if action == "repair":
        require(
            old.get("status") == "blocked" and isinstance(old.get("problem"), dict),
            "仅阻塞状态可请求模型修复",
        )
        stage_id = old["problem"].get("stage_id")
        require(stage_id in STAGES, "阻塞阶段无效，无法请求模型修复")
        if repair_target(stage_id) == "sdd":
            require(
                not old["input"].get("run_id") and isinstance(old["input"].get("spec_text"), str),
                "当前使用模块 1 审批版本，M5 不改写上游规格；请回到模块 1 修订并生成新审批版本，或改为导入本地 SDD 设计规格",
            )
    if action == "repair_answer":
        repair = old.get("repair") or {}
        questions = repair.get("questions") or []
        answers = request.get("answers")
        require(
            old.get("status") == "awaiting_repair_input"
            and repair.get("status") == "needs_human"
            and questions,
            "当前没有待回答的模型问题",
        )
        require(
            isinstance(request.get("actor"), str)
            and 0 < len(request["actor"].strip()) <= 1000,
            "请填写操作人",
        )
        require(
            isinstance(answers, list)
            and len(answers) == len(questions)
            and all(isinstance(a, str) and 0 < len(a.strip()) <= 4000 for a in answers),
            f"请逐项回答全部 {len(questions)} 个问题（每题最多 4000 字）",
        )
        if request.get("repair_id") is not None:
            require(request["repair_id"] == repair.get("id"), "修复提案已更新，请刷新")
    if action in {"repair_reject", "repair_confirm"}:
        repair = old.get("repair") or {}
        require(
            old.get("status") == "awaiting_repair_confirmation"
            and repair.get("status") == "proposal"
            and repair.get("content") is not None,
            "当前没有待确认的模型修复提案",
        )
        require(
            isinstance(request.get("actor"), str)
            and 0 < len(request["actor"].strip()) <= 1000,
            "请填写操作人",
        )
        if request.get("repair_id") is not None:
            require(request["repair_id"] == repair.get("id"), "修复提案已更新，请刷新")
        if request.get("reason") is not None:
            require(
                isinstance(request["reason"], str) and len(request["reason"].strip()) <= 1000,
                "说明最多 1000 字",
            )
        if action == "repair_reject":
            feedback = request.get("feedback")
            require(
                isinstance(feedback, str) and 0 < len(feedback.strip()) <= 2000,
                "请填写打回修改要求（最多 2000 字）",
            )
        else:
            require(request.get("confirmed") is True, "请明确确认应用模型修复提案")
    if action == "repair_cancel":
        require(
            old.get("status") in REPAIR_WAIT and isinstance(old.get("repair"), dict),
            "当前没有可取消的模型修复",
        )
        if request.get("actor") is not None:
            require(
                isinstance(request["actor"], str) and len(request["actor"].strip()) <= 1000,
                "操作人格式无效",
            )
    if action == "adjudicate":
        require(
            old["status"] == "blocked"
            and (old.get("problem") or {}).get("stage_id") == "review"
            and old.get("generated")
            and old.get("graph")
            and (old.get("diagnostics") or {}).get("passed", True)
            and (old.get("review") or {}).get("blockers"),
            "只能裁决独立模型审查阶段的未决阻塞项",
        )
        check_decisions(old["review"], request.get("decisions"))
    if action == "rollback":
        require(
            restore and restore["id"] == old["id"] and request.get("stage") in STAGES,
            "请选择同一计划的有效历史版本和阶段",
        )
        if list(STAGES).index(request["stage"]) > 3:
            require(restore.get("graph") and restore.get("generated"), "此版本尚无模型任务图")
    if action == "confirm":
        require(old["status"] == "waiting_confirmation", "仅通过独立审查的图可人工确认")
        # Reject incomplete decisions before reserving a sequence so users can retry.
        _size_decision(old, request)
    if action == "approve":
        require(old["status"] == "awaiting_approval", "未通过整体质量审查，禁止发布")
    if action == "generate":
        resumable = (
            old["status"] in {"interrupted", "failed"}
            and bool(old.get("source"))
            and not old.get("generated")
            and (old.get("stages", {}).get("semantics") or {}).get("status")
            in {"passed", "warning"}
        )
        require(
            old["status"] == "ready" or resumable,
            "输入尚未通过门禁或已生成，请使用修订",
        )
    if action in {"edit", "regenerate", "refine"}:
        require(old.get("generated") and old.get("graph"), "没有已生成的任务图，请重新调用模型")
        if action == "edit":
            require(isinstance(request.get("graph"), dict), "修订需要完整任务图")
    if action == "cancel":
        require(
            old["status"] not in {"published", "test_approved", "cancelled"},
            "已发布或取消的版本不能取消",
        )
    if old["status"] == "cancelled":
        require(action == "rollback", "已取消，请确认恢复历史版本")


def initial(old, request, restore=None):
    check_action(old, request, restore)
    action = request["action"]
    old = old or {}
    change = action in {
        "validate",
        "edit",
        "revise",
        "rollback",
        "regenerate",
        "refine",
        "repair_confirm",
    }
    rev = old.get("revision", 1) + int(change)
    base = restore if action == "rollback" else old
    if action in REPAIR_ACTIONS:
        state = copy.deepcopy(old)
    elif not old or change:
        payload = request.get("input", {}) if action == "new" else base["input"]
        if action == "validate":
            payload = request.get("input", payload)
        require(isinstance(payload, dict), "输入必须是 JSON 对象")
        payload = copy.deepcopy(payload)
        payload.setdefault("calendar", {"start_date": str(date.today())})
        if isinstance(payload["calendar"], dict):
            payload["calendar"].setdefault("start_date", str(date.today()))
        require(
            not {"api_key", "apiKey", "access_token", "authorization", "password"}.intersection(
                payload
            ),
            "请使用已有 Provider 设置管理密钥，规格输入不接受凭证",
        )
        input_version = digest(payload)[:16]
        state = dict(
            id=old.get("id", "p" + uuid4().hex),
            revision=rev,
            input=payload,
            source=None,
            stages={k: _stage(k, rev, input_version) for k in STAGES},
            calls=[],
            agents={},
            graph=None,
            stage_flow=None,
            diagnostics=None,
            generated=False,
            plan=None,
            review=None,
            matrix=[],
            attempts=[],
            warnings=[],
            origin=base.get("origin", "provider"),
            history=copy.deepcopy(old.get("history", [])),
        )
        if action == "rollback":
            state["rollback"] = {
                "from_sequence": base["sequence"],
                "stage": request["stage"],
                "status": "rolled_back",
            }
    else:
        state = copy.deepcopy(old)
        if action == "generate" and old.get("status") in {"interrupted", "failed"}:
            source_version = (
                (state.get("source") or {}).get("source_version")
                or (state.get("stages", {}).get("input") or {}).get("source_version")
                or ""
            )
            gen_idx = list(STAGES).index("generate")
            for key in list(STAGES)[gen_idx:]:
                state["stages"][key] = _stage(key, rev, source_version)
    state.pop("interrupted", None)
    state.pop("cancel_requested", None)
    state.update(sequence=old.get("sequence", 0) + 1, revision=rev, status="running", problem=None)
    record = {"action": action, "sequence": state["sequence"], "revision": rev, "at": now()}
    if action in HUMAN:
        record.update(_decision(request, rev))
    if action in {"repair_confirm", "repair_answer", "repair_reject", "repair_cancel"}:
        actor = request.get("actor")
        if isinstance(actor, str) and actor.strip():
            record["actor"] = actor.strip()[:1000]
        if action == "repair_confirm":
            reason = request.get("reason")
            record["reason"] = (
                reason.strip()[:1000]
                if isinstance(reason, str) and reason.strip()
                else "确认模型修复提案并继续执行"
            )
            record["confirmed"] = True
        if action == "repair_reject":
            record["feedback"] = request["feedback"].strip()[:2000]
    if action == "rollback":
        record.update(state["rollback"])
    state["history"].append(record)
    return state


class Workflow(WorkflowRepairMixin, WorkflowRefinementMixin, WorkflowPublishMixin):
    def __init__(
        self,
        model=None,
        *,
        extra_agents=None,
        persist=None,
        upstream=None,
        test=False,
        cancel_event=None,
        cancel_intent=None,
    ):
        self.model = model or GraphModel()
        self.extra_agents = extra_agents
        self.persist = persist or (lambda state: None)
        self.upstream = upstream
        self.test = test
        self.cancel_event = cancel_event
        self.cancel_intent = cancel_intent
        if self.cancel_event is not None:
            if (
                hasattr(self.model, "cancel_check")
                and getattr(self.model, "cancel_check", None) is None
            ):
                self.model.cancel_check = self.check_cancelled
            if (
                hasattr(self.model, "cancel_event")
                and getattr(self.model, "cancel_event", None) is None
            ):
                self.model.cancel_event = self.cancel_event

    def check_cancelled(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise WorkflowCancelled()

    def _apply_cancellation(self):
        s = self.state
        intent = self.cancel_intent() if callable(self.cancel_intent) else (self.cancel_intent or {})
        intent = dict(intent) if isinstance(intent, dict) else {}
        s.update(status="cancelled", plan=None, repair=None, problem=None)
        s.pop("cancel_requested", None)
        s.pop("interrupted", None)
        for stage in s["stages"].values():
            if stage["status"] in {"waiting_human", "running"}:
                stage.update(status="rolled_back", completed_at=now())
        for call in s.get("calls") or []:
            if call.get("status") == "running":
                call.update(status="cancelled", error="cancelled")
        s["history"].append(
            {
                "action": "cancel",
                "sequence": s["sequence"],
                "revision": s["revision"],
                "actor": str(intent.get("actor") or "system").strip() or "system",
                "reason": str(intent.get("reason") or "运行中取消本次任务").strip()
                or "运行中取消本次任务",
                "at": intent.get("at") or now(),
                "in_flight": True,
            }
        )

    def save(self):
        if (
            self.state.get("status") == "running"
            and self.cancel_event is not None
            and self.cancel_event.is_set()
        ):
            intent = (
                self.cancel_intent() if callable(self.cancel_intent) else self.cancel_intent
            )
            if isinstance(intent, dict):
                self.state["cancel_requested"] = dict(intent)
        self.persist(self.state)

    def begin(self, key, reviewer="system"):
        self.check_cancelled()
        s = self.state
        self.key = key
        row = s["stages"][key]
        row.update(
            status="running",
            started_at=now(),
            completed_at=None,
            reviewer=reviewer,
            errors=[],
            warnings=[],
            validation_result={},
        )
        self.save()

    def passed(self, result, warnings=None):
        self.check_cancelled()
        warnings = warnings or []
        self.state["warnings"].extend(warnings)
        row = self.state["stages"][self.key]
        row.update(
            status="warning" if warnings else "passed",
            validation_result=result,
            completed_at=now(),
            warnings=warnings,
        )

    def wait(self, status, key):
        self.check_cancelled()
        self.state["status"] = status
        self.state["stages"][key].update(status="waiting_human", reviewer="human")

    def block(self, exc):
        s = self.state
        stage = s["stages"][self.key]
        code = getattr(exc, "code", type(exc).__name__)
        error = _error_detail(exc)
        revisions = s["history"][-1].get("auto_revisions")
        if revisions and revisions[-1]["status"] == "rolled_back":
            error = "自动修订未通过，已保留修订前任务图。" + error
        if self.key in {"structure", "dag"} and s.get("graph") and not s.get("diagnostics"):
            # Early validation failures precede the lifecycle projection. Recover the
            # structured evidence where the input is a well-formed Graph.
            try:
                graph = parse(Graph, s["graph"])
            except ValueError:
                pass
            else:
                self.diagnose(graph)
        if (
            self.key in {"structure", "dag"}
            and (s.get("diagnostics") or {}).get("blockers")
            and not (revisions and revisions[-1]["status"] == "rolled_back")
        ):
            issue = s["diagnostics"]["blockers"][0]
            code = issue["code"]
            if code not in error:
                error = f"{code} · {error}"
        stage.update(
            status="failed" if isinstance(exc, LLMError) else "blocked",
            errors=[error],
            completed_at=now(),
            validation_result={"passed": False, "detail": error},
        )
        pos = list(STAGES).index(self.key)
        target = "input" if pos < 3 else "generate" if pos < 10 else "confirm"
        suggestion = {
            "input": "检查原始文件、版本和审批，补充验收后重新验证。",
            "generate": "核对模型配置和任务字段，修改任务图或提供修订意见后重新请求模型。",
            "confirm": "检查日历与容量，恢复任务图，重新验证后再确认。",
        }[target]
        if revisions:
            suggestion = "本轮自动修订次数已用完，请手动编辑或发起模型修订。"
            if (
                self.key == "review"
                and (s.get("review") or {}).get("blockers")
                and s["diagnostics"]["passed"]
            ):
                suggestion += "可对仍有争议的独立审查阻塞项逐项人工裁决。"
        if code == "model_truncated" and self.key == "generate":
            suggestion = (
                "核对模型输出上限和任务图生成、修订路由的 max_tokens。"
                "修改环境变量后重启服务，点击「重试当前阶段」，或在规划页勾选「大型规格分模块生成」。"
                "若仍被截断，可要求精简重复说明与引文，保留全部需求、验收和依赖。"
            )
        entities = []
        if s.get("source"):
            entities += list(s["source"]["requirements"]) + list(s["source"]["files"])
        if isinstance(s.get("graph"), dict) and isinstance(s["graph"].get("tasks"), list):
            entities += [str(t.get("task_id")) for t in s["graph"]["tasks"] if isinstance(t, dict)]
        affected = [k for k in entities if k in error] or [
            s.get("source", {}).get("project_id") if s.get("source") else "输入文件"
        ]
        s["problem"] = dict(
            stage_id=self.key,
            stage_name=stage["stage_name"],
            type=code,
            severity="blocking",
            detail=error,
            cause=f"{stage['stage_name']}未满足准入要求"
            if not isinstance(exc, LLMError)
            else "模型服务未返回有效响应",
            affected=affected,
            impact="后续排期与发布已锁定，历史版本保持不变。",
            suggestion=suggestion,
            rollback_stage=target,
            validation_result=stage["validation_result"],
        )
        s["status"] = "blocked"
        if self.key in ("quality", "approve", "tasks", "orchestration"):
            s["plan"] = None

    def _check_upstream(self, payload):
        if payload.get("run_id"):
            require(self.upstream, "此服务不支持读取 Studio 项目，请导入交接文件")
            return self.upstream(payload)
        return payload

    def validate(self, base=None, *, reuse_semantics=False):
        s = self.state
        self.begin("input")
        payload = self._check_upstream(s["input"])
        s["agents"] = directory(self.extra_agents, payload.get("resources"))
        source = s["source"] = prepare(payload, catalog=s["agents"])
        normalize_calendar(s["input"]["calendar"])
        if source["metadata"].get("run_mode") == "mock":
            s["origin"] = "test"
        if base and base.get("source") and s["input"].get("run_id"):
            require(
                source["sha256"] == base["source"]["sha256"], "上游已变更，请选择新版本后重新验证"
            )
        for row in s["stages"].values():
            row["source_version"] = source["source_version"]
        self.passed({"files": len(source["files"]), "sha256": source["sha256"]})
        self.begin("design")
        self.passed(validate_input(source))
        self.begin("semantics", "spec_semantic_review")
        semantic_checks(source)
        prior_semantic = base.get("semantic_review") if base else None
        if (
            reuse_semantics
            and base
            and (base.get("source") or {}).get("sha256") == source["sha256"]
            and isinstance(prior_semantic, dict)
            and prior_semantic.get("passed")
            and not prior_semantic.get("blockers")
        ):
            reused = copy.deepcopy(prior_semantic)
            s["semantic_review"] = reused
            prior_calls = [
                copy.deepcopy(c)
                for c in (base.get("calls") or [])
                if c.get("purpose") == "spec_semantic_review"
            ]
            if prior_calls:
                s["calls"][:0] = prior_calls[-1:]
            self.passed(reused, reused.get("warnings") or [])
        else:
            self.review("spec_semantic_review")
        s["status"] = "ready"

    def review(self, purpose, graph=None, base=None, *, allow_lifecycle_blockers=False):
        context = (
            review_context(
                base,
                graph,
                self.state["source"],
                stage_flow=self.state["stage_flow"],
                diagnostics=self.state["diagnostics"],
                allow_lifecycle_blockers=allow_lifecycle_blockers,
            )
            if graph is not None
            else None
        )
        result = self.model.request(
            self.state,
            purpose,
            graph=graph,
            progress=self.save,
            **({"review_context": context} if context else {}),
        )
        if context:
            result = verify_graph_review(result, graph, previous_context=context)
            self.state["review"] = result
            if not result["passed"]:
                # The caller must enforce both gates after the bounded evidence pass.
                self.state["stages"]["review"].update(
                    status="blocked",
                    completed_at=now(),
                    validation_result=result,
                    errors=result["blockers"],
                )
                return
        else:
            self.state["semantic_review"] = result
        require(
            result["passed"] and not result["blockers"],
            " / ".join(result["blockers"]) or result["summary"],
        )
        self.passed(result, result["warnings"])

    def generate(self, prior, feedback, revision=False):
        s = self.state
        staged = (
            not revision
            and not prior
            and bool((s.get("source") or {}).get("options", {}).get("staged_generation"))
        )
        truncated_retried = False
        for attempt in range(3):
            purpose = "task_graph_revision" if revision or attempt else "task_graph_generation"
            self.begin("generate", purpose)
            try:
                if staged and attempt == 0:
                    raw = generate_staged_graph(s, self.model, progress=self.save, feedback=feedback)
                else:
                    raw = self.model.request(
                        s, purpose, graph=prior, feedback=feedback, progress=self.save
                    )
                s["graph"] = raw
                s["generated"] = True
                self.passed(
                    {
                        "request_id": s["calls"][-1]["request_id"],
                        **({"staged_generation": True} if staged and attempt == 0 else {}),
                    }
                )
                self.begin("structure")
                s["graph"] = structure(raw)
                self.passed({"tasks": len(s["graph"]["tasks"])})
                return
            except (LLMError, ValueError) as exc:
                code = getattr(exc, "code", "")
                truncated = code == "model_truncated" and not truncated_retried
                repairable = (
                    self.key == "structure"
                    or code in {"invalid_model_json", "invalid_model_response"}
                    or truncated
                )
                if not repairable or attempt == 2:
                    raise
                if truncated:
                    truncated_retried = True
                    feedback = (
                        "上次输出被截断（model_truncated），请精简任务描述、理由和逐字引文长度，"
                        "保留全部需求、验收与真实依赖，并完整返回 JSON。"
                    )
                else:
                    prior = s["graph"]
                    feedback = f"上次结构验证未通过，请纠正错误并完整返回 JSON。{str(exc)[:1200]}"
                s["attempts"].append(
                    {
                        "stage": self.key,
                        "error": feedback,
                        "request_id": s["calls"][-1]["request_id"] if s.get("calls") else "",
                    }
                )
                s["stages"][self.key].update(status="failed", errors=[str(exc)], completed_at=now())

    def run(self, state, request, base=None):
        self.state = s = state
        action = request["action"]
        self.key = "input"
        try:
            if self.test:
                s["origin"] = "test"
            if action == "cancel":
                s.update(status="cancelled", plan=None, repair=None, problem=None)
                for stage in s["stages"].values():
                    if stage["status"] in {"waiting_human", "running"}:
                        stage.update(status="rolled_back", completed_at=now())
            elif action == "repair":
                try:
                    self._repair_request(base)
                except WorkflowCancelled:
                    raise
                except Exception as exc:
                    # 修复请求本身失败时，必须保留原始阻塞问题，否则下一次重试会丢失真正要修的内容。
                    original_problem = copy.deepcopy(base.get("problem"))
                    self.key = (original_problem or {}).get("stage_id") or "input"
                    self.block(exc)
                    if isinstance(original_problem, dict):
                        original_problem["repair_error"] = self.state["problem"]["detail"]
                        self.state["problem"] = original_problem
                    return s
            elif action == "repair_answer":
                self._repair_answer(request)
            elif action == "repair_reject":
                self._repair_reject(request)
            elif action == "repair_confirm":
                self._confirm_repair(request, base)
            elif action == "repair_cancel":
                self._repair_cancel(request)
            elif action == "adjudicate":
                self.adjudicate(request)
            elif action == "confirm":
                self.confirm(request)
            elif action == "approve":
                self.approve(request)
            else:
                if action == "generate":
                    self.recheck_source()
                else:
                    reuse_semantics = action in {"edit", "regenerate", "refine"} or (
                        action == "rollback" and list(STAGES).index(request["stage"]) >= 3
                    )
                    self.validate(
                        base if action not in {"new", "validate"} else None,
                        reuse_semantics=reuse_semantics,
                    )
                    if action in {"new", "validate"} and not request.get("generate"):
                        return s
                    if action == "rollback" and list(STAGES).index(request["stage"]) < 3:
                        return s
                    s["status"] = "running"
                if (
                    action in {"edit", "regenerate", "rollback", "refine"}
                    and base.get("graph")
                    and base.get("generated")
                ):
                    self.begin("generate", request["actor"])
                    s.update(
                        graph=copy.deepcopy(
                            request["graph"] if action == "edit" else base["graph"]
                        ),
                        generated=True,
                    )
                    s["calls"][:0] = [
                        copy.deepcopy(c)
                        for c in base["calls"]
                        if c["purpose"] in {"task_graph_generation", "task_graph_revision"}
                    ]
                    self.passed({"restored_from": base["sequence"], "action": action})
                    self.begin("structure")
                    s["graph"] = structure(s["graph"])
                    self.passed({"tasks": len(s["graph"]["tasks"])})
                else:
                    feedback = request.get("reason", "")
                    if action == "revise" and base.get("problem"):
                        feedback += "\n上次门禁报告\n" + base["problem"]["detail"]
                    self.generate((base or {}).get("graph"), feedback, action == "revise")
                _record_changes(s, base)
                self.check_graph(
                    base, action in {"new", "generate", "validate", "revise", "refine"}
                )
        except WorkflowCancelled:
            self._apply_cancellation()
        except Exception as exc:
            self.block(exc)
        return s
