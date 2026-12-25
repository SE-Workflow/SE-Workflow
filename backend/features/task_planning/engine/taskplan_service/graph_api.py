"""One versioned workflow API shared by Studio and the standalone M5 server."""

from __future__ import annotations

import copy
import io
import json
import re
import sqlite3
import threading
import zipfile

from flask import Blueprint, Response, current_app, jsonify, request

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
from .refinement_batches import MAX_REQUESTS, max_refinement_requests
from .graph_documents import verify
from .graph_model import GraphModel, now
from .graph_schedule import directory
from .graph_store import Conflict, LEASE_SECONDS, Versions
from .graph_workflow import ACTION_LABELS, LOCAL_ACTIONS, STAGES, check_action, initial
from .design_input import require
from . import service

bp = Blueprint("graph_workflows", __name__, url_prefix="/api/v1/task-plans/workflows")
HEARTBEAT_INTERVAL = 20.0


class _RunHandle:
    def __init__(self, pid: str, sequence: int):
        self.pid = pid
        self.sequence = sequence
        self.cancel_event = threading.Event()
        self.done = threading.Event()
        self._lock = threading.Lock()
        self._cancel_intent: dict | None = None

    def set_cancel(self, intent: dict) -> dict:
        with self._lock:
            if self._cancel_intent is None:
                self._cancel_intent = dict(intent)
            self.cancel_event.set()
            return dict(self._cancel_intent)

    def get_cancel_intent(self) -> dict | None:
        with self._lock:
            return dict(self._cancel_intent) if self._cancel_intent else None


def install(
    app,
    path,
    *,
    agents=None,
    upstream=None,
    routing=None,
    slots=None,
    archive=None,
    lease_seconds=LEASE_SECONDS,
    heartbeat_interval=HEARTBEAT_INTERVAL,
):
    ext = dict(
        path=path,
        agents=agents,
        upstream=upstream,
        archive=archive,
        routing=routing,
        slots=slots or threading.BoundedSemaphore(2),
        lease_seconds=float(lease_seconds),
        heartbeat_interval=float(heartbeat_interval),
        active_runs={},
        active_lock=threading.Lock(),
    )
    app.extensions["m5_graph"] = ext
    app.jinja_env.globals.update(
        m5_granularities=PRESETS, m5_max_rounds=MAX_ROUNDS, m5_max_requests=MAX_REQUESTS
    )
    app.register_blueprint(bp)
    try:
        Versions(path(), lease_seconds=ext["lease_seconds"]).recover_stale_running()
    except (OSError, sqlite3.Error):
        app.logger.warning("启动清理残留 running 任务图快照失败", exc_info=True)


def versions():
    ext = current_app.extensions["m5_graph"]
    return Versions(ext["path"](), lease_seconds=ext.get("lease_seconds", LEASE_SECONDS))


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
        "blocking_repair",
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
            "local_actions": sorted(LOCAL_ACTIONS),
            "async_supported": True,
            "max_refinement_rounds": MAX_ROUNDS,
            "max_refinement_requests": max_refinement_requests(),
            "plan": schema(TaskPlan),
            "agents": directory(ext["agents"]),
            "stages": STAGES,
            "order": list(STAGES),
            "routes": routes,
        }
    )


def _truthy_arg(name: str) -> bool:
    return str(request.args.get(name, "")).strip().lower() in {"1", "true", "yes"}


def _wants_async() -> bool:
    if _truthy_arg("async"):
        return True
    prefer = str(request.headers.get("Prefer") or "").lower()
    return "respond-async" in prefer


def _start_heartbeat(db: Versions, handle: _RunHandle, interval: float, stop_event: threading.Event):
    if interval <= 0:
        return None

    def _beat():
        while not stop_event.wait(interval):
            try:
                if not db.touch(handle.pid, handle.sequence):
                    return
                if not handle.cancel_event.is_set():
                    intent = db.cancel_intent(handle.pid, handle.sequence)
                    if intent:
                        handle.set_cancel(intent)
            except (OSError, sqlite3.Error):
                continue

    thread = threading.Thread(
        target=_beat,
        name=f"m5-hb-{handle.pid[:8]}",
        daemon=True,
    )
    thread.start()
    return thread


