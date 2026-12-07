"""Local, single-process platform adapter for the independently owned A module."""
from __future__ import annotations

import asyncio
import importlib
import json
import io
import logging
import re
import sys
import threading
import tempfile
import zipfile
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, Response, url_for

ROOT = Path(__file__).resolve().parent
MODULE_ROOT = ROOT / "01idea2req_project"
DATA_ROOT = ROOT / "data" / "idea2req_platform"
bp = Blueprint("requirements", __name__)
_lock = threading.RLock()
_active: set[str] = set()
_modules = None


def modules():
    global _modules
    with _lock:
        if _modules is None:
            if str(MODULE_ROOT) not in sys.path:
                sys.path.insert(0, str(MODULE_ROOT))
            try:
                for logger_name in ("autogen_core", "autogen_agentchat"):
                    logging.getLogger(logger_name).setLevel(logging.WARNING)
                _modules = {n: importlib.import_module("idea2req." + n) for n in
                            ("config", "workflow", "model", "mock", "store", "human", "reports", "state_machine")}
            except ImportError as exc:
                raise RuntimeError("需求模块依赖未安装或版本不兼容，请运行 python -m pip install -r 01idea2req_project/requirements.txt") from exc
        return _modules


def store():
    return modules()["store"].StateStore(DATA_ROOT / "workflows.sqlite3")


def checked_id(run_id):
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("流程编号不正确")
    return run_id


def snapshot(run_id):
    m = modules()
    state = store().load(checked_id(run_id))
    data = state.model_dump(mode="json")
    from integrations.se_workflow_studio.source import is_approved_spec
    approved = next((spec for spec in reversed(state.specs) if is_approved_spec(state, spec)), None)
    handoff = None if approved is None else {
        "kind": "model",
        "version": approved.version,
        "url": url_for("decomposition.page", run=state.run_id, version=approved.version),
    }
    if handoff is None and state.mode == "mock" and state.stage == "COMPLETED":
        frozen = next((spec for spec in reversed(state.specs)
                       if spec.run_mode == "mock" and spec.status == "frozen" and spec.approval_id), None)
        if frozen is not None:
            handoff = {"kind": "demo", "version": frozen.version,
                       "url": url_for("taskplan_import", task_plan_id="course-demo")}
    # Configuration contains no credentials; API keys never enter workflow state.
    return {"state": data, "actions": list(m["human"].actions(state)),
            "busy": run_id in _active, "metrics": m["reports"].metrics(state), "handoff": handoff}


def background(run_id):
    """Run until A naturally waits for human input, fails, or completes."""
    m = modules()

    async def segment():
        state = store().load(run_id)
        settings = m["config"].Settings.model_validate(state.configuration)
        client = m["mock"].MockModelClient() if state.mode == "mock" else m["model"].make_openai_client(settings.model)
        try:
            await m["workflow"].Workflow(store(), state, m["model"].ModelGateway(client, settings.model)).run()
        finally:
            await client.close()

    try:
        asyncio.run(segment())
    except Exception as exc:
        logging.getLogger(__name__).exception("A module background run failed: %s", run_id)
        with _lock:
            state = store().load(run_id)
            state.failed_stage = state.stage
            state.stage = "FAILED"
            state.recoverable = True
            # Never return upstream exception bodies (which can contain request secrets).
            state.error = f"平台后台运行异常：{type(exc).__name__}；检查依赖、网络与模型配置后重试。"
            store().save(state, "platform_failure", {"message": state.error})
    finally:
        with _lock:
            _active.discard(run_id)


def launch(run_id):
    if run_id in _active:
        raise ValueError("此流程正在运行，请勿重复启动")
    _active.add(run_id)
    threading.Thread(target=background, args=(run_id,), daemon=True, name=f"a-{run_id[:8]}").start()


@bp.errorhandler(Exception)
def error(exc):
    if isinstance(exc, LookupError):
        return jsonify(error="没有找到该流程"), 404
    if isinstance(exc, (ValueError, RuntimeError)):
        return jsonify(error=str(exc)), 409
    logging.getLogger(__name__).exception("Requirements platform API failed")
    return jsonify(error="平台请求失败，请查看服务端日志。"), 500


@bp.get("/requirements")
def page():
    return render_template("requirements.html")


@bp.get("/api/requirements/runs")
def runs():
    result = []
    for row in store().runs():
        s = store().load(row["run_id"])
        result.append({**row, "idea": s.raw_idea, "mode": s.mode, "busy": s.run_id in _active})
    return jsonify(runs=result)


