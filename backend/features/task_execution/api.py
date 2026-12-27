"""任务执行功能的 HTTP 接口。

执行运行时、执行器和工作区实现位于本功能的 ``engine/`` 目录。平台只向本模块
注入计划存储和平台级计划查询回调；TaskPlan 的人工放行接口仍由任务规划/平台层
负责，因为它修改的是任务规划产物，不是执行会话状态。
"""

from __future__ import annotations

import io
import mimetypes
import os
from pathlib import Path
from typing import Callable

from flask import Blueprint, jsonify, request, send_file, url_for

from backend.shared.config import ROOT, load_settings
from backend.shared.engine.schema import plan_design_handoff
from backend.shared.engine.store import PlanStore

from .engine.agent_execution import (
    AGENT_EXECUTION_MANAGER,
    configure_agent_execution,
)
from .engine.agent_workspace import (
    IGNORED_DIRS,
    WorkspaceError,
    iter_run_artifacts,
    normalize_artifact_path,
    zip_workspace,
)
from .engine import m5_records
from .engine.run_report import run_report, was_interrupted
from .engine.execution_runtime import (
    EXECUTION_MANAGER,
    ExecutionError,
    ExecutionGateError,
    configure_execution_manager,
    execution_gate_reason,
)


def create_blueprint(
    *,
    get_store: Callable[[], PlanStore],
    ensure_plan: Callable[[str], dict | None],
    plan_locked: Callable[[str], bool],
) -> Blueprint:
    """创建任务执行蓝图。

    路由 URL 保持原有 ``/api/plan/<plan_id>/execution...`` 不变，便于现有前端、
    v1 API 别名和外部调用方继续使用。依赖通过工厂注入，避免功能模块反向依赖
    平台壳 ``backend.app.main``。
    """

    bp = Blueprint("task_execution", __name__)

    def _execution_session(plan_id: str) -> dict | None:
        state = AGENT_EXECUTION_MANAGER.get(plan_id)
        if state is None:
            state = EXECUTION_MANAGER.get(plan_id)
        return state

    def _execution_workspace(state: dict) -> Path:
        raw = str(state.get("workspace") or "").strip()
        if not raw:
            raise WorkspaceError("本次执行没有可下载的工作区。")
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        return path.resolve()

    def _execution_block(plan: dict, settings) -> dict | None:
        if settings.execution_backend == "agent":
            if (
                plan.get("meta", {}).get("mock_demo")
                or plan_design_handoff(plan).get("run_mode") == "mock"
            ):
                return {
                    "error": "这是演示或 Mock 预览计划，不能启动真实 Agent 执行；请先生成真实计划。"
                }
            if not settings.execution_configured:
                return {
                    "error": "未配置编码模型，无法使用内置 Agent 执行后端",
                    "hint": "请在 .env 配置 LLM_API_KEY（或 CODING_LLM_API_KEY）后重启平台。",
                }
            return None
        if settings.execution_backend != "http":
            return None
        if (
            plan.get("meta", {}).get("mock_demo")
            or plan_design_handoff(plan).get("run_mode") == "mock"
        ):
            return {
                "error": "这是演示或 Mock 预览计划，请将执行方式切换为模拟执行后再启动。"
            }
        if not settings.execution_configured:
            return {
                "error": "未配置 EXECUTION_ENDPOINT，无法使用 HTTP 执行后端",
                "hint": "请在 .env 配置执行服务地址并重启平台，或将执行方式设为模拟执行。",
            }
        return None

    @bp.get("/api/plan/<plan_id>/execution")
    def api_execution_state(plan_id: str):
        state = _execution_session(plan_id)
        if state is None:
            return jsonify({"error": "尚未开始执行"}), 404
        return jsonify(state)

    def _execution_run_payload(session: dict, record_source: str, settings) -> dict:
        run_id = session["run_id"]
        report = run_report(session, record_source)
        interrupted = was_interrupted(session, record_source)
        downloadable = bool(session.get("finished_at") or interrupted)
        root, source = (None, None)
        if downloadable:
            root, source = AGENT_EXECUTION_MANAGER.run_artifact_root(session, settings)
        files = []
        if root is not None:
            for path in iter_run_artifacts(root):
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                files.append({"path": path.relative_to(root).as_posix(), "size": size})
        archive = session.get("deliverable") or {}
        retryable = AGENT_EXECUTION_MANAGER.can_retry_archive(session, record_source)
        report["resume_url"] = (
            url_for(".api_execution_resume", run_id=run_id)
            if (m5_records.interrupted_task(session) if record_source == "m5" else AGENT_EXECUTION_MANAGER.can_resume(session, record_source)) else None
        )
        report["resumes"] = session.get("resumes", [])
        report["artifacts"] = {
            "status": "available" if files else "missing" if downloadable else "pending",
            "archive_status": archive.get("status"),
            "archive_error": archive.get("error"),
            "delivered": archive.get("status") == "published",
            "partial": bool(files) and interrupted and source == "workspace",
            "archive_retry_url": url_for(".api_execution_archive_retry", run_id=run_id) if retryable else None,
            "source": source,
            "files": files,
            "download_url": url_for(".api_execution_run_artifacts", run_id=run_id) if files else None,
        }
        return report

    @bp.get("/api/execution/runs/<run_id>")
    def api_execution_run(run_id: str):
        settings = load_settings()
        found = AGENT_EXECUTION_MANAGER.get_run(run_id, settings) or m5_records.find_run(run_id)
        if found is None:
            return jsonify({"error": "找不到此 Agent 执行记录", "code": "execution_run_not_found"}), 404
        session, record_source = found
        return jsonify(_execution_run_payload(session, record_source, settings))

    @bp.post("/api/execution/runs/<run_id>/resume")
    def api_execution_resume(run_id: str):
        settings = load_settings()
        found = AGENT_EXECUTION_MANAGER.get_run(run_id, settings) or m5_records.find_run(run_id)
        if not found:
            return jsonify(error="找不到此 Agent 执行记录"), 404
        plan_id = found[0]["plan_id"]
        if found[1] == "m5":
            if plan_locked(plan_id):
                return jsonify(error="演示案例只读"), 403
            try:
                m5_records.update_run(found[0], settings)
            except ExecutionGateError as exc:
                return jsonify(error=str(exc), code="resume_blocked"), 409
            return jsonify(status="waiting_human", run_id=run_id, plan_id=plan_id), 202
        plan = get_store().get(plan_id)
        if plan is None:
            return jsonify(error="原计划不存在"), 404
        if settings.execution_backend != "agent" or plan_locked(plan_id):
            return jsonify(error="只允许在真实 Agent 模式续跑非演示计划。"), 403
        if block := _execution_block(plan, settings):
            return jsonify(block), 400
        configure_agent_execution(settings)
        try:
            state = AGENT_EXECUTION_MANAGER.resume(run_id, plan)
        except ExecutionError as exc:
            return jsonify(error=str(exc), code="resume_blocked"), 409
        return jsonify(state), 202

    @bp.post("/api/execution/runs/<run_id>/archive/retry")
    def api_execution_archive_retry(run_id: str):
        settings = load_settings()
        found = AGENT_EXECUTION_MANAGER.get_run(run_id, settings) or m5_records.find_run(run_id)
        if found is None:
            return jsonify({"error": "找不到此 Agent 执行记录", "code": "execution_run_not_found"}), 404
        if plan_locked(found[0]["plan_id"]):
            return jsonify({"error": "演示案例为只读回放，不能归档。"}), 403
        try:
            if found[1] == "m5":
                if (found[0].get("deliverable") or {}).get("status") != "published":
                    m5_records.update_run(found[0], settings, archive=True)
                result = found
            else:
                result = AGENT_EXECUTION_MANAGER.retry_archive(run_id, settings)
        except ExecutionGateError as exc:
            return jsonify({"error": str(exc), "code": "execution_archive_not_retryable"}), 409
        if result is None:
            return jsonify({"error": "找不到此 Agent 执行记录", "code": "execution_run_not_found"}), 404
        session, record_source = result
        report = _execution_run_payload(session, record_source, settings)
        return jsonify(report), 200 if report["artifacts"]["delivered"] else 500

    @bp.get("/api/execution/runs/<run_id>/artifacts.zip")
    def api_execution_run_artifacts(run_id: str):
        settings = load_settings()
        found = AGENT_EXECUTION_MANAGER.get_run(run_id, settings) or m5_records.find_run(run_id)
        if found is None:
            return jsonify({"error": "找不到此 Agent 执行记录", "code": "execution_run_not_found"}), 404
        session, record_source = found
        if not session.get("finished_at") and not was_interrupted(session, record_source):
            return jsonify({"error": "执行尚未结束", "code": "execution_run_not_finished"}), 409
        root, _ = AGENT_EXECUTION_MANAGER.run_artifact_root(session, settings)
        files = list(iter_run_artifacts(root)) if root is not None else []
        if not files:
            return jsonify({"error": "没有可下载的运行产物", "code": "execution_artifacts_not_found"}), 404
        buffer = io.BytesIO()
        try:
            zip_workspace(root, buffer, files=files)
        except OSError:
            return jsonify({"error": "无法读取运行产物", "code": "execution_artifacts_unavailable"}), 409
        buffer.seek(0)
        return send_file(
            buffer, mimetype="application/zip", as_attachment=True, download_name=f"{run_id}.zip",
        )

    @bp.get("/api/plan/<plan_id>/execution-context")
    def api_execution_context(plan_id: str):
        store = get_store()
        plan = store.get(plan_id)
        if plan is None:
            plan = ensure_plan(plan_id)
        if plan is None:
            return jsonify({"error": "方案不存在或已过期"}), 404
        settings = load_settings()
        simulation = settings.execution_backend not in {"http", "agent"}
        block = _execution_block(plan, settings)
        gate = execution_gate_reason(plan, simulated=simulation)
        http_gate = execution_gate_reason(plan)
        validation = (
            (plan.get("task_decomposition") or {}).get("validation_result") or {}
        )
        demo_locked = plan_locked(plan_id)
        return jsonify(
            {
                "plan_id": plan_id,
                "execution_backend": settings.execution_backend,
                "execution_block": block,
                "execution_gate": gate,
                "http_gate": http_gate,
                "demo_locked": demo_locked,
                "can_approve": bool(
                    http_gate
                    and not block
                    and validation.get("passed") is True
                    and not demo_locked
                ),
                "approval": (plan.get("meta") or {}).get("approval"),
                "resumable_run_id": (
                    AGENT_EXECUTION_MANAGER.latest_resumable_run(plan_id, settings)
                    if settings.execution_backend == "agent" and not demo_locked
                    else None
                ),
            }
        )

    @bp.get("/api/plan/<plan_id>/execution/workspace")
    def api_execution_workspace(plan_id: str):
        state = _execution_session(plan_id)
        if state is None:
            return jsonify({"error": "尚未开始执行"}), 404
        try:
            workspace = _execution_workspace(state)
        except WorkspaceError as exc:
            return jsonify({"error": str(exc)}), 400
        if not workspace.is_dir():
            return (
                jsonify({"error": "工作区不存在（可能已被清理）", "files": []}),
                404,
            )
        files = []
        for current, dirs, names in os.walk(workspace):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for name in sorted(names):
                path = Path(current) / name
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                files.append(
                    {
                        "path": path.relative_to(workspace).as_posix(),
                        "size": size,
                    }
                )
        return jsonify(
            {
                "plan_id": plan_id,
                "run_id": state.get("run_id"),
                "workspace": state.get("workspace"),
                "execution_mode": state.get("execution_mode"),
                "files": files,
            }
        )

    @bp.get("/api/plan/<plan_id>/execution/file")
    def api_execution_file(plan_id: str):
        state = _execution_session(plan_id)
        if state is None:
            return jsonify({"error": "尚未开始执行"}), 404
        try:
            workspace = _execution_workspace(state)
            target = normalize_artifact_path(
                workspace, str(request.args.get("path") or "")
            )
        except WorkspaceError as exc:
            return jsonify({"error": str(exc)}), 400
        if not target.is_file():
            return jsonify({"error": "文件不存在"}), 404
        as_attachment = str(request.args.get("download") or "").lower() in {
            "1",
            "true",
            "yes",
        }
        mimetype = (
            mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        return send_file(
            str(target),
            mimetype=mimetype,
            as_attachment=as_attachment,
            download_name=target.name if as_attachment else None,
        )

    @bp.get("/api/plan/<plan_id>/execution/workspace.zip")
    def api_execution_workspace_zip(plan_id: str):
        state = _execution_session(plan_id)
        if state is None:
            return jsonify({"error": "尚未开始执行"}), 404
        try:
            workspace = _execution_workspace(state)
        except WorkspaceError as exc:
            return jsonify({"error": str(exc)}), 400
        if not workspace.is_dir():
            return jsonify({"error": "工作区不存在（可能已被清理）"}), 404
        buffer = io.BytesIO()
        zip_workspace(workspace, buffer)
        buffer.seek(0)
        return send_file(
            buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"workspace-{plan_id}.zip",
        )

    @bp.post("/api/plan/<plan_id>/execution/start")
    def api_execution_start(plan_id: str):
        store = get_store()
        plan = store.get(plan_id)
        if plan is None:
            return jsonify({"error": "方案不存在或已过期"}), 404
        if plan_locked(plan_id):
            return jsonify({"error": "演示案例为只读回放，不能重新启动执行。"}), 403
        payload = request.get_json(silent=True) or {}
        inject_conflict = bool(payload.get("inject_conflict"))
        settings = load_settings()
        if block := _execution_block(plan, settings):
            return jsonify(block), 400
        if settings.execution_backend == "agent":
            configure_agent_execution(settings)
            EXECUTION_MANAGER.clear(plan_id)
            try:
                state = AGENT_EXECUTION_MANAGER.start(
                    plan_id, plan, inject_conflict=inject_conflict
                )
            except ExecutionGateError as exc:
                return (
                    jsonify(
                        {
                            "error": "计划未通过执行就绪门禁",
                            "detail": str(exc),
                            "code": "plan_not_execution_ready",
                        }
                    ),
                    409,
                )
            except ExecutionError as exc:
                return jsonify({"error": str(exc)}), 400
            return jsonify(state)
        configure_execution_manager(settings)
        AGENT_EXECUTION_MANAGER.clear(plan_id)
        try:
            state = EXECUTION_MANAGER.start(
                plan_id, plan, inject_conflict=inject_conflict
            )
        except ExecutionGateError as exc:
            return (
                jsonify(
                    {
                        "error": "计划未通过执行就绪门禁",
                        "detail": str(exc),
                        "code": "plan_not_execution_ready",
                    }
                ),
                409,
            )
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(state)

    @bp.post("/api/plan/<plan_id>/execution/step")
    def api_execution_step(plan_id: str):
        if plan_locked(plan_id):
            return jsonify({"error": "演示案例为只读回放，不能单步推进执行。"}), 403
        if AGENT_EXECUTION_MANAGER.get(plan_id) is not None:
            return (
                jsonify(
                    {"error": "真实 Agent 在后台自动推进，不需要单步执行；请轮询执行状态。"}
                ),
                409,
            )
        try:
            state = EXECUTION_MANAGER.step(plan_id)
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 409
        return jsonify(state)

    @bp.post("/api/plan/<plan_id>/execution/stop")
    def api_execution_stop(plan_id: str):
        if plan_locked(plan_id):
            return jsonify({"error": "演示案例为只读回放，不能停止或修改执行。"}), 403
        if AGENT_EXECUTION_MANAGER.get(plan_id) is not None:
            try:
                return jsonify(AGENT_EXECUTION_MANAGER.stop(plan_id))
            except ExecutionError as exc:
                return jsonify({"error": str(exc)}), 409
        try:
            state = EXECUTION_MANAGER.stop(plan_id)
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 409
        return jsonify(state)

    @bp.post("/api/plan/<plan_id>/execution/decision")
    def api_execution_decision(plan_id: str):
        if plan_locked(plan_id):
            return jsonify({"error": "演示案例为只读回放，不能提交人工决定。"}), 403
        payload = request.get_json(silent=True) or {}
        option = str(payload.get("option") or "")
        note = str(payload.get("note") or "")[:500]
        if AGENT_EXECUTION_MANAGER.get(plan_id) is not None:
            try:
                return jsonify(
                    AGENT_EXECUTION_MANAGER.decide(plan_id, option, note)
                )
            except ExecutionError as exc:
                return jsonify({"error": str(exc)}), 409
        try:
            state = EXECUTION_MANAGER.decide(plan_id, option, note)
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 409
        return jsonify(state)

    return bp
