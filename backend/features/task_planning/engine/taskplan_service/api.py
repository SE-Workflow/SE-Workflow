"""Standalone M5 V2 API server.

This is a real service, not a Flask blueprint mounted in the Studio process:

    python backend/features/task_planning/engine/api_server.py
    # or, after ``pip install -e ".[api]"``
    spec2plan-api

It exposes only the formal M5 V2 workflow API (``/api/v1/task-plans/workflows``),
independent version storage, provider configuration and purpose routing. V1
offline generation endpoints and legacy TaskPlan CRUD endpoints have been
removed. It does not import ``app.py``, ``engine`` or any Studio-specific
storage.

Security defaults:
- bind to 127.0.0.1;
- remote requests require ``X-API-Key`` when ``TASKPLAN_API_KEY`` is set;
- with no key, only loopback clients are accepted;
- request bodies are capped at 8 MiB and generation concurrency is bounded.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from flask import Blueprint, Flask, Response, current_app, g, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.routing import BaseConverter

from spec2plan.plugins.model_review.client import LLMError, chat_completion
from spec2plan.plugins.model_review.settings import (
    MODEL_PRESETS,
    ModelSettingsError,
    ModelSettingsStore,
)

from . import service, graph_api
from .model_routing import ModelRoutingError, ModelRoutingStore

LOGGER = logging.getLogger("taskplan.api")
API_PREFIX = "/api/v1"
BODY_LIMIT = 8 * 1024 * 1024
TASKPLAN_SCHEMA_VERSION = "2.0.0"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
PUBLIC_PATHS = {
    API_PREFIX,
    f"{API_PREFIX}/health",
    f"{API_PREFIX}/task-plans/health",
    f"{API_PREFIX}/openapi.json",
    f"{API_PREFIX}/docs",
    f"{API_PREFIX}/task-plans/schema",
    f"{API_PREFIX}/model-presets",
}

bp = Blueprint("taskplan_api_v1", __name__, url_prefix=API_PREFIX)


class _V2PlanIdConverter(BaseConverter):
    """只匹配 M5 V2 计划号（p + 32 位十六进制），避免把已下线的旧路由名误判成 405。"""

    regex = r"p[0-9a-f]{32}"


# ---------------------------------------------------------------------------
# app context helpers
# ---------------------------------------------------------------------------
def _state() -> dict[str, Any]:
    return current_app.extensions["taskplan_api"]


def _settings() -> ModelSettingsStore:
    return _state()["settings"]


def _routing() -> ModelRoutingStore:
    return _state()["routing"]


def _api_key() -> str:
    return str(current_app.config.get("TASKPLAN_API_KEY") or "")


def _is_loopback() -> bool:
    """判断浏览器直连地址，不把本机反向代理误判为终端用户。"""
    remote = str(request.remote_addr or "")
    if remote not in LOOPBACK:
        return False
    forwarded_for = request.headers.get("X-Forwarded-For", "")
    forwarded_real = request.headers.get("X-Real-IP", "")
    client = ""
    if forwarded_for:
        client = forwarded_for.split(",")[0].strip()
    elif forwarded_real:
        client = forwarded_real.strip()
    if not client:
        return True
    if str(current_app.config.get("TASKPLAN_TRUST_PROXY") or "").strip() not in {
        "1",
        "true",
        "True",
        "yes",
    }:
        return False
    trusted = current_app.config.get("TASKPLAN_TRUSTED_PROXIES") or ""
    trusted_set = {item.strip() for item in str(trusted).split(",") if item.strip()}
    if trusted_set and remote not in trusted_set:
        return False
    return client in LOOPBACK


def _error(status: int, code: str, message: str):
    response = jsonify({"error": message, "code": code})
    response.status_code = status
    return response


def _payload() -> dict[str, Any]:
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("请求体必须是 JSON 对象。")
    return value


def _text(value: Any, field: str, *, maximum: int, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是字符串。")
    if len(value) > maximum:
        raise ValueError(f"{field} 超过 {maximum} 字符。")
    result = value.strip()
    if required and not result:
        raise ValueError(f"{field} 不能为空。")
    return result


def _data_dir() -> Path:
    configured = str(os.environ.get("TASKPLAN_DATA_DIR") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".spec2plan" / "taskplans"


# ---------------------------------------------------------------------------
# auth / envelope / logging
# ---------------------------------------------------------------------------
def _authenticate():
    if not request.path.startswith(API_PREFIX):
        return None
    g.api_started = time.monotonic()
    g.api_request_id = request.headers.get("X-Request-ID") or uuid4().hex
    path = request.path.rstrip("/") or API_PREFIX
    if request.method == "OPTIONS":
        return None
    expected = _api_key()
    if path in PUBLIC_PATHS:
        return None
    if not expected:
        if _is_loopback() or current_app.testing:
            return None
        return _error(401, "auth_required", "非本机请求必须配置 TASKPLAN_API_KEY 并携带 X-API-Key。")
    supplied = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(supplied, expected):
        return _error(401, "invalid_api_key", "无效或缺失的 X-API-Key。")
    return None


def _body_limit():
    if not request.path.startswith(API_PREFIX) or request.method == "OPTIONS":
        return None
    if request.content_length is not None and request.content_length > BODY_LIMIT:
        return _error(413, "body_too_large", f"请求体过大（上限 {BODY_LIMIT} 字节）。")
    return None


def _envelope(response):
    if not request.path.startswith(API_PREFIX):
        return response
    response.headers["X-Request-ID"] = getattr(g, "api_request_id", "")
    path = request.path.rstrip("/") or API_PREFIX
    if path in {f"{API_PREFIX}/openapi.json", f"{API_PREFIX}/docs", f"{API_PREFIX}/task-plans/schema"}:
        return response
    if path.endswith("/documents/json"):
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
            "code": data.get("code") if isinstance(data, dict) else "",
            "data": data,
            "request_id": getattr(g, "api_request_id", ""),
        }
    response.set_data(json.dumps(body, ensure_ascii=False))
    response.mimetype = "application/json"
    return response


def _log_request(response):
    if not request.path.startswith(API_PREFIX):
        return response
    started = getattr(g, "api_started", None)
    elapsed = (time.monotonic() - started) * 1000 if started else -1.0
    LOGGER.info(
        "taskplan.api.request method=%s path=%s status=%d request_id=%s elapsed_ms=%.1f",
        request.method,
        request.path,
        int(response.status_code),
        getattr(g, "api_request_id", ""),
        elapsed,
    )
    return response


# ---------------------------------------------------------------------------
# catalog / health / docs
# ---------------------------------------------------------------------------
@bp.get("")
def catalog():
    endpoints = []
    for rule in current_app.url_map.iter_rules():
        if not rule.rule.startswith(API_PREFIX):
            continue
        endpoints.append(
            {
                "path": rule.rule,
                "methods": sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}),
                "endpoint": rule.endpoint,
            }
        )
    return jsonify(
        {
            "name": "Spec2Plan M5 V2 API",
            "version": "v2",
            "base_url": f"{request.url_root.rstrip('/')}{API_PREFIX}",
            "docs": f"{request.url_root.rstrip('/')}{API_PREFIX}/docs",
            "openapi": f"{request.url_root.rstrip('/')}{API_PREFIX}/openapi.json",
            "auth": "X-API-Key" if _api_key() else "none (loopback only)",
            "workflow_api": f"{API_PREFIX}/task-plans/workflows",
            "endpoints": sorted(endpoints, key=lambda item: (item["path"], item["methods"])),
        }
    )


@bp.get("/health")
@bp.get("/task-plans/health")
def health():
    m5_available = False
    model_view: dict[str, Any] = {}
    routing_view: dict[str, Any] = {}
    settings_error = ""
    try:
        m5_available = bool(service.available())
        model_view = _settings().view()
        routing_view = _routing().view()
    except Exception as exc:  # health must still return process state
        settings_error = str(exc)[:300]
    return jsonify(
        {
            "status": "ok" if m5_available else "degraded",
            "version": "2.0.0",
            "engine": "spec2plan-m5-v2",
            "m5_available": m5_available,
            "taskplan_schema_version": TASKPLAN_SCHEMA_VERSION,
            "workflow_schema_version": TASKPLAN_SCHEMA_VERSION,
            "auth": "X-API-Key" if _api_key() else "loopback-only",
            "model_providers": len(model_view.get("providers") or []),
            "active_provider": model_view.get("active_provider"),
            "routing_revision": routing_view.get("revision"),
            "settings_error": settings_error,
            "concurrency_limit": _state()["concurrency_limit"],
        }
    )


@bp.get("/openapi.json")
def openapi():
    paths: dict[str, dict] = {}
    for rule in current_app.url_map.iter_rules():
        if not rule.rule.startswith(API_PREFIX):
            continue
        path = rule.rule[len(API_PREFIX) :] or "/"
        path = re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", path)
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
            paths.setdefault(path, {})[method.lower()] = {
                "summary": f"{method} {path}",
                "operationId": f"{method.lower()}_{rule.endpoint.replace('.', '_').replace('<', '').replace('>', '')}",
                "responses": {
                    "200": {"description": "成功"},
                    "202": {"description": "异步任务或取消意图已受理"},
                    "400": {"description": "请求或契约无效"},
                    "401": {"description": "缺少或错误的 X-API-Key"},
                    "409": {"description": "revision 冲突或计划已存在"},
                    "422": {"description": "门禁未通过或需要人工确认"},
                    "502": {"description": "模型服务调用失败"},
                },
            }
    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "Spec2Plan M5 V2 API",
            "version": "2.0.0",
            "description": "M5 V2 正式任务图工作流 API：任务分解、独立审查、确认排期与冻结发布。",
        },
        "servers": [{"url": API_PREFIX}],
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
<title>Spec2Plan M5 V2 API</title>
<style>body{font:14px/1.7 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#1e293b}
code{background:#f1f0ff;padding:2px 6px;border-radius:5px;color:#4f46e5}h1{margin-bottom:4px}
li{margin:5px 0}.muted{color:#64748b}.box{background:#faf9ff;border:1px solid #e6e2ff;border-radius:10px;padding:16px;margin:18px 0}</style>
<h1>Spec2Plan M5 V2 API</h1>
<p class="muted">独立任务分解与编排服务：<code>/api/v1</code> · 工作流入口 <code>/api/v1/task-plans/workflows</code></p>
<div class="box">
<p><b>鉴权</b>：配置 <code>TASKPLAN_API_KEY</code> 后，每个请求加 <code>X-API-Key</code>。未配置时只接受本机请求。</p>
<p><b>统一响应</b>：<code>{"ok": true, "data": ..., "request_id": "..."}</code>；工作流 ZIP 下载为原始文件。</p>
<p><b>唯一入口</b>：M5 V2 工作流；V1 离线生成和旧 TaskPlan CRUD 接口已移除。</p>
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


@bp.get("/model-presets")
def model_presets():
    return jsonify({"presets": MODEL_PRESETS})


@bp.get("/task-plans/schema")
def task_plan_schema():
    return jsonify(graph_api.schema())


# ---------------------------------------------------------------------------
# provider / routing configuration
# ---------------------------------------------------------------------------
@bp.get("/model-providers")
def model_providers():
    return jsonify(_settings().view())


@bp.put("/model-providers")
def save_model_providers():
    payload = _payload()
    return jsonify(_settings().save(payload))


@bp.post("/model-providers/test")
def test_model_provider():
    payload = _payload()
    result = _settings().test_connection(payload)
    return jsonify(result)


@bp.get("/model-routing")
def model_routing():
    return jsonify(_routing().view())


@bp.put("/model-routing")
def save_model_routing():
    payload = _payload()
    return jsonify(_routing().save(payload))


@bp.post("/model-routing/test")
def test_model_routing():
    payload = _payload()
    purpose = _text(
        payload.get("purpose") or "task_graph_generation",
        "purpose",
        maximum=64,
        required=True,
    )
    provider = _routing().resolve(
        purpose,
        _text(payload.get("provider_id"), "provider_id", maximum=64) or None,
    )
    response = chat_completion(
        provider,
        [{"role": "user", "content": "Reply with exactly OK. Do not explain."}],
        max_tokens=16,
        temperature=0,
        json_mode=False,
        timeout_seconds=30,
    )
    return jsonify(
        {
            "ok": True,
            "purpose": purpose,
            "provider_id": provider.get("id"),
            "model": response.get("model") or provider.get("model"),
            "latency_ms": response.get("latency_ms"),
            "usage": response.get("usage") or {},
        }
    )


# ---------------------------------------------------------------------------
# task plan catalog (M5 V2 workflows only)
# ---------------------------------------------------------------------------
@bp.get("/task-plans")
def task_plan_catalog():
    return jsonify(
        [
            {
                "plan_id": row["id"],
                "task_plan_id": row["id"],
                "status": row["status"],
                "title": row["title"],
                "frozen": row["status"] in ("published", "test_approved"),
                "schema_version": TASKPLAN_SCHEMA_VERSION,
            }
            for row in graph_api.versions().recent()
        ]
    )


@bp.get("/task-plans/<v2plan:plan_id>")
def task_plan_read(plan_id: str):
    plan = graph_api.read_plan(plan_id)
    if not plan:
        return _error(404, "plan_not_found", "该任务计划不存在或已下线。")
    return jsonify(plan)


@bp.get("/task-plans/<v2plan:plan_id>/documents/<fmt>")
def task_plan_document(plan_id: str, fmt: str):
    if fmt not in {"json", "md"}:
        return _error(400, "invalid_format", "格式只支持 json / md。")
    state = graph_api.snapshot(plan_id)
    task_plan = (state or {}).get("plan")
    if not task_plan:
        return _error(404, "document_not_found", "该任务计划不存在或尚未生成文档。")
    documents = task_plan.get("documents") or {}
    if fmt == "json":
        data = json.dumps(task_plan, ensure_ascii=False, indent=2)
        mimetype = "application/json"
        filename = "TaskPlan.json"
    else:
        doc = request.args.get("doc", "tasks")
        key = "orchestration_md" if doc == "orchestration" else "tasks_md"
        data = documents.get(key) or ""
        mimetype = "text/markdown; charset=utf-8"
        filename = "Orchestration.md" if doc == "orchestration" else "Tasks.md"
    if not data:
        return _error(404, "document_not_found", "该计划尚未生成文档。")
    return Response(
        data,
        mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# error handlers
# ---------------------------------------------------------------------------
@bp.errorhandler(ModelSettingsError)
def _settings_error(exc: ModelSettingsError):
    return _error(exc.status, exc.code, exc.message)


@bp.errorhandler(ModelRoutingError)
def _routing_error(exc: ModelRoutingError):
    return _error(exc.status, exc.code, exc.message)


@bp.errorhandler(LLMError)
def _llm_error(exc: LLMError):
    return _error(502, exc.code, exc.message)


@bp.errorhandler(ValueError)
def _value_error(exc: ValueError):
    return _error(400, "invalid_request", str(exc)[:500])


@bp.errorhandler(HTTPException)
def _http_error(exc: HTTPException):
    return _error(
        int(exc.code or 400),
        str(exc.name or "http_error").lower().replace(" ", "_"),
        str(exc.description or exc.name),
    )


@bp.errorhandler(Exception)
def _unexpected_error(exc: Exception):
    LOGGER.exception("taskplan.api.unhandled")
    return _error(500, "internal_error", "服务器内部错误。")


# ---------------------------------------------------------------------------
# app factory / entry point
# ---------------------------------------------------------------------------
def create_app(
    *,
    settings_dir: str | os.PathLike[str] | None = None,
    data_dir: str | os.PathLike[str] | None = None,
    api_key: str | None = None,
    testing: bool = False,
    concurrency_limit: int | None = None,
) -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False  # type: ignore[attr-defined]
    app.config["MAX_CONTENT_LENGTH"] = BODY_LIMIT
    app.config["JSON_SORT_KEYS"] = False
    app.config["TESTING"] = testing
    app.config["TASKPLAN_API_KEY"] = (
        str(api_key)
        if api_key is not None
        else str(os.environ.get("TASKPLAN_API_KEY") or os.environ.get("API_ACCESS_KEY") or "")
    )
    app.config["TASKPLAN_TRUST_PROXY"] = str(
        os.environ.get("TASKPLAN_TRUST_PROXY") or ""
    )
    app.config["TASKPLAN_TRUSTED_PROXIES"] = str(
        os.environ.get("TASKPLAN_TRUSTED_PROXIES") or ""
    )
    limit = concurrency_limit
    if limit is None:
        raw_limit = (
            os.environ.get("M5_CONCURRENCY")
            or os.environ.get("TASKPLAN_MAX_CONCURRENT")
            or "2"
        )
        limit = int(raw_limit or 2)
    limit = max(1, min(int(limit), 16))
    settings = ModelSettingsStore(Path(settings_dir) if settings_dir is not None else None)
    directory = Path(data_dir) if data_dir is not None else _data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    app.extensions["taskplan_api"] = {
        "settings": settings,
        "routing": ModelRoutingStore(settings),
        "data_dir": directory,
        "generation_slots": threading.BoundedSemaphore(limit),
        "concurrency_limit": limit,
    }
    app.url_map.converters["v2plan"] = _V2PlanIdConverter
    app.register_blueprint(bp)
    ext = app.extensions["taskplan_api"]
    graph_api.install(
        app,
        lambda: ext["data_dir"],
        routing=ext["routing"],
        slots=ext["generation_slots"],
    )
    app.before_request(_authenticate)
    app.before_request(_body_limit)
    app.after_request(_envelope)
    app.after_request(_log_request)
    return app


def main(argv: list[str] | None = None) -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # optional convenience; all settings also work via env
        load_dotenv = None
    if load_dotenv is not None:
        for candidate in (
            Path.cwd() / ".env",
            Path(__file__).resolve().parents[1] / ".env",
        ):
            if candidate.is_file():
                load_dotenv(candidate)
    parser = argparse.ArgumentParser(description="Spec2Plan independent M5 V2 API")
    parser.add_argument("--host", default=os.environ.get("TASKPLAN_API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TASKPLAN_API_PORT", "8020") or 8020))
    parser.add_argument("--data-dir", default=os.environ.get("TASKPLAN_DATA_DIR") or None)
    parser.add_argument("--settings-dir", default=os.environ.get("SPEC2PLAN_SETTINGS_DIR") or None)
    parser.add_argument("--api-key", default=os.environ.get("TASKPLAN_API_KEY") or None)
    parser.add_argument(
        "--max-concurrent",
        type=int,
        default=int(
            os.environ.get("M5_CONCURRENCY")
            or os.environ.get("TASKPLAN_MAX_CONCURRENT")
            or "2"
        ),
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=str(os.environ.get("LOG_LEVEL") or "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = create_app(
        settings_dir=args.settings_dir,
        data_dir=args.data_dir,
        api_key=args.api_key,
        concurrency_limit=args.max_concurrent,
    )
    LOGGER.info("Spec2Plan M5 V2 API listening on http://%s:%s%s", args.host, args.port, API_PREFIX)
    app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":  # pragma: no cover
    main()