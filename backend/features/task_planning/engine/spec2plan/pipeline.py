"""V1 offline preview and CLI compatibility. Formal M5 requests use taskplan_service.start_workflow."""


from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from .analysis import SpecAnalysis, analyze_spec
from .decompose import decompose
from .governance import audit_spec
from .models import Agent, OrchestrationPlan, Task, validate_tasks
from .orchestrate import default_agents, load_agents_from_dicts, orchestrate
from .render import render_outputs, write_outputs
from .spec_parser import parse_spec
from .work_calendar import calendar_span, normalize_calendar

MAX_INPUT_BYTES = 20 * 1024 * 1024
_APPROVAL_STATUSES = {"approved", "pending", "rejected"}


@dataclass
class GenerationOptions:
    """模块级规划参数；只包含影响计划的内容，不含模型 provider 配置。"""

    project: str = ""
    owner: str = ""
    approver: str = ""
    granularity: str = "medium"
    # 大型规格的默认硬预算；显式传 0 表示不限制（CLI/API 可覆盖）。
    max_tasks: int = 120
    agents: list[Agent] | list[dict[str, Any]] | None = None
    baseline_keys: set[str] | None = None
    baseline_label: str = ""
    actuals: dict[str, float] | None = None
    approvals: list[dict[str, Any]] | None = None
    calendar: dict[str, Any] | None = None
    verification_map: dict[str, Any] | None = None
    verification_map_label: str = ""
    source_encoding: str = "utf-8"
    # 以下为新增人工输入；放在末尾，避免破坏已有位置参数调用。
    # 需求 ID → 人工确认的验证契约（方法/语句/命令/探针/环境）；在分解前
    # 写入需求，使验证任务按真实契约生成，而不是事后给缺口任务补字段。
    verification_plan: dict[str, Any] | None = None
    verification_plan_label: str = ""
    # 人工验收契约：需求 ID → 验收语句/命令/探针；没有显式输入时保持空，
    # 不从 Test Plan/Summary 推测。
    acceptance_contract: dict[str, Any] | None = None
    acceptance_contract_label: str = ""
    # 需求 ID → 显式写作用域；只来自设计模块/需求的结构化字段。
    scope_map: dict[str, list[str]] | None = None


@dataclass
class GeneratedPlan:
    """一次生成的完整结果；四件套可在内存中直接读取。"""

    plan: OrchestrationPlan
    analysis: SpecAnalysis
    source_encoding: str
    source_sha256: str
    source_name: str
    documents: dict[str, str] = field(default_factory=dict)

    @property
    def tasks_markdown(self) -> str:
        return self.documents["tasks_md"]

    @property
    def orchestration_markdown(self) -> str:
        return self.documents["orchestration_md"]

    def write(self, out_dir: str | Path, *, visualize: bool = False) -> dict[str, Path]:
        """把四件套写入目录；可视化只作为显式可选输出。"""
        return write_outputs(self.plan, out_dir, visualize=visualize)


def load_baseline_keys(path: Path) -> set[str]:
    """读取上一版 tasks.json 的稳定任务键。"""
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取基线 {path}：{exc}") from exc
    rows = payload.get("tasks") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"基线 {path} 缺少 tasks 数组，不是有效的 tasks.json。")
    keys: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("stable_key") or row.get("id") or "").strip()
        if key:
            keys.add(key)
    return keys


def load_actuals(path: Path) -> dict[str, float]:
    """读取历史实际工时，按 stable_key 映射到当前任务。"""
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取实际工时 {path}：{exc}") from exc
    rows = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("实际工时必须是数组，或包含 items 数组的对象。")
    actuals: dict[str, float] = {}
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {index} 条实际工时不是对象。")
        key = str(row.get("stable_key") or row.get("key") or "").strip()
        if not key:
            raise ValueError(f"第 {index} 条实际工时缺少 stable_key。")
        if key in actuals:
            raise ValueError(f"实际工时重复：{key}。")
        try:
            value = float(cast(Any, row.get("actual_effort", row.get("actual_days"))))
        except (TypeError, ValueError):
            raise ValueError(f"第 {index} 条实际工时必须是正数。") from None
        if value <= 0 or not math.isfinite(value):
            raise ValueError(f"第 {index} 条实际工时必须是有限正数。")
        actuals[key] = value
    return actuals


