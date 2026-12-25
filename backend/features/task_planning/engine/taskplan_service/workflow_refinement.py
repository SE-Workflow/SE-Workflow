"""Local repair, granularity refinement, diagnostics, and auto-revision mixin."""

from __future__ import annotations

import copy

from spec2plan.plugins.model_review.client import LLMError
from .design_input import digest, require
from .granularity import MAX_ROUNDS, inspect_tasks, mode_for
from .graph_contract import (
    Task,
    allowed_designs,
    collect_reference_errors,
    dag,
    estimates,
    parse,
    structure,
    trace,
)
from .graph_diagnostics import REVISION_BLOCKERS, diagnose_graph, qa_evidence
from .graph_model import WorkflowCancelled
from .refinement_batches import max_refinement_requests, refine_round
from .stage_flow import build_stage_flow
from .task_refinement import apply_edge_refs, edge_ref_batches, repair_exact, repair_refs
from .workflow_common import (
    AUTO_REVISION_ACTIONS,
    MAX_AUTO_DIAGNOSTIC_REVISIONS,
    _error_detail,
    _record_changes,
    _reference_block,
    revision_evidence,
)


class WorkflowRefinementMixin:
    def repair_generated(self, graph, requests, *, references_only=False):
        """Repair a private draft. Manual edits and historical restores never enter."""
        s = self.state
        source = s["source"]
        candidate, fixes = repair_exact(graph, source, references_only=references_only)
        self.begin("dag")
        order, _ = dag(candidate)
        self.passed({"order": order, "edges": len(candidate["dependencies"])})
        self.begin("trace")
        errors = collect_reference_errors(candidate, source)
        # A task retry or a resumed request budget cannot resubmit any edge.
        attempted = {i for call in requests for i in call.get("edge_indices", [])}
        pending = [e for e in errors["edges"] if e["edge_index"] not in attempted]
        try:
            for batch in edge_ref_batches(candidate, pending):
                require(len(requests) < max_refinement_requests(), "L3 依赖引文修复请求预算已用完")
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
        repaired = {}
        while True:
            self.begin("dag")
            order, _ = dag(candidate)
            self.passed({"order": order, "edges": len(candidate["dependencies"])})
            try:
                self.begin("trace")
                matrix = trace(candidate, s["source"])
                self.passed(self.trace_summary(candidate, matrix))
                self.begin("estimate")
                estimates(candidate, s["agents"], source=s["source"])
                return structure(candidate), fixes
            except ValueError as exc:
                tid = str(exc).split(" ", 1)[0]
                task = next((t for t in candidate["tasks"] if t["task_id"] == tid), None)
                if (
                    references_only
                    or not task
                    or repaired.get(tid, 0) >= 2
                    or str(exc).startswith(f"{tid} → ")
                    or len(requests) >= max_refinement_requests()
                ):
                    raise
                feedback = str(exc)[:900]
            repaired[tid] = repaired.get(tid, 0) + 1
            reqs = s["source"]["requirements"]
            links = s["source"]["design_links"]
            bound = task.get("requirement_ids") or []
            cases = set(task.get("acceptance_ids") or [])
            designs = set(task.get("design_ids") or [])
            missing_cases = [
                rid
                for rid in bound
                if rid in reqs and not cases.intersection(reqs[rid]["acceptance"])
            ]
            missing_designs = [
                rid
                for rid in bound
                if links and rid in links and not designs.intersection(links[rid])
            ]
            extra = []
            if missing_cases:
                extra.append(
                    "该任务列出的每个需求都必须至少绑定一个属于它的验收编号，当前缺失："
                    + "、".join(missing_cases)
                )
            if missing_designs:
                extra.append(
                    "该任务列出的每个需求都必须至少绑定一个 design_links 中的对应设计，当前缺失："
                    + "、".join(missing_designs)
                )
            if extra:
                feedback = "；".join(extra) + "。" + feedback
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
        except WorkflowCancelled:
            raise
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
        except WorkflowCancelled:
            raise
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
