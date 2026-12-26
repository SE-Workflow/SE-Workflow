"""Blocking-repair protocol mixin for the M5 V2 workflow state machine."""

from __future__ import annotations

import copy
from uuid import uuid4

from .design_input import digest, prepare, require, semantic_checks, validate_input
from .graph_contract import dag, estimates, structure, trace
from .graph_model import WorkflowCancelled, now
from .workflow_common import (
    MAX_REPAIR_TURNS,
    STAGES,
    _error_detail,
    _record_changes,
    _stage,
    repair_target,
)


class WorkflowRepairMixin:
    @staticmethod
    def _repair_audit(repair):
        keys = (
            "id",
            "status",
            "stage_id",
            "stage_name",
            "target",
            "summary",
            "questions",
            "attempts",
            "answers",
            "rejections",
            "created_at",
            "updated_at",
            "error",
        )
        return {key: copy.deepcopy(repair[key]) for key in keys if key in repair}

    def _repair_base_artifact(self, repair):
        content = repair.get("content")
        has_prior = content is not None
        if repair["target"] == "sdd":
            fallback = self.state.get("input", {}).get("spec_text")
        else:
            fallback = self.state.get("graph")
        return copy.deepcopy(content if has_prior else fallback), has_prior

    def _repair_context(self, repair):
        s = self.state
        target = repair["target"]
        base_artifact, has_prior = self._repair_base_artifact(repair)
        source = s.get("source") or {}
        context = {
            "target": target,
            "problem": copy.deepcopy(repair["problem"]),
            "base_kind": (
                "prior_proposal"
                if has_prior
                else ("original_sdd" if target == "sdd" else "current_graph")
            ),
            "base_artifact": base_artifact,
            "prior_summary": repair.get("summary") or "",
            "feedback_history": {
                "answers": copy.deepcopy(repair.get("answers", [])),
                "rejections": copy.deepcopy(repair.get("rejections", [])),
            },
            "requirements": copy.deepcopy(source.get("requirements") or {}),
            "designs": copy.deepcopy(source.get("designs") or []),
            "design_links": copy.deepcopy(source.get("design_links") or {}),
            "options": copy.deepcopy(source.get("options") or {}),
        }
        if target == "sdd":
            context.update(
                source_name=s.get("input", {}).get("source_name") or "design-v001.md",
            )
            return context
        context.update(
            originals=copy.deepcopy(source.get("files") or {}),
            scope=source.get("scope") or "",
            agents=copy.deepcopy(s.get("agents") or {}),
            diagnostics=copy.deepcopy(s.get("diagnostics")),
            review=copy.deepcopy(s.get("review")),
            semantic_review={
                "warnings": copy.deepcopy(
                    (s.get("semantic_review") or {}).get("warnings", [])
                )
            },
        )
        return context

    def _validate_sdd_candidate(self, text):
        require(isinstance(text, str) and text.strip(), "模型未返回完整 SDD 文本")
        payload = copy.deepcopy(self.state["input"])
        payload.pop("files", None)
        payload["spec_text"] = text
        source = prepare(payload, catalog=self.state.get("agents") or None)
        validate_input(source)
        semantic_checks(source)
        return source

    @staticmethod
    def _apply_repair_edits(base_text, edits):
        text = str(base_text or "")
        for index, edit in enumerate(edits):
            old = edit["old_text"]
            new = edit["new_text"]
            found = text.count(old)
            require(
                found == 1,
                f"edits[{index}].old_text 必须在当前 SDD 文本中唯一出现（实际出现 {found} 次），"
                "请摘取更完整的上下文或改用完整 content",
            )
            text = text.replace(old, new, 1)
        return text

    def _validate_repair_output(self, repair, output):
        require(isinstance(output, dict), "模型修复响应必须是对象")
        status = output.get("status")
        require(status in {"proposal", "needs_human"}, "模型修复状态无效")
        require(output.get("target") == repair["target"], "模型修复目标与阻塞阶段不一致")
        summary = str(output.get("summary") or "").strip()
        require(0 < len(summary) <= 5000, "模型修复缺少修改说明")
        questions = output.get("questions") or []
        require(
            isinstance(questions, list)
            and all(isinstance(q, str) and q.strip() for q in questions),
            "模型提问格式无效",
        )
        questions = [q.strip() for q in questions]
        edits = output.get("edits") or []
        require(isinstance(edits, list), "模型修复 edits 必须是数组")
        content = output.get("content")
        if status == "needs_human":
            require(1 <= len(questions) <= 5, "模型提问需包含 1-5 条具体问题")
            require(content in (None, "") and not edits, "模型提问时不应同时返回修复内容")
            return "needs_human", None, summary, questions
        require(not questions, "模型给出修复提案时不应同时提问")
        base_artifact, has_prior = self._repair_base_artifact(repair)
        if repair["target"] == "sdd":
            if edits:
                require(
                    content in (None, ""),
                    "SDD 修复提案不能同时返回完整 content 和 edits",
                )
                content = self._apply_repair_edits(base_artifact, edits)
            require(isinstance(content, str) and content.strip(), "模型未返回完整 SDD 文本或修改补丁")
            if has_prior and isinstance(base_artifact, str):
                require(content.strip() != base_artifact.strip(), "模型返回的 SDD 与当前版本完全相同，未完成修复")
            self._validate_sdd_candidate(content)
            return "proposal", content, summary, questions
        require(not edits, "任务图修复必须返回完整任务图 content，不支持 edits")
        require(isinstance(content, dict), "模型未返回完整任务图对象")
        candidate = structure(content)
        if self.state.get("source"):
            dag(candidate)
            trace(candidate, self.state["source"])
            if self.state.get("agents"):
                estimates(candidate, self.state["agents"], source=self.state["source"])
        if has_prior and isinstance(base_artifact, dict) and candidate == base_artifact:
            raise ValueError("模型返回的任务图与当前版本完全相同，未完成修复")
        return "proposal", candidate, summary, questions

    def _generate_repair(self, repair):
        s = self.state
        last_error = ""
        for attempt in range(2):
            if repair.get("attempts", 0) >= MAX_REPAIR_TURNS:
                raise ValueError(
                    f"模型修复轮次已达上限（{MAX_REPAIR_TURNS} 次），请人工编辑或回退"
                )
            repair["attempts"] = repair.get("attempts", 0) + 1
            repair["status"] = "generating"
            repair["error"] = None
            repair["updated_at"] = now()
            context = self._repair_context(repair)
            if last_error:
                context["output_validation_error"] = last_error
            self.save()
            try:
                output = self.model.request(
                    s, "blocking_repair", repair_context=context, progress=self.save
                )
            except ValueError as exc:
                last_error = str(exc)[:3200]
                if attempt == 0 and repair.get("attempts", 0) < MAX_REPAIR_TURNS:
                    continue
                raise ValueError(f"模型修复提案未通过预校验：{last_error}") from exc
            try:
                result = self._validate_repair_output(repair, output)
            except ValueError as exc:
                last_error = str(exc)[:3200]
                if attempt == 0 and repair.get("attempts", 0) < MAX_REPAIR_TURNS:
                    continue
                raise ValueError(f"模型修复提案未通过预校验：{last_error}") from exc
            return result
        raise ValueError("模型修复未返回有效提案")

    def _apply_repair_result(self, repair, kind, content, summary, questions):
        s = self.state
        repair["updated_at"] = now()
        repair["error"] = None
        if kind == "needs_human":
            repair.update(status="needs_human", questions=questions, summary=summary)
            s["status"] = "awaiting_repair_input"
        else:
            repair.update(status="proposal", questions=[], content=content, summary=summary)
            s["status"] = "awaiting_repair_confirmation"
        s["problem"] = None

    def _repair_request(self, base):
        s = self.state
        problem = copy.deepcopy(base.get("problem"))
        if isinstance(problem, dict):
            problem.pop("repair_error", None)
        require(isinstance(problem, dict) and problem.get("stage_id") in STAGES, "阻塞信息无效")
        stage = problem["stage_id"]
        self.key = stage
        target = repair_target(stage)
        if target == "sdd":
            require(
                not s.get("input", {}).get("run_id")
                and isinstance(s.get("input", {}).get("spec_text"), str),
                "当前使用模块 1 审批版本，M5 不改写上游规格；请回到模块 1 修订或改为导入本地 SDD",
            )
        repair = {
            "id": "r" + uuid4().hex,
            "status": "generating",
            "stage_id": stage,
            "stage_name": problem.get("stage_name") or STAGES[stage],
            "target": target,
            "problem": copy.deepcopy(problem),
            "summary": "",
            "content": None,
            "questions": [],
            "attempts": 0,
            "answers": [],
            "rejections": [],
            "created_at": now(),
            "updated_at": now(),
        }
        s["repair"] = repair
        s["problem"] = None
        self.save()
        try:
            kind, content, summary, questions = self._generate_repair(repair)
        except WorkflowCancelled:
            raise
        except Exception as exc:
            s["repair"] = None
            s["history"][-1]["repair"] = {
                "id": repair["id"],
                "stage_id": stage,
                "target": target,
                "status": "failed",
                "error": _error_detail(exc),
            }
            raise
        self._apply_repair_result(repair, kind, content, summary, questions)
        record = s["history"][-1]
        record["repair"] = self._repair_audit(repair)
        if s.get("calls"):
            record["request_id"] = s["calls"][-1].get("request_id")

    def _repair_answer(self, request):
        s = self.state
        repair = s.get("repair")
        require(isinstance(repair, dict) and repair.get("status") == "needs_human", "当前没有待回答的模型问题")
        answers = [item.strip() for item in request["answers"]]
        questions = list(repair.get("questions") or [])
        require(len(answers) == len(questions), "请逐项回答全部模型问题")
        self.key = repair.get("stage_id", "input")
        entry = {
            "questions": copy.deepcopy(questions),
            "answers": answers,
            "actor": request["actor"].strip(),
            "at": now(),
        }
        history_items = repair.setdefault("answers", [])
        if (
            repair.get("error")
            and history_items
            and history_items[-1].get("answers") == answers
            and history_items[-1].get("questions") == questions
        ):
            history_items[-1] = entry
        else:
            history_items.append(entry)
        repair["updated_at"] = now()
        repair["error"] = None
        self.save()
        try:
            kind, content, summary, next_questions = self._generate_repair(repair)
        except WorkflowCancelled:
            raise
        except Exception as exc:
            repair["status"] = "needs_human"
            repair["error"] = _error_detail(exc)
            repair["updated_at"] = now()
            s["status"] = "awaiting_repair_input"
            s["problem"] = None
            s["history"][-1]["repair"] = self._repair_audit(repair)
            return
        self._apply_repair_result(repair, kind, content, summary, next_questions)
        record = s["history"][-1]
        record["repair"] = self._repair_audit(repair)
        if s.get("calls"):
            record["request_id"] = s["calls"][-1].get("request_id")

    def _repair_reject(self, request):
        s = self.state
        repair = s.get("repair")
        require(isinstance(repair, dict) and repair.get("status") == "proposal", "当前没有待确认的模型修复提案")
        self.key = repair.get("stage_id", "input")
        feedback = request["feedback"].strip()
        entry = {
            "feedback": feedback,
            "actor": request["actor"].strip(),
            "at": now(),
        }
        history_items = repair.setdefault("rejections", [])
        if (
            repair.get("error")
            and history_items
            and history_items[-1].get("feedback") == feedback
        ):
            history_items[-1] = entry
        else:
            history_items.append(entry)
        repair["updated_at"] = now()
        repair["error"] = None
        self.save()
        try:
            kind, content, summary, questions = self._generate_repair(repair)
        except WorkflowCancelled:
            raise
        except Exception as exc:
            repair["status"] = "proposal"
            repair["error"] = _error_detail(exc)
            repair["updated_at"] = now()
            s["status"] = "awaiting_repair_confirmation"
            s["problem"] = None
            s["history"][-1]["repair"] = self._repair_audit(repair)
            return
        self._apply_repair_result(repair, kind, content, summary, questions)
        record = s["history"][-1]
        record["repair"] = self._repair_audit(repair)
        if s.get("calls"):
            record["request_id"] = s["calls"][-1].get("request_id")

    def _repair_cancel(self, request):
        s = self.state
        repair = s.get("repair")
        require(isinstance(repair, dict), "当前没有可取消的模型修复")
        problem = copy.deepcopy(repair["problem"])
        audit = self._repair_audit(repair)
        audit["status"] = "cancelled"
        if isinstance(request.get("actor"), str) and request["actor"].strip():
            audit["actor"] = request["actor"].strip()
        s["repair"] = None
        s["problem"] = problem
        s["status"] = "blocked"
        s["history"][-1]["repair"] = audit

    def _confirm_repair(self, request, base):
        s = self.state
        repair = copy.deepcopy(s.get("repair") or {})
        require(
            repair.get("status") == "proposal" and repair.get("content") is not None,
            "没有待确认的模型修复提案",
        )
        self.key = repair.get("stage_id", "generate")
        audit = self._repair_audit(repair)
        audit["status"] = "applied"
        audit["decision"] = {
            "actor": request["actor"].strip(),
            "reason": (
                request["reason"].strip()
                if isinstance(request.get("reason"), str) and request["reason"].strip()
                else "确认模型修复提案并继续执行"
            ),
            "at": now(),
            "revision": s["revision"],
        }
        record = s["history"][-1]
        record.update(
            actor=audit["decision"]["actor"],
            reason=audit["decision"]["reason"],
            confirmed=True,
            parent_sequence=base["sequence"],
            repair=audit,
        )
        s["repair"] = None
        s["problem"] = None
        if repair["target"] == "sdd":
            self._confirm_sdd_repair(repair, base, record)
        else:
            self._confirm_graph_repair(repair, request, base, record)

    def _confirm_sdd_repair(self, repair, base, record):
        s = self.state
        payload = copy.deepcopy(s["input"])
        payload["spec_text"] = repair["content"]
        record["input_before"] = digest(base.get("input", {}))
        record["input_after"] = digest(payload)
        s.update(
            input=payload,
            source=None,
            agents={},
            graph=None,
            generated=False,
            stages={
                key: _stage(key, s["revision"], digest(payload)[:16]) for key in STAGES
            },
            calls=[],
            stage_flow=None,
            diagnostics=None,
            plan=None,
            review=None,
            semantic_review=None,
            matrix=[],
            attempts=[],
            warnings=[],
            repair=None,
            problem=None,
            status="running",
        )
        for key in ("graph_hash", "granularity_report", "rollback"):
            s.pop(key, None)
        self.validate(None)
        s["status"] = "running"
        self.generate(None, "", False)
        _record_changes(s, base)
        self.check_graph(base, True)

    def _confirm_graph_repair(self, repair, request, base, record):
        s = self.state
        rev = s["revision"]
        source = copy.deepcopy(base.get("source") or s.get("source"))
        require(isinstance(source, dict), "缺少已通过验证的规格来源，无法应用任务图修复")
        old_stages = base.get("stages") or {}
        input_stage = old_stages.get("input") or {}
        source_version = input_stage.get("source_version") or source.get("source_version") or ""
        pre = list(STAGES)[: list(STAGES).index("generate")]
        stages = {}
        for key in STAGES:
            if key in pre and key in old_stages:
                row = copy.deepcopy(old_stages[key])
                row["revision"] = rev
                row["source_version"] = source_version
                stages[key] = row
            else:
                stages[key] = _stage(key, rev, source_version)
        semantic = copy.deepcopy(base.get("semantic_review") or s.get("semantic_review"))
        s.update(
            source=source,
            agents=copy.deepcopy(base.get("agents") or s.get("agents") or {}),
            stages=stages,
            semantic_review=semantic,
            graph=None,
            generated=False,
            stage_flow=None,
            diagnostics=None,
            plan=None,
            review=None,
            matrix=[],
            attempts=[],
            warnings=[],
            repair=None,
            problem=None,
            status="running",
        )
        for key in ("graph_hash", "granularity_report", "rollback"):
            s.pop(key, None)
        self.begin("generate", request["actor"].strip())
        s["graph"] = copy.deepcopy(repair["content"])
        s["generated"] = True
        self.passed({"repair_applied": True, "repair_id": repair["id"], "target": "graph"})
        self.begin("structure")
        s["graph"] = structure(s["graph"])
        self.passed({"tasks": len(s["graph"]["tasks"])})
        _record_changes(s, base)
        record["after"] = digest(s["graph"])
        self.check_graph(base, False)
