"""SE Workflow Studio 入口（V5）。

启动：
    pip install -r requirements.txt
    copy .env.example .env   # 填入自己的 LLM_API_KEY
    python app.py

页面：
    GET  /                     输入页（需求 + 示例 + LLM 配置状态）
    POST /analyze              提交需求 → 生成工作流程图 → 跳转结果页
    GET  /result/<plan_id>     结果页（工作流程图 / 任务分解 / 编排文档）
    GET  /result/<plan_id>/orchestration-report  React 排期报告页（结果页 iframe / 新窗口共用）
    GET  /settings             LLM 配置状态 / 测试连接 / Prompt 预览

API：
    POST /api/analyze          生成方案（JSON）
    GET  /api/plan/<plan_id>   读取方案
    GET  /api/plan/<plan_id>/orchestration  当前任务图的编排快照
    GET  /api/plan/<plan_id>/orchestration-report  React 报告页数据
    GET/PUT /api/plan/<plan_id>/document    读取 / 保存编排文档
    POST /api/plan/<plan_id>/document/regenerate  重新生成编排文档
    POST /api/plan/<plan_id>/execution/start|step|stop|decision  任务执行
    PUT  /api/plan/<plan_id>   保存网页编辑后的方案
    POST /api/llm/test         测试 LLM 连通性
    GET  /api/settings         配置状态（Key 已掩码）
    GET  /api/health           健康检查
"""

from __future__ import annotations

import copy
import io
import json
import logging
import os
import mimetypes
import re
from datetime import datetime
from html import escape as html_escape
from pathlib import Path

from flask import (
    Flask,
    Response,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)

