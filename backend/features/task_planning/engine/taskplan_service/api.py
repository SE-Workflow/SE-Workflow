"""Standalone M5 API server.

This is a real service, not a Flask blueprint mounted in the Studio process:

    python 05taskplan_project/api_server.py
    # or, after ``pip install -e ".[api]"``
    spec2plan-api

It exposes the formal OpenSpec workflow, independent version storage,
provider configuration, purpose routing and V1 compatibility endpoints. It
does not import ``app.py``, ``engine`` or any Studio-specific storage.

Security defaults:
- bind to 127.0.0.1;
- remote requests require ``X-API-Key`` when ``TASKPLAN_API_KEY`` is set;
- with no key, only loopback clients are accepted;
- request bodies are capped at 8 MiB and generation concurrency is bounded.
"""

from __future__ import annotations

import argparse
import copy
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

from spec2plan.plugins.model_review.client import LLMError, chat_completion
from spec2plan.plugins.model_review.settings import (
    MODEL_PRESETS,
    ModelSettingsError,
    ModelSettingsStore,
)
from spec2plan.pipeline import GenerationOptions

from . import service, graph_api
from .api_store import TaskPlanStore, TaskPlanStoreError
from .model_advisory import plan_review, spec_insights
from .model_routing import ModelRoutingError, ModelRoutingStore
from .taskplan_schema import (
    GENERATOR_NAME,
    GENERATOR_VERSION,
    TASKPLAN_JSON_SCHEMA,
    TASKPLAN_SCHEMA_VERSION,
    freeze_taskplan,
    validate_taskplan,
)
from .taskplan import approval_history, approve_taskplan, audit_imported_taskplan

LOGGER = logging.getLogger("taskplan.api")
API_PREFIX = "/api/v1"
BODY_LIMIT = 8 * 1024 * 1024
MAX_SPEC_CHARS = 2_000_000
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


class GenerationBusyError(RuntimeError):
    """Raised when every generation slot is occupied."""

bp = Blueprint("taskplan_api_v1", __name__, url_prefix=API_PREFIX)


# ---------------------------------------------------------------------------
# app context helpers
# ---------------------------------------------------------------------------
def _state() -> dict[str, Any]:
    return current_app.extensions["taskplan_api"]


def _store() -> TaskPlanStore:
    return _state()["store"]


def _settings() -> ModelSettingsStore:
    return _state()["settings"]


def _routing() -> ModelRoutingStore:
    return _state()["routing"]


def _api_key() -> str:
    return str(current_app.config.get("TASKPLAN_API_KEY") or "")


def _is_loopback() -> bool:
    """判断浏览器直连地址，不把本机反向代理误判为终端用户。

    默认只信任 ``request.remote_addr``。若部署在 nginx/网关后，必须显式
    设置 ``TASKPLAN_TRUST_PROXY=1``；可选 ``TASKPLAN_TRUSTED_PROXIES``
    限定代理地址。收到 X-Forwarded-For 时按最左客户端地址判断，避免
    代理把远程请求伪装成本机请求。
    """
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
        # 未显式声明代理时，X-Forwarded-For 可能来自恶意客户端，不能放行。
        return False
    trusted = current_app.config.get("TASKPLAN_TRUSTED_PROXIES") or ""
    trusted_set = {
        item.strip()
        for item in str(trusted).split(",")
        if item.strip()
    }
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


def _int(value: Any, field: str, *, default: int = 0, minimum: int = 0, maximum: int = 10000) -> int:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        raise ValueError(f"{field} 必须是整数。")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是整数。") from exc
    if not minimum <= result <= maximum:
        raise ValueError(f"{field} 必须在 {minimum}-{maximum} 之间。")
    return result


