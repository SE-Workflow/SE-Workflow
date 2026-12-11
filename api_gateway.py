"""Unified external API: /api/v1.

- One base URL for all modules.
- Optional ``X-API-Key`` authentication (``API_ACCESS_KEY``).
- Uniform JSON envelope: ``{ok, data, error, request_id}``.
- Task decomposition backend is proxied; consumers never need port 8010.
- OpenAPI JSON and a lightweight docs page are included.
"""

from __future__ import annotations

import hmac
import json
import re
from uuid import uuid4

from flask import Blueprint, Response, current_app, g, jsonify, request

from config import load_settings
from engine.taskplan_bridge import plan_from_taskplan
from integrations.se_workflow_studio import (
    TaskServiceError,
    call as task_call,
    ensure_backend as ensure_task_backend,
)

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")
_REMEMBER = None
_PUBLIC = {
    "/api/v1",
    "/api/v1/health",
    "/api/v1/openapi.json",
    "/api/v1/docs",
}


def install_api_v1(app, remember) -> None:
    """Register unified API aliases, auth and docs on the Flask app."""
    global _REMEMBER
    _REMEMBER = remember
    app.register_blueprint(bp)

    aliases = [
        ("/api/v1/plans/analyze", "v1_plans_analyze", "api_analyze", ["POST"]),
        ("/api/v1/plans/<plan_id>", "v1_plan_get", "api_get_plan", ["GET"]),
        ("/api/v1/plans/<plan_id>", "v1_plan_save", "api_save_plan", ["PUT", "POST"]),
        ("/api/v1/plans/<plan_id>/orchestration", "v1_plan_orchestration", "api_plan_orchestration", ["GET"]),
        ("/api/v1/plans/<plan_id>/report", "v1_plan_report", "orchestration_report", ["GET"]),
        ("/api/v1/plans/<plan_id>/document", "v1_plan_document", "api_plan_document", ["GET"]),
        ("/api/v1/plans/<plan_id>/document", "v1_plan_document_save", "api_save_plan_document", ["PUT"]),
        ("/api/v1/plans/<plan_id>/document/regenerate", "v1_plan_document_regenerate", "api_regenerate_plan_document", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution", "v1_execution_state", "api_execution_state", ["GET"]),
        ("/api/v1/plans/<plan_id>/execution/start", "v1_execution_start", "api_execution_start", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/step", "v1_execution_step", "api_execution_step", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/stop", "v1_execution_stop", "api_execution_stop", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/decision", "v1_execution_decision", "api_execution_decision", ["POST"]),
        ("/api/v1/requirements/runs", "v1_requirements_runs", "requirements.runs", ["GET"]),
        ("/api/v1/requirements/runs", "v1_requirements_create", "requirements.create", ["POST"]),
        ("/api/v1/requirements/runs/<run_id>", "v1_requirements_read", "requirements.read", ["GET"]),
        ("/api/v1/requirements/runs/<run_id>/events", "v1_requirements_events", "requirements.events", ["GET"]),
        ("/api/v1/requirements/runs/<run_id>/respond", "v1_requirements_respond", "requirements.respond", ["POST"]),
        ("/api/v1/requirements/runs/<run_id>/resume", "v1_requirements_resume", "requirements.resume", ["POST"]),
        ("/api/v1/requirements/runs/<run_id>/spec.<fmt>", "v1_requirements_spec", "requirements.download", ["GET"]),
        ("/api/v1/requirements/runs/<run_id>/artifacts.zip", "v1_requirements_artifacts", "requirements.artifacts", ["GET"]),
        ("/api/v1/requirements/runs/<run_id>/artifacts", "v1_requirements_artifact_list", "requirements.artifact_list", ["GET"]),
        ("/api/v1/requirements/runs/<run_id>/artifacts/<kind>/<int:version>", "v1_requirements_artifact_read", "requirements.artifact_read", ["GET"]),
    ]
    for rule, name, endpoint, methods in aliases:
        view = app.view_functions.get(endpoint)
        if view is not None:
            app.add_url_rule(rule, name, view, methods=methods)

    app.before_request(_authenticate)
    app.after_request(_envelope)


def _authenticate():
    if not request.path.startswith("/api/v1"):
        return None
    g.api_request_id = request.headers.get("X-Request-ID") or uuid4().hex
    path = request.path.rstrip("/") or "/api/v1"
    if path in _PUBLIC or request.method == "OPTIONS":
        return None
    expected = load_settings().api_access_key
    if not expected:
        return None
    supplied = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(supplied, expected):
        return jsonify({"error": "无效或缺失的 X-API-Key"}), 401
    return None


def _envelope(response):
    if not request.path.startswith("/api/v1"):
        return response
    response.headers["X-Request-ID"] = getattr(g, "api_request_id", "")
    path = request.path.rstrip("/") or "/api/v1"
    if path in {"/api/v1/openapi.json", "/api/v1/docs"}:
        return response
    if response.mimetype != "application/json" or response.status_code == 204:
        return response
    data = response.get_json(silent=True)
    if data is None:
        return response
    ok = response.status_code < 400
    if ok:
        body = {"ok": True, "data": data, "request_id": getattr(g, "api_request_id", "")}
    else:
        error = data.get("error") if isinstance(data, dict) else "请求失败"
        body = {
            "ok": False,
            "error": error or "请求失败",
            "data": data,
            "request_id": getattr(g, "api_request_id", ""),
        }
    response.set_data(json.dumps(body, ensure_ascii=False))
    response.mimetype = "application/json"
    return response


@bp.get("")
def catalog():
    endpoints = []
    for rule in current_app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1"):
            continue
        endpoints.append(
            {
                "path": rule.rule,
                "methods": sorted(rule.methods - {"HEAD", "OPTIONS"}),
                "endpoint": rule.endpoint,
            }
        )
    return jsonify(
        {
            "name": "SE Workflow Studio API",
            "version": "v1",
            "base_url": f"{request.url_root.rstrip('/')}/api/v1",
            "docs": f"{request.url_root.rstrip('/')}/api/v1/docs",
            "openapi": f"{request.url_root.rstrip('/')}/api/v1/openapi.json",
            "auth": "X-API-Key" if load_settings().api_access_key else "none (local)",
            "endpoints": sorted(endpoints, key=lambda item: (item["path"], item["methods"])),
        }
    )


@bp.get("/health")
def health():
    settings = load_settings()
    return jsonify(
        {
            "status": "ok",
            "version": "2.0.0",
            "mode": settings.mode,
            "model": settings.model,
            "execution_backend": settings.execution_backend,
        }
    )


@bp.get("/openapi.json")
def openapi():
    paths: dict[str, dict] = {}
    for rule in current_app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1"):
            continue
        path = rule.rule[len("/api/v1") :] or "/"
        path = re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", path)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            paths.setdefault(path, {})[method.lower()] = {
                "summary": f"{method} {path}",
                "operationId": f"{method.lower()}_{rule.endpoint.replace('.', '_').replace('<', '').replace('>', '')}",
                "responses": {
                    "200": {"description": "成功"},
                    "401": {"description": "缺少或错误的 X-API-Key"},
                },
            }
    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "SE Workflow Studio API",
            "version": "1.0.0",
            "description": "统一入口：需求分析、任务分解、任务计划、编排文档、任务执行、测试后端代理。",
        },
        "servers": [{"url": "/api/v1"}],
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"}
            }
        },
        "security": [{"ApiKeyAuth": []}],
        "paths": paths,
    }
    return jsonify(spec)


