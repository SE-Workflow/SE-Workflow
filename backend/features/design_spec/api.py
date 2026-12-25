"""Local, single-process platform adapter for the independently owned A module."""
from __future__ import annotations

import asyncio
import importlib
import json
import io
import logging
import re
import sqlite3
import sys
import threading
import tempfile
import zipfile
from contextlib import suppress
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from flask import Blueprint, jsonify, render_template, request, Response, url_for
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from backend.app.demo_cases import case_for_requirement_run, is_demo_requirement_run

ROOT = Path(__file__).resolve().parents[3]
MODULE_ROOT = Path(__file__).resolve().parent / "engine"
DATA_ROOT = ROOT / "data" / "idea2req_platform"
bp = Blueprint("requirements", __name__)
_lock = threading.RLock()
_active: set[str] = set()
_segments: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Task]] = {}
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
                            ("config", "workflow", "model", "mock", "store", "human", "reports", "state_machine",
                             "approval", "artifacts", "core_human", "inputs", "project_inputs")}
            except ImportError as exc:
                raise RuntimeError("需求模块依赖未安装或版本不兼容，请运行 python -m pip install -r backend/features/design_spec/engine/requirements.txt") from exc
        return _modules


@lru_cache(maxsize=16)
def _store_at(path):
    return modules()["store"].StateStore(path)


def store():
    # Serialize SQLite setup at cold start, including concurrent page polls and first submissions.
    with _lock:
        return _store_at(DATA_ROOT / "workflows.sqlite3")


def checked_id(run_id):
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("流程编号不正确")
    return run_id


def exhausted_call_budget(state, m):
    machine = m["state_machine"]
    if state.stage != machine.Stage.FAILED or not state.recoverable or not machine.is_core(state):
        return None
    group = machine.stage_group(state)
    usage = state.metrics.stage_usage.get(group)
    limit = m["config"].Settings.for_run(state.configuration).workflow.max_stage_calls
    if usage is None or usage.calls < limit:
        return None

    from yaml import YAMLError

    configured_limit = None
    with suppress(OSError, ValueError, YAMLError):
        configured_limit = m["config"].load_settings(MODULE_ROOT / "config" / "settings.yaml").workflow.max_stage_calls
    return {"stage": group, "used": usage.calls, "limit": limit, "configured_limit": configured_limit}