@bp.post("/api/requirements/runs")
def create():
    payload = request.get_json(silent=True) or {}
    idea = payload.get("idea", "")
    mode = payload.get("mode", "mock")
    if not isinstance(idea, str) or not idea.strip() or len(idea) > 20000:
        raise ValueError("请输入 1–20000 字的产品想法")
    if mode not in {"mock", "model"}:
        raise ValueError("请选择 Mock 或真实模型")
    with _lock:
        m = modules()
        m["config"].load_environment()
        if mode == "model" and not m["config"].api_key():
            raise ValueError("需求模块缺少 MODEL_API_KEY；请配置 01idea2req_project/.env 后重启平台")
        settings = m["config"].load_settings(MODULE_ROOT / "config" / "settings.yaml")
        if mode == "mock":
            # A's replay model only understands this fixture; do not label a custom
            # product as though it had been analyzed by the course fixture.
            idea = (MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
        state = m["workflow"].create_run(store(), idea.strip(), mode, settings)
        launch(state.run_id)
        return jsonify(run_id=state.run_id), 202


@bp.get("/api/requirements/runs/<run_id>")
def read(run_id):
    with _lock:
        return jsonify(snapshot(run_id))


@bp.get("/api/requirements/runs/<run_id>/events")
def events(run_id):
    checked_id(run_id)
    store().load(run_id)
    after = request.args.get("after", 0, type=int)
    result = [e for e in store().events(run_id) if e["revision"] > after
              and e["kind"] not in {"team_state", "team_snapshot"}]
    return jsonify(events=result[-300:])


@bp.post("/api/requirements/runs/<run_id>/respond")
def respond(run_id):
    payload = request.get_json(silent=True) or {}
    with _lock:
        checked_id(run_id)
        if run_id in _active:
            raise ValueError("Agent 正在运行，请等待人工节点再提交")
        actor, note = payload.get("actor", ""), payload.get("note", "")
        if not isinstance(actor, str) or not actor.strip() or not isinstance(note, str) or not note.strip():
            raise ValueError("请填写操作者和具体说明")
        m = modules()
        state = store().load(run_id)
        m["human"].respond(store(), state, payload.get("action"), actor.strip(), note.strip(), payload.get("version"))
        if state.stage not in m["state_machine"].WAITING | m["state_machine"].TERMINAL:
            launch(run_id)
        return jsonify(snapshot(run_id))


@bp.post("/api/requirements/runs/<run_id>/resume")
def resume(run_id):
    with _lock:
        checked_id(run_id)
        if run_id in _active:
            raise ValueError("此流程正在运行")
        m = modules()
        state = store().load(run_id)
        if state.stage == "FAILED":
            m["workflow"].retry_failed(store(), state)
        if state.stage in m["state_machine"].WAITING | m["state_machine"].TERMINAL:
            raise ValueError("当前节点需要人工处理，或流程已经结束")
        launch(run_id)
        return jsonify(run_id=run_id), 202


@bp.get("/api/requirements/runs/<run_id>/spec.<fmt>")
def download(run_id, fmt):
    state = store().load(checked_id(run_id))
    if not state.specs:
        raise ValueError("规格尚未生成")
    version = request.args.get("version", type=int)
    if "version" in request.args and version is None:
        raise ValueError("规格版本必须为整数")
    spec = next((s for s in state.specs if s.version == version), None) if version is not None else state.specs[-1]
    if spec is None:
        raise ValueError("没有找到该规格版本")
    if fmt == "json":
        body, mime = spec.model_dump_json(indent=2), "application/json"
    elif fmt == "md":
        body, mime = modules()["reports"].srs_markdown(spec, state.specs), "text/markdown"
    else:
        raise ValueError("仅支持 md 或 json")
    return Response(body, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="SRS-{spec.version:03}.{fmt}"'})


@bp.get("/api/requirements/runs/<run_id>/artifacts.zip")
def artifacts(run_id):
    """Use A's own exporter so every available stage artifact stays consistent."""
    state = store().load(checked_id(run_id))
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="idea2req-export-") as directory:
        folder = Path(directory)
        modules()["reports"].export(state, folder)
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    archive.write(path, path.name)
    return Response(buffer.getvalue(), mimetype="application/zip", headers={
        "Content-Disposition": f'attachment; filename="requirements-{run_id[:8]}.zip"'})