def load_approvals(path: Path) -> list[dict[str, Any]]:
    """读取签核记录；只记录人工批准事实，不覆盖自动审计。"""
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取签核记录 {path}：{exc}") from exc
    rows = payload.get("approvals") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("签核记录必须是数组，或包含 approvals 数组的对象。")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {index} 条签核记录不是对象。")
        gate = str(row.get("gate_id") or row.get("gate") or "").strip()
        status = str(row.get("status") or "").strip().lower()
        approver = str(row.get("approver") or "").strip()
        if not gate:
            raise ValueError(f"第 {index} 条签核记录缺少 gate_id。")
        if status not in _APPROVAL_STATUSES:
            raise ValueError(f"第 {index} 条签核记录 status 必须是 approved/pending/rejected。")
        if gate in seen:
            raise ValueError(f"签核记录重复：{gate}。同一门禁只能有一条当前记录。")
        seen.add(gate)
        records.append(
            {
                "gate_id": gate,
                "status": status,
                "approver": approver or "未指定",
                "approved_at": str(row.get("approved_at") or "").strip(),
                "comment": str(row.get("comment") or "").strip(),
            }
        )
    return records


def load_verification_map(path: Path) -> dict[str, Any]:
    """读取人工验证契约映射。

    映射只绑定需求到已存在的验证任务，并可补充人工确认的方法、语句、
    命令或探针；不会凭空创建测试任务。格式：
    ``{"requirements": {"REQ-001": {"task_ids": ["T12"], ...}}}``。
    """
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取验证契约映射 {path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("验证契约映射必须是 JSON 对象。")
    rows = payload.get("requirements", payload)
    if not isinstance(rows, dict):
        raise ValueError("验证契约映射必须包含 requirements 对象，或本身就是需求映射对象。")
    allowed_row_fields = {"task_ids", "method", "statement", "environment", "commands", "probes"}
    for req_id, row in rows.items():
        if not isinstance(req_id, str) or not req_id.strip():
            raise ValueError("验证契约映射的 requirement_id 必须是非空字符串。")
        if isinstance(row, list):
            row = {"task_ids": row}
        if not isinstance(row, dict):
            raise ValueError(f"{req_id} 的映射值必须是 task_ids 数组或对象。")
        unknown = set(row) - allowed_row_fields
        if unknown:
            raise ValueError(f"{req_id} 包含不支持的映射字段：{sorted(unknown)}。")
        task_ids = row.get("task_ids")
        if not isinstance(task_ids, list) or not task_ids:
            raise ValueError(f"{req_id} 必须提供非空 task_ids 数组。")
        for task_id in task_ids:
            if not isinstance(task_id, str) or not task_id.strip():
                raise ValueError(f"{req_id} 的 task_ids 必须是非空字符串数组。")
        for field_name in ("commands", "probes"):
            values = row.get(field_name, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item.strip() for item in values
            ):
                raise ValueError(f"{req_id} 的 {field_name} 必须是非空字符串数组。")
        for field_name in ("method", "statement", "environment"):
            value = row.get(field_name, "")
            if not isinstance(value, str):
                raise ValueError(f"{req_id} 的 {field_name} 必须是字符串。")
    return {
        "source": str(payload.get("source") or "").strip(),
        "requirements": {
            str(req_id).strip(): (
                {"task_ids": row} if isinstance(row, list) else dict(row)
            )
            for req_id, row in rows.items()
        },
    }


def validate_verification_plan(payload: Any) -> dict[str, Any]:
    """校验人工验证计划的结构；CLI、API 与服务层共用同一契约。"""
    if not isinstance(payload, dict):
        raise ValueError("验证计划必须是 JSON 对象。")
    rows = payload.get("requirements", payload)
    if not isinstance(rows, dict):
        raise ValueError("验证计划必须包含 requirements 对象，或本身就是需求映射对象。")
    allowed = {"method", "statement", "environment", "commands", "probes"}
    for req_id, row in rows.items():
        if not isinstance(req_id, str) or not req_id.strip():
            raise ValueError("验证计划的 requirement_id 必须是非空字符串。")
        if not isinstance(row, dict):
            raise ValueError(f"{req_id} 的验证计划必须是对象。")
        unknown = set(row) - allowed
        if unknown:
            raise ValueError(f"{req_id} 包含不支持的验证计划字段：{sorted(unknown)}。")
        method = str(row.get("method") or "").strip()
        statement = str(row.get("statement") or "").strip()
        if not method or not statement:
            raise ValueError(f"{req_id} 必须同时提供 method 和 statement。")
        for field_name in ("commands", "probes"):
            values = row.get(field_name, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item.strip() for item in values
            ):
                raise ValueError(f"{req_id} 的 {field_name} 必须是非空字符串数组。")
        environment = row.get("environment", "")
        if not isinstance(environment, str):
            raise ValueError(f"{req_id} 的 environment 必须是字符串。")
    return {
        "source": str(payload.get("source") or "").strip(),
        "requirements": {
            str(req_id).strip(): dict(row) for req_id, row in rows.items()
        },
    }


def load_verification_plan(path: Path) -> dict[str, Any]:
    """读取人工确认的验证计划（分解前契约）。

    与 ``verification_map`` 的区别：映射只能把需求绑定到已经存在的验证
    任务；本文件在分解前写入需求验证契约，让分解器生成真实验证任务。
    没有 ``method``/``statement`` 的条目会被拒绝，避免把“待验证”写成计划。
    """
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取验证计划 {path}：{exc}") from exc
    try:
        return validate_verification_plan(payload)
    except ValueError as exc:
        raise ValueError(f"验证计划 {path} 无效：{exc}") from exc


def load_scope_map(path: Path) -> dict[str, list[str]]:
    """读取需求 → 写作用域映射；空数组表示该需求没有声明写域。"""
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取写域映射 {path}：{exc}") from exc
    rows = payload.get("requirements", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, dict):
        raise ValueError("写域映射必须是需求对象，或包含 requirements 对象。")
    result: dict[str, list[str]] = {}
    for req_id, paths in rows.items():
        if not isinstance(req_id, str) or not req_id.strip():
            raise ValueError("写域映射的 requirement_id 必须是非空字符串。")
        if not isinstance(paths, list) or any(
            not isinstance(item, str) or not item.strip() for item in paths
        ):
            raise ValueError(f"{req_id} 的写域必须是路径字符串数组。")
        if paths:
            result[req_id.strip()] = list(dict.fromkeys(item.strip() for item in paths))[:32]
    return result


def apply_scope_map(
    tasks: list[Task],
    scope_map: dict[str, list[str]] | None,
    *,
    requirement_ids: set[str] | None = None,
) -> dict[str, Any]:
    """把需求/设计模块的显式写域合并到任务，供调度器判断并行冲突。

    只接受结构化输入；没有映射的任务保持 ``scope_known=False``。调用必须
    发生在 ``orchestrate`` 之前，否则排期仍按“写域未知”串行。未知需求 ID
    或绝对/越界路径直接报错，避免映射文件与规格悄悄错位。
    """
    if not scope_map:
        return {"enabled": False, "requirements": [], "task_ids": []}
    normalized: dict[str, list[str]] = {}
    for key, values in scope_map.items():
        requirement_id = str(key).strip()
        if not requirement_id or not isinstance(values, list):
            raise ValueError("scope_map 必须是“需求 ID → 路径数组”的对象。")
        if requirement_ids is not None and requirement_id not in requirement_ids:
            raise ValueError(f"scope_map 引用未知需求 ID：{requirement_id}")
        paths: list[str] = []
        for value in values:
            path = str(value).strip().replace("\\", "/")
            if not path:
                continue
            if (
                path.startswith("/")
                or path.startswith("~")
                or "://" in path
                or ".." in path.split("/")
                or re.match(r"^[A-Za-z]:/", path)
            ):
                raise ValueError(f"{requirement_id} 的写域不是安全相对路径：{value}")
            if path not in paths:
                paths.append(path)
        if paths:
            normalized[requirement_id] = paths[:32]
    touched: set[str] = set()
    for task in tasks:
        paths = [str(path).strip() for path in (task.scope_paths or []) if str(path).strip()]
        for requirement_id in task.requirement_ids or []:
            for path in normalized.get(str(requirement_id), []):
                if path not in paths:
                    paths.append(path)
        if paths:
            task.scope_paths = list(dict.fromkeys(paths))[:32]
            task.scope_known = True
            touched.add(task.id)
    return {
        "enabled": True,
        "requirements": sorted(normalized),
        "task_ids": sorted(touched),
    }


def apply_verification_map(
    tasks: list[Task],
    requirements: list[Any],
    mapping: dict[str, Any] | None,
    *,
    label: str = "",
) -> dict[str, Any]:
    """把人工验证契约绑定到已经生成的验证任务。

    这是覆盖矩阵的输入补丁，不是自动推断：task_id 必须已经存在且属于
    verification 阶段；需求 ID 必须存在于当前规格。未知 ID 直接报错，
    避免映射文件与规格悄悄错位。
    """
    if not mapping:
        return {"enabled": False, "entries": 0, "requirements": [], "task_ids": []}
    rows = mapping.get("requirements", mapping) if isinstance(mapping, dict) else mapping
    if not isinstance(rows, dict):
        raise ValueError("验证契约映射必须是需求对象。")
    task_by_id = {task.id: task for task in tasks}
    req_by_id = {str(getattr(req, "id", "") or ""): req for req in requirements}
    mapped_requirements: list[str] = []
    mapped_tasks: list[str] = []
    added_commands = 0
    added_probes = 0
    task_requirement_map: dict[str, set[str]] = {}
    task_statement_map: dict[str, list[str]] = {}
    task_method_map: dict[str, list[str]] = {}
    for req_id, row in rows.items():
        if req_id not in req_by_id:
            raise ValueError(f"验证契约映射引用未知需求 ID：{req_id}")
        if not isinstance(row, dict):
            raise ValueError(f"{req_id} 的映射值必须是对象。")
        unknown_fields = set(row) - {
            "task_ids", "method", "statement", "environment",
            "commands", "probes", "evidence",
        }
        if unknown_fields:
            raise ValueError(f"{req_id} 包含不支持的映射字段：{sorted(unknown_fields)}。")
        task_ids = row.get("task_ids") or []
        if (
            not isinstance(task_ids, list)
            or not task_ids
            or any(not isinstance(item, str) or not item.strip() for item in task_ids)
        ):
            raise ValueError(f"{req_id} 必须提供非空字符串 task_ids 数组。")
        for field_name in ("commands", "probes", "evidence"):
            values = row.get(field_name, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item.strip() for item in values
            ):
                raise ValueError(f"{req_id} 的 {field_name} 必须是非空字符串数组。")
        for field_name in ("method", "statement", "environment"):
            if not isinstance(row.get(field_name, ""), str):
                raise ValueError(f"{req_id} 的 {field_name} 必须是字符串。")
        for task_id in task_ids:
            task = task_by_id.get(task_id)
            if task is None:
                raise ValueError(f"验证契约映射引用未知任务 ID：{task_id}")
            if task.phase != "verification":
                raise ValueError(f"{task_id} 不是验证阶段任务，不能绑定验证契约。")
            if "verification-gap" in task.tags:
                raise ValueError(f"{task_id} 是验证缺口任务，不能当作已验证任务绑定。")
            if req_id not in task.requirement_ids:
                task.requirement_ids.append(req_id)
            task_requirement_map.setdefault(task_id, set()).add(req_id)
            for tag in ("verification", "verification-map"):
                if tag not in task.tags:
                    task.tags.append(tag)
            for field_name, counter_name in (("commands", "commands"), ("probes", "probes")):
                for value in row.get(field_name, []) or []:
                    target = getattr(task, f"verification_{counter_name}")
                    if value not in target:
                        target.append(value)
                        if field_name == "commands":
                            added_commands += 1
                        else:
                            added_probes += 1
            if str(row.get("method") or "").strip():
                task_method_map.setdefault(task_id, []).append(str(row["method"]).strip())
            if str(row.get("statement") or "").strip():
                task_statement_map.setdefault(task_id, []).append(str(row["statement"]).strip())
            if str(row.get("environment") or "").strip():
                task.verification_environment = str(row["environment"]).strip()
            task.evidence_required = list(dict.fromkeys(
                task.evidence_required
                + [
                    str(item).strip()
                    for item in (row.get("evidence") or [])
                    if str(item).strip()
                ]
                + [f"人工验证映射 {req_id}：{label or '外部映射文件'}；按验收证据要求取证。"]
            ))
            mapped_tasks.append(task_id)
        requirement = req_by_id[req_id]
        if str(row.get("method") or "").strip():
            requirement.verification_method = str(row["method"]).strip()
        if str(row.get("statement") or "").strip():
            requirement.verification_statement = str(row["statement"]).strip()
        mapped_requirements.append(req_id)

    for task_id, req_ids in task_requirement_map.items():
        task = task_by_id[task_id]
        methods = sorted(set(task_method_map.get(task_id, [])))
        if len(methods) == 1:
            task.verification_method = methods[0]
        elif len(methods) > 1:
            task.verification_method = "多方法（见需求矩阵）"
        statements = sorted(set(task_statement_map.get(task_id, [])))
        if statements:
            if len(req_ids) == 1:
                task.verification_statement = statements[0]
            else:
                task.verification_statement = (
                    f"人工映射覆盖 {len(req_ids)} 条需求"
                    f"（{', '.join(sorted(req_ids))}）；验证语句见需求矩阵。"
                )

    return {
        "enabled": True,
        "source": str(mapping.get("source") or "").strip(),
        "label": label,
        "entries": len(rows),
        "requirements": sorted(set(mapped_requirements)),
        "task_ids": sorted(set(mapped_tasks)),
        "commands_added": added_commands,
        "probes_added": added_probes,
        "evidence_task_ids": sorted({
            task.id for task in tasks
            if task.id in set(mapped_tasks)
            and (task.verification_commands or task.verification_probes)
        }),
        "executable_requirement_ids": sorted({
            req_id for req_id in set(mapped_requirements)
            if any(
                req_id in task.requirement_ids
                and (task.verification_commands or task.verification_probes)
                for task in tasks
            )
        }),
    }


def summarize_approvals(records: list[dict[str, Any]], plan_gate_ids: list[str]) -> dict[str, Any]:
    """汇总签核覆盖情况，不把部分批准伪装成完整批准。"""
    required = ["RG-1", "QG-A", *plan_gate_ids]
    approved = {row["gate_id"] for row in records if row["status"] == "approved"}
    rejected = {row["gate_id"] for row in records if row["status"] == "rejected"}
    pending = {row["gate_id"] for row in records if row["status"] == "pending"}
    missing = [gate for gate in required if gate not in approved]
    if rejected:
        status = "rejected"
    elif not records:
        status = "missing"
    elif pending:
        status = "pending"
    elif not missing:
        status = "approved"
    else:
        status = "partial"
    return {
        "status": status,
        "required_gates": required,
        "approved_gates": sorted(approved),
        "pending_gates": sorted(pending),
        "rejected_gates": sorted(rejected),
        "missing_gates": missing,
        "record_count": len(records),
    }


def apply_actuals(tasks: list[Task], actuals: dict[str, float]) -> dict[str, Any]:
    """用已发生的历史工时校准匹配任务，并明确报告未匹配项。"""
    matched: list[str] = []
    unmatched = sorted(set(actuals) - {task.stable_key for task in tasks})
    before = round(sum(task.effort for task in tasks), 3)
    for task in tasks:
        actual = actuals.get(task.stable_key)
        if actual is None:
            continue
        task.effort = round(actual, 3)
        task.estimate_confidence = "high"
        task.estimate_low = round(actual * 0.95, 2)
        task.estimate_high = round(actual * 1.05, 2)
        task.estimate_basis = f"实际工时回填：{actual:.2f} 人日（stable_key 精确匹配）"
        matched.append(task.stable_key)
    after = round(sum(task.effort for task in tasks), 3)
    return {
        "matched_count": len(matched),
        "unmatched_count": len(unmatched),
        "unmatched_keys": unmatched,
        "total_effort_before": before,
        "total_effort_after": after,
    }


def generate_plan(
    spec_text: str,
    *,
    source_name: str = "design-v001.md",
    options: GenerationOptions | None = None,
) -> GeneratedPlan:
    """执行唯一的公开规划流水线。

    ``spec_text`` 是已经解码的规格正文；文件格式读取由 ``document_io`` 或
    调用方负责。这样 PDF/Word 适配器、Web 表单和测试可以共用同一条解析链。
    """
    options = options or GenerationOptions()
    if len(spec_text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError(
            f"规格超过 {MAX_INPUT_BYTES} 字节上限；请拆分文档或先做格式精简。"
        )
    if not spec_text.strip():
        raise ValueError("规格正文为空。")
    if options.max_tasks < 0:
        raise ValueError("max_tasks 不能为负数。")
    if options.granularity not in {"coarse", "medium", "fine"}:
        raise ValueError("granularity 必须是 coarse/medium/fine。")

    source_path = Path(source_name)
    doc = parse_spec(spec_text, fallback_title=source_path.stem, source_name=str(source_name))
    verification_map_req_ids: set[str] = set()
    if isinstance(options.verification_map, dict):
        rows = options.verification_map.get("requirements", options.verification_map)
        if isinstance(rows, dict):
            verification_map_req_ids = {str(req_id).strip() for req_id in rows}
    verification_plan = options.verification_plan
    if verification_plan:
        try:
            verification_plan = validate_verification_plan(verification_plan)
        except ValueError as exc:
            raise ValueError(f"验证计划无效：{exc}") from exc
    analysis = analyze_spec(
        doc,
        granularity=options.granularity,
        max_tasks=options.max_tasks,
        skip_gap_requirement_ids=verification_map_req_ids,
        verification_plan=verification_plan,
    )
    warnings: list[str] = []
    verification_plan_stats = dict(analysis.verification_plan_stats or {})
    if verification_plan_stats.get("entries"):
        warnings.append(
            "验证契约来自人工验证计划："
            + (options.verification_plan_label or "未命名计划")
            + f"（{verification_plan_stats['entries']} 条需求）；"
            "命令/探针只表示执行入口已登记，不表示已经执行或通过。"
        )
    pending_plan_ids = list(verification_plan_stats.get("pending_requirement_ids") or [])
    if pending_plan_ids:
        warnings.append(
            "人工验证计划暂未匹配到已解析需求："
            + "、".join(pending_plan_ids)
            + "；通用规格若走 REQ-### 兜底路径会再次应用，当前不能视为已覆盖。"
        )
    tasks, decompose_warnings = decompose(analysis)
    warnings.extend(decompose_warnings)

    scope_stats = apply_scope_map(
        tasks,
        options.scope_map,
        requirement_ids={str(req.id) for req in analysis.requirements if str(req.id)},
    )
    if scope_stats.get("task_ids"):
        warnings.append(
            "写作用域来自设计模块/需求的结构化路径："
            f"{len(scope_stats['task_ids'])} 个任务已声明 scope_paths；"
            "排期按真实路径冲突判断并行。"
        )

    verification_map_stats: dict[str, Any] = {"enabled": False, "entries": 0}
    if options.verification_map:
        verification_map_stats = apply_verification_map(
            tasks,
            analysis.requirements,
            options.verification_map,
            label=options.verification_map_label,
        )
        if verification_map_stats.get("entries"):
            # 映射是人工输入补丁；重新计算规格就绪度，避免“需求已经绑定
            # 验证任务、但就绪卡片仍显示 0/N 条有验证契约”的陈旧读数。
            analysis.readiness = audit_spec(doc, analysis)
            warnings.append(
                "验证契约来自验收用例映射："
                + (options.verification_map_label or "未命名映射")
                + f"（{verification_map_stats['entries']} 条需求）；"
                "只表示证据线索已绑定，不表示验证已执行。"
            )

    calibration = None
    if options.actuals:
        calibration = apply_actuals(tasks, options.actuals)
        if calibration["unmatched_keys"]:
            warnings.append(
                "实际工时未匹配到当前任务（stable_key 不一致）："
                + "、".join(calibration["unmatched_keys"][:5])
            )

    problems = validate_tasks(tasks)
    if problems:
        raise ValueError("任务分解校验失败：" + "；".join(problems))

    if options.agents is None or not options.agents:
        agents = default_agents(tasks)
    elif isinstance(options.agents[0], Agent):
        agents = list(options.agents)  # type: ignore[arg-type]
    else:
        agents = load_agents_from_dicts(list(options.agents))  # type: ignore[arg-type]

    project = options.project.strip() or doc.title
    digest = hashlib.sha256(spec_text.encode("utf-8")).hexdigest()
    metadata = dict(doc.metadata or {})
    spec_version = str(
        metadata.get("version")
        or metadata.get("spec_version")
        or metadata.get("revision")
        or "unversioned"
    ).strip()
    source_status = str(metadata.get("status") or "unknown").strip()
    context = {
        "spec_type": analysis.spec_type,
        "source_file": str(source_name),
        "source_encoding": options.source_encoding,
        "source_sha256": digest,
        "source_metadata": metadata,
        "document_control": {
            "spec_version": spec_version,
            "source_status": source_status,
            "source_encoding": options.source_encoding,
        },
        "granularity": analysis.granularity,
        "project_owner": options.owner.strip(),
        "accountable": (options.approver or options.owner).strip(),
        "goals": analysis.goals,
        "non_goals": analysis.non_goals,
        "requirements": [item.to_dict() for item in analysis.requirements],
        "requirement_count": len(analysis.requirements),
        "section_count": len(doc.sections),
        "work_unit_count": len(analysis.units),
        "task_cap": options.max_tasks,
        "readiness": analysis.readiness,
        "spec_warnings": analysis.warnings,
        "calibration": calibration,
        "verification_map": verification_map_stats,
        "verification_plan": verification_plan_stats,
        "scope_map": scope_stats,
    }
    plan = orchestrate(
        project=project,
        spec_title=doc.title,
        tasks=tasks,
        agents=cast(list[Agent], agents),
        context=context,
        input_digest=digest,
        readiness=analysis.readiness,
    )
    plan.metrics["spec_type"] = analysis.spec_type
    plan.metrics["granularity"] = analysis.granularity
    plan.metrics["work_unit_count"] = len(analysis.units)
    plan.metrics["task_cap"] = options.max_tasks
    plan.metrics["verification_plan"] = verification_plan_stats
    plan.metrics["scope_map"] = scope_stats
    plan.warnings = list(dict.fromkeys(warnings + plan.warnings))
    plan.assumptions.append(
        "编排拓扑为建议层：只读现有任务图与 Agent 分配，不改变任务、依赖或 makespan。"
    )

    if options.approvals is not None:
        summary = summarize_approvals(options.approvals, [gate["id"] for gate in plan.quality_gates])
        plan.context["approvals"] = options.approvals
        plan.context["approval_summary"] = summary
        plan.context["document_control"]["approval_status"] = summary["status"]
        if summary["status"] != "approved":
            plan.warnings.append(
                f"签核状态为 {summary['status']}；缺少批准的门禁："
                + "、".join(summary["missing_gates"][:6])
            )

    if options.calendar is not None:
        calendar = normalize_calendar(options.calendar)
        first_day, last_day = calendar_span(calendar, plan.makespan)
        plan.context["calendar"] = calendar
        plan.metrics["calendar_start"] = first_day.isoformat()
        plan.metrics["calendar_finish"] = last_day.isoformat()
        plan.assumptions = [
            assumption
            for assumption in plan.assumptions
            if "未设置日历工作日" not in assumption
        ]
        plan.assumptions.append(
            "日历日期按 start_date/workdays/holidays 映射，仅供展示；"
            "工期和 makespan 仍以人日为单位。"
        )

    if options.baseline_keys is not None:
        current_keys = [task.stable_key for task in plan.tasks]
        added = sorted(set(current_keys) - options.baseline_keys)
        removed = sorted(options.baseline_keys - set(current_keys))
        unchanged = sorted(set(current_keys) & options.baseline_keys)
        change = {
            "baseline_file": options.baseline_label,
            "added": added,
            "removed": removed,
            "unchanged": unchanged,
            "added_count": len(added),
            "removed_count": len(removed),
            "unchanged_count": len(unchanged),
        }
        plan.context["change_control"] = change
        plan.metrics["task_delta"] = {
            "added": len(added),
            "removed": len(removed),
            "unchanged": len(unchanged),
        }

    documents = render_outputs(plan)
    return GeneratedPlan(
        plan=plan,
        analysis=analysis,
        source_encoding=options.source_encoding,
        source_sha256=digest,
        source_name=str(source_name),
        documents=documents,
    )


def slug(value: str) -> str:
    """输出目录用的稳定 slug；保留调用方显式传入的 ASCII 名称。"""
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    return text or "spec"
