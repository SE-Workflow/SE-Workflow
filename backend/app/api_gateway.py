"""Unified external API: /api/v1.

- One base URL for all modules.
- Optional ``X-API-Key`` authentication (``API_ACCESS_KEY``).
- Uniform JSON envelope: ``{ok, data, error, request_id}``.
- Task decomposition runs in-process through M5 (spec2plan); no extra port.
- OpenAPI JSON and a lightweight docs page are included.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import time
from uuid import uuid4

from flask import Blueprint, Response, current_app, g, jsonify, request

from backend.shared.config import load_settings
from backend.shared.engine.taskplan_bridge import plan_from_taskplan
from backend.integrations.se_workflow_studio import TaskServiceError

LOGGER = logging.getLogger("se_workflow.api")

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")
_REMEMBER = None
_PUBLIC = {
    "/api/v1",
    "/api/v1/health",
    "/api/v1/openapi.json",
    "/api/v1/docs",
    "/api/v1/task-plans/schema",
}
_API_BODY_LIMIT = 8 * 1024 * 1024
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _is_loopback() -> bool:
    """判断终端客户端是否本机，不把反向代理或伪造转发头当成本机。

    默认只信 ``remote_addr``；显式 ``TASKPLAN_TRUST_PROXY=1`` 后才解析
    X-Forwarded-For/X-Real-IP 的最左客户端地址，并可用
    ``TASKPLAN_TRUSTED_PROXIES`` 限定代理来源。未声明信任时收到转发头
    一律按非本机处理，避免代理/客户端把远程请求伪装成本机免鉴权。
    """
    remote = str(request.remote_addr or "")
    if remote not in _LOOPBACK:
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
    settings = load_settings()
    if not settings.trust_proxy:
        return False
    trusted = {
        item.strip()
        for item in str(settings.trusted_proxies or "").split(",")
        if item.strip()
    }
    if trusted and remote not in trusted:
        return False
    return client in _LOOPBACK


_LEGACY_API_PREFIXES = (
    "/api/task-plans",
    "/api/integrations/requirements",
    "/api/snapshots",
)
# Web 控制台的数据/变更接口同样属于外部可达面：非本机访问必须鉴权，
# 不能因为路径不带 /api/v1 就默认开放（HOST=0.0.0.0 时尤其危险）。
_WEB_API_PREFIXES = ("/api/plan/",)


def _is_external_api() -> bool:
    """统一 API、旧 backend 兼容入口与 Web 数据接口都按外部 API 对待。"""
    path = request.path
    return (
        path.startswith("/api/v1")
        or path.startswith(_LEGACY_API_PREFIXES)
        or path.startswith(_WEB_API_PREFIXES)
    )


def _body_too_large():
    if not _is_external_api():
        return None
    if request.method == "OPTIONS":
        return None
    if request.content_length is not None and request.content_length > _API_BODY_LIMIT:
        return jsonify({"error": f"请求体过大（上限 {_API_BODY_LIMIT} 字节）"}), 413
    return None


def _log_api_request(response):
    """结构化访问日志：只记录路径、状态、耗时与请求 ID，不记录请求体/Key。"""
    if not _is_external_api():
        return response
    started = getattr(g, "api_started", None)
    elapsed = (time.monotonic() - started) * 1000 if started else -1.0
    request_id = getattr(g, "api_request_id", "")
    if request_id:
        response.headers.setdefault("X-Request-ID", request_id)
    LOGGER.info(
        "api.request method=%s path=%s status=%d request_id=%s elapsed_ms=%.1f",
        request.method,
        request.path,
        int(response.status_code),
        request_id,
        elapsed,
    )
    return response


def _legacy_requirements_source_gone(**_kwargs):
    """旧外部需求源连接接口已移除；给出明确迁移路径而不是 404。"""
    return jsonify(
        {
            "error": "外部需求源连接 backend 已移除（410 Gone）。",
            "code": "legacy_requirements_source_removed",
            "migration": {
                "需求运行": "/api/v1/requirements/runs",
                "已审批规格生成 TaskPlan": "/api/v1/task-plans/generate（run_id，兼容 snapshot_id）",
                "自定义规格直接生成": "/api/v1/task-plans/from-spec",
            },
        }
    ), 410


def _legacy_snapshots_gone(**_kwargs):
    """旧快照接口由需求运行产物替代。"""
    return jsonify(
        {
            "error": "旧快照接口已移除（410 Gone）。",
            "code": "legacy_snapshots_removed",
            "migration": {
                "规格产物": "/api/v1/requirements/runs/<run_id>/artifacts",
                "规格下载": "/api/v1/requirements/runs/<run_id>/spec.json",
            },
        }
    ), 410


def install_api_v1(app, remember) -> None:
    """Register unified API aliases, auth and docs on the Flask app."""
    global _REMEMBER
    _REMEMBER = remember
    app.register_blueprint(bp)
    app.after_request(_log_api_request)

    aliases = [
        ("/api/v1/plans/analyze", "v1_plans_analyze", "api_analyze", ["POST"]),
        ("/api/v1/plans/<plan_id>", "v1_plan_get", "api_get_plan", ["GET"]),
        ("/api/v1/plans/<plan_id>", "v1_plan_save", "api_save_plan", ["PUT", "POST"]),
        ("/api/v1/plans/<plan_id>/orchestration", "v1_plan_orchestration", "api_plan_orchestration", ["GET"]),
        ("/api/v1/plans/<plan_id>/report", "v1_plan_report", "orchestration_report", ["GET"]),
        ("/api/v1/plans/<plan_id>/document", "v1_plan_document", "api_plan_document", ["GET"]),
        ("/api/v1/plans/<plan_id>/approvals", "v1_plan_approvals", "api_plan_approvals", ["GET"]),
        ("/api/v1/plans/<plan_id>/document", "v1_plan_document_save", "api_save_plan_document", ["PUT"]),
        ("/api/v1/plans/<plan_id>/document/regenerate", "v1_plan_document_regenerate", "api_regenerate_plan_document", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution", "v1_execution_state", "task_execution.api_execution_state", ["GET"]),
        ("/api/v1/plans/<plan_id>/execution/start", "v1_execution_start", "task_execution.api_execution_start", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/step", "v1_execution_step", "task_execution.api_execution_step", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/stop", "v1_execution_stop", "task_execution.api_execution_stop", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/decision", "v1_execution_decision", "task_execution.api_execution_decision", ["POST"]),
        ("/api/v1/plans/<plan_id>/execution/workspace", "v1_execution_workspace", "task_execution.api_execution_workspace", ["GET"]),
        ("/api/v1/plans/<plan_id>/execution/file", "v1_execution_file", "task_execution.api_execution_file", ["GET"]),
        ("/api/v1/plans/<plan_id>/execution/workspace.zip", "v1_execution_workspace_zip", "task_execution.api_execution_workspace_zip", ["GET"]),
        ("/api/v1/requirements/documents", "v1_requirements_document", "requirements.upload_document", ["POST"]),
        ("/api/v1/requirements/projects", "v1_requirements_project", "requirements.upload_project", ["POST"]),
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

    # 旧 backend（FastAPI /api/task-plans）兼容入口：同一进程、同一
    # PlanStore，返回原始 JSON（不套 v1 envelope），避免组内旧调用方 404。
    legacy_aliases = [
        ("/api/task-plans/generate", "legacy_task_plans_generate", "api_v1.task_plans_generate", ["POST"]),
        ("/api/task-plans/import", "legacy_task_plans_import", "api_v1.task_plans_import", ["POST"]),
        ("/api/task-plans", "legacy_task_plans_catalog", "api_v1.task_plans_catalog", ["GET"]),
        ("/api/task-plans/<plan_id>", "legacy_task_plans_read", "api_v1.task_plans_read", ["GET"]),
        ("/api/task-plans/<plan_id>/documents/<fmt>", "legacy_task_plans_document", "api_v1.task_plans_document", ["GET"]),
        ("/api/task-plans/<plan_id>/resequence", "legacy_task_plans_resequence", "api_v1.task_plans_resequence", ["POST"]),
        ("/api/task-plans/<plan_id>/freeze", "legacy_task_plans_freeze", "api_v1.task_plans_freeze", ["POST"]),
    ]
    for rule, name, endpoint, methods in legacy_aliases:
        view = app.view_functions.get(endpoint)
        if view is not None:
            app.add_url_rule(rule, name, view, methods=methods)

    # 外部需求源连接 backend 已随 M5 集成移除；保留显式迁移入口，
    # 返回 410 + 新路径指引，而不是让旧调用方拿到含糊的 404。
    app.add_url_rule(
        "/api/integrations/requirements/<path:_rest>",
        "legacy_requirements_source_gone",
        _legacy_requirements_source_gone,
        methods=["GET", "POST", "PUT", "DELETE"],
    )
    app.add_url_rule(
        "/api/integrations/requirements",
        "legacy_requirements_source_root_gone",
        _legacy_requirements_source_gone,
        methods=["GET", "POST"],
    )
    app.add_url_rule(
        "/api/snapshots",
        "legacy_snapshots_gone",
        _legacy_snapshots_gone,
        methods=["GET"],
    )
    app.add_url_rule(
        "/api/snapshots/<path:_rest>",
        "legacy_snapshots_rest_gone",
        _legacy_snapshots_gone,
        methods=["GET"],
    )

    app.before_request(_authenticate)
    app.before_request(_body_too_large)
    app.after_request(_envelope)


def _authenticate():
    if not _is_external_api():
        return None
    g.api_started = time.monotonic()
    g.api_request_id = request.headers.get("X-Request-ID") or uuid4().hex
    path = request.path.rstrip("/") or "/api/v1"
    if path in _PUBLIC or request.method == "OPTIONS":
        return None
    expected = load_settings().api_access_key
    if not expected:
        # 本机开发允许无 Key；一旦对局域网/公网暴露，必须显式配置
        # API_ACCESS_KEY，不能默认“人人可调用 TaskPlan/发布接口”。
        if _is_loopback() or current_app.testing:
            return None
        return jsonify({"error": "非本机请求必须配置并携带 X-API-Key"}), 401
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
    # 文件下载必须是原始 TaskPlan，不能再套 {ok,data,...}；否则外部
    # 编排器拿到的不是可校验的 TaskPlan。
    if path.endswith("/documents/json"):
        return response
    if path == "/api/v1/task-plans/schema":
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
                "methods": sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}),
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
    taskplan_schema = ""
    taskplan_generator = ""
    m5_available = False
    try:
        from taskplan_service.service import available as m5_available_fn
        from taskplan_service.taskplan_schema import (
            GENERATOR_NAME,
            GENERATOR_VERSION,
            TASKPLAN_SCHEMA_VERSION,
        )

        taskplan_schema = TASKPLAN_SCHEMA_VERSION
        taskplan_generator = f"{GENERATOR_NAME}@{GENERATOR_VERSION}"
        m5_available = bool(m5_available_fn())
    except Exception:  # pragma: no cover - 安装损坏时仍返回进程健康
        pass
    return jsonify(
        {
            "status": "ok",
            "version": "2.0.0",
            "mode": settings.mode,
            "model": settings.model,
            "execution_backend": settings.execution_backend,
            "taskplan_schema_version": taskplan_schema,
            "taskplan_generator": taskplan_generator,
            "m5_available": m5_available,
            "auth": "X-API-Key" if settings.api_access_key else "local-only",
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
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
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
            "description": "统一入口：需求分析、任务分解（M5）、任务计划、编排文档、任务执行。",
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


def _plan_or_404(plan_id: str):
    from backend.app.main import store

    plan = store.get(plan_id)
    if plan is None:
        # 外部调用方通常拿到的是 TaskPlan.plan_id，而 Studio 的 URL 使用
        # 保存后的 plan id。两者都接受，避免“生成成功但下载 404”。
        for row in store.recent():
            candidate = store.get(str(row.get("id") or ""))
            task_plan = (candidate or {}).get("task_decomposition")
            if isinstance(task_plan, dict) and str(task_plan.get("plan_id")) == plan_id:
                plan = candidate
                break
    if plan is None:
        raise TaskServiceError("方案不存在或已过期", 404)
    return plan


def _taskplan_revision(task_plan: dict | None) -> int:
    task_plan = task_plan if isinstance(task_plan, dict) else {}
    try:
        return int(task_plan.get("revision") or 1)
    except (TypeError, ValueError):
        return 1


def _current_revision(plan: dict) -> int:
    task_plan = plan.get("task_decomposition")
    if isinstance(task_plan, dict):
        return _taskplan_revision(task_plan)
    raw_meta = plan.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    try:
        return int(meta.get("revision") or 1)
    except (TypeError, ValueError):
        return 1


def _expected_revision(payload: dict | None = None) -> int | None:
    header = str(request.headers.get("If-Match") or "").strip().strip('"')
    if header:
        try:
            return int(header)
        except ValueError:
            return -1
    payload = payload if isinstance(payload, dict) else {}
    value = payload.get("revision")
    if value is None and isinstance(payload.get("meta"), dict):
        value = payload["meta"].get("revision")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


@bp.get("/task-plans/health")
def task_plans_health():
    try:
        import backend.features.task_planning.adapter  # noqa: F401

        from taskplan_service import service
        from taskplan_service.taskplan_schema import (
            GENERATOR_NAME,
            GENERATOR_VERSION,
            TASKPLAN_SCHEMA_VERSION,
        )

        if not service.available():
            raise TaskServiceError("Spec2Plan 核心库不可用", 503)
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Spec2Plan 不可用：{exc}"}), 503
    return jsonify(
        {
            "ok": True,
            "engine": "spec2plan",
            "available": True,
            "taskplan_schema_version": TASKPLAN_SCHEMA_VERSION,
            "generator": f"{GENERATOR_NAME}@{GENERATOR_VERSION}",
        }
    )


@bp.get("/task-plans/schema")
def task_plans_schema():
    import backend.features.task_planning.adapter  # noqa: F401

    from taskplan_service.taskplan_schema import TASKPLAN_JSON_SCHEMA

    return jsonify(TASKPLAN_JSON_SCHEMA)


@bp.post("/task-plans/from-spec")
def task_plans_from_spec():
    """通用设计规格正文直接生成 TaskPlan，不依赖模块 1 的审批记录。"""
    payload = request.get_json(silent=True) or {}
    spec_text = str(payload.get("spec_text") or payload.get("text") or "")
    if not spec_text.strip():
        return jsonify({"error": "spec_text 不能为空"}), 400
    if len(spec_text) > 2_000_000:
        return jsonify({"error": "spec_text 过长（上限 2000000 字符）"}), 400
    source_name = str(payload.get("source_name") or "spec.md")
    project_name = str(payload.get("project_name") or "")
    verification_plan = payload.get("verification_plan")
    acceptance_contract = payload.get("acceptance_contract")
    scope_map = payload.get("scope_map")
    if verification_plan is not None and not isinstance(verification_plan, dict):
        return jsonify({"error": "verification_plan 必须是 JSON 对象"}), 400
    if acceptance_contract is not None and not isinstance(acceptance_contract, dict):
        return jsonify({"error": "acceptance_contract 必须是 JSON 对象"}), 400
    if scope_map is not None and not isinstance(scope_map, dict):
        return jsonify({"error": "scope_map 必须是需求到路径数组的 JSON 对象"}), 400
    try:
        import backend.features.task_planning.adapter  # noqa: F401

        from spec2plan.pipeline import GenerationOptions
        from taskplan_service import service

        options = GenerationOptions(
            project=project_name,
            acceptance_contract=acceptance_contract,
            acceptance_contract_label="API acceptance_contract"
            if acceptance_contract
            else "",
            verification_plan=verification_plan,
            verification_plan_label="API verification_plan" if verification_plan else "",
            scope_map=scope_map,
        )
        bundle = service.generate_from_spec(
            spec_text,
            project_name=project_name,
            source_name=source_name,
            plan_id=payload.get("plan_id"),
            options=options,
        )
        plan = plan_from_taskplan(bundle.task_plan)
        plan_id = _REMEMBER(plan) if _REMEMBER else None
    except (ValueError, KeyError, TypeError) as exc:
        return jsonify({"error": f"规格无法生成 TaskPlan：{exc}"}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"生成失败：{exc}"}), 500
    task_plan = plan["task_decomposition"]
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan_id": task_plan.get("plan_id"),
            "stats": plan["stats"],
            "validation": task_plan.get("validation_result"),
            "task_plan": task_plan,
        }
    )


@bp.post("/task-plans/<plan_id>/freeze")
def task_plans_freeze(plan_id: str):
    from backend.app.main import store
    import backend.features.task_planning.adapter  # noqa: F401

    from taskplan_service.taskplan_schema import freeze_taskplan

    try:
        plan = _plan_or_404(plan_id)
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    if (plan.get("meta") or {}).get("demo_case"):
        return jsonify({"error": "演示案例为只读回放，不能冻结任务计划。"}), 403
    task_plan = plan.get("task_decomposition")
    if not isinstance(task_plan, dict):
        return jsonify({"error": "该方案没有 TaskPlan"}), 404
    payload = request.get_json(silent=True) or {}
    expected = _expected_revision(payload)
    if expected is not None and expected != _current_revision(plan):
        return jsonify({"error": "TaskPlan 已被修改，请刷新后重试", "current_revision": _current_revision(plan)}), 409
    try:
        freeze_taskplan(task_plan, note=str(payload.get("note") or "API 冻结"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    plan["status"] = "frozen"
    actual_id = str((plan.get("meta") or {}).get("plan_id") or plan_id)
    store.save(actual_id, plan)
    return jsonify({"ok": True, "task_plan": task_plan})


@bp.post("/task-plans/generate")
def task_plans_generate():
    """按模块 1 的已审批交接生成 TaskPlan（进程内，无外部服务）。"""
    from backend.features.design_spec.api import checked_id, modules, store as requirement_store

    from backend.integrations.se_workflow_studio.source import approved_spec, design_bundle

    payload = request.get_json(silent=True) or {}
    # 兼容旧 backend 调用方：snapshot_id 是 run_id 的历史别名。
    run_id = str(payload.get("run_id") or payload.get("snapshot_id") or "")
    version = str(payload.get("version") or "latest-approved")
    design_version = payload.get("design_version")
    acceptance_contract = payload.get("acceptance_contract")
    verification_plan = payload.get("verification_plan")
    if acceptance_contract is not None and not isinstance(acceptance_contract, dict):
        return jsonify({"error": "acceptance_contract 必须是 JSON 对象"}), 400
    if verification_plan is not None and not isinstance(verification_plan, dict):
        return jsonify({"error": "verification_plan 必须是 JSON 对象"}), 400
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return jsonify({"error": "run_id 必须是 32 位十六进制"}), 400
    try:
        state = requirement_store().load(checked_id(run_id))
        handoff = None
        if modules()["state_machine"].is_core(state):
            handoff = design_bundle(state, version, design_version, allow_mock=True)
            spec = state.specs[handoff.requirements_version - 1]
        else:
            spec = approved_spec(run_id, version)
        import backend.features.task_planning.adapter  # noqa: F401

        from spec2plan.pipeline import GenerationOptions
        from taskplan_service import service

        bundle = service.generate_from_handoff(
            handoff=handoff.model_dump(mode="json") if handoff else None,
            spec=spec.model_dump(mode="json"),
            project_name=spec.overview.product_name,
            run_id=run_id,
            options=GenerationOptions(
                project=spec.overview.product_name,
                acceptance_contract=acceptance_contract,
                acceptance_contract_label="API acceptance_contract"
                if acceptance_contract
                else "",
                verification_plan=verification_plan,
                verification_plan_label="API verification_plan"
                if verification_plan
                else "",
            ),
        )
        plan = plan_from_taskplan(bundle.task_plan)
        plan_id = _REMEMBER(plan) if _REMEMBER else None
    except (LookupError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 409
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"生成失败：{exc}"}), 500
    task_plan = plan["task_decomposition"]
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan_id": task_plan.get("plan_id"),
            "stats": plan["stats"],
            "validation": task_plan.get("validation_result"),
        }
    )


@bp.post("/task-plans/import")
def task_plans_import():
    """外部已有 TaskPlan（JSON）时直接导入，便于跨工具复用。"""
    payload = request.get_json(silent=True) or {}
    task_plan = payload.get("task_plan")
    if not isinstance(task_plan, dict):
        return jsonify({"error": "请求体需要包含 task_plan 对象"}), 400
    try:
        import backend.features.task_planning.adapter  # noqa: F401

        from taskplan_service.taskplan import audit_imported_taskplan
        from taskplan_service.taskplan_schema import validate_taskplan

        validate_taskplan(task_plan)
        # 导入不采信客户端审计结论/人工放行：服务端重算后再落库。
        audit_imported_taskplan(task_plan)
        plan = plan_from_taskplan(task_plan)
        plan_id = _REMEMBER(plan) if _REMEMBER else None
    except (ValueError, KeyError, TypeError) as exc:
        return jsonify({"error": f"TaskPlan 无法转换：{exc}"}), 400
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan_id": task_plan.get("plan_id"),
            "stats": plan["stats"],
            "validation": task_plan.get("validation_result"),
        }
    )


@bp.get("/task-plans")
def task_plans_catalog():
    from backend.app.main import store
    import backend.features.task_planning.adapter  # noqa: F401
    from taskplan_service import graph_api

    try:
        v2_rows = graph_api.versions().recent()
    except Exception:
        v2_rows = []
    return jsonify(
        [
            {
                "plan_id": row["id"],
                "title": row.get("title"),
                "demo": bool(row.get("demo")),
                **({"status": row["status"]} if row.get("status") else {}),
            }
            for row in v2_rows + store.recent()
        ]
    )


@bp.get("/task-plans/<plan_id>")
def task_plans_read(plan_id: str):
    import backend.features.task_planning.adapter  # noqa: F401
    from taskplan_service import graph_api

    formal = graph_api.read_plan(plan_id)
    if formal:
        return jsonify(formal)
    try:
        task_plan = _plan_or_404(plan_id).get("task_decomposition")
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    if not isinstance(task_plan, dict):
        return jsonify({"error": "该方案没有任务分解快照"}), 404
    return jsonify(task_plan)


@bp.get("/task-plans/<plan_id>/documents/<fmt>")
def task_plans_document(plan_id: str, fmt: str):
    if fmt not in {"json", "md"}:
        return jsonify({"error": "格式只支持 json / md"}), 400
    import backend.features.task_planning.adapter  # noqa: F401
    from taskplan_service import graph_api

    try:
        task_plan = (
            graph_api.read_plan(plan_id)
            or _plan_or_404(plan_id).get("task_decomposition")
            or {}
        )
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    documents = task_plan.get("documents") or {}
    if fmt == "json":
        data = json.dumps(task_plan, ensure_ascii=False, indent=2)
        mimetype = "application/json"
        filename = "TaskPlan.json"
    else:
        doc = request.args.get("doc", "tasks")
        key = "orchestration_md" if doc == "orchestration" else "tasks_md"
        data = documents.get(key) or ""
        mimetype = "text/markdown"
        filename = "Orchestration.md" if doc == "orchestration" else "Tasks.md"
    if not data:
        return jsonify({"error": "该计划尚未生成文档"}), 404
    return Response(
        data,
        mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@bp.post("/task-plans/<plan_id>/resequence")
def task_plans_resequence(plan_id: str):
    """任务图被外部修改后重新排期，并重建任务分解/编排文档。"""
    from backend.app.main import store
    from backend.shared.engine.spec2plan_runtime import resequence

    try:
        plan = _plan_or_404(plan_id)
    except TaskServiceError as exc:
        return jsonify({"error": exc.message}), exc.status
    if (plan.get("meta") or {}).get("demo_case"):
        return jsonify({"error": "演示案例为只读回放，不能重新排期。"}), 403
    task_plan = plan.get("task_decomposition")
    if isinstance(task_plan, dict) and (task_plan.get("lifecycle") or {}).get("frozen"):
        return jsonify({"error": "TaskPlan 已冻结，不能重排；请创建新修订版"}), 409
    expected = _expected_revision(request.get_json(silent=True) or {})
    if expected is not None and expected != _current_revision(plan):
        return jsonify({"error": "TaskPlan 已被修改，请刷新后重试", "current_revision": _current_revision(plan)}), 409
    try:
        plan = resequence(plan)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"重排失败：{exc}"}), 400
    actual_id = str((plan.get("meta") or {}).get("plan_id") or plan_id)
    store.save(actual_id, plan)
    return jsonify({"ok": True, "plan": plan, "stats": plan["stats"]})
