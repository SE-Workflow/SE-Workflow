"""Studio 与 M5 V2 工作流的衔接层。

任务分解与编排的唯一入口是 M5 V2 正式工作流
（``/api/v1/task-plans/workflows``）。本模块只提供：

- 从模块 1 已审批需求/设计读取可用设计选项；
- 为旧需求工作台提供设计交接上下文（不生成任务计划）；
- 渲染已迁移到 React 的任务分解页面入口。
"""

from __future__ import annotations

from uuid import uuid4

from flask import Blueprint, current_app, jsonify, render_template, request, url_for

from backend.shared.config import load_settings
from backend.features.design_spec.api import checked_id, modules, store as requirement_store

from .source import design_bundle, is_approved_spec, saved_states, source_bp

bp = Blueprint(
    "decomposition",
    __name__,
    template_folder="templates",
)


def spec_options():
    specs = []
    for state in saved_states():
        for spec in reversed(state.specs):
            if is_approved_spec(state, spec):
                specs.append(
                    {
                        "value": f"{state.run_id}:{spec.version}",
                        "name": spec.overview.product_name,
                        "version": spec.version,
                        "count": len(spec.requirements),
                        "design": design_bundle(state, str(spec.version)).design_version
                        if modules()["state_machine"].is_core(state)
                        else None,
                    }
                )
    return specs


def install(app, *, frontend_index, **_kwargs):
    app.register_blueprint(bp)
    app.register_blueprint(source_bp)
    app.extensions["design_taskplan_frontend_index"] = frontend_index
    return None


def _load_decomposition_source(run_id: str, version: str, design_version):
    state = requirement_store().load(checked_id(run_id))
    handoff = None
    if modules()["state_machine"].is_core(state):
        handoff = design_bundle(state, version, design_version, allow_mock=True)
        spec = state.specs[handoff.requirements_version - 1]
    else:
        from .source import approved_spec

        spec = approved_spec(run_id, version)
    return spec, handoff


def _decomposition_context_payload(run_id: str, version: str, design_version):
    try:
        spec, handoff = _load_decomposition_source(run_id, version, design_version)
    except (LookupError, ValueError) as exc:
        return None, str(exc), 409
    handoff_payload = None
    if handoff is not None:
        handoff_payload = {
            "design_artifact_id": handoff.design_artifact_id,
            "design_version": handoff.design_version,
            "requirements_artifact_id": handoff.requirements_artifact_id,
            "requirements_version": handoff.requirements_version,
            "run_mode": handoff.run_mode,
            "design_modules": [
                {
                    "design_id": module.design_id,
                    "name": module.name,
                    "requirement_ids": list(module.requirement_ids),
                }
                for module in handoff.design_modules
            ],
        }
    return (
        {
            "run_id": run_id,
            "version": str(version),
            "spec_version": spec.version,
            "product_name": spec.overview.product_name,
            "source": f"{run_id}:{spec.version}",
            "design_version": str(handoff.design_version) if handoff else "",
            "handoff": handoff_payload,
            "request_id": uuid4().hex,
            "manual_url": url_for("planner_page", manual=1),
            "source_url": f"/requirements#{run_id}",
            "workflow_url": "/api/v1/task-plans/workflows",
        },
        "",
        200,
    )


@bp.get("/tools/decomposition")
def page():
    run_id, version = request.args.get("run", ""), request.args.get("version", "")
    design_version = request.args.get("design")
    if not run_id or not version:
        loader = current_app.extensions.get("design_taskplan_frontend_index")
        if loader is None:
            raise RuntimeError("前端入口未注册")
        return loader()
    try:
        _load_decomposition_source(run_id, version, design_version)
    except (LookupError, ValueError) as exc:
        return (
            render_template(
                "app/message.html",
                title="暂时不能继续任务分解",
                message=str(exc),
                settings=load_settings().public(),
            ),
            409,
        )
    loader = current_app.extensions.get("design_taskplan_frontend_index")
    if loader is None:
        raise RuntimeError("前端入口未注册")
    return loader()


@bp.get("/api/planner/decomposition/context")
def api_decomposition_context():
    payload, error, status = _decomposition_context_payload(
        request.args.get("run", ""),
        request.args.get("version", ""),
        request.args.get("design"),
    )
    if error:
        return jsonify(error=error), status
    return jsonify(payload)