def snapshot(run_id):
    m = modules()
    state = store().load(checked_id(run_id))
    data = state.model_dump(mode="json")
    busy = run_id in _active
    machine = m["state_machine"]
    core = machine.is_core(state)
    legal = m["human"].actions(state)
    result = {"state": data, "actions": list(legal if not busy else ("cancel",) if core and "cancel" in legal else ()),
              "busy": busy, "metrics": m["reports"].metrics(state), "handoff": None,
              "change_requests": m["human"].review_change_requests(state), "profile": "core" if core else "compat",
              "stages": m["core_human"].stage_view(state, busy),
              "can_resume": not busy and state.stage not in machine.WAITING | {machine.Stage.COMPLETED, machine.Stage.CANCELLED},
              "gate": m["core_human"].gate(state) if core else None}
    result["retry_budget"] = exhausted_call_budget(state, m) if result["can_resume"] else None
    demo_case = case_for_requirement_run(run_id)
    if demo_case:
        # 演示案例是只读回放：不提供任何会改变流程状态的操作。
        result["actions"] = ()
        result["can_resume"] = False
        result["demo"] = True
        result["demo_case"] = {
            "id": demo_case.get("id"),
            "title": demo_case.get("title"),
            "summary": demo_case.get("summary"),
            "plan_id": demo_case.get("plan_id"),
            "scope": demo_case.get("scope"),
            "scope_note": demo_case.get("scope_note"),
        }
        plan_id = str(demo_case.get("plan_id") or "").strip()
        if re.fullmatch(r"p[0-9a-f]{32}", plan_id):
            result["handoff"] = {
                "kind": "demo_case",
                "label": "下一步：查看任务分解与编排 →",
                "help": "继续查看该演示案例的任务分解、Agent 编排、真实执行和交付物。",
                "url": f"/result/{plan_id}",
                "plan_id": plan_id,
            }
        else:
            # 旧版 32 位 V1 任务计划结果页已下线，改由已审批设计规格进入 M5 V2 任务分解与编排。
            req_version: int | None = None
            design_version: int | None = None
            if core:
                with suppress(ValueError):
                    handoff = m["artifacts"].handoff_data(state)
                    req_version = handoff.requirements_version
                    design_version = handoff.design_version
            if req_version is not None and design_version is not None:
                next_url = url_for(
                    "planner_page",
                    run=run_id,
                    version=req_version,
                    design=design_version,
                )
            else:
                next_url = url_for("planner_page")
            result["handoff"] = {
                "kind": "demo_case",
                "label": "下一步：进入 M5 V2 任务分解与编排 →",
                "help": "使用该演示案例的已审批 SDD 设计规格，通过 M5 V2 工作流生成任务图与编排。",
                "url": next_url,
                "version": req_version,
                "design_version": design_version,
                "plan_id": None,
            }
        return result
    if core:
        if state.stage == machine.Stage.COMPLETED:
            try:
                m["artifacts"].require_current(state, "handoff")
                handoff = m["artifacts"].handoff_data(state)
            except ValueError:
                pass
            else:
                result["handoff"] = {"kind": state.mode, "version": handoff.requirements_version,
                                     "design_version": handoff.design_version,
                                     "url": url_for("planner_page", run=run_id, version=handoff.requirements_version,
                                                    design=handoff.design_version)}
        return result
    from backend.integrations.se_workflow_studio.source import is_approved_spec
    approved = next((spec for spec in reversed(state.specs) if is_approved_spec(state, spec)), None)
    handoff = None if approved is None else {
        "kind": "model",
        "version": approved.version,
        "url": url_for("decomposition.page", run=state.run_id, version=approved.version),
    }
    return result | {"handoff": handoff}


def background(run_id):
    """Run until A naturally waits for human input, fails, or completes."""
    m = modules()
    # 需求流程可能在另一个进程里创建；恢复运行时（resume/重启后）也必须重新
    # 读取根目录 .env，否则真实模型模式会因为未加载 LLM_API_KEY 而失败。
    m["config"].load_environment()

    async def segment():
        state = store().load(run_id)
        if state.stage in m["state_machine"].WAITING | m["state_machine"].TERMINAL:
            return
        with _lock:
            current_task = asyncio.current_task()
            assert current_task is not None
            _segments[run_id] = (asyncio.get_running_loop(), current_task)
        settings = m["config"].Settings.model_validate(state.configuration)
        client = m["mock"].MockModelClient() if state.mode == "mock" else m["model"].make_openai_client(settings.model)
        try:
            await m["workflow"].Workflow(store(), state, m["model"].ModelGateway(client, settings.model)).run()
        finally:
            await client.close()

    try:
        asyncio.run(segment())
    except (asyncio.CancelledError, m["store"].ConcurrentUpdate):
        pass
    except Exception as exc:
        logging.getLogger(__name__).exception("A module background run failed: %s", run_id)
        with _lock:
            state = store().load(run_id)
            machine = m["state_machine"]
            if state.stage in machine.WAITING | machine.TERMINAL:
                return
            machine.move(state, machine.Stage.FAILED)
            state.recoverable = True
            # Never return upstream exception bodies (which can contain request secrets).
            state.error = f"平台后台运行异常：{type(exc).__name__}；检查依赖、网络与模型配置后重试。"
            store().save(state, "platform_failure", {"message": state.error})
    finally:
        with _lock:
            _segments.pop(run_id, None)
            _active.discard(run_id)