def _expected_revision(payload: dict[str, Any] | None = None) -> int | None:
    header = str(request.headers.get("If-Match") or "").strip().strip('"')
    if header:
        try:
            return int(header)
        except ValueError:
            return -1
    payload = payload or {}
    value = payload.get("revision")
    if value is None and isinstance(payload.get("meta"), dict):
        value = payload["meta"].get("revision")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _same_spec(left: str, right: str) -> bool:
    return re.sub(r"\s+", " ", str(left or "")).strip() == re.sub(
        r"\s+", " ", str(right or "")
    ).strip()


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
    if response.headers.get("X-Taskplan-Raw") == "1":
        response.headers.pop("X-Taskplan-Raw", None)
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
# payload / generation helpers
# ---------------------------------------------------------------------------
def _generation_options(payload: dict[str, Any], *, project_name: str) -> GenerationOptions:
    acceptance_contract = payload.get("acceptance_contract") or payload.get(
        "acceptance_map"
    )
    verification_plan = payload.get("verification_plan") or payload.get("verification")
    scope_map = payload.get("scope_map") or payload.get("scope")
    for field, value in (
        ("acceptance_contract", acceptance_contract),
        ("verification_plan", verification_plan),
        ("scope_map", scope_map),
    ):
        if value is not None and not isinstance(value, dict):
            raise ValueError(f"{field} 必须是 JSON 对象。")
    max_tasks = _int(payload.get("max_tasks"), "max_tasks", default=120, maximum=500)
    return GenerationOptions(
        project=project_name,
        owner=_text(payload.get("owner"), "owner", maximum=120),
        approver=_text(payload.get("approver"), "approver", maximum=120),
        granularity=_text(payload.get("granularity") or "medium", "granularity", maximum=32),
        max_tasks=max_tasks,
        acceptance_contract=acceptance_contract,
        acceptance_contract_label="API acceptance_contract" if acceptance_contract else "",
        verification_plan=verification_plan,
        verification_plan_label="API verification_plan" if verification_plan else "",
        scope_map=scope_map,
    )


def _acquire_generation_slot() -> None:
    slots: threading.BoundedSemaphore = _state()["generation_slots"]
    if not slots.acquire(blocking=False):
        raise GenerationBusyError("generation_busy")


def _release_generation_slot() -> None:
    slots: threading.BoundedSemaphore = _state()["generation_slots"]
    slots.release()


def _generate_from_spec(payload: dict[str, Any], *, spec_text: str, project_name: str, source_name: str):
    if len(spec_text) > MAX_SPEC_CHARS:
        raise ValueError(f"spec_text 过长（上限 {MAX_SPEC_CHARS} 字符）。")
    _acquire_generation_slot()
    try:
        return service.generate_from_spec(
            spec_text,
            project_name=project_name,
            source_name=source_name,
            plan_id=payload.get("plan_id"),
            options=_generation_options(payload, project_name=project_name),
        )
    finally:
        _release_generation_slot()


def _generate_from_handoff(payload: dict[str, Any], *, project_name: str):
    outer = payload.get("handoff")
    if isinstance(outer, dict) and isinstance(outer.get("handoff"), dict):
        handoff = outer["handoff"]
        spec = outer.get("spec") or payload.get("spec")
    else:
        handoff = outer
        spec = payload.get("spec")
    if handoff is not None and not isinstance(handoff, dict):
        raise ValueError("handoff 必须是 JSON 对象或 null。")
    if not isinstance(spec, dict):
        raise ValueError("spec 必须是模块 1 的 RequirementsSpec JSON 对象。")
    _acquire_generation_slot()
    try:
        return service.generate_from_handoff(
            handoff=handoff,
            spec=spec,
            project_name=project_name,
            run_id=_text(payload.get("run_id"), "run_id", maximum=128),
            plan_id=payload.get("plan_id"),
            options=_generation_options(payload, project_name=project_name),
        )
    finally:
        _release_generation_slot()


def _resolve_provider(payload: dict[str, Any], purpose: str) -> dict[str, Any]:
    provider_id = _text(payload.get("provider_id"), "provider_id", maximum=64)
    return _routing().resolve(purpose, provider_id or None)


