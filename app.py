"""SE Workflow Studio 入口（V5）。

启动：
    pip install -r requirements.txt
    copy .env.example .env   # 填入自己的 LLM_API_KEY
    python app.py

页面：
    GET  /                     输入页（需求 + 示例 + LLM 配置状态）
    POST /analyze              提交需求 → 生成工作流程图 → 跳转结果页
    GET  /result/<plan_id>     结果页（工作流程图 / 任务分解 / 编排文档）
    GET  /result/<plan_id>/orchestration-report  编排报告 HTML（读取保存的快照）
    GET  /settings             LLM 配置状态 / 测试连接 / Prompt 预览

API：
    POST /api/analyze          生成方案（JSON）
    GET  /api/plan/<plan_id>   读取方案
    GET  /api/plan/<plan_id>/orchestration  当前任务图的编排快照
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
import logging
import os
from datetime import datetime
from html import escape as html_escape

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for, make_response

from config import (
    AGENTS,
    EXAMPLES,
    MAX_TASKS,
    MIN_TASKS,
    PROMPT_VERSION,
    agent_catalog_text,
    build_decompose_messages,
    build_orchestrate_messages,
    load_settings,
)
from engine import (
    PipelineError,
    PlanStore,
    ValidationError,
    build_view,
    generate,
    validate_saved_plan,
)
from engine.llm_client import LLMClient, LLMError
from engine.schema import COURSE_DEMO_LABEL
from engine.store import StoreConflictError
from engine.taskplan_bridge import plan_from_taskplan
from engine.agent_document import generate_agent_document
from engine.execution_runtime import (
    EXECUTION_MANAGER,
    ExecutionError,
    ExecutionGateError,
    configure_execution_manager,
)
from engine.orchestrator_bridge import (
    ExternalOrchestrationError,
    ensure_schedule_snapshot,
    external_snapshot,
    orchestrate_from_plan,
    render_report,
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
LOGGER = logging.getLogger(__name__)

app = Flask(__name__)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["JSON_SORT_KEYS"] = False

store = PlanStore()

from platform_a import bp as requirements_blueprint
from integrations.se_workflow_studio import (
    DEMO_ID as TASK_DECOMPOSITION_DEMO_ID,
    TaskServiceError,
    install as install_task_decomposition,
    load_demo_plan,
    panel_context_for_plan,
)

app.register_blueprint(requirements_blueprint)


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
            "message.html",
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


install_task_decomposition(app, save_plan=_remember, get_plan=lambda plan_id: store.get(plan_id))


@app.get("/tools/taskplan/<task_plan_id>/import")
def taskplan_import(task_plan_id: str):
    """导入固定演示计划（真实生成走 /tools/planner/decomposition）。"""
    is_demo = task_plan_id == TASK_DECOMPOSITION_DEMO_ID
    if not is_demo:
        return (
            render_template(
                "message.html",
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
                "message.html",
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
                "message.html",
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
    return render_template("workspace.html")


def _planner_home(*, form: dict | None = None, error: str = ""):
    """任务与编排首页：输入框 + 最近计划，工作台作为生成后的落点。"""
    from integrations.se_workflow_studio import taskplan_console as console

    return render_template(
        "planner_home.html",
        settings=load_settings().public(),
        form=form or console.default_form(),
        plans=store.recent()[:12],
        granularities=("coarse", "medium", "fine"),
        error=error,
    )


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
    return _planner_home()


@app.post("/tools/planner")
def planner_generate():
    """统一入口：模块 1 SDD、自定义规格或交接 JSON → 任务计划 → 工作台。"""
    from integrations.se_workflow_studio import taskplan_console as console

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
        return _planner_home(form=form, error=exc.message), exc.status
    except ValueError as exc:
        return (
            _planner_home(
                form=form,
                error=f"设计规格无法生成任务计划：{str(exc)[:500]}",
            ),
            400,
        )
    except Exception as exc:  # noqa: BLE001 - 页面给出可诊断错误
        return (
            _planner_home(
                form=form,
                error=f"生成失败：{str(exc)[:500]}",
            ),
            500,
        )
    response = redirect(url_for("result", plan_id=plan_id, _anchor="decompose"))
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
                "tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error="请粘贴设计规格正文。",
            ),
            400,
        )
    if len(spec_text) > 2_000_000:
        return (
            render_template(
                "tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error="设计规格正文过长（上限 2000000 字符）。",
            ),
            400,
        )
    try:
        import taskplan_m5  # noqa: F401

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
                "tasks_empty.html",
                settings=load_settings().public(),
                manual=True,
                error=f"设计规格无法生成 TaskPlan：{str(exc)[:500]}",
            ),
            400,
        )
    return redirect(url_for("result", plan_id=_remember(plan), _anchor="decompose"))


@app.get("/testing")
def testing_page():
    return render_template("testing.html", settings=load_settings().public())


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
    plan = store.get(plan_id)
    if plan is None:
        return (
            render_template(
                "message.html",
                title="方案已过期",
                message="该方案不存在或已被清理，请回到首页重新输入需求生成。",
                settings=load_settings().public(),
            ),
            404,
        )
    settings = load_settings()
    snapshot = plan.get("orchestration")
    needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
    plan = ensure_schedule_snapshot(plan)
    if needs_snapshot and plan.get("orchestration"):
        store.save(plan_id, plan)
    document = plan.get("agent_document")
    if not isinstance(document, dict) or (
        document.get("stale") and not document.get("edited")
    ):
        plan["agent_document"] = generate_agent_document(plan)
        store.save(plan_id, plan)
    response = make_response(render_template(
        "result.html",
        plan=plan,
        view=build_view(plan),
        plan_id=plan_id,
        settings=settings.public(),
        agents_catalog=[
            {"id": agent_id, **meta} for agent_id, meta in AGENTS.items()
        ],
        task_decomposition=panel_context_for_plan(plan),
        decomposition_origin="result",
        prompt_version=PROMPT_VERSION,
        task_projects=store.recent(),
    ))
    response.set_cookie('last_task_plan', plan_id, max_age=30*24*3600, httponly=True, samesite='Lax')
    return response


@app.get("/result/<plan_id>/orchestration-report")
def orchestration_report(plan_id: str):
    """完整 HEFT 可视化报告：可独立打开，也嵌入结果页「Agent 排期」Tab。"""
    plan = store.get(plan_id)
    if plan is None:
        return Response(
            "<h1>方案不存在或已过期</h1>",
            status=404,
            mimetype="text/html; charset=utf-8",
        )
    try:
        snapshot = plan.get("orchestration")
        needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
        plan = ensure_schedule_snapshot(plan)
        if needs_snapshot and plan.get("orchestration"):
            store.save(plan_id, plan)
        result = orchestrate_from_plan(plan)
        html = render_report(result)
    except ExternalOrchestrationError as exc:
        LOGGER.warning("生成 Agent 编排报告失败：%s", exc.message)
        return Response(
            "<h1>Agent 编排报告生成失败</h1><p>"
            + html_escape(exc.message + (f"；{exc.hint}" if exc.hint else ""))
            + "</p>",
            status=502,
            mimetype="text/html; charset=utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("生成 Agent 编排报告失败")
        return Response(
            "<h1>Agent 编排报告生成失败</h1><p>"
            + html_escape(str(exc)[:400])
            + "</p>",
            status=500,
            mimetype="text/html; charset=utf-8",
        )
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


@app.get("/settings")
def settings_page():
    settings = load_settings()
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
    return render_template(
        "settings.html",
        settings=settings.public(),
        decompose_system=decompose_messages[0]["content"],
        decompose_user=decompose_messages[1]["content"],
        orchestrate_system=orchestrate_messages[0]["content"],
        orchestrate_user=orchestrate_messages[1]["content"],
        prompt_version=PROMPT_VERSION,
    )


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
        return jsonify({"error": "方案不存在或已过期"}), 404
    snapshot = plan.get("orchestration")
    needs_snapshot = not isinstance(snapshot, dict) or not snapshot or snapshot.get("stale")
    plan = ensure_schedule_snapshot(plan)
    if needs_snapshot and plan.get("orchestration"):
        store.save(plan_id, plan)
    document = plan.get("agent_document")
    if not isinstance(document, dict) or (
        document.get("stale") and not document.get("edited")
    ):
        plan["agent_document"] = generate_agent_document(plan)
        store.save(plan_id, plan)
    return jsonify({"plan_id": plan_id, "plan": plan})


@app.route("/api/plan/<plan_id>", methods=["PUT", "POST"])
def api_save_plan(plan_id: str):
    original = store.get(plan_id)
    if original is None:
        return jsonify({"error": "方案不存在或已过期，无法保存"}), 404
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
    from api_gateway import _current_revision, _expected_revision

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
            import taskplan_m5  # noqa: F401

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
    document = plan.get("agent_document")
    if (
        not isinstance(document, dict)
        or not document.get("markdown")
        or (document.get("stale") and not document.get("edited"))
    ):
        document = generate_agent_document(plan)
        plan["agent_document"] = document
        store.save(plan_id, plan)
    return jsonify({"document": document})


@app.put("/api/plan/<plan_id>/document")
def api_save_plan_document(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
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
    plan = ensure_schedule_snapshot(plan)
    plan["agent_document"] = generate_agent_document(plan)
    store.save(plan_id, plan)
    return jsonify({"ok": True, "document": plan["agent_document"]})


# ----------------------------------------------------------------------
# 任务执行
# ----------------------------------------------------------------------
@app.get("/api/plan/<plan_id>/execution")
def api_execution_state(plan_id: str):
    state = EXECUTION_MANAGER.get(plan_id)
    if state is None:
        return jsonify({"error": "尚未开始执行"}), 404
    return jsonify(state)


@app.post("/api/plan/<plan_id>/approval")
def api_plan_approval(plan_id: str):
    """人工放行 conditional 的 M5 TaskPlan，记录 reviewer/scope/时间。"""
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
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
    return jsonify(
        {
            "plan_id": plan_id,
            "execution_ready": bool(validation.get("execution_ready")),
            "approval": validation.get("approval"),
            "task_plan": task_plan,
        }
    )


@app.post("/api/plan/<plan_id>/execution/start")
def api_execution_start(plan_id: str):
    plan = store.get(plan_id)
    if plan is None:
        return jsonify({"error": "方案不存在或已过期"}), 404
    payload = request.get_json(silent=True) or {}
    inject_conflict = bool(payload.get("inject_conflict"))
    settings = load_settings()
    if plan.get("meta", {}).get("mock_demo") and settings.execution_backend == "http":
        return jsonify(error="这是预置任务演示，请将执行方式设置为 simulated 后再运行，避免调用真实执行服务。"), 400
    if settings.execution_backend == "http" and not settings.execution_configured:
        return jsonify(
            {
                "error": "未配置 EXECUTION_ENDPOINT，无法使用 HTTP 执行后端",
                "hint": "在 .env 配置 EXECUTION_ENDPOINT，或把 EXECUTION_BACKEND 改为 simulated。",
            }
        ), 400
    configure_execution_manager(settings)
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
    try:
        state = EXECUTION_MANAGER.step(plan_id)
    except ExecutionError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(state)


@app.post("/api/plan/<plan_id>/execution/stop")
def api_execution_stop(plan_id: str):
    try:
        state = EXECUTION_MANAGER.stop(plan_id)
    except ExecutionError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(state)


@app.post("/api/plan/<plan_id>/execution/decision")
def api_execution_decision(plan_id: str):
    payload = request.get_json(silent=True) or {}
    option = str(payload.get("option") or "")
    note = str(payload.get("note") or "")[:500]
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
            "message.html",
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
        "message.html",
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
            "message.html",
            title="服务器开小差了",
            message="请稍后重试；如果问题持续存在，请查看启动终端里的日志。",
            settings=load_settings().public(),
        ),
        500,
    )


from api_gateway import install_api_v1  # noqa: E402

install_api_v1(app, _remember)


if __name__ == "__main__":
    settings = load_settings()
    configure_execution_manager(settings)
    print("=" * 64)
    print("  SE Workflow Studio · 任务分解 + Agent 编排")
    print(f"  模式：{settings.mode_label}")
    print(
        "  执行："
        + (
            f"HTTP Agent（{settings.execution_endpoint or '未配置 endpoint'}）"
            if settings.execution_backend == "http"
            else "内置模拟"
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