def _mark_worker_failed(db: Versions, state: dict, exc: Exception, logger) -> None:
    """Fallback for unexpected worker exceptions outside Workflow.run; mark failed rather than blocked."""
    timestamp = now()
    reason = f"后台执行异常中断：{type(exc).__name__}"
    active_stage_id = None
    active_stage_name = None
    for stage_id, stage in (state.get("stages") or {}).items():
        if isinstance(stage, dict) and stage.get("status") == "running":
            if active_stage_id is None:
                active_stage_id = stage_id
                active_stage_name = stage.get("stage_name") or stage_id
            stage.update(
                status="failed",
                completed_at=timestamp,
                errors=[reason],
                validation_result={"passed": False, "detail": reason},
            )
    for call in state.get("calls") or []:
        if isinstance(call, dict) and call.get("status") == "running":
            call.update(status="failed", error=type(exc).__name__)
    state.pop("cancel_requested", None)
    state["status"] = "failed"
    state["problem"] = None
    state["interrupted"] = {
        "at": timestamp,
        "reason": reason,
        "stage_id": active_stage_id,
        "stage_name": active_stage_name,
    }
    try:
        db.save(state)
    except Exception:
        logger.warning("后台任务失败兜底落盘未成功 %s", state.get("id"), exc_info=True)


def _run_reserved(
    app,
    ext: dict,
    db: Versions,
    state: dict,
    payload: dict,
    base: dict | None,
    *,
    handle: _RunHandle,
    needs_slot: bool,
    test: bool,
    is_background: bool,
):
    stop_heartbeat = threading.Event()
    heartbeat_thread = None
    try:
        if needs_slot:
            heartbeat_thread = _start_heartbeat(
                db,
                handle,
                ext.get("heartbeat_interval", HEARTBEAT_INTERVAL),
                stop_heartbeat,
            )

        def _execute():
            result = service.advance_workflow(
                state,
                payload,
                base,
                model=GraphModel(ext["routing"]),
                extra_agents=ext["agents"],
                upstream=ext["upstream"],
                test=test,
                persist=db.save,
                cancel_event=handle.cancel_event,
                cancel_intent=handle.get_cancel_intent,
            )
            db.save(result)
            return result

        if is_background:
            with app.app_context():
                return _execute()
        return _execute()
    except Exception as exc:
        if is_background:
            app.logger.exception("M5 V2 后台任务执行异常 %s", handle.pid)
            _mark_worker_failed(db, state, exc, app.logger)
            return state
        raise
    finally:
        stop_heartbeat.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=1.0)
        with ext["active_lock"]:
            if ext["active_runs"].get(handle.pid) is handle:
                ext["active_runs"].pop(handle.pid, None)
        handle.done.set()
        if needs_slot:
            ext["slots"].release()