from backend.shared.config import (
    AGENTS,
    EXAMPLES,
    MAX_TASKS,
    MIN_TASKS,
    PROMPT_VERSION,
    ROOT,
    agent_catalog_text,
    build_decompose_messages,
    build_orchestrate_messages,
    load_settings,
)
from backend.shared.engine import (
    PipelineError,
    PlanStore,
    ValidationError,
    build_view,
    generate,
    validate_saved_plan,
)
from backend.shared.engine.llm_client import LLMClient, LLMError
from backend.shared.engine.schema import COURSE_DEMO_LABEL, plan_design_handoff
from backend.shared.engine.store import StoreConflictError
from backend.shared.engine.taskplan_bridge import plan_from_taskplan
from backend.shared.engine.agent_document import generate_agent_document, needs_agent_document
from backend.shared.engine.execution_runtime import (
    EXECUTION_MANAGER,
    ExecutionError,
    ExecutionGateError,
    configure_execution_manager,
    execution_gate_reason,
)
from backend.shared.engine.agent_execution import (
    AGENT_EXECUTION_MANAGER,
    configure_agent_execution,
)
from backend.shared.engine.agent_workspace import (
    IGNORED_DIRS,
    WorkspaceError,
    normalize_artifact_path,
    zip_workspace,
)
from backend.shared.engine.orchestrator_bridge import (
    ExternalOrchestrationError,
    ensure_schedule_snapshot,
    external_snapshot,
    orchestrate_from_plan,
    report_payload,
    render_report,
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
LOGGER = logging.getLogger(__name__)

app = Flask(
    __name__,
    template_folder=str(ROOT / "frontend" / "templates"),
    static_folder=str(ROOT / "frontend" / "static"),
    static_url_path="/static",
)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["JSON_SORT_KEYS"] = False

store = PlanStore()
FRONTEND_DIST = ROOT / "frontend" / "dist"
QUALITY_SUMMARY_FILE = ROOT / "data" / "quality_gate" / "latest.json"


def _frontend_index():
    return send_from_directory(FRONTEND_DIST, "index.html", max_age=0)


def _source_design_for_plan(plan: dict) -> dict | None:
    source = (plan.get("task_decomposition") or {}).get("source")
    context = source.get("context") if isinstance(source, dict) else None
    handoff = (
        context.get("design_handoff") if isinstance(context, dict) else None
    )
    if not isinstance(handoff, dict):
        return None
    run_id = str(handoff.get("workflow_id") or "")
    version = str(handoff.get("design_version") or "")
    label = str(
        handoff.get("design_artifact_id")
        or (f"设计 V{version}" if version else "")
    )
    url = ""
    if re.fullmatch(r"[0-9a-f]{32}", run_id) and re.fullmatch(
        r"[1-9]\d*", version
    ):
        url = (
            f"/api/requirements/runs/{run_id}/artifacts/design/{version}"
            "?format=md"
        )
    return {"label": label, "url": url}


def _quality_summary() -> dict:
    if not QUALITY_SUMMARY_FILE.is_file():
        return {"available": False}
    try:
        payload = json.loads(QUALITY_SUMMARY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False, "error": "门禁统计文件无法读取"}
    if not isinstance(payload, dict):
        return {"available": False, "error": "门禁统计文件格式无效"}
    return {"available": True, **payload}


def _public_demo_cases() -> list[dict]:
    cases = []
    for case in list_demo_cases():
        steps = case.get("steps")
        cases.append(
            {
                "id": case["id"],
                "title": case.get("title") or case["id"],
                "summary": case.get("summary") or "",
                "steps": [str(step) for step in steps] if isinstance(steps, list) else [],
                "deliverable_label": case.get("deliverable_label") or "可运行交付物",
            }
        )
    return cases

from backend.features.design_spec.api import bp as requirements_blueprint, install_demo_requirements_state
from backend.app.demo_cases import (
    case_for_plan,
    demo_case_for_plan,
    get_demo_case,
    is_demo_plan,
    list_demo_cases,
)
from backend.integrations.se_workflow_studio import (
    DEMO_ID as TASK_DECOMPOSITION_DEMO_ID,
    TaskServiceError,
    install as install_task_decomposition,
    load_demo_plan,
    panel_context_for_plan,
)

app.register_blueprint(requirements_blueprint)


def install_demo_case(case_id: str) -> dict:
    """把一个项目内演示案例装入既有存储（只读回放数据）。"""
    case = get_demo_case(case_id)
    if case is None:
        raise ValueError("演示案例不存在")
    directory = ROOT / str(case.get("directory") or f"demo_cases/{case['id']}")

    requirement_run_id = str(case.get("requirement_run_id") or "").strip()
    requirement_file = directory / "requirements_state.json"
    if requirement_run_id and requirement_file.is_file():
        payload = json.loads(requirement_file.read_text(encoding="utf-8-sig"))
        install_demo_requirements_state(requirement_run_id, payload)

    plan_id = str(case.get("plan_id") or "").strip()
    plan_file = directory / "plan.json"
    if plan_id and plan_file.is_file():
        plan = json.loads(plan_file.read_text(encoding="utf-8-sig"))
        if not isinstance(plan, dict) or not plan.get("nodes"):
            raise ValueError("演示案例计划文件不完整")
        meta = dict(plan.get("meta") or {})
        meta["demo_case"] = case["id"]
        meta["plan_id"] = plan_id
        plan["meta"] = meta
        store.save(plan_id, plan)

    execution_file = directory / "execution.json"
    if plan_id and execution_file.is_file():
        execution = json.loads(execution_file.read_text(encoding="utf-8-sig"))
        if not isinstance(execution, dict) or not execution.get("tasks"):
            raise ValueError("演示案例执行记录不完整")
        execution["plan_id"] = plan_id
        if case.get("workspace"):
            execution["workspace"] = str(case["workspace"])
        AGENT_EXECUTION_MANAGER.register_snapshot(plan_id, execution)
    return case


def _ensure_demo_plan(plan_id: str) -> dict | None:
    """直接访问演示计划时按需装入案例数据。"""
    case = next(
        (item for item in list_demo_cases() if item.get("plan_id") == plan_id),
        None,
    )
    if case is None:
        return None
    try:
        install_demo_case(case["id"])
    except Exception:  # noqa: BLE001 - 展示页应回退到正常错误页
        LOGGER.exception("按需装入演示案例失败：%s", case["id"])
        return None
    return store.get(plan_id)


def _demo_plan_locked(plan_id: str) -> bool:
    return case_for_plan(plan_id) is not None or is_demo_plan(store.get(plan_id))


def _prepare_result_plan(plan_id: str) -> tuple[dict | None, dict | None]:
    """Load the plan and make sure the result page has its snapshots ready."""
    plan = store.get(plan_id)
    if plan is None:
        plan = _ensure_demo_plan(plan_id)
    if plan is None:
        return None, None
    demo_case = demo_case_for_plan(plan)
    if demo_case is not None and AGENT_EXECUTION_MANAGER.get(plan_id) is None:
        try:
            install_demo_case(demo_case["id"])
            plan = store.get(plan_id) or plan
        except Exception:  # noqa: BLE001 - 页面仍可展示计划
            LOGGER.exception("演示案例执行记录装入失败：%s", plan_id)
    snapshot = plan.get("orchestration")
    needs_snapshot = (
        not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
    )
    plan = ensure_schedule_snapshot(plan)
    if needs_snapshot and plan.get("orchestration"):
        store.save(plan_id, plan)
    if needs_agent_document(plan):
        plan["agent_document"] = generate_agent_document(plan)
        store.save(plan_id, plan)
    return plan, demo_case


# ----------------------------------------------------------------------
# 页面辅助
# ----------------------------------------------------------------------
def _base_context(**extra) -> dict:
    settings = load_settings()
    context = {
        "examples": EXAMPLES,
        "settings": settings.public(),
        "prompt_version": PROMPT_VERSION,
    }
    context.update(extra)
    return context


def _index_page(*, error: str = "", requirement: str = "", status: int = 200):
    return (
        render_template(
            "app/message.html",
            **_base_context(title="请从需求规格继续", message=error or "请先完成需求规格，再继续任务分解。"),
        ),
        status,
    )


def _remember(plan: dict, plan_id: str | None = None) -> str:
    plan_id = plan_id or store.new_id()
    # 返回值与持久化副本保持一致：POST /api/analyze 的 plan 和 GET 读回结果
    # 必须指向同一个 plan_id，否则调用方无法用响应中的方案直接做幂等比较。
    plan.setdefault("meta", {})["plan_id"] = plan_id
    store.save(plan_id, plan)
    return plan_id


install_task_decomposition(
    app,
    save_plan=_remember,
    get_plan=lambda plan_id: store.get(plan_id),
    frontend_index=_frontend_index,
)


@app.get("/tools/taskplan/<task_plan_id>/import")
def taskplan_import(task_plan_id: str):
    """导入固定演示计划（真实生成走 /tools/planner/decomposition）。"""
    is_demo = task_plan_id == TASK_DECOMPOSITION_DEMO_ID
    if not is_demo:
        return (
            render_template(
                "app/message.html",
                title="没有找到任务计划",
                message="请回到任务分解板块重新生成。",
                settings=load_settings().public(),
            ),
            404,
        )
    try:
        task_plan = load_demo_plan()
    except TaskServiceError as exc:
        return (
            render_template(
                "app/message.html",
                title="无法读取任务计划",
                message=str(exc),
                settings=load_settings().public(),
            ),
            exc.status,
        )
    try:
        plan = plan_from_taskplan(task_plan)
        if is_demo:
            plan["meta"]["mock_demo"] = True
            plan["meta"]["engine_label"] = COURSE_DEMO_LABEL
    except (ValueError, KeyError) as exc:
        LOGGER.exception("TaskPlan 转 Studio plan 失败")
        return (
            render_template(
                "app/message.html",
                title="任务计划无法导入",
                message=f"任务计划数据不完整：{exc}",
                settings=load_settings().public(),
            ),
            400,
        )
    plan_id = _remember(plan)
    return redirect(url_for("result", plan_id=plan_id, _anchor="decompose"))


def _error_response(exc: Exception, *, want_json: bool, status: int = 500):
    if isinstance(exc, (PipelineError, ValidationError)):
        message = exc.message
        hint = getattr(exc, "hint", "")
        detail = getattr(exc, "detail", "")
        status = getattr(exc, "status", status)
    elif isinstance(exc, LLMError):
        message = exc.message
        hint = exc.hint
        detail = exc.detail
        status = 502
    else:
        message = "生成失败，请稍后重试。"
        hint = ""
        detail = str(exc)
    LOGGER.exception("生成工作流程图失败")
    if want_json:
        return jsonify({"error": message, "hint": hint, "detail": detail}), status
    text = message + (f"\n{hint}" if hint else "")
    return _index_page(error=text, status=status)


def _is_api() -> bool:
    return request.path.startswith("/api/")


# ----------------------------------------------------------------------
# 页面路由
# ----------------------------------------------------------------------
@app.get("/")
def index():
    return _frontend_index()


@app.get("/demo/<case_id>")
def demo_case_entry(case_id: str):
    try:
        case = install_demo_case(case_id)
    except ValueError:
        return (
            render_template(
                "app/message.html",
                title="演示案例不存在",
                message="请回到首页选择可用的演示案例。",
                settings=load_settings().public(),
            ),
            404,
        )
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("装入演示案例失败：%s", case_id)
        return (
            render_template(
                "app/message.html",
                title="演示案例暂时无法打开",
                message=f"案例数据装入失败：{str(exc)[:300]}",
                settings=load_settings().public(),
            ),
            500,
        )
    run_id = str(case.get("requirement_run_id") or "").strip()
    if run_id:
        return redirect(f"/requirements?demo={case['id']}&stage=discussion#{run_id}")
    plan_id = str(case.get("plan_id") or "").strip()
    if plan_id:
        return redirect(f"/result/{plan_id}#decompose")
    return redirect(url_for("index"))


def _planner_home(*, form: dict | None = None, error: str = ""):
    """任务与编排首页：输入框 + 最近计划，工作台作为生成后的落点。"""
    from backend.integrations.se_workflow_studio import taskplan_console as console

    return render_template(
        "app/planner_home.html",
        settings=load_settings().public(),
        form=form or console.default_form(),
        plans=store.recent()[:12],
        granularities=("coarse", "medium", "fine"),
        error=error,
    )


def _planner_context_payload() -> dict:
    from backend.integrations.se_workflow_studio import taskplan_console as console

    return {
        "form": console.default_form(),
        "granularities": [
            {"value": "coarse", "label": "粗粒度（模块级任务）"},
            {"value": "medium", "label": "中粒度（默认）"},
            {"value": "fine", "label": "细粒度（子任务更多）"},
        ],
        "input_modes": [
            {"value": "auto", "label": "自动识别 Markdown / 交接 JSON"},
            {"value": "markdown", "label": "按设计规格 Markdown 处理"},
            {"value": "handoff", "label": "按模块 1 交接 JSON 处理"},
        ],
        "max_chars": console.MAX_INPUT_CHARS,
        "plans": [
            {
                "plan_id": row["id"],
                "title": row.get("title") or "未命名任务",
                "demo": bool(row.get("demo")),
            }
            for row in store.recent()[:12]
        ],
    }


def _planner_generation_attempt() -> tuple[dict, str | None, str, int]:
    from backend.integrations.se_workflow_studio import taskplan_console as console

    form = console.parse_form()
    try:
        uploaded_text, uploaded_name = console.read_upload()
        bundle, _input_kind = console.generate_bundle(
            form,
            uploaded_text=uploaded_text,
            uploaded_name=uploaded_name,
        )
        plan = plan_from_taskplan(bundle.task_plan)
        plan_id = _remember(plan)
    except console.ConsoleError as exc:
        return form, None, exc.message, exc.status
    except ValueError as exc:
        return form, None, f"设计规格无法生成任务计划：{str(exc)[:500]}", 400
    except Exception as exc:  # noqa: BLE001 - 页面给出可诊断错误
        return form, None, f"生成失败：{str(exc)[:500]}", 500
    return form, plan_id, "", 200


@app.get("/tools/planner")
def planner_page():
    if request.args.get('run') and request.args.get('version'):
        return redirect(url_for('decomposition.page', run=request.args['run'], version=request.args['version'],
                                design=request.args.get('design')))
    if request.args.get('task_plan'):
        return redirect(url_for('taskplan_import', task_plan_id=request.args['task_plan']))
    requested = request.args.get('plan_id')
    if requested:
        return redirect(url_for('result', plan_id=requested, _anchor='decompose'))
    return _frontend_index()


@app.post("/tools/planner")
def planner_generate():
    """统一入口：模块 1 SDD、自定义规格或交接 JSON → 任务计划 → 工作台。"""
    form, plan_id, error, status = _planner_generation_attempt()
    if error:
        return _planner_home(form=form, error=error), status
    response = redirect(url_for("result", plan_id=plan_id, _anchor="decompose"))
    response.set_cookie("last_task_plan", plan_id, max_age=30 * 24 * 3600)
    return response


@app.get("/api/planner/context")
def api_planner_context():
    return jsonify(_planner_context_payload())


@app.post("/api/planner/generate")
def api_planner_generate():
    _, plan_id, error, status = _planner_generation_attempt()
    if error:
        return jsonify(error=error), status
    response = jsonify(
        plan_id=plan_id,
        redirect=url_for("result", plan_id=plan_id, _anchor="decompose"),
    )
    response.set_cookie("last_task_plan", plan_id, max_age=30 * 24 * 3600)
    return response


@app.post("/tools/planner/from-spec")
def planner_from_spec():
    """Web 端直接输入通用设计规格正文，走 M5（不依赖模块 1 审批）。"""
    spec_text = (request.form.get("spec_text") or "").strip()
    source_name = (request.form.get("source_name") or "spec.md").strip() or "spec.md"
    project_name = (request.form.get("project_name") or "").strip()
    if not spec_text:
        return (
            render_template(
                "features/task_planning/tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error="请粘贴设计规格正文。",
            ),
            400,
        )
    if len(spec_text) > 2_000_000:
        return (
            render_template(
                "features/task_planning/tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error="设计规格正文过长（上限 2000000 字符）。",
            ),
            400,
        )
    try:
        import backend.features.task_planning.adapter  # noqa: F401

        import json

        from spec2plan.pipeline import GenerationOptions
        from taskplan_service import service

        acceptance_raw = (request.form.get("acceptance_contract") or "").strip()
        acceptance_contract = json.loads(acceptance_raw) if acceptance_raw else None
        if acceptance_contract is not None and not isinstance(acceptance_contract, dict):
            raise ValueError("人工验收契约必须是 JSON 对象。")
        bundle = service.generate_from_spec(
            spec_text,
            project_name=project_name,
            source_name=source_name,
            options=GenerationOptions(
                project=project_name,
                acceptance_contract=acceptance_contract,
                acceptance_contract_label="Web 入口人工验收契约"
                if acceptance_contract
                else "",
            ),
        )
        plan = plan_from_taskplan(bundle.task_plan)
    except Exception as exc:  # noqa: BLE001 - 页面给出可诊断错误
        return (
            render_template(
                "features/task_planning/tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error=f"设计规格无法生成 TaskPlan：{str(exc)[:500]}",
            ),
            400,
        )
    return redirect(url_for("result", plan_id=_remember(plan), _anchor="decompose"))


@app.get("/testing")
def testing_page():
    return _frontend_index()


@app.get("/api/testing/summary")
def api_testing_summary():
    return jsonify(_quality_summary())


@app.get("/api/demo-cases")
def api_demo_cases():
    return jsonify(cases=_public_demo_cases())


@app.post("/analyze")
def analyze_route():
    requirement = (request.form.get("requirement") or "").strip()
    force_mock = (request.form.get("mode") or "").strip().lower() == "mock"
    if not requirement:
        return _index_page(error="请先在需求工作页输入需求内容。", status=400)
    try:
        plan = generate(requirement, force_mock=force_mock)
    except Exception as exc:  # noqa: BLE001 - 统一转成页面友好提示
        return _error_response(exc, want_json=False)
    return redirect(url_for("result", plan_id=_remember(plan)))


@app.get("/result/<plan_id>")
def result(plan_id: str):
    plan, _demo_case = _prepare_result_plan(plan_id)
    if plan is None:
        return (
            render_template(
                "app/message.html",
                title="方案已过期",
                message="该方案不存在或已被清理，请回到首页重新输入需求生成。",
                settings=load_settings().public(),
            ),
            404,
        )
    response = make_response(_frontend_index())
    response.set_cookie('last_task_plan', plan_id, max_age=30*24*3600, httponly=True, samesite='Lax')
    return response


def _orchestration_report_result(plan_id: str):
    """加载 plan 并计算报告结果，返回 (result, kind, exception)。"""
    plan = store.get(plan_id)
    if plan is None:
        return None, "missing", None
    try:
        snapshot = plan.get("orchestration")
        needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
        plan = ensure_schedule_snapshot(plan)
        if needs_snapshot and plan.get("orchestration"):
            store.save(plan_id, plan)
        return orchestrate_from_plan(plan), "", None
    except ExternalOrchestrationError as exc:
        LOGGER.warning("生成 Agent 编排报告失败：%s", exc.message)
        return None, "external", exc
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("生成 Agent 编排报告失败")
        return None, "internal", exc


@app.get("/result/<plan_id>/orchestration-report")
def orchestration_report_page(plan_id: str):
    """结果页排期 Tab 与“新窗口打开”共用的独立 React 报告页。"""
    plan = store.get(plan_id)
    if plan is None:
        return (
            render_template(
                "app/message.html",
                title="方案已过期",
                message="该方案不存在或已被清理，请回到首页重新输入需求生成。",
                settings=load_settings().public(),
            ),
            404,
        )
    return _frontend_index()


@app.get("/api/plan/<plan_id>/orchestration-report")
def api_plan_orchestration_report(plan_id: str):
    """React 报告页使用的数据接口；字段与旧 HTML 报告内嵌 DATA 一致。"""
    result, kind, exc = _orchestration_report_result(plan_id)
    if kind == "missing":
        return jsonify({"error": "方案不存在或已过期"}), 404
    if kind == "external":
        return jsonify({**exc.as_dict(), "error": exc.message}), 502
    if kind == "internal":
        return jsonify({"error": "生成 Agent 编排报告失败", "detail": str(exc)[:400]}), 500
    report = jsonify(report_payload(result))
    report.headers["Cache-Control"] = "no-store"
    return report


@app.get("/api/plan/<plan_id>/orchestration-report.html")
def orchestration_report(plan_id: str):
    """保留给 v1 API 和已有脚本的完整 HTML 报告。"""
    result, kind, exc = _orchestration_report_result(plan_id)
    if kind == "missing":
        return Response(
            "<h1>方案不存在或已过期</h1>",
            status=404,
            mimetype="text/html; charset=utf-8",
        )
    if kind == "external":
        return Response(
            "<h1>Agent 编排报告生成失败</h1><p>"
            + html_escape(exc.message + (f"；{exc.hint}" if exc.hint else ""))
            + "</p>",
            status=502,
            mimetype="text/html; charset=utf-8",
        )
    if kind == "internal":
        return Response(
            "<h1>Agent 编排报告生成失败</h1><p>"
            + html_escape(str(exc)[:400])
            + "</p>",
            status=500,
            mimetype="text/html; charset=utf-8",
        )
    html = render_report(result)
    return Response(
        html,
        mimetype="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/plan/<plan_id>/orchestration")
def api_plan_orchestration(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    snapshot = plan.get("orchestration")
    needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
    plan = ensure_schedule_snapshot(plan)
    if needs_snapshot and plan.get("orchestration"):
        store.save(plan_id, plan)
    try:
        result = orchestrate_from_plan(plan)
    except ExternalOrchestrationError as exc:
        return jsonify({**exc.as_dict(), "error": exc.message}), 502
    return jsonify(external_snapshot(result))


def _settings_prompts() -> dict:
    decompose_messages = build_decompose_messages(
        "（示例需求）我要做一个小红书",
        agent_catalog_text(),
        MIN_TASKS,
        MAX_TASKS,
    )
    orchestrate_messages = build_orchestrate_messages(
        "（示例需求）我要做一个小红书",
        '[{"id":"T01","name":"需求澄清","module":"规划","priority":"P0","effort":2,"suggested_agent":"pm"}]',
        agent_catalog_text(),
    )
    return {
        "prompt_version": PROMPT_VERSION,
        "decompose": {
            "system": decompose_messages[0]["content"],
            "user": decompose_messages[1]["content"],
        },
        "orchestrate": {
            "system": orchestrate_messages[0]["content"],
            "user": orchestrate_messages[1]["content"],
        },
    }


@app.get("/settings")
def settings_page():
    return _frontend_index()


@app.get("/assets/<path:filename>")
def frontend_asset(filename: str):
    return send_from_directory(FRONTEND_DIST / "assets", filename, max_age=31536000)


# ----------------------------------------------------------------------
# JSON API
# ----------------------------------------------------------------------
@app.post("/api/analyze")
def api_analyze():
    payload = request.get_json(silent=True) or {}
    requirement = (payload.get("requirement") or "").strip()
    mock_value = payload.get("mock")
    force_mock = (
        mock_value is True
        or str(mock_value).strip().lower() in {"1", "true", "yes"}
        or str(payload.get("mode") or "").lower() == "mock"
    )
    if not requirement:
        return jsonify({"error": "requirement 不能为空", "hint": "请传入需求文本。"}), 400
    try:
        plan = generate(requirement, force_mock=force_mock)
    except Exception as exc:  # noqa: BLE001
        return _error_response(exc, want_json=True)
    plan_id = _remember(plan)
    return jsonify({"plan_id": plan_id, "plan": plan}), 200


@app.get("/api/plan/<plan_id>")
def api_get_plan(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        plan = _ensure_demo_plan(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    snapshot = plan.get("orchestration")
    needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
    plan = ensure_schedule_snapshot(plan)
    if needs_snapshot and plan.get("orchestration"):
        store.save(plan_id, plan)
    if needs_agent_document(plan):
        plan["agent_document"] = generate_agent_document(plan)
        store.save(plan_id, plan)
    return jsonify({"plan_id": plan_id, "plan": plan})


@app.get("/api/plan/<plan_id>/task-decomposition")
def api_plan_task_decomposition(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        plan = _ensure_demo_plan(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    context = panel_context_for_plan(plan)
    task_plan_id = context.get("plan_id") or ""
    downloads = None
    if task_plan_id:
        downloads = {
            "tasks_md": url_for(
                "decomposition.download",
                plan_id=task_plan_id,
                fmt="md",
                doc="tasks",
            ),
            "orchestration_md": url_for(
                "decomposition.download",
                plan_id=task_plan_id,
                fmt="md",
                doc="orchestration",
            ),
            "json": url_for(
                "decomposition.download",
                plan_id=task_plan_id,
                fmt="json",
            ),
        }
    return jsonify(
        {
            "plan_id": plan_id,
            "task_plan_id": task_plan_id,
            "task_plan": context.get("plan"),
            "is_demo": bool(context.get("is_demo")),
            "demo_available": bool(context.get("demo_available")),
            "design": context.get("design"),
            "design_notice": context.get("design_notice"),
            "error": context.get("error") or "",
            "origin": "result",
            "demo_locked": bool(
                demo_case_for_plan(plan) or is_demo_plan(plan)
            ),
            "downloads": downloads,
            "import_url": url_for("planner_page"),
            "demo_plan_url": url_for(
                "planner_page",
                task_plan="course-demo",
                _anchor="task-decomposition",
            ),
        }
    )


@app.get("/api/plan/<plan_id>/graph-context")
def api_plan_graph_context(plan_id: str):
    plan, demo_case = _prepare_result_plan(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    demo_locked = bool(
        demo_case
        or is_demo_plan(plan)
        or case_for_plan(plan_id) is not None
    )
    return jsonify(
        {
            "plan_id": plan_id,
            "plan": plan,
            "view": build_view(plan),
            "agents_catalog": [
                {"id": agent_id, **meta} for agent_id, meta in AGENTS.items()
            ],
            "read_only": demo_locked,
            "demo_locked": demo_locked,
            "demo_case": demo_case,
            "task_projects": store.recent(),
        }
    )


@app.route("/api/plan/<plan_id>", methods=["PUT", "POST"])
def api_save_plan(plan_id: str):
    original = store.get(plan_id)
    if original is None:
        return jsonify({"error": "方案不存在或已过期，无法保存"}), 404
    if is_demo_plan(original) or case_for_plan(plan_id) is not None:
        return jsonify({"error": "演示案例为只读回放，不能修改方案。"}), 403
    task_plan = original.get("task_decomposition") or {}
    if isinstance(task_plan, dict) and (task_plan.get("lifecycle") or {}).get("frozen"):
        return jsonify({"error": "TaskPlan 已冻结，不能编辑；请创建新修订版"}), 409
    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"error": "请求体必须是 JSON"}), 400
    # 前端/外部调用方可能只回传 nodes/edges 等图字段；TaskPlan 快照必须
    # 以服务端当前版本为准继承，否则保存后统一 API 会读到旧版或直接 404。
    payload_plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else payload
    if (
        isinstance(payload_plan, dict)
        and not isinstance(payload_plan.get("task_decomposition"), dict)
        and isinstance(task_plan, dict)
        and task_plan
    ):
        payload_plan["task_decomposition"] = task_plan
    # 审计 ground truth 锚定服务端原版：保存只允许编辑节点/任务，不允许
    # 借保存改写 source.context/requirements，否则“改规格让审计通过”可行。
    if (
        isinstance(payload_plan, dict)
        and isinstance(payload_plan.get("task_decomposition"), dict)
        and isinstance(task_plan, dict)
        and isinstance(task_plan.get("source"), dict)
    ):
        payload_plan["task_decomposition"]["source"] = copy.deepcopy(task_plan["source"])
    # 课程演示标记以服务端为准：前端可能丢弃 meta.mock_demo，重建时
    # 仍要按演示契约处理，避免 legacy 快照被当成现代计划强制重排。
    if isinstance(payload_plan, dict) and (original.get("meta") or {}).get("mock_demo"):
        payload_meta = payload_plan.get("meta")
        if not isinstance(payload_meta, dict):
            payload_meta = {}
            payload_plan["meta"] = payload_meta
        payload_meta["mock_demo"] = True
    from backend.app.api_gateway import _current_revision, _expected_revision

    expected = _expected_revision(payload)
    if expected is not None and expected != _current_revision(original):
        return (
            jsonify(
                {
                    "error": "方案已被修改，请刷新后重试",
                    "current_revision": _current_revision(original),
                }
            ),
            409,
        )
    try:
        plan = validate_saved_plan(payload)
    except ValidationError as exc:
        return (
            jsonify({"error": exc.message, "errors": exc.errors, "hint": "请检查节点与连线是否完整。"}),
            400,
        )
    if isinstance(plan.get("task_decomposition"), dict):
        try:
            import backend.features.task_planning.adapter  # noqa: F401

            from taskplan_service.taskplan_schema import validate_taskplan

            validate_taskplan(plan["task_decomposition"])
        except ValueError as exc:
            return jsonify({"error": f"TaskPlan 契约校验失败：{exc}"}), 400
    meta = dict(plan.get("meta") or {})
    old_revision = _current_revision(original)
    try:
        next_revision = int(meta.get("revision") or old_revision + 1)
    except (TypeError, ValueError):
        next_revision = old_revision + 1
    next_revision = max(old_revision + 1, next_revision)
    meta["revision"] = next_revision
    plan["meta"] = meta
    # 乐观锁的事实源是 TaskPlan.revision；保存时必须同步递增，否则后续
    # 客户端拿旧 revision 仍能覆盖新计划。
    if isinstance(plan.get("task_decomposition"), dict):
        task_plan = plan["task_decomposition"]
        try:
            task_revision = int(task_plan.get("revision") or old_revision)
        except (TypeError, ValueError):
            task_revision = old_revision
        # resequence 已把 TaskPlan.revision 递增过时不再二次递增，
        # 保证一次保存只前进一个修订号，平台与统一 API 版本一致。
        task_plan["revision"] = max(next_revision, task_revision)
        meta["revision"] = task_plan["revision"]
        plan["task_decomposition"] = task_plan
    # 课程演示标记以保存前的原方案为准，避免编辑保存后丢失。
    if (original.get("meta") or {}).get("mock_demo"):
        plan["meta"]["mock_demo"] = True
        plan["meta"]["engine_label"] = COURSE_DEMO_LABEL
    try:
        store.save(plan_id, plan, expected_revision=expected)
    except StoreConflictError as exc:
        return (
            jsonify(
                {
                    "error": str(exc),
                    "current_revision": _current_revision(store.get(plan_id) or {}),
                }
            ),
            409,
        )
    # 任务图变了，旧的执行会话失效。
    EXECUTION_MANAGER.clear(plan_id)
    AGENT_EXECUTION_MANAGER.clear(plan_id)
    return jsonify(
        {
            "ok": True,
            "plan_id": plan_id,
            "plan": plan,
            "view": build_view(plan),
            "stats": plan["stats"],
        }
    )


@app.get("/api/plan/<plan_id>/approvals")
def api_plan_approvals(plan_id: str):
    """人工放行审计 trail：当前结论 + 历史批准/失效记录（含 reviewer/scope/时间）。"""
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    task_plan = plan.get("task_decomposition")
    if not isinstance(task_plan, dict):
        return jsonify({"error": "当前方案没有 TaskPlan 编排快照"}), 400
    from taskplan_service.taskplan import approval_history

    return jsonify(
        {
            "plan_id": plan_id,
            "revision": task_plan.get("revision"),
            "approval": (task_plan.get("validation_result") or {}).get("approval"),
            "history": approval_history(task_plan),
        }
    )


@app.get("/api/plan/<plan_id>/document")
def api_plan_document(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    plan = ensure_schedule_snapshot(plan)
    if needs_agent_document(plan):
        plan["agent_document"] = generate_agent_document(plan)
        store.save(plan_id, plan)
    return jsonify(
        {
            "document": plan["agent_document"],
            "read_only": bool(
                is_demo_plan(plan) or case_for_plan(plan_id) is not None
            ),
            "source_design": _source_design_for_plan(plan),
        }
    )


@app.put("/api/plan/<plan_id>/document")
def api_save_plan_document(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    if is_demo_plan(plan) or case_for_plan(plan_id) is not None:
        return jsonify({"error": "演示案例为只读回放，不能修改编排文档。"}), 403
    payload = request.get_json(silent=True) or {}
    markdown = payload.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        return jsonify({"error": "文档内容不能为空"}), 400
    if len(markdown) > 200_000:
        return jsonify({"error": "文档内容过长（上限 200000 字符）"}), 400
    plan["agent_document"] = {
        "markdown": markdown,
        "generated_at": (plan.get("agent_document") or {}).get("generated_at") or "",
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "edited": True,
        "stale": False,
    }
    store.save(plan_id, plan)
    return jsonify({"ok": True, "document": plan["agent_document"]})


@app.post("/api/plan/<plan_id>/document/regenerate")
def api_regenerate_plan_document(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    if is_demo_plan(plan) or case_for_plan(plan_id) is not None:
        return jsonify({"error": "演示案例为只读回放，不能重新生成编排文档。"}), 403
    plan = ensure_schedule_snapshot(plan)
    plan["agent_document"] = generate_agent_document(plan)
    store.save(plan_id, plan)
    return jsonify({"ok": True, "document": plan["agent_document"]})


# ----------------------------------------------------------------------
# 任务执行
# ----------------------------------------------------------------------
@app.get("/api/plan/<plan_id>/execution")
def api_execution_state(plan_id: str):
    state = AGENT_EXECUTION_MANAGER.get(plan_id)
    if state is None:
        state = EXECUTION_MANAGER.get(plan_id)
    if state is None:
        return jsonify({"error": "尚未开始执行"}), 404
    return jsonify(state)


@app.get("/api/plan/<plan_id>/execution-context")
def api_execution_context(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        plan = _ensure_demo_plan(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    settings = load_settings()
    simulation = settings.execution_backend not in {"http", "agent"}
    block = execution_block(plan, settings)
    gate = execution_gate_reason(plan, simulated=simulation)
    http_gate = execution_gate_reason(plan)
    validation = (
        (plan.get("task_decomposition") or {}).get("validation_result") or {}
    )
    demo_locked = bool(
        is_demo_plan(plan) or case_for_plan(plan_id) is not None
    )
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
        }
    )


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


@app.get("/api/plan/<plan_id>/execution/workspace")
def api_execution_workspace(plan_id: str):
    state = _execution_session(plan_id)
    if state is None:
        return jsonify({"error": "尚未开始执行"}), 404
    try:
        workspace = _execution_workspace(state)
    except WorkspaceError as exc:
        return jsonify({"error": str(exc)}), 400
    if not workspace.is_dir():
        return jsonify({"error": "工作区不存在（可能已被清理）", "files": []}), 404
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


@app.get("/api/plan/<plan_id>/execution/file")
def api_execution_file(plan_id: str):
    state = _execution_session(plan_id)
    if state is None:
        return jsonify({"error": "尚未开始执行"}), 404
    try:
        workspace = _execution_workspace(state)
        target = normalize_artifact_path(workspace, str(request.args.get("path") or ""))
    except WorkspaceError as exc:
        return jsonify({"error": str(exc)}), 400
    if not target.is_file():
        return jsonify({"error": "文件不存在"}), 404
    as_attachment = str(request.args.get("download") or "").lower() in {"1", "true", "yes"}
    mimetype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return send_file(
        str(target),
        mimetype=mimetype,
        as_attachment=as_attachment,
        download_name=target.name if as_attachment else None,
    )


@app.get("/api/plan/<plan_id>/execution/workspace.zip")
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


@app.post("/api/plan/<plan_id>/approval")
def api_plan_approval(plan_id: str):
    """人工放行 conditional 的 M5 TaskPlan，记录 reviewer/scope/时间。"""
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    if is_demo_plan(plan) or case_for_plan(plan_id) is not None:
        return jsonify({"error": "演示案例为只读回放，不能提交人工放行。"}), 403
    task_plan = plan.get("task_decomposition")
    if not isinstance(task_plan, dict):
        return jsonify({"error": "当前方案没有 TaskPlan 编排快照"}), 400
    payload = request.get_json(silent=True) or {}
    reviewer = str(payload.get("reviewer") or "").strip()
    scope = str(payload.get("scope") or "").strip()
    if not reviewer or not scope:
        return jsonify({"error": "人工放行必须提供 reviewer 和 scope"}), 400
    try:
        from taskplan_service.taskplan import approve_taskplan

        approve_taskplan(
            task_plan,
            reviewer=reviewer,
            scope=scope,
            note=str(payload.get("note") or ""),
            basis=str(payload.get("basis") or ""),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "approval_rejected"}), 400
    validation = task_plan.get("validation_result") or {}
    plan["task_decomposition"] = task_plan
    from taskplan_service.taskplan import gate_meta_fields

    meta = dict(plan.get("meta") or {})
    meta.update(gate_meta_fields(validation))
    meta["revision"] = int(task_plan.get("revision") or 1)
    plan["meta"] = meta
    store.save(plan_id, plan)
    EXECUTION_MANAGER.clear(plan_id)
    AGENT_EXECUTION_MANAGER.clear(plan_id)
    return jsonify(
        {
            "plan_id": plan_id,
            "execution_ready": bool(validation.get("execution_ready")),
            "approval": validation.get("approval"),
            "task_plan": task_plan,
        }
    )


def execution_block(plan, settings):
    if settings.execution_backend == "agent":
        if plan.get("meta", {}).get("mock_demo") or plan_design_handoff(plan).get("run_mode") == "mock":
            return {"error": "这是演示或 Mock 预览计划，不能启动真实 Agent 执行；请先生成真实计划。"}
        if not settings.execution_configured:
            return {
                "error": "未配置编码模型，无法使用内置 Agent 执行后端",
                "hint": "请在 .env 配置 LLM_API_KEY（或 CODING_LLM_API_KEY）后重启平台。",
            }
        return None
    if settings.execution_backend != "http":
        return None
    if plan.get("meta", {}).get("mock_demo") or plan_design_handoff(plan).get("run_mode") == "mock":
        return {"error": "这是演示或 Mock 预览计划，请将执行方式切换为模拟执行后再启动。"}
    if not settings.execution_configured:
        return {"error": "未配置 EXECUTION_ENDPOINT，无法使用 HTTP 执行后端",
                "hint": "请在 .env 配置执行服务地址并重启平台，或将执行方式设为模拟执行。"}
    return None


@app.post("/api/plan/<plan_id>/execution/start")
def api_execution_start(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    if is_demo_plan(plan) or case_for_plan(plan_id) is not None:
        return jsonify({"error": "演示案例为只读回放，不能重新启动执行。"}), 403
    payload = request.get_json(silent=True) or {}
    inject_conflict = bool(payload.get("inject_conflict"))
    settings = load_settings()
    if block := execution_block(plan, settings):
        return jsonify(block), 400
    if settings.execution_backend == "agent":
        configure_agent_execution(settings)
        EXECUTION_MANAGER.clear(plan_id)
        try:
            state = AGENT_EXECUTION_MANAGER.start(
                plan_id, plan, inject_conflict=inject_conflict
            )
        except ExecutionGateError as exc:
            return jsonify(
                {
                    "error": "计划未通过执行就绪门禁",
                    "detail": str(exc),
                    "code": "plan_not_execution_ready",
                }
            ), 409
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(state)
    configure_execution_manager(settings)
    AGENT_EXECUTION_MANAGER.clear(plan_id)
    try:
        state = EXECUTION_MANAGER.start(plan_id, plan, inject_conflict=inject_conflict)
    except ExecutionGateError as exc:
        return jsonify(
            {
                "error": "计划未通过执行就绪门禁",
                "detail": str(exc),
                "code": "plan_not_execution_ready",
            }
        ), 409
    except ExecutionError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(state)


@app.post("/api/plan/<plan_id>/execution/step")
def api_execution_step(plan_id: str):
    if _demo_plan_locked(plan_id):
        return jsonify({"error": "演示案例为只读回放，不能单步推进执行。"}), 403
    if AGENT_EXECUTION_MANAGER.get(plan_id) is not None:
        return jsonify(
            {"error": "真实 Agent 在后台自动推进，不需要单步执行；请轮询执行状态。"}
        ), 409
    try:
        state = EXECUTION_MANAGER.step(plan_id)
    except ExecutionError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(state)


@app.post("/api/plan/<plan_id>/execution/stop")
def api_execution_stop(plan_id: str):
    if _demo_plan_locked(plan_id):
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


@app.post("/api/plan/<plan_id>/execution/decision")
def api_execution_decision(plan_id: str):
    if _demo_plan_locked(plan_id):
        return jsonify({"error": "演示案例为只读回放，不能提交人工决定。"}), 403
    payload = request.get_json(silent=True) or {}
    option = str(payload.get("option") or "")
    note = str(payload.get("note") or "")[:500]
    if AGENT_EXECUTION_MANAGER.get(plan_id) is not None:
        try:
            return jsonify(AGENT_EXECUTION_MANAGER.decide(plan_id, option, note))
        except ExecutionError as exc:
            return jsonify({"error": str(exc)}), 409
    try:
        state = EXECUTION_MANAGER.decide(plan_id, option, note)
    except ExecutionError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(state)


@app.post("/api/llm/test")
def api_llm_test():
    settings = load_settings()
    if not settings.configured:
        return (
            jsonify(
                {
                    "error": "尚未配置 LLM_API_KEY",
                    "hint": "复制 .env.example 为 .env，填入 Key、base_url 与模型名后重启服务。",
                    "mode": settings.mode,
                }
            ),
            400,
        )
    try:
        result = LLMClient(settings).test_connection()
    except LLMError as exc:
        return jsonify({**exc.as_dict(), "mode": settings.mode}), exc.status or 502
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("LLM 连通性测试失败")
        return jsonify({"error": "连接测试失败", "detail": str(exc)[:400]}), 502
    return jsonify({"ok": True, "model": settings.model, "base_url": settings.base_url, **result})


@app.get("/api/settings")
def api_settings():
    settings = load_settings()
    return jsonify(settings.public())


@app.get("/api/settings/prompts")
def api_settings_prompts():
    return jsonify(_settings_prompts())


@app.get("/api/health")
def health():
    settings = load_settings()
    return jsonify(
        {
            "status": "ok",
            "version": "2.0.0",
            "mode": settings.mode,
            "model": settings.model,
            "configured": settings.configured,
            "execution_backend": settings.execution_backend,
            "execution_configured": settings.execution_configured,
            "prompt_version": PROMPT_VERSION,
        }
    )


# ----------------------------------------------------------------------
# 错误处理
# ----------------------------------------------------------------------
@app.errorhandler(404)
def not_found(_error):
    if _is_api():
        return jsonify({"error": "接口不存在"}), 404
    return (
        render_template(
            "app/message.html",
            title="页面不存在",
            message="请回到首页重新开始。",
            settings=load_settings().public(),
        ),
        404,
    )


@app.errorhandler(413)
def too_large(_error):
    if _is_api():
        return jsonify({"error": "请求体过大"}), 413
    return render_template(
        "app/message.html",
        title="内容过大",
        message="需求或方案数据超过 4MB，请精简后重试。",
        settings=load_settings().public(),
    ), 413


@app.errorhandler(500)
def server_error(_error):
    if _is_api():
        return jsonify({"error": "服务器内部错误"}), 500
    return (
        render_template(
            "app/message.html",
            title="服务器开小差了",
            message="请稍后重试；如果问题持续存在，请查看启动终端里的日志。",
            settings=load_settings().public(),
        ),
        500,
    )


from backend.app.api_gateway import install_api_v1  # noqa: E402

install_api_v1(app, _remember)


def main() -> None:
    settings = load_settings()
    configure_execution_manager(settings)
    configure_agent_execution(settings)
    print("=" * 64)
    print("  SE Workflow Studio · 任务分解 + Agent 编排")
    print(f"  模式：{settings.mode_label}")
    print(
        "  执行："
        + (
            f"HTTP Agent（{settings.execution_endpoint or '未配置 endpoint'}）"
            if settings.execution_backend == "http"
            else (
                f"内置代码 Agent（{settings.effective_coding_model}，工作区 {settings.workspace_root}）"
                if settings.execution_backend == "agent"
                else "内置模拟"
            )
        )
    )
    if settings.configured:
        print(f"  模型：{settings.model}  ·  {settings.base_url}")
    else:
        print("  未检测到 LLM_API_KEY：将使用 Mock 演示。")
        print("  接入真实大模型：copy .env.example .env 后填入 Key。")
    print(f"  打开浏览器访问 http://{settings.host}:{settings.port}")
    print("=" * 64)
    app.run(host=settings.host, port=settings.port, debug=False)


if __name__ == "__main__":
    main()
