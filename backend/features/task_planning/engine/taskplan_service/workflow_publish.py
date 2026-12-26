"""Adjudication, confirmation/scheduling, document rendering, and publish-approval mixin."""

from __future__ import annotations

from .design_input import digest, prepare, require, semantic_checks, validate_input
from .graph_contract import (
    ReviewAdjudication,
    dag,
    estimates,
    parse,
    structure,
    team_options,
    trace,
)
from .graph_documents import render, verify
from .graph_model import now
from .graph_schedule import GENERATOR, schedule
from .review_verifier import adjudicated_review
from .workflow_common import STAGES, _decision, _size_decision


class WorkflowPublishMixin:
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
        self.key = "design"
        validate_input(s["source"])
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