def install_demo_requirements_state(run_id: str, payload: dict) -> dict:
    """把完成的需求流程快照灌入现有 SQLite，作为只读演示数据。

    历史工件展示需要按 ``source_revision`` 读取快照。为了让项目内演示
    不携带完整事件数据库，这里把所有工件的来源修订指向最终快照（最终
    状态仍保留全部版本），从而只需一个快照即可查看各阶段产物。
    """
    m = modules()
    from idea2req.schemas import FlowState, utc_now

    state = FlowState.model_validate(payload)
    final_revision = max(1, int(state.revision or 0))
    state.revision = final_revision
    for artifact in state.artifacts:
        artifact.source_revision = final_revision
    serialized = state.model_dump_json()
    at = utc_now().isoformat()
    records = store()
    with sqlite3.connect(records.path, timeout=10) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("DELETE FROM snapshots WHERE run_id=?", (run_id,))
        db.execute("DELETE FROM runs WHERE run_id=?", (run_id,))
        db.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
            (run_id, final_revision, state.stage.value, at, serialized),
        )
        db.execute(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                final_revision,
                state.stage.value,
                at,
                serialized,
                "demo_snapshot",
                json.dumps({"source": "demo_case"}, ensure_ascii=False),
            ),
        )
    return {
        "run_id": run_id,
        "revision": final_revision,
        "stage": state.stage.value,
    }


def launch(run_id):
    if run_id in _active:
        raise ValueError("此流程正在运行，请勿重复启动")
    _active.add(run_id)
    threading.Thread(target=background, args=(run_id,), daemon=True, name=f"a-{run_id[:8]}").start()


@bp.errorhandler(Exception)
def error(exc):
    if isinstance(exc, RequestEntityTooLarge):
        return jsonify(error="上传超出大小或文件数量限制，请分批或按模块导入"), 413
    if isinstance(exc, BadRequest):
        return jsonify(error="请求格式不正确"), 400
    if isinstance(exc, LookupError):
        return jsonify(error="没有找到该流程"), 404
    if isinstance(exc, (ValueError, RuntimeError)):
        return jsonify(error=str(exc)), 409
    logging.getLogger(__name__).exception("Requirements platform API failed")
    return jsonify(error="平台请求失败，请查看服务端日志。"), 500


@bp.get("/requirements")
def page():
    demo_id = request.args.get("demo")
    if demo_id:
        try:
            from backend.app.main import install_demo_case

            install_demo_case(demo_id)
        except Exception:  # noqa: BLE001 - 页面仍可打开已保存的其他流程
            logging.getLogger(__name__).exception("装入需求演示案例失败：%s", demo_id)
    from backend.app.main import _frontend_index

    return _frontend_index()


@bp.get("/api/requirements/runs")
def runs():
    result = []
    for row in store().runs():
        s = store().load(row["run_id"])
        result.append({**row, "idea": s.raw_idea, "mode": s.mode, "busy": s.run_id in _active})
    return jsonify(runs=result)


