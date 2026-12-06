"""Read-only export of approved Studio requirements for the planner."""
from hashlib import sha256

from flask import Blueprint, Response, jsonify

from platform_a import checked_id, modules, store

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
    return (state.mode == spec.run_mode == "model" and spec.status == "frozen"
            and bool(spec.approval_id))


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
    raise ValueError("规格须来自真实运行，且已冻结并具有审批编号。")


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
    raw = (modules()["reports"].json_text(spec) + "\n").encode("utf-8")
    return Response(raw, mimetype="application/json", headers={
        "X-Source-Project": run_id,
        "X-Source-File": f"RequirementsSpec-v{spec.version:03}.json",
        "X-Content-SHA256": sha256(raw).hexdigest(),
        "Cache-Control": "no-store",
    })


