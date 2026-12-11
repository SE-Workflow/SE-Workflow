"""Connect Studio's approved specifications to the existing 序图 service."""
from __future__ import annotations

import atexit
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid4, uuid5

import requests
from flask import Blueprint, Response, current_app, redirect, render_template, request, url_for

from config import load_settings
from platform_a import checked_id, modules, store as requirement_store

from .source import approved_spec, design_bundle, is_approved_spec, saved_states, source_bp

ADDON_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ADDON_DIR.parents[1]
bp = Blueprint("decomposition", __name__, template_folder="templates", static_folder="static",
               static_url_path="/studio-addons/task-decomposition")
SOURCE_API = "/api/integrations/requirements"
PLANS_API = "/api/task-plans"
DEFAULT_API_URL = "http://127.0.0.1:8010"
DEMO_ID = "course-demo"
DEMO_DIR = ADDON_DIR / "fixtures" / "course-demo"
CONNECTION_NAME = "SE Workflow Studio"
SOURCE_CONFIG = {
    "name": CONNECTION_NAME,
    "projects_path": "/api/integration/projects",
    "versions_path": "/api/integration/projects/{project_id}/requirements/versions",
    "latest_path": "/api/integration/projects/{project_id}/requirements/latest-approved",
    "version_path": "/api/integration/projects/{project_id}/requirements/{version}",
    "field_map": {},
}
_connection_lock = Lock()
_backend_lock = Lock()
_preview_lock = Lock()
_backend_process = None


def _stop_backend() -> None:
    global _backend_process
    process, _backend_process = _backend_process, None
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


atexit.register(_stop_backend)


class TaskServiceError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def call(path, *, body=None, timeout=20, raw=False, method=None):
    base = os.getenv("TASK_DECOMPOSITION_API_URL", DEFAULT_API_URL).rstrip("/")
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.request(
                method or ("GET" if body is None else "POST"),
                base + path,
                json=body,
                timeout=(5, timeout),
                allow_redirects=False,
            )
    except requests.Timeout as exc:
        raise TaskServiceError("序图服务响应超时。可在当前页面重试，已保存的结果会按原请求编号取回。", 504) from exc
    except requests.RequestException as exc:
        raise TaskServiceError("无法连接任务分解后端，请检查 Studio 启动终端里的日志。", 503) from exc
    if 200 <= response.status_code < 300 and raw:
        return response.content
    try:
        data = response.json()
    except ValueError as exc:
        raise TaskServiceError("序图服务返回了无法读取的响应，请检查接口地址。") from exc
    if 200 <= response.status_code < 300:
        return data
    detail = data.get("detail") if isinstance(data, dict) else None
    status = response.status_code if 400 <= response.status_code < 600 else 502
    raise TaskServiceError(detail if isinstance(detail, str) else "序图服务未能完成请求。", status)


def studio_connection():
    settings = load_settings()
    source_url = os.getenv("STUDIO_REQUIREMENTS_SOURCE_URL", f"http://127.0.0.1:{settings.port}").rstrip("/")
    config = {**SOURCE_CONFIG, "base_url": source_url}
    with _connection_lock:
        for connection in call(SOURCE_API + "/connections"):
            if not connection["has_token"] and all(connection.get(key) == value for key, value in config.items()):
                return connection["id"]
        return call(SOURCE_API + "/connect", body=config)["id"]


def _backend_python() -> str:
    venv = PROJECT_ROOT / "backend/.venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    return str(venv) if venv.is_file() else sys.executable


def ensure_backend() -> None:
    """确保本机序图后端在运行；外部已配置 TASK_DECOMPOSITION_API_URL 时直接复用。"""
    global _backend_process
    if os.getenv("TASK_DECOMPOSITION_API_URL"):
        return
    try:
        call("/api/health", timeout=1)
        return
    except TaskServiceError as exc:
        if exc.status != 503:
            raise

    with _backend_lock:
        try:
            call("/api/health", timeout=1)
            return
        except TaskServiceError as exc:
            if exc.status != 503:
                raise
        main_file = PROJECT_ROOT / "backend/app/main.py"
        if not main_file.is_file():
            raise TaskServiceError(
                "未找到任务分解后端 backend/app/main.py，请检查项目文件。", 503
            )
        command = [
            _backend_python(),
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            str(PROJECT_ROOT / "backend"),
            "--host",
            "127.0.0.1",
            "--port",
            "8010",
        ]
        try:
            _backend_process = subprocess.Popen(command, cwd=PROJECT_ROOT)
        except OSError as exc:
            raise TaskServiceError(f"无法启动任务分解后端：{exc}", 503) from exc
        deadline = time.time() + 20
        while time.time() < deadline:
            if _backend_process.poll() is not None:
                raise TaskServiceError(
                    "任务分解后端启动失败，请查看主项目启动终端的日志。", 503
                )
            try:
                call("/api/health", timeout=1)
                return
            except TaskServiceError:
                time.sleep(0.35)
        raise TaskServiceError(
            "任务分解后端启动超时，请检查 backend 依赖是否安装。", 503
        )


