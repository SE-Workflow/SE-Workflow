"""独立的任务分解与编排控制台。

M5（``05taskplan_project``）本身不依赖模块 1 的审批状态；这个页面把这条
能力单独暴露出来：粘贴模块 1 输出的设计规格，直接得到任务分解文档、
任务编排文档和 TaskPlan JSON，并可逐份下载。

与 ``/tools/planner`` 的区别：不经过工作台、结果页或审批记录，输入就是
一段文本（或模块 1 的结构化交接 JSON），输出就是可下载的工件。
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any
from urllib.parse import quote

from flask import (
    Blueprint,
    Response,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)

from backend.shared.config import load_settings

_M5_IMPORT_ERROR: Exception | None = None
try:  # M5 缺失时给出页面级错误，而不是导入期崩溃
    import backend.features.task_planning.adapter  # noqa: F401  确保仓库内 spec2plan 优先于 site-packages
except ImportError as exc:  # pragma: no cover - 安装损坏时的兜底
    _M5_IMPORT_ERROR = exc

try:
    from taskplan_service import service as _M5_SERVICE
except ImportError as exc:  # pragma: no cover - 安装损坏时的兜底
    _M5_SERVICE = None  # type: ignore[assignment]
    _M5_IMPORT_ERROR = _M5_IMPORT_ERROR or exc

bp = Blueprint("taskplan_console", __name__, template_folder="templates")

MAX_INPUT_CHARS = 2_000_000
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
PREVIEW_CHARS = 12000
GRANULARITIES = {"coarse", "medium", "fine"}
FORM_FIELDS = (
    "spec_text",
    "project_name",
    "source_name",
    "input_mode",
    "granularity",
    "acceptance_contract",
    "verification_plan",
    "scope_map",
)


class ConsoleError(Exception):
    """页面要把错误留在输入框旁边，而不是抛 500。"""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def default_form() -> dict[str, str]:
    """统一首页的初始表单值，和独立控制台保持一致。"""
    return _form_context()


def parse_form() -> dict[str, str]:
    """读取并去空白，保留用户输入，便于生成失败时回填页面。"""
    return {key: (request.form.get(key) or "").strip() for key in FORM_FIELDS}


def read_upload() -> tuple[str, str]:
    """公开的上传读取入口；出错抛 ``ConsoleError``，由页面统一展示。"""
    return _read_upload()


def generate_bundle(
    form: dict[str, str],
    *,
    uploaded_text: str = "",
    uploaded_name: str = "",
):
    """统一首页/独立控制台共用的生成入口，返回 ``(bundle, input_kind)``。"""
    if uploaded_text:
        form["spec_text"] = uploaded_text
        if uploaded_name and form.get("source_name") in {"", "spec.md"}:
            form["source_name"] = uploaded_name
    return _generate_from_request(form)


def _service():
    if _M5_SERVICE is None:
        raise ConsoleError(f"任务分解模块不可用：{_M5_IMPORT_ERROR}", 503)
    return _M5_SERVICE


def _decode(raw: bytes, filename: str) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ConsoleError(f"{filename or '上传文件'} 不是可识别的文本编码（支持 UTF-8 / GB18030）。")


def _read_upload() -> tuple[str, str]:
    upload = request.files.get("spec_file")
    if upload is None or not (upload.filename or "").strip():
        return "", ""
    raw = upload.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ConsoleError("上传文件过大（上限 8 MB）。")
    return _decode(raw, upload.filename or ""), upload.filename or ""


def _parse_json_field(text: str, label: str) -> dict[str, Any] | None:
    body = text.strip()
    if not body:
        return None
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ConsoleError(f"{label} 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ConsoleError(f"{label} 必须是 JSON 对象。")
    return payload


def _looks_like_handoff(payload: dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    if "handoff" in payload or "design_handoff" in payload or "design_bundle" in payload:
        return True
    return any(key in payload for key in ("design_modules", "design_sections", "traceability"))


def _looks_like_spec(payload: dict[str, Any]) -> bool:
    return isinstance(payload, dict) and any(
        key in payload for key in ("requirements", "overview", "product_name")
    )


def _detect_json_kind(payload: dict[str, Any]) -> str:
    if _looks_like_handoff(payload):
        return "handoff"
    if _looks_like_spec(payload):
        return "spec"
    return ""


def _parse_handoff_input(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ConsoleError("交接输入必须是 JSON 对象。")
    handoff = payload.get("handoff") or payload.get("design_handoff") or payload.get("design_bundle")
    spec = payload.get("spec") or payload.get("requirements_spec")
    kind = _detect_json_kind(payload)
    if kind == "handoff" and handoff is None:
        handoff = payload
    if kind == "spec" and spec is None and handoff is None:
        spec = payload
    if handoff is None and spec is None:
        raise ConsoleError(
            "JSON 输入既不像模块 1 的设计交接（缺少 handoff/design_modules），"
            "也不像需求规格（缺少 requirements/overview）。"
        )
    if handoff is not None and not isinstance(handoff, dict):
        raise ConsoleError("handoff 必须是 JSON 对象。")
    if spec is not None and not isinstance(spec, dict):
        raise ConsoleError("spec 必须是 JSON 对象。")
    if handoff and not spec:
        raise ConsoleError(
            "交接 JSON 只有设计结构、没有需求表：请同时提供 spec（需求规格），"
            "或直接粘贴设计规格 Markdown。"
        )
    return handoff or {}, spec or {}


def _generate_from_request(form: dict[str, str]):
    service = _service()

    mode = (form.get("input_mode") or "auto").strip().lower()
    if mode not in {"auto", "markdown", "handoff"}:
        mode = "auto"
    granularity = (form.get("granularity") or "medium").strip().lower()
    if granularity not in GRANULARITIES:
        raise ConsoleError("粒度必须是 coarse / medium / fine。")
    acceptance_contract = _parse_json_field(
        form.get("acceptance_contract") or "", "人工验收契约"
    )
    verification_plan = _parse_json_field(form.get("verification_plan") or "", "人工验证计划")
    scope_map = _parse_json_field(form.get("scope_map") or "", "写域映射")

    # 必须在 taskplan_m5 就位后再导入：仓库内 spec2plan 才是带新字段的版本。
    from spec2plan.pipeline import GenerationOptions

    options = GenerationOptions(
        project=form.get("project_name") or "",
        granularity=granularity,
        acceptance_contract=acceptance_contract,
        acceptance_contract_label="独立控制台输入（人工验收契约）"
        if acceptance_contract
        else "",
        verification_plan=verification_plan,
        verification_plan_label="独立控制台输入" if verification_plan else "",
        scope_map=scope_map,
    )

    text = (form.get("spec_text") or "").strip()
    source_name = (form.get("source_name") or "").strip() or "spec.md"

    if mode in {"auto", "handoff"} and text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            if mode == "handoff":
                raise ConsoleError(
                    f"交接 JSON 解析失败：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}"
                ) from exc
            payload = None
        if isinstance(payload, dict) and (_detect_json_kind(payload) or mode == "handoff"):
            handoff, spec = _parse_handoff_input(payload)
            return service.generate_from_handoff(
                handoff=handoff or None,
                spec=spec or None,
                project_name=form.get("project_name") or "",
                options=options,
            ), "handoff"
        if mode == "handoff":
            raise ConsoleError("交接 JSON 必须是 JSON 对象。")

    if not text:
        raise ConsoleError("请把模块 1 输出的设计规格粘贴到输入框，或上传文件。")
    if len(text) > MAX_INPUT_CHARS:
        raise ConsoleError(f"输入过长（上限 {MAX_INPUT_CHARS} 字符）。")
    from taskplan_service.sdd_input import looks_like_module1_sdd

    bundle = service.generate_from_spec(
        text,
        project_name=form.get("project_name") or "",
        source_name=source_name,
        options=options,
    )
    return (
        bundle,
        "module1-sdd" if looks_like_module1_sdd(text) else "markdown",
    )


def _task_stats(task_plan: dict[str, Any]) -> dict[str, Any]:
    tasks = [task for task in task_plan.get("tasks") or [] if isinstance(task, dict)]
    verification = [task for task in tasks if task.get("phase") == "verification"]
    automated = [
        task
        for task in verification
        if task.get("verification_commands") or task.get("verification_probes")
    ]
    gaps = [task for task in verification if task.get("verification_gap")]
    validation = task_plan.get("validation_result") or {}
    requirements = (
        (task_plan.get("source") or {}).get("context", {}).get("requirements_context") or []
    )
    phases: dict[str, int] = {}
    for task in tasks:
        key = str(task.get("phase") or "unspecified")
        phases[key] = phases.get(key, 0) + 1
    return {
        "tasks": len(tasks),
        "verification": len(verification),
        "verification_automated": len(automated),
        "verification_gaps": len(gaps),
        "requirements": len(requirements),
        "acceptance_total": validation.get("acceptance_total"),
        "acceptance_covered": validation.get("acceptance_covered"),
        "phases": phases,
    }


def _documents(task_plan: dict[str, Any]) -> dict[str, str]:
    raw_docs = task_plan.get("documents")
    docs = raw_docs if isinstance(raw_docs, dict) else {}
    tasks_md = str(docs.get("tasks_md") or "")
    orchestration_md = str(docs.get("orchestration_md") or "")
    plan_json = json.dumps(task_plan, ensure_ascii=False, indent=2)
    return {
        "tasks": tasks_md,
        "orchestration": orchestration_md,
        "json": plan_json,
    }


def _preview(text: str, limit: int = PREVIEW_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _result_context(
    task_plan: dict[str, Any],
    plan_id: str,
    input_kind: str,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    docs = _documents(task_plan)
    previews = {key: _preview(value) for key, value in docs.items()}
    validation = task_plan.get("validation_result") or {}
    audit = task_plan.get("audit") or {}
    if not isinstance(audit, dict) or not audit:
        status = str(validation.get("audit_status") or "").strip()
        if status:
            audit = {
                "status": status,
                "label": {
                    "ready": "通过",
                    "conditional": "有条件通过",
                    "blocked": "未通过",
                }.get(status, status),
                "score": validation.get("audit_score"),
            }
    else:
        # 页面用统一的“通过/有条件通过/未通过”口径；TaskPlan 里保留
        # 治理层的完整标签，便于 API 消费者区分“规格就绪”和“计划审计”。
        status = str(audit.get("status") or validation.get("audit_status") or "").strip()
        if status:
            audit = dict(audit)
            audit["label"] = {
                "ready": "通过",
                "conditional": "有条件通过",
                "blocked": "未通过",
            }.get(status, str(audit.get("label") or status))
    release = validation.get("release_baseline") or {}
    return {
        "plan_id": plan_id,
        "input_kind": input_kind,
        "summary": task_plan.get("summary") or "",
        "stats": _task_stats(task_plan),
        "validation": validation,
        "audit": audit,
        "release": release,
        "documents": docs,
        "previews": previews,
        "project": (task_plan.get("source") or {}).get("project_name")
        or task_plan.get("connection_name")
        or "任务计划",
        "lifecycle": task_plan.get("lifecycle") or {},
        "warnings": list(warnings or []),
    }


def _form_context(**overrides: str) -> dict[str, str]:
    form = {key: "" for key in FORM_FIELDS}
    form.update({"source_name": "spec.md", "input_mode": "auto", "granularity": "medium"})
    form.update({key: str(value) for key, value in overrides.items() if value is not None})
    return form


def _render(*, form: dict[str, str], result: dict[str, Any] | None, error: str = "", status: int = 200):
    return (
        render_template(
            "taskplan_console.html",
            settings=load_settings().public(),
            form=form,
            result=result,
            error=error,
            granularities=("coarse", "medium", "fine"),
        ),
        status,
    )


def register(app, *, save_plan, get_plan) -> None:
    app.register_blueprint(bp)
    app.extensions["taskplan_console_store"] = (save_plan, get_plan)


@bp.get("/tools/taskplan")
def page():
    # 旧控制台地址统一收口到任务与编排首页，避免两个入口各有一套输入框。
    return redirect(url_for("planner_page"), code=302)


@bp.post("/tools/taskplan")
def generate():
    form = parse_form()
    try:
        uploaded_text, uploaded_name = read_upload()
        bundle, input_kind = generate_bundle(
            form,
            uploaded_text=uploaded_text,
            uploaded_name=uploaded_name,
        )
        from backend.shared.engine.taskplan_bridge import plan_from_taskplan

        task_plan = bundle.task_plan
        studio_plan = plan_from_taskplan(task_plan)
        save, _ = current_app.extensions["taskplan_console_store"]
        plan_id = save(studio_plan)
    except ConsoleError as exc:
        return _render(form=form, result=None, error=exc.message, status=exc.status)
    except ValueError as exc:
        return _render(form=form, result=None, error=f"设计规格无法生成任务计划：{exc}", status=400)
    except Exception as exc:  # noqa: BLE001 - 页面要给出可诊断信息
        return _render(form=form, result=None, error=f"生成失败：{exc}", status=500)

    if bundle.warnings:
        for warning in bundle.warnings:
            task_plan.setdefault("meta", {}).setdefault("console_warnings", []).append(warning)
    return _render(
        form=form,
        result=_result_context(task_plan, plan_id, input_kind, bundle.warnings),
    )


def _document_payload(plan_id: str, fmt: str) -> tuple[bytes, str, str]:
    _, load = current_app.extensions["taskplan_console_store"]
    plan = load(plan_id)
    if not isinstance(plan, dict):
        raise ConsoleError("结果已过期：请重新生成一次。", 404)
    task_plan = plan.get("task_decomposition")
    if not isinstance(task_plan, dict):
        raise ConsoleError("该链接没有任务计划快照。", 404)
    docs = _documents(task_plan)
    project = (task_plan.get("source") or {}).get("project_name") or "taskplan"
    slug = re.sub(r"[^\w.-]+", "-", str(project)).strip("-")[:60] or "taskplan"
    if fmt == "tasks":
        return docs["tasks"].encode("utf-8"), "text/markdown", f"{slug}-tasks.md"
    if fmt == "orchestration":
        return (
            docs["orchestration"].encode("utf-8"),
            "text/markdown",
            f"{slug}-orchestration.md",
        )
    if fmt == "json":
        return docs["json"].encode("utf-8"), "application/json", f"{slug}-TaskPlan.json"
    if fmt == "zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f"{slug}-tasks.md", docs["tasks"])
            archive.writestr(f"{slug}-orchestration.md", docs["orchestration"])
            archive.writestr(f"{slug}-TaskPlan.json", docs["json"])
        return buffer.getvalue(), "application/zip", f"{slug}-taskplan.zip"
    raise ConsoleError("只支持 tasks / orchestration / json / zip。", 400)


def _download_response(data: bytes, mimetype: str, filename: str, *, inline: bool):
    disposition = "inline" if inline else "attachment"
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-") or "document"
    header = (
        f'{disposition}; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(filename)}"
    )
    return Response(data, mimetype=mimetype, headers={"Content-Disposition": header})


@bp.get("/tools/taskplan/<plan_id>/download/<fmt>")
def download(plan_id: str, fmt: str):
    try:
        data, mimetype, filename = _document_payload(plan_id, fmt)
    except ConsoleError as exc:
        return Response(exc.message, status=exc.status, mimetype="text/plain; charset=utf-8")
    if request.args.get("inline") == "1" and fmt != "zip":
        mimetype = "text/plain; charset=utf-8"
    return _download_response(
        data, mimetype, filename, inline=request.args.get("inline") == "1"
    )