def _review_plan(
    payload: dict[str, Any],
    *,
    plan_id: str,
    spec_text: str,
    task_plan: dict[str, Any],
    persist: bool,
) -> dict[str, Any]:
    provider = _resolve_provider(payload, "plan_review")
    advisory = plan_review(provider, spec_text, task_plan)
    if persist:
        _store().add_advisory(plan_id, advisory)
    return advisory


def _model_failure_payload(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, LLMError):
        return {"status": "failed", "code": exc.code, "message": exc.message, "advisory": True}
    if isinstance(exc, (ModelRoutingError, ModelSettingsError)):
        return {"status": "failed", "code": exc.code, "message": exc.message, "advisory": True}
    return {"status": "failed", "code": "model_error", "message": str(exc)[:500], "advisory": True}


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
            "name": "Spec2Plan M5 API",
            "version": "v1",
            "base_url": f"{request.url_root.rstrip('/')}{API_PREFIX}",
            "docs": f"{request.url_root.rstrip('/')}{API_PREFIX}/docs",
            "openapi": f"{request.url_root.rstrip('/')}{API_PREFIX}/openapi.json",
            "auth": "X-API-Key" if _api_key() else "none (loopback only)",
            "model_mode": "provider + purpose routing; advisory calls never mutate the plan",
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
            "status": "ok",
            "version": "2.0.0",
            "engine": "spec2plan",
            "m5_available": m5_available,
            "taskplan_schema_version": TASKPLAN_SCHEMA_VERSION,
            "workflow_schema_version":"2.0.0",
            "generator": f"{GENERATOR_NAME}@{GENERATOR_VERSION}",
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
                    "400": {"description": "请求或契约无效"},
                    "401": {"description": "缺少或错误的 X-API-Key"},
                    "409": {"description": "revision 冲突或计划已存在"},
                    "502": {"description": "模型服务调用失败"},
                },
            }
    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "Spec2Plan M5 API",
            "version": "1.0.0",
            "description": "独立任务分解与编排 API：确定性 TaskPlan + 可插拔模型 advisory。",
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
<title>Spec2Plan M5 API</title>
<style>body{font:14px/1.7 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#1e293b}
code{background:#f1f0ff;padding:2px 6px;border-radius:5px;color:#4f46e5}h1{margin-bottom:4px}
li{margin:5px 0}.muted{color:#64748b}.box{background:#faf9ff;border:1px solid #e6e2ff;border-radius:10px;padding:16px;margin:18px 0}</style>
<h1>Spec2Plan M5 API</h1>
<p class="muted">独立任务分解与编排服务：<code>/api/v1</code></p>
<div class="box">
<p><b>鉴权</b>：配置 <code>TASKPLAN_API_KEY</code> 后，每个请求加 <code>X-API-Key</code>。未配置时只接受本机请求。</p>
<p><b>统一响应</b>：<code>{"ok": true, "data": ..., "request_id": "..."}</code>；TaskPlan JSON/Markdown 下载为原始文件。</p>
<p><b>模型边界</b>：模型只输出 advisory；确定性 TaskPlan、排期、审计和发布门禁不被模型改写。</p>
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
    if request.args.get("version")=="2":
        return jsonify(graph_api.schema())
    return jsonify(TASKPLAN_JSON_SCHEMA)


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
    purpose = _text(payload.get("purpose") or "plan_review", "purpose", maximum=64, required=True)
    provider = _routing().resolve(purpose, _text(payload.get("provider_id"), "provider_id", maximum=64) or None)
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
# task plan generation / retrieval
# ---------------------------------------------------------------------------
@bp.get("/task-plans")
def task_plan_catalog():
    workflows = [dict(plan_id=row["id"],task_plan_id=row["id"],status=row["status"],title=row["title"],
                      frozen=row["status"] in ("published","test_approved"),schema_version="2.0.0")
                 for row in graph_api.versions().recent()]
    return jsonify(workflows + _store().list_plans())


@bp.post("/task-plans/from-spec")
def task_plan_from_spec():
    payload = _payload()
    if not graph_api.legacy_preview():
        return graph_api.from_payload(payload)
    spec_text = str(
        payload.get("spec_text")
        or payload.get("design_spec")
        or payload.get("spec")
        or payload.get("text")
        or ""
    )
    if not spec_text.strip():
        return _error(400, "empty_spec", "spec_text 不能为空。")
    if len(spec_text) > MAX_SPEC_CHARS:
        return _error(400, "spec_too_large", f"spec_text 超过 {MAX_SPEC_CHARS} 字符。")
    source_name = _text(
        payload.get("source_name") or payload.get("filename") or "spec.md",
        "source_name",
        maximum=200,
        required=True,
    )
    project_name = _text(payload.get("project_name"), "project_name", maximum=200)
    bundle = _generate_from_spec(
        payload,
        spec_text=spec_text,
        project_name=project_name,
        source_name=source_name,
    )
    task_plan = bundle.task_plan
    plan_id = str(task_plan.get("plan_id") or "")
    record = _store().create(task_plan, spec_text=spec_text, plan_id=plan_id)
    warnings = list(bundle.warnings or [])
    advisory = None
    if payload.get("model_review"):
        try:
            advisory = _review_plan(
                payload,
                plan_id=plan_id,
                spec_text=spec_text,
                task_plan=task_plan,
                persist=True,
            )
        except Exception as exc:  # advisory must not fail deterministic generation
            LOGGER.exception("from-spec advisory review failed")
            advisory = _model_failure_payload(exc)
            warnings.append(f"模型复核失败：{advisory.get('message')}")
    record = _store().get_record(plan_id) or record
    return jsonify(
        {
            "plan_id": plan_id,
            "record_revision": record["record_revision"],
            "task_plan_id": task_plan.get("plan_id"),
            "stats": {
                "task_count": len(task_plan.get("tasks") or []),
                "validation": task_plan.get("validation_result"),
            },
            "validation": task_plan.get("validation_result"),
            "warnings": warnings,
            "advisory": advisory,
            "task_plan": task_plan,
        }
    )


@bp.post("/task-plans/from-handoff")
@bp.post("/task-plans/generate")
def task_plan_from_handoff():
    payload = _payload()
    if not graph_api.legacy_preview():
        return graph_api.from_payload(payload)
    project_name = _text(payload.get("project_name"), "project_name", maximum=200)
    bundle = _generate_from_handoff(payload, project_name=project_name)
    task_plan = bundle.task_plan
    plan_id = str(task_plan.get("plan_id") or "")
    # Review needs the composed design text. The caller may also pass the
    # original spec explicitly; otherwise reconstruct it from the handoff.
    spec_text = str(
        payload.get("spec_text") or payload.get("design_spec") or ""
    )
    if not spec_text and (payload.get("handoff") is not None or payload.get("spec") is not None):
        try:
            from .handoff import build_context, compose_spec

            context = build_context(
                handoff=payload.get("handoff"),
                spec=payload.get("spec"),
                project_name=project_name,
                run_id=_text(payload.get("run_id"), "run_id", maximum=128),
            )
            spec_text = compose_spec(context)
        except Exception:  # review is optional; generation already succeeded
            spec_text = ""
    record = _store().create(task_plan, spec_text=spec_text, plan_id=plan_id)
    warnings = list(bundle.warnings or [])
    advisory = None
    if payload.get("model_review"):
        try:
            advisory = _review_plan(
                payload,
                plan_id=plan_id,
                spec_text=spec_text,
                task_plan=task_plan,
                persist=True,
            )
        except Exception as exc:
            LOGGER.exception("from-handoff advisory review failed")
            advisory = _model_failure_payload(exc)
            warnings.append(f"模型复核失败：{advisory.get('message')}")
    record = _store().get_record(plan_id) or record
    return jsonify(
        {
            "plan_id": plan_id,
            "record_revision": record["record_revision"],
            "task_plan_id": task_plan.get("plan_id"),
            "validation": task_plan.get("validation_result"),
            "warnings": warnings,
            "advisory": advisory,
            "task_plan": task_plan,
        }
    )


@bp.post("/task-plans/import")
def task_plan_import():
    payload = _payload()
    task_plan = payload.get("task_plan")
    if not isinstance(task_plan, dict):
        return _error(400, "invalid_task_plan", "请求体需要包含 task_plan 对象。")
    plan = copy.deepcopy(task_plan)
    validate_taskplan(plan)
    # 导入不采信客户端审计结论/人工放行：服务端重算后再落库。
    audit_imported_taskplan(plan)
    record = _store().create(plan, spec_text=str(payload.get("spec_text") or ""))
    return jsonify(
        {
            "plan_id": plan["plan_id"],
            "record_revision": record["record_revision"],
            "task_plan_id": plan.get("plan_id"),
            "validation": plan.get("validation_result"),
        }
    )


@bp.post("/task-plans/validate")
def task_plan_validate():
    payload = _payload()
    task_plan = payload.get("task_plan")
    if not isinstance(task_plan, dict):
        return _error(400, "invalid_task_plan", "请求体需要包含 task_plan 对象。")
    plan = copy.deepcopy(task_plan)
    validate_taskplan(plan)
    return jsonify({"valid": True, "task_plan": plan})


@bp.get("/task-plans/<plan_id>")
def task_plan_read(plan_id: str):
    plan = graph_api.read_plan(plan_id) or _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    record = _store().get_record(plan_id)
    return jsonify({"plan_id": plan_id, "record_revision": (record or {}).get("record_revision"), "task_plan": plan})


@bp.get("/task-plans/<plan_id>/orchestration")
def task_plan_orchestration(plan_id: str):
    plan = graph_api.read_plan(plan_id) or _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    return jsonify(
        {
            "plan_id": plan_id,
            "revision": plan.get("revision"),
            "orchestration": plan.get("schedule") or plan.get("orchestration") or {},
        }
    )


@bp.get("/task-plans/<plan_id>/validation")
def task_plan_validation(plan_id: str):
    plan = graph_api.read_plan(plan_id) or _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    return jsonify(
        {
            "plan_id": plan_id,
            "revision": plan.get("revision"),
            "validation_result": plan.get("validation_result") or {},
        }
    )


@bp.get("/task-plans/<plan_id>/documents/json")
def task_plan_document_json(plan_id: str):
    plan = graph_api.read_plan(plan_id) or _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    return Response(
        json.dumps(plan, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{plan_id}.json"',
            "X-Taskplan-Raw": "1",
        },
    )


@bp.get("/task-plans/<plan_id>/documents/md")
def task_plan_document_md(plan_id: str):
    plan = graph_api.read_plan(plan_id) or _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    doc = request.args.get("doc", "tasks")
    if doc not in {"tasks", "orchestration"}:
        return _error(400, "invalid_document", "doc 只支持 tasks 或 orchestration。")
    key = "orchestration_md" if doc == "orchestration" else "tasks_md"
    raw_documents = plan.get("documents")
    documents = raw_documents if isinstance(raw_documents, dict) else {}
    content = str(documents.get(key) or "")
    if not content:
        return _error(404, "document_not_found", f"计划没有 {key} 文档。")
    filename = "Orchestration.md" if doc == "orchestration" else "Tasks.md"
    return Response(
        content,
        mimetype="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Taskplan-Raw": "1",
        },
    )


@bp.get("/task-plans/<plan_id>/advisories")
def task_plan_advisories(plan_id: str):
    return jsonify({"plan_id": plan_id, "advisories": _store().get_advisories(plan_id)})


@bp.get("/task-plans/<plan_id>/approvals")
def task_plan_approvals(plan_id: str):
    """人工放行审计 trail：当前放行结论 + 历史批准/失效记录。"""
    plan = _store().get_plan(plan_id)
    if plan is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    return jsonify(
        {
            "plan_id": plan_id,
            "revision": plan.get("revision"),
            "approval": (plan.get("validation_result") or {}).get("approval"),
            "history": approval_history(plan),
        }
    )


@bp.post("/task-plans/<plan_id>/review")
def task_plan_review(plan_id: str):
    payload = _payload()
    record = _store().get_record(plan_id)
    if record is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    stored_spec = str(record.get("spec_text") or "")
    requested_spec = str(payload.get("spec_text") or "")
    if stored_spec and requested_spec.strip() and not _same_spec(stored_spec, requested_spec):
        return _error(
            409,
            "spec_mismatch",
            "请求中的 spec_text 与该计划保存的规格不一致；请重新生成计划，避免把评审挂到错误版本。",
        )
    spec_text = stored_spec or requested_spec
    if not spec_text.strip():
        return _error(400, "spec_text_required", "计划没有保存规格正文；请在请求中提供 spec_text。")
    task_plan = record["task_plan"]
    advisory = _review_plan(
        payload,
        plan_id=plan_id,
        spec_text=spec_text,
        task_plan=task_plan,
        persist=bool(payload.get("persist", True)),
    )
    advisory["spec_source"] = "stored" if stored_spec else "request"
    return jsonify({"plan_id": plan_id, "advisory": advisory, "persisted": bool(payload.get("persist", True))})


@bp.post("/task-plans/<plan_id>/approve")
def task_plan_approve(plan_id: str):
    payload = _payload()
    record = _store().get_record(plan_id)
    if record is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    task_plan = record["task_plan"]
    expected = _expected_revision(payload)
    current = int(task_plan.get("revision") or 1)
    if expected is not None and expected != current:
        return _error(409, "revision_conflict", f"TaskPlan 已被修改（当前 revision={current}）。")
    reviewer = _text(payload.get("reviewer"), "reviewer", maximum=120)
    scope = _text(payload.get("scope"), "scope", maximum=500)
    if not reviewer or not scope:
        return _error(400, "approval_required", "人工放行必须提供 reviewer 和 scope。")
    task_plan = approve_taskplan(
        task_plan,
        reviewer=reviewer,
        scope=scope,
        note=str(payload.get("note") or ""),
        basis=str(payload.get("basis") or ""),
    )
    task_plan["revision"] = current + 1
    record["task_plan"] = task_plan
    updated = _store().update(record, expected_record_revision=record.get("record_revision"))
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan": updated["task_plan"],
            "record_revision": updated["record_revision"],
            "revision": updated["task_plan"].get("revision"),
            "execution_ready": bool(
                (updated["task_plan"].get("validation_result") or {}).get("execution_ready")
            ),
            "approval": (updated["task_plan"].get("validation_result") or {}).get("approval"),
        }
    )


