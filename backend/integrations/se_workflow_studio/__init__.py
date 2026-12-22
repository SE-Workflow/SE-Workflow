"""把 Studio 已审批的设计规格交给本仓库的 M5（spec2plan）模块。

历史实现通过 HTTP 调 8010 端口的“序图”后端，再由后端反向拉取需求；
现在整条链路在进程内完成：

已审批需求 + 设计交接  →  ``taskplan_service.generate_from_handoff``
                        →  TaskPlan（含任务分解文档、任务编排文档）
                        →  ``engine.taskplan_bridge.plan_from_taskplan``
                        →  Studio 方案（任务图 / 排期 / 追溯）

因此不再需要 ``requests``、子进程、端口配置或反向同步接口。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid4, uuid5

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, url_for

from backend.shared.config import load_settings
from backend.features.design_spec.api import checked_id, modules, store as requirement_store

from .source import design_bundle, is_approved_spec, saved_states, source_bp

ADDON_DIR = Path(__file__).resolve().parent
DEMO_ID = "course-demo"
DEMO_DIR = ADDON_DIR / "fixtures" / "course-demo"
bp = Blueprint(
    "decomposition",
    __name__,
    template_folder="templates",
)
_preview_lock = Lock()


class TaskServiceError(Exception):
    """保留旧异常类型，供页面与 API 统一渲染错误。"""

    def __init__(self, message, status=500):
        super().__init__(message)
        self.status = status
        self.message = message


def _service():
    import backend.features.task_planning.adapter  # noqa: F401  确保 05taskplan_project 在 sys.path 上

    from taskplan_service import service

    return service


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


def _demo_available() -> bool:
    return all((DEMO_DIR / f"TaskPlan.{fmt}").is_file() for fmt in ("json", "md"))


def load_demo_plan() -> dict:
    """课程演示用的固定 TaskPlan（本地样例，不参与真实生成）。"""
    try:
        return json.loads((DEMO_DIR / "TaskPlan.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise TaskServiceError("演示任务计划文件无法读取。", 500) from exc


def panel_context_for_plan(plan: dict):
    """结果页的任务分解 Tab：读取随 plan 保存的 TaskPlan 快照。"""
    task_plan = plan.get("task_decomposition") if isinstance(plan, dict) else None
    meta = (plan or {}).get("meta") or {}
    design = ((task_plan or {}).get("source", {}).get("context") or {}).get("design_handoff")
    if not (
        isinstance(design, dict)
        and design.get("design_artifact_id")
        and design.get("workflow_id")
    ):
        # 没有模块 1 运行号时无法核对“已修订/审批版本”，不做无依据的修订告警。
        design = None
    design_notice = None
    if design:
        try:
            state = requirement_store().load(checked_id(design["workflow_id"]))
            handoff = design_bundle(
                state,
                str(design["requirements_version"]),
                design["design_version"],
                allow_mock=True,
            )
            if handoff.design_digest != design["design_digest"]:
                raise ValueError("设计指纹已变更")
        except LookupError:
            design_notice = "无法核对来源设计的当前版本。请在来源工作台检查审批状态。"
        except ValueError:
            design_notice = "来源需求或设计已修订。此任务计划绑定原审批版本，请核对后再继续使用。"
    return {
        "specs": spec_options(),
        "selected": "",
        "request_id": uuid4().hex,
        "error": "",
        "plan": task_plan if isinstance(task_plan, dict) else None,
        "plan_id": meta.get("task_plan_id") or "",
        "is_demo": bool(meta.get("mock_demo")),
        "demo_available": _demo_available(),
        "design": design,
        "design_notice": design_notice,
    }


def install(app, *, save_plan, get_plan, frontend_index):
    app.register_blueprint(bp)
    app.register_blueprint(source_bp)
    app.extensions["design_taskplan_preview"] = (save_plan, get_plan)
    app.extensions["design_taskplan_frontend_index"] = frontend_index

    # 独立控制台：输入模块 1 输出 → 任务分解/编排文档 → 下载，
    # 不依赖审批状态和结果页。
    from .import taskplan_console

    taskplan_console.register(app, save_plan=save_plan, get_plan=get_plan)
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
            "generate_url": "/api/planner/decomposition",
        },
        "",
        200,
    )


def _generate_decomposition(selection: str, request_id: str, design_version):
    run_id, _, version = selection.partition(":")
    if not (
        re.fullmatch(r"[1-9][0-9]*", version)
        and re.fullmatch(r"[0-9a-f]{32}", request_id)
    ):
        return None, "请选择一个已审批冻结的需求版本。", 400
    try:
        spec, handoff = _load_decomposition_source(run_id, version, design_version)
        digest = handoff.design_digest if handoff else ""
        generation_id = uuid5(
            NAMESPACE_URL, f"studio/{request_id}/{run_id}/{version}/{digest}"
        ).hex
        save, load = current_app.extensions["design_taskplan_preview"]
        with _preview_lock:
            if load(generation_id) is None:
                bundle = _service().generate_from_handoff(
                    handoff=handoff.model_dump(mode="json") if handoff else None,
                    spec=spec.model_dump(mode="json"),
                    project_name=spec.overview.product_name,
                    run_id=run_id,
                    plan_id=generation_id,
                )
                from backend.shared.engine.taskplan_bridge import plan_from_taskplan

                studio = plan_from_taskplan(bundle.task_plan)
                studio["meta"]["engine_label"] = (
                    "设计交接 · Spec2Plan 任务分解与编排"
                    if handoff
                    else "需求规格 · Spec2Plan 任务分解与编排"
                )
                save(studio, generation_id)
    except (LookupError, ValueError) as exc:
        return None, str(exc), 409
    except TaskServiceError as exc:
        return None, str(exc), exc.status
    except Exception as exc:  # noqa: BLE001 - 生成失败要给用户可读提示
        return None, f"任务分解生成失败：{exc}", 500
    return generation_id, "", 303


@bp.get("/tools/decomposition")
def page():
    run_id, version = request.args.get("run", ""), request.args.get("version", "")
    design_version = request.args.get("design")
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


@bp.post("/api/planner/decomposition")
def api_generate_decomposition():
    payload = request.get_json(silent=True) or {}
    generation_id, error, status = _generate_decomposition(
        str(payload.get("source") or ""),
        str(payload.get("request_id") or ""),
        payload.get("design_version") or None,
    )
    if error:
        return jsonify(error=error), status
    return jsonify(
        plan_id=generation_id,
        redirect=url_for("result", plan_id=generation_id, _anchor="decompose"),
    )


@bp.post("/tools/planner/decomposition")
def generate():
    selection = request.form.get("source", "")
    request_id = request.form.get("request_id", "")
    design_version = request.form.get("design_version") or None

    def render_error(message, status):
        return (
            render_template(
                "app/message.html",
                settings=load_settings().public(),
                title="任务分解尚未完成",
                message=message,
            ),
            status,
        )

    generation_id, error, status = _generate_decomposition(
        selection, request_id, design_version
    )
    if error:
        return render_error(error, status)
    return redirect(url_for("result", plan_id=generation_id, _anchor="decompose"), code=303)


@bp.get("/tools/decomposition/<plan_id>")
def previous_result(plan_id):
    if plan_id == DEMO_ID:
        return redirect(url_for("planner_page", task_plan=plan_id, _anchor="task-decomposition"))
    return redirect(url_for("result", plan_id=plan_id, _anchor="decompose"))


@bp.get("/tools/decomposition/<plan_id>/download/<fmt>")
@bp.get("/tools/planner/decomposition/<plan_id>/download/<fmt>")
def download(plan_id, fmt):
    if fmt not in {"json", "md"}:
        return render_template("app/message.html", title="没有找到任务计划", message="请检查计划链接。"), 404
    if plan_id == DEMO_ID:
        try:
            data = (DEMO_DIR / f"TaskPlan.{fmt}").read_bytes()
        except OSError:
            return render_template("app/message.html", title="没有找到演示文档", message="请检查计划文件。"), 404
        return Response(
            data,
            mimetype="text/markdown" if fmt == "md" else "application/json",
            headers={"Content-Disposition": f'attachment; filename="TaskPlan.{fmt}"'},
        )
    _, load = current_app.extensions["design_taskplan_preview"]
    cached = load(plan_id)
    task_plan = (cached or {}).get("task_decomposition")
    if not isinstance(task_plan, dict):
        return render_template("app/message.html", title="没有找到任务计划", message="请检查计划链接。"), 404
    if fmt == "json":
        data = json.dumps(task_plan, ensure_ascii=False, indent=2)
        filename = "TaskPlan.json"
    else:
        doc = request.args.get("doc", "tasks")
        key = "orchestration_md" if doc == "orchestration" else "tasks_md"
        data = (task_plan.get("documents") or {}).get(key) or ""
        filename = "Orchestration.md" if doc == "orchestration" else "Tasks.md"
        if not data:
            return (
                render_template(
                    "app/message.html",
                    title="没有任务文档",
                    message="该计划尚未生成对应文档。",
                ),
                404,
            )
    return Response(
        data,
        mimetype="text/markdown" if fmt == "md" else "application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
