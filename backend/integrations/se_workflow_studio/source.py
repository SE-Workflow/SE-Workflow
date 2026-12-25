"""Read-only export of approved Studio requirements for the planner."""
from hashlib import sha256

from flask import Blueprint, Response, jsonify

from backend.features.design_spec.api import checked_id, modules, store

source_bp = Blueprint("decomposition_source", __name__)


@source_bp.errorhandler(LookupError)
def not_found(exc):
    return jsonify(error=str(exc)), 404


@source_bp.errorhandler(ValueError)
def ineligible(exc):
    return jsonify(error=str(exc)), 409


def saved_states():
    records = store()
    for row in records.runs():
        yield records.load(row["run_id"])


def is_approved_spec(state, spec):
    if state.mode != "model" or spec.status != "frozen":
        return False
    approval = modules()["approval"]
    if approval.frozen_spec_errors(spec, state.run_id):
        return False
    if modules()["state_machine"].is_core(state):
        try:
            design_bundle(state, str(spec.version))
        except ValueError:
            return False
    record = approval.approval_record(spec)
    return [entry for entry in state.human_decisions if entry.decision_id == spec.approval_id] == [record]


def design_bundle(state, version="latest-approved", design_version=None, *, allow_mock=False):
    m = modules()
    if (not m["state_machine"].is_core(state) or state.stage != "COMPLETED"
            or (state.mode == "mock" and not allow_mock)):
        raise ValueError("请先确认当前设计规格，再交接任务分解。")
    m["artifacts"].require_current(state, "handoff")
    handoff = m["artifacts"].handoff_data(state)
    if version not in {"latest-approved", str(handoff.requirements_version)}:
        raise ValueError("交接引用的需求版本已失效，请从需求工作页重新打开。")
    if design_version is not None and str(design_version) != str(handoff.design_version):
        raise ValueError("交接引用的设计版本已失效，请从需求工作页重新打开。")
    return handoff


def approved_spec(run_id, version):
    state = store().load(checked_id(run_id))
    specs = sorted(state.specs, key=lambda spec: spec.version, reverse=True)
    if version != "latest-approved":
        specs = [spec for spec in specs if str(spec.version) == version]
        if not specs:
            raise LookupError("没有找到该需求版本")
    for spec in specs:
        if is_approved_spec(state, spec):
            return spec
    raise ValueError("规格须来自真实运行，且冻结内容、版本、审批记录与交接校验一致。")


@source_bp.get("/api/integration/projects")
def integration_projects():
    return jsonify([{
        "id": state.run_id,
        "name": state.specs[-1].overview.product_name if state.specs else state.raw_idea[:80],
        "mode": state.mode,
        "stage": state.stage,
        "version_count": len(state.specs),
    } for state in saved_states()])


@source_bp.get("/api/integration/projects/<run_id>/requirements/versions")
def integration_versions(run_id):
    state = store().load(checked_id(run_id))
    return jsonify([{
        "version": str(spec.version),
        "status": spec.status,
        "approval_id": spec.approval_id,
        "mode": spec.run_mode,
        "eligible": is_approved_spec(state, spec),
    } for spec in sorted(state.specs, key=lambda item: item.version, reverse=True)])


@source_bp.get("/api/integration/projects/<run_id>/requirements/<version>")
def integration_spec(run_id, version):
    spec = approved_spec(run_id, version)
    data = spec.model_dump(mode="json")
    if spec.workflow_profile == "core":
        state = store().load(run_id)
        handoff = design_bundle(state, str(spec.version))
        data["design_handoff"] = handoff.model_dump(mode="json")
    raw = (modules()["reports"].json_text(data) + "\n").encode("utf-8")
    return Response(raw, mimetype="application/json", headers={
        "X-Source-Project": run_id,
        "X-Source-File": f"RequirementsSpec-v{spec.version:03}.json",
        "X-Content-SHA256": sha256(raw).hexdigest(),
        "Cache-Control": "no-store",
    })


def workflow_source(payload):
    """Always re-resolve a selected revision. Client copies cannot override approved artifacts."""
    run_id = checked_id(str(payload["run_id"]))
    state = store().load(run_id)
    version = str(payload.get("version") or "latest-approved")
    if modules()["state_machine"].is_core(state):
        handoff = design_bundle(state, version, payload.get("design_version") or None, allow_mock=True)
        spec = state.specs[handoff.requirements_version - 1]
        design = handoff.model_dump(mode="json")
    else:
        import backend.features.task_planning.adapter  # noqa: F401
        from taskplan_service.sdd_input import SRS_REF, parse_module1_sdd

        spec = approved_spec(run_id, version)
        text = payload.get("design_text")
        if not isinstance(text, str) or not SRS_REF.search(text):
            raise ValueError("此历史需求没有已审批的设计，请上传引用当前 SRS 版本的模块 1 SDD 文件。")
        sdd = parse_module1_sdd(text, source_name=payload.get("source_name") or "design.md")
        if not sdd or sdd.requirements_version != spec.version:
            raise ValueError("SDD 与冻结的 SRS 版本不匹配，请核对原始文件。")
        design = sdd.handoff
        design.update(workflow_id=run_id, run_mode=state.mode)
    options = (
        "resources", "calendar", "scope_map", "verification_plan", "acceptance_contract",
        "granularity", "granularity_mode", "auto_refine", "auto_revise", "release_required",
        "enable_skill_sharing", "project_agents", "options", "metadata",
    )
    return {
        **{k: payload[k] for k in options if k in payload},
        "spec": spec.model_dump(mode="json"),
        "handoff": design,
        "project_name": spec.overview.product_name,
        "project_id": run_id,
    }



