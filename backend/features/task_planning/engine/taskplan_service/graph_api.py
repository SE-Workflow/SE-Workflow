"""One versioned workflow API shared by Studio and the standalone M5 server."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import threading
import zipfile

from flask import Blueprint, Response, after_this_request, current_app, jsonify, request

from .graph_contract import (
    Graph,
    Review,
    ReviewAdjudication,
    StageFlow,
    TaskPlan,
    schema,
    structure,
)
from .stage_flow import build_stage_flow
from .granularity import PRESETS, MAX_ROUNDS, MODES
from .refinement_batches import MAX_REQUESTS
from .graph_documents import verify
from .graph_model import GraphModel
from .graph_schedule import directory
from .graph_store import Versions, Conflict
from .graph_workflow import ACTION_LABELS, initial, STAGES
from .openspec_input import require
from . import service

bp = Blueprint("graph_workflows", __name__, url_prefix="/api/v1/task-plans/workflows")


def install(app, path, *, agents=None, upstream=None, routing=None, slots=None, archive=None):
    app.extensions["m5_graph"] = dict(
        path=path,
        agents=agents,
        upstream=upstream,
        archive=archive,
        routing=routing,
        slots=slots or threading.BoundedSemaphore(2),
    )
    app.jinja_env.globals.update(
        m5_granularities=PRESETS, m5_max_rounds=MAX_ROUNDS, m5_max_requests=MAX_REQUESTS
    )
    app.register_blueprint(bp)


def versions():
    return Versions(current_app.extensions["m5_graph"]["path"]())


def snapshot(pid):
    if not re.fullmatch(r"p[0-9a-f]{32}", pid):
        return None
    seq = request.args.get("sequence", type=int)
    if "sequence" in request.args and (seq is None or seq <= 0):
        return None
    return versions().get(pid, seq)


def read_plan(pid):
    row = snapshot(pid)
    return row.get("plan") if row else None


@bp.get("/contract")
def contract():
    ext = current_app.extensions["m5_graph"]
    model = GraphModel(ext["routing"])
    routes = {}
    for purpose in (
        "spec_semantic_review",
        "task_graph_generation",
        "task_graph_revision",
        "task_graph_review",
    ):
        try:
            p = model.routing.resolve(purpose)
            routes[purpose] = {
                k: p[k] for k in ("id", "model", "temperature", "max_tokens", "timeout_seconds")
            }
        except Exception:
            routes[purpose] = None
    return jsonify(
        {
            "graph": schema(Graph),
            "review": schema(Review),
            "adjudication": schema(ReviewAdjudication),
            "stage_flow": schema(StageFlow),
            "granularities": PRESETS,
            "granularity_modes": MODES,
            "actions": ACTION_LABELS,
            "max_refinement_rounds": MAX_ROUNDS,
            "max_refinement_requests": MAX_REQUESTS,
            "plan": schema(TaskPlan),
            "agents": directory(ext["agents"]),
            "stages": STAGES,
            "order": list(STAGES),
            "routes": routes,
        }
    )


def run_action(payload, pid=None):
    ext = current_app.extensions["m5_graph"]
    db = versions()
    require(isinstance(payload, dict), "请求必须是 JSON 对象")
    require(isinstance(payload.get("action"), str), "缺少操作")
    old = db.get(pid) if pid else None
    if pid and not old:
        raise LookupError("计划不存在")
    if old and (type(payload.get("sequence")) is not int or payload["sequence"] != old["sequence"]):
        raise Conflict("版本已更新，请刷新后再操作")
    base = old
    if payload.get("action") == "rollback":
        require(type(payload.get("restore_sequence")) is int, "请选择要恢复的历史版本")
        base = db.get(pid, payload["restore_sequence"])
    if not ext["slots"].acquire(blocking=False):
        raise Conflict("生成服务忙，请稍后重试")
    try:
        state = initial(old, payload, base)
        db.reserve(state)
        state = service.advance_workflow(
            state,
            payload,
            base,
            model=GraphModel(ext["routing"]),
            extra_agents=ext["agents"],
            upstream=ext["upstream"],
            test=current_app.testing,
            persist=db.save,
        )
        db.save(state)
        return state
    finally:
        ext["slots"].release()


def response_for(payload, pid=None):
    try:
        state = run_action(payload, pid)
    except Conflict as exc:
        return jsonify(error=str(exc)), 409
    except LookupError as exc:
        return jsonify(error=str(exc)), 404
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400
    except (OSError, sqlite3.Error):
        return jsonify(error="版本存储不可用，请检查磁盘权限和可用空间，禁止继续发布"), 503
    if state["problem"]:
        return jsonify(**state, error=state["problem"]["detail"]), 422
    return jsonify(state)


def from_payload(payload):
    if not isinstance(payload, dict):
        return jsonify(error="请求必须是 JSON 对象"), 400
    data = dict(payload)
    if isinstance(data.get("handoff"), dict) and isinstance(data["handoff"].get("handoff"), dict):
        outer = data["handoff"]
        data.update(handoff=outer["handoff"], spec=outer.get("spec") or data.get("spec"))
    if data.get("filename") and not data.get("source_name"):
        data["source_name"] = data["filename"]
    if "spec_text" not in data:
        data["spec_text"] = (
            data.get("design_spec")
            or data.get("text")
            or (data.get("spec") if isinstance(data.get("spec"), str) else "")
        )
    return response_for({"action": "new", "input": data, "generate": True})


@bp.post("")
def create():
    return response_for({"action": "new", "input": request.get_json(silent=True)})


@bp.post("/<pid>")
def transition(pid):
    return response_for(request.get_json(silent=True), pid)


def workbench_snapshot(pid):
    """Unversioned reads may display archives. Publishing only accepts real snapshots."""
    state = snapshot(pid)
    archive = current_app.extensions["m5_graph"].get("archive")
    if not state and "sequence" not in request.args and archive:
        return archive(pid)
    if (
        state
        and "sequence" not in request.args
        and state.get("graph_hash")
        and not (state.get("stage_flow") or {}).get("schema_version")
    ):
        # Read-only enrichment: never rewrite historical plans or versioned responses.
        try:
            state["stage_flow"] = build_stage_flow(
                structure(state["graph"]), (state.get("plan") or {}).get("schedule")
            )
        except (ValueError, KeyError, TypeError):
            current_app.logger.warning("历史任务图无法生成阶段视图 %s", pid)
    return state


@bp.get("/<pid>")
def read(pid):
    state = workbench_snapshot(pid)
    if not state:
        return jsonify(error="找不到该版本"), 404
    return jsonify(state)


@bp.get("/<pid>/bundle")
def bundle(pid):
    plan = read_plan(pid)
    if not plan:
        return jsonify(error="此版本未通过文档审查"), 409
    try:
        archive = package(plan)
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
    return Response(
        archive,
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{pid}.zip"'},
    )


def package(plan):
    verify(plan)
    body = io.BytesIO()
    source = plan["source"]
    prefix = f"openspec/changes/{source['change_id']}/"
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in source["tree"].items():
            if "openspec/" + name not in (
                prefix + "tasks.md",
                prefix + "orchestration.md",
                prefix + "TaskPlan.json",
            ):
                z.writestr("openspec/" + name, data)
        for name in ("tasks", "orchestration"):
            z.writestr(prefix + name + ".md", plan["documents"][name + "_md"])
        z.writestr(prefix + "TaskPlan.json", json.dumps(plan, ensure_ascii=False, indent=2))
    return body.getvalue()


def legacy_preview():
    """Negotiate the old synchronous wire format before running any gate.

    The Studio UI uses /workflows, which never calls this function. A V2 input
    cannot switch to V1 on a failed validation or model request.
    """
    data = request.get_json(silent=True) if request.is_json else request.form
    if (
        not isinstance(data, dict)
        or {"files", "change_id", "source_version", "resources", "calendar"} & data.keys()
    ):
        return False
    mode = request.args.get("mode")
    if mode is None and request.is_json and request.path.endswith("/from-spec"):
        text = data.get("spec_text") or data.get("design_spec") or data.get("text")
        # V1 callers send numbered Markdown requirements, or the old design_spec + filename pair.
        if isinstance(text, str) and not re.search(
            r"(?im)^#{1,6}\s+(?:Context|Goals /|Decisions|Risks /|(?:\w+ )?Requirements|Requirement:|Scenario:|软件设计规格 SDD-)",
            text,
        ):
            if re.search(r"(?m)^(?:[-*]|###)\s+(?:FR|NFR|REQ)-\d+\b", text) or (
                "filename" in data and "design_spec" in data
            ):
                mode = "legacy-preview"
    if mode != "legacy-preview":
        return False

    @after_this_request
    def identify(response):
        response.headers["X-M5-Mode"] = "legacy-preview"
        response.headers["Link"] = '</api/v1/task-plans/workflows>; rel="successor-version"'
        return response

    return True