@bp.get("/docs")
def docs():
    return Response(
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>SE Workflow Studio API</title>
<style>body{font:14px/1.7 system-ui,sans-serif;max-width:1000px;margin:40px auto;padding:0 20px;color:#1e293b}
code{background:#f1f0ff;padding:2px 6px;border-radius:5px;color:#4f46e5}h1{margin-bottom:4px}
li{margin:5px 0}.muted{color:#64748b}.box{background:#faf9ff;border:1px solid #e6e2ff;border-radius:10px;padding:16px;margin:18px 0}</style>
<h1>SE Workflow Studio API</h1>
<p class="muted">统一入口：<code>/api/v1</code></p>
<div class="box">
<p><b>鉴权</b>：如果配置了 <code>API_ACCESS_KEY</code>，每个请求加请求头 <code>X-API-Key: 你的Key</code>。</p>
<p><b>统一响应</b>：<code>{"ok": true, "data": ..., "request_id": "..."}</code>；失败时 <code>ok=false</code>。</p>
<p><b>OpenAPI</b>：<a href="/api/v1/openapi.json">/api/v1/openapi.json</a></p>
</div>
<h2>接口列表</h2><ul id="list"><li>加载中…</li></ul>
<script>
fetch('/api/v1/openapi.json').then(r=>r.json()).then(spec=>{
  const list=document.getElementById('list'); list.innerHTML='';
  Object.entries(spec.paths).sort().forEach(([path,methods])=>{
    Object.entries(methods).forEach(([method,info])=>{
      const li=document.createElement('li');
      li.innerHTML='<code>'+method.toUpperCase()+' '+path+'</code> <span class="muted">'+info.summary+'</span>';
      list.appendChild(li);
    });
  });
}).catch(()=>{document.getElementById('list').textContent='文档加载失败';});
</script></html>""",
        mimetype="text/html",
    )


def _backend_error(exc: TaskServiceError):
    return jsonify({"error": exc.message, "hint": "检查任务分解后端是否启动。"}), exc.status


@bp.get("/task-plans/health")
def task_plans_health():
    try:
        ensure_task_backend()
        return jsonify(task_call("/api/health", timeout=10))
    except TaskServiceError as exc:
        return _backend_error(exc)


@bp.post("/task-plans/import")
def task_plans_import():
    payload = request.get_json(silent=True) or {}
    task_plan_id = str(payload.get("task_plan_id") or "")
    if not re.fullmatch(r"[0-9a-f]{32}", task_plan_id):
        return jsonify({"error": "task_plan_id 必须是 32 位十六进制"}), 400
    try:
        ensure_task_backend()
        task_plan = task_call(f"/api/task-plans/{task_plan_id}")
        plan = plan_from_taskplan(task_plan)
        plan_id = _REMEMBER(plan) if _REMEMBER else None
    except TaskServiceError as exc:
        return _backend_error(exc)
    except (ValueError, KeyError) as exc:
        return jsonify({"error": f"TaskPlan 无法转换：{exc}"}), 400
    return jsonify(
        {
            "task_plan_id": task_plan_id,
            "plan_id": plan_id,
            "stats": plan["stats"],
            "task_decomposition": True,
        }
    )


@bp.route("/task-plans", methods=["GET"])
def task_plans_catalog():
    return _proxy_task("", "GET")


@bp.route("/task-plans/<path:subpath>", methods=["GET", "POST", "PUT"])
def task_plans_proxy(subpath: str):
    if subpath.endswith("documents/download"):
        return _proxy_task(subpath, request.method, raw=True)
    return _proxy_task(subpath, request.method)


def _proxy_task(subpath: str, method: str, *, raw: bool = False):
    try:
        ensure_task_backend()
    except TaskServiceError as exc:
        return _backend_error(exc)
    query = request.query_string.decode("utf-8")
    path = "/api/task-plans" + (f"/{subpath}" if subpath else "")
    if query:
        path += "?" + query
    body = request.get_json(silent=True) if method in {"POST", "PUT"} else None
    try:
        data = task_call(path, body=body, timeout=900, raw=raw, method=method)
    except TaskServiceError as exc:
        return _backend_error(exc)
    if raw:
        mimetype = "text/markdown" if "download" in subpath else "application/octet-stream"
        return Response(data, mimetype=mimetype)
    return jsonify(data)


@bp.route("/requirements-source/<path:subpath>", methods=["GET", "POST"])
def requirements_source(subpath: str):
    try:
        ensure_task_backend()
    except TaskServiceError as exc:
        return _backend_error(exc)
    query = request.query_string.decode("utf-8")
    path = f"/api/integrations/requirements/{subpath}" + (f"?{query}" if query else "")
    body = request.get_json(silent=True) if request.method == "POST" else None
    try:
        return jsonify(task_call(path, body=body, timeout=60, method=request.method))
    except TaskServiceError as exc:
        return _backend_error(exc)
