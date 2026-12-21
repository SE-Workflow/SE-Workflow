"""State transitions for formal M5 plans. Only the provider can create the first graph."""

from __future__ import annotations

import copy
from datetime import date
from uuid import uuid4

from spec2plan.plugins.model_review.client import LLMError
from spec2plan.work_calendar import normalize_calendar
from .graph_contract import (
    Graph,
    Task,
    ReviewAdjudication,
    allowed_designs,
    collect_reference_errors,
    team_options,
    dag,
    estimates,
    structure,
    trace,
    parse,
)
from .review_verifier import (
    adjudicated_review,
    check_decisions,
    review_context,
    revision_items,
    verify_graph_review,
)
from .graph_documents import render, verify
from .graph_diagnostics import REVISION_BLOCKERS, diagnose_graph, qa_evidence
from .graph_model import GraphModel, now
from .graph_schedule import GENERATOR, directory, schedule
from .stage_flow import build_stage_flow
from .granularity import MAX_ROUNDS, inspect_tasks, mode_for
from .refinement_batches import MAX_REQUESTS, refine_round
from .task_refinement import apply_edge_refs, edge_ref_batches, repair_exact, repair_refs
from .openspec_input import prepare, validate_openspec, semantic_checks, digest, require

STAGES = {
    "input": "设计规格输入",
    "openspec": "OpenSpec 严格验证",
    "semantics": "需求与设计语义审查",
    "generate": "模型任务图生成",
    "structure": "结构验证",
    "dag": "依赖与交接验证",
    "trace": "需求追溯与逐字引用",
    "estimate": "人日与角色审查",
    "review": "独立模型审查",
    "confirm": "人工确认任务图",
    "schedule": "资源调度与编排",
    "tasks": "任务分解文档",
    "orchestration": "任务编排文档",
    "quality": "整体质量审查",
    "approve": "人工发布审批",
}
ACTION_LABELS = {
    "new": "验证规格",
    "validate": "重新验证输入",
    "generate": "生成任务图",
    "revise": "重新调用模型",
    "refine": "继续拆分超限任务",
    "edit": "提交修订并重审",
    "adjudicate": "人工裁决审查意见",
    "rollback": "确认回退",
    "confirm": "确认任务图并排期",
    "approve": "审批发布",
    "cancel": "取消本次任务",
    "regenerate": "重新生成文档",
}
ACTIONS = set(ACTION_LABELS)
HUMAN = ACTIONS - {"new", "generate"}
MAX_AUTO_DIAGNOSTIC_REVISIONS = 1
AUTO_REVISION_ACTIONS = {"new", "generate", "validate", "revise"}


def revision_evidence(state):
    """Select only confirmed defects. A structural warning alone cannot become a hard gate."""
    report = state["diagnostics"]
    blockers = [i for i in report["blockers"] if i["code"] in REVISION_BLOCKERS]
    items = list(revision_items(state["review"], state["graph"]))
    reasons = [i["code"] for i in blockers] + [i["type"] for i in items]
    qa = qa_evidence(state["graph"], state["stage_flow"])
    low = [i for i in report["warnings"] if i["code"] == "LOW_QA_EFFORT_RATIO"]
    if low and report["metrics"]["task_count"] >= 6 and not qa["covered"]:
        reasons.append("LOW_QA_EFFORT_RATIO")
    if not reasons:
        return None
    warnings = [i for i in report["warnings"] if i["code"] == "MICRO_TASK_CHAIN"]
    if low:
        warnings.extend(low)
    gaps = [set(i["nodes"]) for i in items if i["type"] == "logic_gap"]
    warnings.extend(
        w
        for w in report["warnings"]
        if w["code"] == "HANDOFF_UNEXPLAINED" and any(set(w["nodes"]) <= nodes for nodes in gaps)
    )
    return dict(
        reasons=list(dict.fromkeys(reasons)),
        diagnostics=dict(blockers=blockers, warnings=warnings, metrics=report["metrics"]),
        review_items=items,
        qa_evidence=qa,
    )


class ReferenceBlock(ValueError):
    """Include every outstanding owner and ref index even on large graphs."""


def _reference_block(errors, reason):
    lines = []
    for item in errors["tasks"] + errors["edges"]:
        edge = f"dependencies[{item['edge_index']}]." if item["owner_type"] == "edge" else ""
        lines.append(f"{edge}source_refs[{item['ref_index']}] {item['error']}")
    return ReferenceBlock(" / ".join([str(reason), *lines]))