@bp.get("/api/requirements/example")
def example():
    try:
        text = (MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
    except OSError:
        text = ""
    return jsonify(text=text)


@bp.post("/api/requirements/documents")
def upload_document():
    inputs = modules()["inputs"]
    files = request.files.getlist("file")
    if len(files) != 1 or not files[0].filename:
        return jsonify(error="请上传一份文档"), 400
    try:
        ref = inputs.import_document(DATA_ROOT, files[0].filename, files[0].stream.read(4 * inputs.MB + 1))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(document_id=ref.input_id, **ref.model_dump(mode="json")), 201


@bp.post("/api/requirements/projects")
def upload_project():
    projects = modules()["project_inputs"]
    request.max_form_parts = projects.MAX_FILES + 2
    archive, files = request.files.getlist("file"), request.files.getlist("files")
    commit = request.form.get("commit")
    try:
        if len(archive) == 1 and not files and archive[0].filename:
            ref = projects.import_zip(DATA_ROOT, archive[0].filename, archive[0].read(), commit)
        elif files and not archive and all(f.filename for f in files):
            ref = projects.import_directory(DATA_ROOT, files, commit, request.form.get("previous_id"))
        else:
            return jsonify(error="请选择一个项目目录或一个 ZIP 文件"), 400
        _, rows = modules()["inputs"].load_input(DATA_ROOT, ref.input_id)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(project_id=ref.input_id, baseline=projects.summary(ref, rows), **ref.model_dump(mode="json")), 201


@bp.post("/api/requirements/runs")
def create():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(error="请输入有效的需求参数"), 400
    documents = payload.get("document_ids", [])
    project = payload.get("project_id")
    if (not isinstance(documents, list) or any(not isinstance(key, str) for key in documents)
            or (project is not None and (not isinstance(project, str) or not project))):
        return jsonify(error="请输入有效的文档或项目编号"), 400
    idea = payload.get("idea", "")
    if documents and isinstance(idea, str) and not idea.strip():
        idea = "根据导入文档整理需求"
    mode = payload.get("mode", "mock")
    request_id = payload.get("request_id")
    if not isinstance(idea, str) or not idea.strip() or len(idea) > 20000:
        raise ValueError("请输入 1–20000 字的产品想法")
    if mode not in {"mock", "model"}:
        raise ValueError("请选择 Mock 或真实模型")
    if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id)):
        raise ValueError("请求编号不正确")
    with _lock:
        m = modules()
        m["config"].load_environment()
        if mode == "model" and not m["config"].api_key():
            raise ValueError("需求模块缺少 MODEL_API_KEY；请配置项目根目录 .env（或 backend/features/design_spec/engine/.env）后重启平台")
        settings = m["config"].load_settings(MODULE_ROOT / "config" / "settings.yaml")
        default_version = settings.workflow.spec_schema_version if settings.workflow.mode == "core" else 1
        version = payload.get("schema_version", default_version)
        if type(version) is not int or version not in (1, 2):
            return jsonify(error="schema_version 必须为整数 1 或 2"), 400
        if version == 2 and settings.workflow.mode != "core":
            return jsonify(error="v2 规格需要 core 六阶段流程"), 409
        settings.workflow.spec_schema_version = version
        requested = payload.get("profile", settings.workflow.profile)
        if requested not in (None, "quick", "standard", "rigorous"):
            return jsonify(error="分析深度须为 quick、standard 或 rigorous"), 400
        if requested and settings.workflow.mode != "core":
            return jsonify(error="分析深度选择需要 core 六阶段流程"), 409
        kind = payload.get("project_kind", "existing" if project else settings.workflow.project_kind)
        if kind not in ("new", "existing"):
            return jsonify(error="无效的项目类型"), 400
        if kind == "existing" and not project:
            return jsonify(error="已有项目必须先导入并完成只读基线分析"), 409
        if kind == "new" and project:
            return jsonify(error="已有项目不能跳过基线分析"), 409
        settings.workflow.project_kind = kind
        settings.workflow.profile = requested
        if mode == "mock" and settings.workflow.mode != "core":
            idea = (MODULE_ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8-sig")
        run_id = uuid5(NAMESPACE_URL, "se-workflow/requirements/" + request_id).hex if request_id else None
        try:
            state = m["workflow"].create_run(store(), idea.strip(), mode, settings, run_id=run_id,
                                             document_ids=documents, project_id=project)
        except sqlite3.IntegrityError:
            if run_id is None:
                raise
            state = store().load(run_id)
            previous = state.configuration.get("workflow", {}).get("profile")
            if (state.raw_idea != idea.strip() or state.mode != mode
                    or ("schema_version" in payload and state.schema_version != version)
                    or requested != previous or state.document_ids != documents or state.project_id != project):
                return jsonify(error="该请求编号已用于其他想法、输入资料、运行模式、分析深度或规格版本"), 409
            return jsonify(run_id=run_id), 202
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
    if is_demo_requirement_run(run_id):
        return jsonify(error="演示案例仅支持只读回放，不能提交人工决定。"), 403
    with _lock:
        checked_id(run_id)
        actor, note = payload.get("actor", ""), payload.get("note", "")
        if (not isinstance(actor, str) or not actor.strip() or len(actor) > 80
                or not isinstance(note, str) or not note.strip() or len(note) > 20_000):
            raise ValueError("请填写操作者和具体说明")
        m = modules()
        records = store()
        state = records.load(run_id)
        action = payload.get("action")
        answers = payload.get("answers", [])
        data_choices = payload.get("data_choices", [])
        cancelling = action == "cancel" and m["state_machine"].is_core(state)
        if run_id in _active and not cancelling:
            raise ValueError("Agent 正在运行，请等待人工节点再提交")
        try:
            if action == "clarify" and not isinstance(answers, list):
                raise ValueError("澄清回答格式不正确")
            if action == "clarify" and not isinstance(data_choices, list):
                raise ValueError("数据选择格式不正确")
            m["human"].respond(records, state, action, actor.strip(), note.strip(), payload.get("version"),
                               issue_id=payload.get("issue_id"), artifact_id=payload.get("artifact_id"),
                               revision=payload.get("revision"), decision_id=payload.get("decision_id"),
                               content=payload.get("content"), answers=answers, data_choices=data_choices)
        except ValueError as exc:
            # The /api/v1 alias runs outside this blueprint's error handler.
            return error(exc)
        if cancelling and run_id in _segments:
            loop, task = _segments[run_id]
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(task.cancel)
        if state.stage not in m["state_machine"].WAITING | m["state_machine"].TERMINAL:
            launch(run_id)
        return jsonify(snapshot(run_id))


@bp.post("/api/requirements/runs/<run_id>/resume")
def resume(run_id):
    if is_demo_requirement_run(run_id):
        return jsonify(error="演示案例仅支持只读回放，不能恢复或重跑流程。"), 403
    with _lock:
        checked_id(run_id)
        if run_id in _active:
            raise ValueError("此流程正在运行")
        m = modules()
        records = store()
        state = records.load(run_id)
        if state.stage == "FAILED":
            body = request.get_json(silent=True) or {}
            options = ("model_timeout", "agenda_time_limit", "max_stage_calls", "max_context_chars")
            overrides = {key: body[key] for key in options if key in body}
            if overrides.get("max_stage_calls") is None and (budget := exhausted_call_budget(state, m)):
                overrides["max_stage_calls"] = budget["configured_limit"]
            m["workflow"].retry_failed(records, state, **overrides)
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
        modules()["reports"].export(state, folder, store())
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    archive.write(path, path.name)
    return Response(buffer.getvalue(), mimetype="application/zip", headers={
        "Content-Disposition": f'attachment; filename="requirements-{run_id[:8]}.zip"'})


@bp.get("/api/requirements/runs/<run_id>/artifacts")
def artifact_list(run_id):
    state = store().load(checked_id(run_id))
    return jsonify(artifacts=[item.model_dump(mode="json") for item in state.artifacts])


@bp.get("/api/requirements/runs/<run_id>/artifacts/<kind>/<int:version>")
def artifact_read(run_id, kind, version):
    records = store()
    state = records.load(checked_id(run_id))
    m = modules()
    item = m["artifacts"].artifact_at(state, kind, version)
    data, body = m["reports"].artifact_document(records, state, item)
    if (fmt := request.args.get("format")) in {"md", "json"}:
        return Response(body if fmt == "md" else m["reports"].json_text(data),
                        mimetype="text/markdown" if fmt == "md" else "application/json",
                        headers={"Content-Disposition": f'attachment; filename="{item.kind}-v{version:03}.{fmt}"'})
    return jsonify(artifact=item.model_dump(mode="json"), content=body, structured_data=data,
                   editable=m["core_human"].editable(kind, data), mode=state.mode)