@bp.post("/task-plans/<plan_id>/freeze")
def task_plan_freeze(plan_id: str):
    payload = _payload()
    record = _store().get_record(plan_id)
    if record is None:
        return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
    task_plan = record["task_plan"]
    expected = _expected_revision(payload)
    current = int(task_plan.get("revision") or 1)
    if expected is not None and expected != current:
        return _error(409, "revision_conflict", f"TaskPlan 已被修改（当前 revision={current}）。")
    if bool((task_plan.get("lifecycle") or {}).get("frozen")):
        return jsonify({"plan_id": plan_id, "task_plan": task_plan, "already_frozen": True})
    freeze_taskplan(task_plan, note=_text(payload.get("note") or "API 冻结", "note", maximum=500))
    task_plan["revision"] = current + 1
    record["task_plan"] = task_plan
    updated = _store().update(record, expected_record_revision=record.get("record_revision"))
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan": updated["task_plan"],
            "record_revision": updated["record_revision"],
            "revision": updated["task_plan"].get("revision"),
        }
    )


# ---------------------------------------------------------------------------
# advisory only
# ---------------------------------------------------------------------------
@bp.post("/spec-insights")
def spec_insights_endpoint():
    payload = _payload()
    spec_text = str(payload.get("spec_text") or "")
    plan_id = _text(payload.get("plan_id"), "plan_id", maximum=128)
    task_plan = None
    record = None
    stored_spec = ""
    if plan_id:
        record = _store().get_record(plan_id)
        if record is None:
            return _error(404, "plan_not_found", f"TaskPlan {plan_id} 不存在。")
        task_plan = record["task_plan"]
        stored_spec = str(record.get("spec_text") or "")
        if stored_spec and spec_text.strip() and not _same_spec(stored_spec, spec_text):
            return _error(
                409,
                "spec_mismatch",
                "请求中的 spec_text 与该计划保存的规格不一致；请重新生成计划，避免把提案挂到错误版本。",
            )
        if not spec_text:
            spec_text = stored_spec
    if not spec_text.strip():
        return _error(400, "empty_spec", "spec_text 不能为空；也可以提供已保存的 plan_id。")
    provider = _resolve_provider(payload, "spec_insights")
    advisory = spec_insights(provider, spec_text, task_plan=task_plan)
    advisory["spec_source"] = "stored" if stored_spec else "request"
    if plan_id and record is not None and bool(payload.get("persist", True)):
        _store().add_advisory(plan_id, advisory)
    return jsonify({"advisory": advisory, "plan_id": plan_id or None})