def _error_detail(exc):
    if isinstance(exc, ReferenceBlock):
        return str(exc)
    if isinstance(exc, (ValueError, LLMError)) or hasattr(exc, "code"):
        return str(exc)[:3200]
    return f"{type(exc).__name__}，请核查输入结构和服务配置"


def _stage(key, revision, version):
    return dict(
        stage_id=key,
        stage_name=STAGES[key],
        status="pending",
        started_at=None,
        completed_at=None,
        validation_result={},
        errors=[],
        warnings=[],
        reviewer="system",
        revision=revision,
        source_version=version,
    )


def _decision(request, revision):
    return dict(
        revision=revision,
        actor=request["actor"].strip(),
        reason=request["reason"].strip(),
        at=now(),
    )


def _record_changes(state, base):
    """Keep the generation trail and explain role and effort changes on the affected revision."""
    record = state["history"][-1]
    record["after"] = digest(state["graph"])
    previous = (base or {}).get("graph")
    if not isinstance(previous, dict) or not isinstance(previous.get("tasks"), list):
        return
    record.update(parent_sequence=base["sequence"], before=digest(previous))
    fields = (
        "owner_role",
        "suggested_agent",
        "eligible_agents",
        "mandatory_skills",
        "preferred_skills",
        "role_assignment_reason",
        "estimated_effort_person_days",
        "optimistic_effort",
        "most_likely_effort",
        "pessimistic_effort",
        "estimate_confidence",
        "estimate_basis",
    )

    def values(graph):
        return {
            t["task_id"]: {k: t.get(k) for k in fields}
            for t in graph["tasks"]
            if isinstance(t, dict) and isinstance(t.get("task_id"), str)
        }

    before, after = values(previous), values(state["graph"])
    record["task_changes"] = [
        {"task_id": tid, "before": before.get(tid), "after": after.get(tid)}
        for tid in sorted(before.keys() | after.keys())
        if before.get(tid) != after.get(tid)
    ]


def _size_decision(state, request):
    """Recompute against the reviewed graph, including parents ineligible for splitting."""
    report = inspect_tasks(state["graph"], state["source"]["options"])
    ids = [x["task_id"] for x in report["findings"] if x["oversized"]]
    if not ids or report["granularity_mode"] == "advisory":
        return {}
    if report["granularity_mode"] == "auto":
        require(request.get("oversized_confirmed") is True, "请明确确认保留超限任务后再排期")
        return dict(oversized_confirmed=True)
    waived = request.get("waived_tasks")
    reason = request.get("waiver_reason")
    require(
        isinstance(waived, list)
        and all(isinstance(t, str) for t in waived)
        and sorted(waived) == sorted(ids),
        "严格模式需逐项豁免全部超限任务：" + "、".join(ids),
    )
    require(
        isinstance(reason, str) and 0 < len(reason.strip()) <= 1000,
        "请填写豁免理由（最多 1000 字）",
    )
    return dict(waived_tasks=ids, waiver_reason=reason.strip())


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
        require(old["status"] == "ready", "输入尚未通过门禁或已生成，请使用修订")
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
    change = action in {"validate", "edit", "revise", "rollback", "regenerate", "refine"}
    rev = old.get("revision", 1) + int(change)
    base = restore if action == "rollback" else old
    if not old or change:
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
    state.update(sequence=old.get("sequence", 0) + 1, status="running", problem=None)
    record = {"action": action, "sequence": state["sequence"], "revision": rev, "at": now()}
    if action in HUMAN:
        record.update(_decision(request, rev))
    if action == "rollback":
        record.update(state["rollback"])
    state["history"].append(record)
    return state