@contextmanager
def local_backend():
    """兼容旧调用：确保后端存在，但不在请求结束时终止它。"""
    ensure_backend()
    yield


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
                    }
                )
    return specs


def _demo_available() -> bool:
    return all((DEMO_DIR / f"TaskPlan.{fmt}").is_file() for fmt in ("json", "md"))


def load_demo_plan() -> dict:
    """读取课程管理演示 TaskPlan（fixtures 本地文件，不依赖 backend 服务）。"""
    path = DEMO_DIR / "TaskPlan.json"
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise TaskServiceError("演示任务计划文件无法读取。", 500) from exc


def panel_context(*, selected=None, request_id=None, error=""):
    specs = spec_options()
    if selected is None:
        selected = f"{request.args.get('run', '')}:{request.args.get('version', '')}"
    plan_id = request.args.get("task_plan")
    demo_available = _demo_available()
    if not plan_id and not specs and demo_available:
        plan_id = DEMO_ID
    plan = None
    if plan_id:
        try:
            if plan_id == DEMO_ID and demo_available:
                plan = json.loads((DEMO_DIR / "TaskPlan.json").read_bytes())
            elif re.fullmatch(r"[0-9a-f]{32}", plan_id):
                ensure_backend()
                plan = call(PLANS_API + f"/{plan_id}")
            else:
                error = "没有找到该任务计划。"
        except TaskServiceError as exc:
            error = str(exc)
        except (ValueError, OSError):
            error = "演示任务计划文件无法读取。"
    return {"specs": specs, "selected": selected, "request_id": request_id or uuid4().hex,
            "error": error, "plan": plan, "plan_id": plan_id,
            "is_demo": plan_id == DEMO_ID, "demo_available": demo_available}


def panel_context_for_plan(plan: dict):
    """结果页的任务分解 Tab：读取随 plan 保存的 TaskPlan 快照。"""
    task_plan = plan.get("task_decomposition") if isinstance(plan, dict) else None
    meta = (plan or {}).get("meta") or {}
    design = ((task_plan or {}).get("source", {}).get("context") or {}).get("design_handoff")
    design_notice = None
    if design:
        try:
            state = requirement_store().load(checked_id(design["workflow_id"]))
            handoff = design_bundle(state, str(design["requirements_version"]), design["design_version"], allow_mock=True)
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
        "design": design, "design_notice": design_notice,
    }


def install(app, *, save_plan, get_plan):
    app.register_blueprint(bp)
    app.register_blueprint(source_bp)
    app.extensions["design_taskplan_preview"] = (save_plan, get_plan)
    return local_backend


@bp.get("/tools/decomposition")
def page():
    run_id, version = request.args.get("run", ""), request.args.get("version", "")
    design_version = request.args.get("design")
    try:
        state = requirement_store().load(checked_id(run_id))
        handoff = None
        if modules()["state_machine"].is_core(state):
            handoff = design_bundle(state, version, design_version, allow_mock=True)
            spec = state.specs[handoff.requirements_version - 1]
        else:
            spec = approved_spec(run_id, version)
    except (LookupError, ValueError) as exc:
        return render_template("message.html", title="暂时不能继续任务分解", message=str(exc),
                               settings=load_settings().public()), 409
    return render_template("task_generation.html", spec=spec, run_id=run_id, handoff=handoff,
                           request_id=uuid4().hex, settings=load_settings().public())