# ---------------------------------------------------------------------------
# error handlers
# ---------------------------------------------------------------------------
@bp.errorhandler(TaskPlanStoreError)
def _store_error(exc: TaskPlanStoreError):
    return _error(exc.status, exc.code, exc.message)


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


@bp.errorhandler(GenerationBusyError)
def _generation_busy(exc: GenerationBusyError):
    return _error(429, "generation_busy", "生成并发已满，请稍后重试。")


@bp.errorhandler(HTTPException)
def _http_error(exc: HTTPException):
    return _error(int(exc.code or 400), str(exc.name or "http_error").lower().replace(" ", "_"), str(exc.description or exc.name))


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
        limit = int(os.environ.get("TASKPLAN_MAX_CONCURRENT", "2") or 2)
    limit = max(1, min(int(limit), 16))
    settings = ModelSettingsStore(Path(settings_dir) if settings_dir is not None else None)
    app.extensions["taskplan_api"] = {
        "settings": settings,
        "routing": ModelRoutingStore(settings),
        "store": TaskPlanStore(Path(data_dir) if data_dir is not None else None),
        "generation_slots": threading.BoundedSemaphore(limit),
        "concurrency_limit": limit,
    }
    app.register_blueprint(bp)
    ext = app.extensions["taskplan_api"]
    graph_api.install(app, lambda: ext["store"].directory, routing=ext["routing"], slots=ext["generation_slots"])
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
    parser = argparse.ArgumentParser(description="Spec2Plan independent M5 API")
    parser.add_argument("--host", default=os.environ.get("TASKPLAN_API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TASKPLAN_API_PORT", "8020") or 8020))
    parser.add_argument("--data-dir", default=os.environ.get("TASKPLAN_DATA_DIR") or None)
    parser.add_argument("--settings-dir", default=os.environ.get("SPEC2PLAN_SETTINGS_DIR") or None)
    parser.add_argument("--api-key", default=os.environ.get("TASKPLAN_API_KEY") or None)
    parser.add_argument("--max-concurrent", type=int, default=int(os.environ.get("TASKPLAN_MAX_CONCURRENT", "2") or 2))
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
    LOGGER.info("Spec2Plan M5 API listening on http://%s:%s%s", args.host, args.port, API_PREFIX)
    app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":  # pragma: no cover
    main()