class Workflow:
    def __init__(self, model=None, *, extra_agents=None, persist=None, upstream=None, test=False):
        self.model = model or GraphModel()
        self.extra_agents = extra_agents
        self.persist = persist or (lambda state: None)
        self.upstream = upstream
        self.test = test

    def save(self):
        self.persist(self.state)

    def begin(self, key, reviewer="system"):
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
                "修改环境变量后重启服务，点击「重试当前阶段」。"
                "若仍被截断，可要求精简重复说明与引文，保留全部需求、验收和依赖。"
            )
        entities = []
        if s.get("source"):
            entities += list(s["source"]["requirements"]) + list(s["source"]["files"])
        if isinstance(s.get("graph"), dict) and isinstance(s["graph"].get("tasks"), list):
            entities += [str(t.get("task_id")) for t in s["graph"]["tasks"] if isinstance(t, dict)]
        affected = [k for k in entities if k in error] or [
            s.get("source", {}).get("change_id") if s.get("source") else "输入文件"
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

    def validate(self, base=None):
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
        self.begin("openspec")
        self.passed(validate_openspec(source))
        self.begin("semantics", "spec_semantic_review")
        semantic_checks(source)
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
        for attempt in range(3):
            purpose = "task_graph_revision" if revision or attempt else "task_graph_generation"
            self.begin("generate", purpose)
            try:
                raw = self.model.request(
                    s, purpose, graph=prior, feedback=feedback, progress=self.save
                )
                s["graph"] = raw
                s["generated"] = True
                self.passed({"request_id": s["calls"][-1]["request_id"]})
                self.begin("structure")
                s["graph"] = structure(raw)
                self.passed({"tasks": len(s["graph"]["tasks"])})
                return
            except (LLMError, ValueError) as exc:
                repairable = self.key == "structure" or getattr(exc, "code", "") in {
                    "invalid_model_json",
                    "invalid_model_response",
                }
                if not repairable or attempt == 2:
                    raise
                prior = s["graph"]
                feedback = f"上次结构验证未通过，请纠正错误并完整返回 JSON。{str(exc)[:1200]}"
                s["attempts"].append(
                    {
                        "stage": self.key,
                        "error": feedback,
                        "request_id": s["calls"][-1]["request_id"],
                    }
                )
                s["stages"][self.key].update(status="failed", errors=[str(exc)], completed_at=now())

    def repair_generated(self, graph, requests, *, references_only=False):
        """Repair a private draft. Manual edits and historical restores never enter."""
        s = self.state
        source = s["source"]
        candidate, fixes = repair_exact(graph, source, references_only=references_only)
        self.begin("dag")
        dag(candidate)
        self.begin("trace")
        errors = collect_reference_errors(candidate, source)
        # A task retry or a resumed request budget cannot resubmit any edge.
        attempted = {i for call in requests for i in call.get("edge_indices", [])}
        pending = [e for e in errors["edges"] if e["edge_index"] not in attempted]
        try:
            for batch in edge_ref_batches(candidate, pending):
                require(len(requests) < MAX_REQUESTS, "L3 依赖引文修复请求预算已用完")
                self.begin("trace", "task_graph_revision")
                targets = [f"{r['source_task_id']} → {r['target_task_id']}" for r in batch]
                call = dict(
                    round=0,
                    retry=True,
                    targets=targets,
                    mode="repair_edge_refs",
                    edge_indices=[r["edge_index"] for r in batch],
                )
                requests.append(call)
                start = len(s["calls"])
                try:
                    result = self.model.request(
                        s, "task_graph_revision", repair_edge_refs=batch, progress=self.save
                    )
                    fixes.extend(apply_edge_refs(candidate, batch, result, source))
                    call["status"] = "applied"
                except (ValueError, LLMError):
                    call["status"] = "failed"
                    raise
                finally:
                    if len(s["calls"]) > start:
                        call["request_id"] = s["calls"][-1]["request_id"]
                    s["attempts"].append(
                        dict(stage="trace", error="L3 依赖引文无法唯一定位", **call)
                    )
            return self._validate_repairs(candidate, fixes, requests, references_only)
        except (ValueError, LLMError) as exc:
            remaining = collect_reference_errors(candidate, source)
            if any(remaining.values()):
                raise _reference_block(remaining, exc) from exc
            raise

    def _validate_repairs(self, candidate, fixes, requests, references_only):
        s = self.state
        repaired = set()
        while True:
            self.begin("dag")
            dag(candidate)
            try:
                self.begin("trace")
                trace(candidate, s["source"])
                self.begin("estimate")
                estimates(candidate, s["agents"], source=s["source"])
                return structure(candidate), fixes
            except ValueError as exc:
                tid = str(exc).split(" ", 1)[0]
                task = next((t for t in candidate["tasks"] if t["task_id"] == tid), None)
                if (
                    references_only
                    or not task
                    or tid in repaired
                    or str(exc).startswith(f"{tid} → ")
                    or len(requests) >= MAX_REQUESTS
                ):
                    raise
                feedback = str(exc)[:900]
            repaired.add(tid)
            self.begin(self.key, "task_graph_revision")
            call = dict(round=0, retry=True, targets=[tid])
            requests.append(call)
            start = len(s["calls"])
            try:
                result = self.model.request(
                    s,
                    "task_graph_revision",
                    repair_task=task,
                    feedback=feedback,
                    progress=self.save,
                )
            finally:
                if len(s["calls"]) > start:
                    call["request_id"] = s["calls"][-1]["request_id"]
                s["attempts"].append(dict(stage=self.key, error=feedback, **call))
            replacement = parse(Task, result)
            editable = (
                {"requirement_ids", "acceptance_ids", "design_ids", "source_refs"}
                if self.key == "trace"
                else {
                    "owner_role",
                    "suggested_agent",
                    "eligible_agents",
                    "role_assignment_reason",
                    "estimate_basis",
                    "estimated_effort_person_days",
                    "optimistic_effort",
                    "most_likely_effort",
                    "pessimistic_effort",
                    "estimate_confidence",
                }
            )
            require(replacement["task_id"] == tid, "局部修复任务编号不匹配")
            valid = s["source"]["requirements"]
            known = {
                "requirement_ids": set(valid),
                "design_ids": allowed_designs(s["source"], task["requirement_ids"]),
                "acceptance_ids": {x for r in valid.values() for x in r["acceptance"]},
            }
            for key in editable:
                if key in known:
                    lost = (set(task[key]) & known[key]) - set(replacement[key])
                    require(
                        not lost,
                        f"{tid} 局部修复不得丢失有效的 {key} {sorted(lost)}",
                    )
                task[key] = replacement[key]
            fixes.extend(repair_refs(tid, task["source_refs"], s["source"]))
            fixes.append(f"{tid} 单项修复：{feedback}")

    def diagnose(self, graph, timing=None):
        s = self.state
        report = diagnose_graph(
            graph, stage_flow=s.get("stage_flow"), schedule=timing, source=s["source"]
        )
        s["diagnostics"] = report
        for item in report["warnings"]:
            message = f"{item['code']} · {item['evidence']}"
            if message not in s["warnings"]:
                s["warnings"].append(message)
        return report

    def project_graph(self, graph, timing=None, *, collect_evidence=False):
        s = self.state
        s["stage_flow"] = build_stage_flow(graph, timing)
        if any(
            stage["stage_key"] == "deployment_release" and stage["task_ids"]
            for stage in s["stage_flow"]["stages"]
        ):
            # A proposed release must not disappear to evade the subsequent coverage check.
            s["source"]["options"]["release_required"] = True
        report = self.diagnose(graph, timing)
        if collect_evidence and all(i["code"] in REVISION_BLOCKERS for i in report["blockers"]):
            return
        self.require_diagnostics()

    def require_diagnostics(self):
        report = self.state["diagnostics"]
        if not report["passed"]:
            self.key = "dag"
            raise ValueError(
                " / ".join(f"{i['code']} · {i['evidence']}" for i in report["blockers"])
            )

    def check_graph(self, base, allow_refinement):
        s = self.state
        prior_warnings = list(s["warnings"])
        options = s["source"]["options"]
        action = s["history"][-1]["action"]
        automatic = allow_refinement and (mode_for(options) != "advisory" or action == "refine")
        reserved = {t["task_id"] for t in s["graph"]["tasks"]}
        rounds, requests = [], []
        graph = s["graph"]
        fixes = []

        def size_report():
            report = inspect_tasks(graph, options)
            reason = None
            if rounds or any(call["round"] for call in requests):
                status = "executed"
            elif not automatic:
                status = "skipped"
                reason = {
                    "edit": "manual_edit",
                    "rollback": "rollback",
                    "regenerate": "regenerate",
                }.get(action, "auto_refine_disabled")
            elif report["eligible_count"]:
                status, reason = "skipped", "not_started"
            elif report["oversized_count"]:
                status, reason = "skipped", "no_eligible_tasks"
            else:
                status = "not_needed"
            report.update(
                automatic=automatic,
                rounds=rounds,
                requests=requests,
                repairs=fixes,
                execution_status=status,
                skip_reason=reason,
            )
            s["granularity_report"] = report
            return report

        size_report()
        if allow_refinement:
            candidate, fixes = self.repair_generated(graph, requests, references_only=not automatic)
            if fixes:
                s["graph"] = graph = candidate
                s["history"][-1]["repairs"] = fixes
                _record_changes(s, base)
        s["matrix"] = self.check_links(graph)
        self.begin("estimate")
        warnings = estimates(graph, s["agents"], source=s["source"])
        while True:
            report = size_report()
            targets = report["eligible_count"]
            if not automatic or not targets or len(rounds) >= MAX_ROUNDS:
                break
            self.begin("estimate", "task_graph_revision")
            candidate, changes, calls = refine_round(
                graph, report, reserved.copy(), s, self.model, self.save, requests
            )
            order, _ = dag(candidate)
            matrix = trace(candidate, s["source"])
            warnings = estimates(candidate, s["agents"], source=s["source"])
            reserved.update(t["task_id"] for t in candidate["tasks"])
            rounds.append(
                dict(
                    request_id=s["calls"][-1]["request_id"],
                    changes=changes,
                    requests=calls,
                    before=digest(graph),
                    after=digest(candidate),
                )
            )
            s["history"][-1]["refinements"] = rounds
            graph = s["graph"] = candidate
            s["matrix"] = matrix
            s["stages"]["structure"]["validation_result"]["tasks"] = len(graph["tasks"])
            s["stages"]["dag"]["validation_result"] = dict(
                order=order, edges=len(graph["dependencies"])
            )
            s["stages"]["trace"]["validation_result"] = self.trace_summary(graph, matrix)
            _record_changes(s, base)
        for item in rounds:
            for change in item["changes"]:
                before, after = change["before_days"], change["after_days"]
                if abs(after - before) > 0.25 * before:
                    warnings.append(
                        f"{change['original_task_id']} 拆分前后工作量变化超过 25%（{before:g} → {after:g} 人日），请核对估算依据"
                    )
        warnings.extend(item["message"] for item in report["findings"])
        if automatic and targets:
            warnings.append(f"已达 {MAX_ROUNDS} 轮自动拆分上限，请人工核对剩余超限任务后再确认")
        self.passed(
            {"tasks": len(graph["tasks"]), "granularity": report["level"], "rounds": len(rounds)},
            warnings,
        )
        record = s["history"][-1]
        enabled = (
            action in AUTO_REVISION_ACTIONS
            and options.get("auto_revise", False)
            and len(record.get("auto_revisions", [])) < MAX_AUTO_DIAGNOSTIC_REVISIONS
        )
        record["after"] = digest(graph)
        self.assess_graph(base, collect_evidence=enabled)
        if enabled and (feedback := revision_evidence(s)):
            self.auto_revise(base, feedback, prior_warnings)
        self.require_diagnostics()
        self.key = "review"
        require(
            s["review"]["passed"] and not s["review"]["blockers"],
            " / ".join(s["review"]["blockers"]) or s["review"]["summary"],
        )
        s["graph_hash"] = digest(s["graph"])
        self.wait("waiting_confirmation", "confirm")

    def assess_graph(self, base, *, collect_evidence):
        graph = self.state["graph"]
        self.project_graph(graph, collect_evidence=collect_evidence)
        self.begin("review", "task_graph_review")
        self.review("task_graph_review", graph, base, allow_lifecycle_blockers=collect_evidence)

    def auto_revise(self, base, feedback, prior_warnings):
        """One full-graph request. Never feed its result back to generate() or local refinement."""
        s = self.state
        record = s["history"][-1]
        before = {k: s[k] for k in ("graph", "review", "diagnostics", "stage_flow", "revision")}
        evidence = feedback["diagnostics"]
        audit = dict(
            stage="auto_revision",
            purpose="task_graph_revision",
            status="running",
            reasons=feedback["reasons"],
            evidence=feedback,
            fingerprints=[i["fingerprint"] for i in evidence["blockers"] + evidence["warnings"]],
            before=record["after"],
            after=record["after"],
            request_id=None,
            initial_review_request_id=s["calls"][-1]["request_id"],
            revalidation={},
        )
        record.setdefault("auto_revisions", []).append(audit)
        s["attempts"].append(audit)
        checks = audit["revalidation"]
        previous_stages = copy.deepcopy(s["stages"])
        start = len(s["calls"])
        try:
            self.begin("generate", "task_graph_revision")
            try:
                raw = self.model.request(
                    s,
                    "task_graph_revision",
                    graph=before["graph"],
                    feedback=feedback,
                    progress=self.save,
                )
            finally:
                if len(s["calls"]) > start:
                    audit["request_id"] = s["calls"][start]["request_id"]
            self.passed({"request_id": audit["request_id"]})
            self.begin("structure")
            audit["candidate_hash"] = digest(raw)
            candidate = structure(raw)
            checks["structure"] = True
            self.passed({"tasks": len(candidate["tasks"])})
            matrix = self.check_links(candidate, checks)
            self.begin("estimate")
            warnings = estimates(candidate, s["agents"], source=s["source"])
            size = inspect_tasks(candidate, s["source"]["options"])
            checks["estimate"] = True
        except Exception as exc:
            checks[self.key] = False
            audit.update(status="rolled_back", failed_stage=self.key, error=_error_detail(exc))
            s["stages"] = previous_stages
            raise

        # Commit only after all hard field checks. Keep the first graph for incremental review.
        s.update(
            graph=candidate,
            matrix=matrix,
            warnings=prior_warnings,
            review=None,
            diagnostics=None,
            stage_flow=None,
        )
        s["granularity_report"].update(size)
        warnings.extend(i["message"] for i in size["findings"])
        self.passed(
            {
                "tasks": len(candidate["tasks"]),
                "granularity": size["level"],
                "rounds": len(s["granularity_report"]["rounds"]),
            },
            warnings,
        )
        _record_changes(s, base)
        audit["after"] = record["after"]
        try:
            self.assess_graph(before, collect_evidence=True)
        except Exception as exc:
            audit.update(status="failed", failed_stage=self.key, error=_error_detail(exc))
            raise
        finally:
            if s["calls"][-1]["purpose"] == "task_graph_review":
                checks["review_request_id"] = s["calls"][-1]["request_id"]
            if s["stage_flow"] is not None:
                checks["qa_evidence"] = qa_evidence(candidate, s["stage_flow"])
            checks.update(
                stage_flow=s["stage_flow"] is not None,
                diagnostics=(s["diagnostics"] or {}).get("passed", False),
                review=(s["review"] or {}).get("passed", False),
                review_mode=(s["review"] or {}).get("review_mode"),
                diagnostic_blockers=(s["diagnostics"] or {}).get("blockers", []),
                warning_fingerprints=[
                    i["fingerprint"] for i in (s["diagnostics"] or {}).get("warnings", [])
                ],
                review_blockers=(s["review"] or {}).get("blockers", []),
            )
        audit["status"] = "passed" if checks["diagnostics"] and checks["review"] else "blocked"

    def check_links(self, graph, checks=None):
        s = self.state
        self.begin("dag")
        order, _ = dag(graph)
        if checks is not None:
            checks["dag"] = True
        self.passed({"order": order, "edges": len(graph["dependencies"])})
        self.begin("trace")
        matrix = trace(graph, s["source"])
        if checks is not None:
            checks["trace"] = True
        self.passed(self.trace_summary(graph, matrix))
        return matrix

    def trace_summary(self, graph, matrix):
        return {
            "covered": len(self.state["source"]["requirements"]),
            "bindings": len(matrix),
            "quotes": sum(
                len(row["source_refs"]) for row in graph["tasks"] + graph["dependencies"]
            ),
        }

    def recheck_source(self):
        s = self.state
        require(s["source"]["sha256"] == digest(s["source"]["files"]), "来源原文已变更，请重新校验")
        if s["input"].get("run_id"):
            fresh = prepare(self._check_upstream(s["input"]), catalog=s["agents"])
            require(
                fresh["sha256"] == s["source"]["sha256"], "来源已变更，请返回需求阶段核对最新审批"
            )

    def check_prior_stages(self):
        s = self.state
        for k in STAGES:
            if k == self.key:
                break
            stage = s["stages"][k]
            require(
                stage["revision"] == s["revision"] and stage["status"] in {"passed", "warning"},
                f"{k} 尚未通过本版本审查",
            )

    def adjudicate(self, request):
        s = self.state
        record = s["history"][-1]
        self.key = "review"
        self.check_prior_stages()
        # Attribute failed rechecks to the hard gate, never to a waivable review item.
        self.key = "input"
        self.recheck_source()
        self.key = "openspec"
        validate_openspec(s["source"])
        self.key = "semantics"
        semantic_checks(s["source"])
        semantic = s["semantic_review"]
        require(semantic["passed"] and not semantic["blockers"], "规格语义审查未通过")
        self.key = "structure"
        graph = structure(s["graph"])
        self.key = "dag"
        dag(graph)
        self.key = "trace"
        matrix = trace(graph, s["source"])
        self.key = "estimate"
        estimates(graph, s["agents"], source=s["source"])
        previous_hash = s["history"][-2].get("after")
        require(
            graph == s["graph"] and (not previous_hash or digest(graph) == previous_hash),
            "任务图已变化，请重新审查",
        )
        self.project_graph(graph)
        self.begin("review", record["actor"])
        decision = parse(
            ReviewAdjudication,
            {
                **{k: record[k] for k in ("actor", "reason", "at", "revision")},
                "decisions": request["decisions"],
            },
        )
        review = adjudicated_review(s["review"], decision)
        s.update(
            matrix=matrix,
            graph_hash=digest(graph),
            review=review,
            problem=None,
        )
        record.update(
            after=s["graph_hash"], decisions=decision["decisions"], review_hash=digest(review)
        )
        self.passed(review, review["warnings"])
        s["stages"]["review"]["status"] = "warning"
        self.wait("waiting_confirmation", "confirm")

    def recheck(self):
        s = self.state
        self.recheck_source()
        require(digest(s["graph"]) == s["graph_hash"], "任务图已变更，请重新审查")
        require(s["review"]["passed"] and not s["review"]["blockers"], "独立审查未通过")
        self.check_prior_stages()

    def confirm(self, request):
        s = self.state
        self.begin("confirm", request["actor"])
        self.recheck()
        decision = _decision(request, s["revision"])
        size_decision = _size_decision(s, request)
        decision.update(size_decision)
        s["history"][-1].update(size_decision)
        self.passed(decision)
        self.begin("schedule")
        source = s["source"]
        timing, path, resources = schedule(
            s["graph"],
            s["agents"],
            s["input"]["calendar"],
            source["options"].get("scope_map"),
            **team_options(source),
            enable_skill_sharing=source["options"].get("enable_skill_sharing", False),
        )
        self.passed(
            {"completion": timing["completion_date"], "critical_path": path}, resources["conflicts"]
        )
        metadata = dict(
            plan_id=s["id"],
            plan_version=s["revision"],
            source_version=source["source_version"],
            source_hash=source["sha256"],
            generator_version=GENERATOR,
            generated_at=now(),
            origin=s["origin"],
            calls=s["calls"],
            graph_hash=s["graph_hash"],
        )
        self.project_graph(s["graph"], timing)
        plan = dict(
            **s["graph"],
            stage_flow=s["stage_flow"],
            diagnostics=s["diagnostics"],
            schema_version="2.0.0",
            metadata=metadata,
            source=source,
            review_result=s["review"],
            traceability_matrix=s["matrix"],
            resource_plan=resources,
            critical_path=path,
            schedule=timing,
            confirmation=decision,
            approval=None,
            documents={"hashes": {}},
            validation_result={
                "passed": True,
                "checks": list(STAGES)[:-1],
                "warnings": s["warnings"],
            },
            lifecycle={"state": "awaiting_approval", "frozen": False, "history": s["history"]},
        )
        for key in ("tasks", "orchestration"):
            self.begin(key)
            self.passed(render(plan, key + "_md"))
        self.begin("quality")
        self.passed(verify(plan))
        s["plan"] = plan
        self.wait("awaiting_approval", "approve")

    def approve(self, request):
        s = self.state
        self.begin("approve", request["actor"])
        self.recheck()
        plan = s["plan"]
        verify(plan)
        require(plan["metadata"]["graph_hash"] == s["graph_hash"], "审批版本与已审查任务图不同")
        test = s["origin"] == "test" or s["source"]["metadata"].get("run_mode") == "mock"
        status = "test_approved" if test else "published"
        plan["approval"] = _decision(request, s["revision"])
        plan["lifecycle"].update(state=status, frozen=True, history=s["history"])
        result = render(plan, "orchestration_md")
        s["stages"]["orchestration"]["validation_result"] = result
        verify(plan)
        self.passed(plan["approval"])
        s["status"] = status

    def run(self, state, request, base=None):
        self.state = s = state
        action = request["action"]
        self.key = "input"
        try:
            if self.test:
                s["origin"] = "test"
            if action == "cancel":
                s.update(status="cancelled", plan=None)
                for stage in s["stages"].values():
                    if stage["status"] in {"waiting_human", "running"}:
                        stage.update(status="rolled_back", completed_at=now())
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
                    self.validate(base if action not in {"new", "validate"} else None)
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
        except Exception as exc:
            self.block(exc)
        return s