@bp.post("/tools/planner/decomposition")
def generate():
    selection = request.form.get("source", "")
    run_id, _, version = selection.partition(":")
    request_id = request.form.get("request_id", "")
    design_version = request.form.get("design_version") or None

    def render_error(message, status):
        return render_template("message.html", settings=load_settings().public(),
                               title="任务分解尚未完成", message=message), status

    if not (re.fullmatch(r"[1-9][0-9]*", version) and re.fullmatch(r"[0-9a-f]{32}", request_id)):
        return render_error("请选择一个已审批冻结的需求版本。", 400)

    try:
        state = requirement_store().load(checked_id(run_id))
        handoff = None
        if modules()["state_machine"].is_core(state):
            handoff = design_bundle(state, version, design_version, allow_mock=True)
        generation_id = uuid5(NAMESPACE_URL, f"studio/{request_id}/{run_id}/{version}/{handoff.design_digest if handoff else ''}").hex
        if handoff and state.mode == "mock":
            from engine.taskplan_bridge import plan_from_taskplan

            from .design_preview import mock_taskplan

            save, load = current_app.extensions["design_taskplan_preview"]
            with _preview_lock:
                if load(generation_id) is None:
                    preview = mock_taskplan(state.specs[handoff.requirements_version - 1], handoff, generation_id)
                    studio = plan_from_taskplan(preview)
                    studio["meta"]["engine_label"] = "Mock 设计交接 · HEFT 编排"
                    save(studio, generation_id)
            return redirect(url_for("result", plan_id=generation_id, _anchor="decompose"), code=303)
        approved_spec(run_id, version)
        ensure_backend()
        source = {"connection_id": studio_connection(), "project_id": run_id, "version": version}
        if handoff:
            source["design_version"] = handoff.design_version
        snapshot = call(SOURCE_API + "/sync", body=source)
        plan = call(PLANS_API + "/generate", body={
            "snapshot_id": snapshot["id"], "request_id": generation_id,
            "reason": (f"依据已审批需求 V{version} 与设计 V{handoff.design_version}" if handoff
                       else f"由 SE Workflow Studio 的已审批需求 V{version} 生成"),
        }, timeout=900)
    except (LookupError, ValueError) as exc:
        return render_error(str(exc), 409)
    except TaskServiceError as exc:
        return render_error(str(exc), exc.status)
    # 生成后立即把序图 TaskPlan 转成 Studio plan，进入工作流程图/编排。
    return redirect(url_for("taskplan_import", task_plan_id=plan["plan_id"]), code=303)


@bp.get("/tools/decomposition/<plan_id>")
def previous_result(plan_id):
    if plan_id == DEMO_ID:
        return redirect(url_for("planner_page", task_plan=plan_id, _anchor="task-decomposition"))
    return redirect(url_for("taskplan_import", task_plan_id=plan_id))


@bp.get("/tools/decomposition/<plan_id>/download/<fmt>")
@bp.get("/tools/planner/decomposition/<plan_id>/download/<fmt>")
def download(plan_id, fmt):
    _, load = current_app.extensions["design_taskplan_preview"]
    cached = load(plan_id)
    preview = cached.get("task_decomposition") if cached else None
    if preview and preview.get("source", {}).get("context", {}).get("design_handoff", {}).get("run_mode") == "mock":
        from backend.app.documents.markdown import render

        if fmt == "md":
            return Response(render(preview), mimetype="text/markdown")
        if fmt == "json":
            return Response(json.dumps(preview, ensure_ascii=False, indent=2), mimetype="application/json")
    if fmt not in {"json", "md"} or (plan_id != DEMO_ID and not re.fullmatch(r"[0-9a-f]{32}", plan_id)):
        return render_template("message.html", title="没有找到任务计划", message="请检查计划链接。"), 404
    try:
        if plan_id == DEMO_ID:
            data = (DEMO_DIR / f"TaskPlan.{fmt}").read_bytes()
        else:
            ensure_backend()
            endpoint = PLANS_API + f"/{plan_id}" + ("/documents/download" if fmt == "md" else "")
            revision = request.args.get("revision", type=int)
            if fmt == "md" and revision is not None:
                endpoint += f"?revision={revision}"
            data = call(endpoint, raw=True)
    except OSError:
        return render_template("message.html", title="没有找到演示文档", message="请检查计划文件。"), 404
    except TaskServiceError as exc:
        return render_template("message.html", title="无法读取任务计划", message=str(exc)), exc.status
    return Response(data, mimetype="text/markdown" if fmt == "md" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="TaskPlan.{fmt}"'})