def _execute_action(payload, pid=None, *, background=False):
    ext = current_app.extensions["m5_graph"]
    db = versions()
    require(isinstance(payload, dict), "请求必须是 JSON 对象")
    require(isinstance(payload.get("action"), str), "缺少操作")
    action = payload["action"]
    old = db.get(pid) if pid else None
    if pid and not old:
        raise LookupError("计划不存在")
    if old and (type(payload.get("sequence")) is not int or payload["sequence"] != old["sequence"]):
        raise Conflict("版本已更新，请刷新后再操作")

    # Cooperative cancellation for an in-flight running workflow: record cancel intent
    # rather than failing with 409 or mutating the row to blocked.
    if action == "cancel" and old and old.get("status") == "running":
        check_action(old, payload, old)
        intent = {
            "actor": payload["actor"].strip(),
            "reason": payload["reason"].strip(),
            "at": now(),
        }
        with ext["active_lock"]:
            handle = ext["active_runs"].get(pid)
            if handle is not None and handle.sequence != old["sequence"]:
                handle = None
        if handle is not None:
            handle.set_cancel(intent)
            updated = db.request_cancel(pid, old["sequence"], intent)
            if updated is not None:
                return updated, 202
            latest = db.get(pid)
            if latest and latest.get("status") == "cancelled":
                return latest, 200
            if latest and latest.get("sequence") == old["sequence"]:
                old = latest
            else:
                raise Conflict("版本已更新，请刷新后再操作")
        elif not db.is_lease_expired(pid, old["sequence"]):
            updated = db.request_cancel(pid, old["sequence"], intent)
            if updated is not None:
                return updated, 202
            latest = db.get(pid)
            if latest and latest.get("status") == "cancelled":
                return latest, 200
            if latest and latest.get("sequence") == old["sequence"]:
                old = latest
            else:
                raise Conflict("版本已更新，请刷新后再操作")

    base = old
    if action == "rollback":
        require(type(payload.get("restore_sequence")) is int, "请选择要恢复的历史版本")
        base = db.get(pid, payload["restore_sequence"])

    # Validate action & build initial state before touching concurrency slots so
    # malformed requests receive 400 immediately rather than 409 when busy.
    state = initial(old, payload, base)
    needs_slot = action not in LOCAL_ACTIONS
    run_async = bool(background and needs_slot)
    if needs_slot and not ext["slots"].acquire(blocking=False):
        raise Conflict("生成服务忙，请稍后重试", code="service_busy")

    handle = _RunHandle(state["id"], state["sequence"])
    try:
        db.reserve(state)
    except Exception:
        if needs_slot:
            ext["slots"].release()
        raise

    with ext["active_lock"]:
        ext["active_runs"][handle.pid] = handle

    app = current_app._get_current_object()
    testing = current_app.testing
    if run_async:
        accepted_snapshot = copy.deepcopy(state)
        worker = threading.Thread(
            target=_run_reserved,
            args=(app, ext, db, state, copy.deepcopy(payload), copy.deepcopy(base)),
            kwargs=dict(
                handle=handle,
                needs_slot=needs_slot,
                test=testing,
                is_background=True,
            ),
            name=f"m5-run-{handle.pid[:8]}",
            daemon=True,
        )
        worker.start()
        return accepted_snapshot, 202

    result = _run_reserved(
        app,
        ext,
        db,
        state,
        payload,
        base,
        handle=handle,
        needs_slot=needs_slot,
        test=testing,
        is_background=False,
    )
    return result, 200


def run_action(payload, pid=None):
    state, _ = _execute_action(payload, pid, background=False)
    return state


def response_for(payload, pid=None, *, background=False):
    try:
        state, status_code = _execute_action(payload, pid, background=background)
    except Conflict as exc:
        body = {"error": str(exc)}
        if getattr(exc, "code", None):
            body["code"] = exc.code
        return jsonify(body), 409
    except LookupError as exc:
        return jsonify(error=str(exc)), 404
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400
    except (OSError, sqlite3.Error):
        return jsonify(error="版本存储不可用，请检查磁盘权限和可用空间，禁止继续发布"), 503
    if state.get("problem"):
        return jsonify({**state, "error": state["problem"]["detail"]}), 422
    if status_code != 200:
        return jsonify(state), status_code
    return jsonify(state)


@bp.post("")
def create():
    payload = {"action": "new", "input": request.get_json(silent=True)}
    if _truthy_arg("generate"):
        payload["generate"] = True
    return response_for(payload, background=_wants_async())


@bp.post("/<pid>")
def transition(pid):
    return response_for(request.get_json(silent=True), pid, background=_wants_async())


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
    prefix = f"task-plan/{plan['metadata'].get('plan_id') or source['project_id']}/"
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in source["files"].items():
            if prefix + name not in (
                prefix + "tasks.md",
                prefix + "orchestration.md",
                prefix + "TaskPlan.json",
            ):
                z.writestr(prefix + name, data)
        for name in ("tasks", "orchestration"):
            z.writestr(prefix + name + ".md", plan["documents"][name + "_md"])
        z.writestr(prefix + "TaskPlan.json", json.dumps(plan, ensure_ascii=False, indent=2))
    return body.getvalue()
