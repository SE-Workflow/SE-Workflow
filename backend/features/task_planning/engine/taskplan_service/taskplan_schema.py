"""TaskPlan 的公开契约、生命周期与轻量结构校验。

这里不依赖 jsonschema 第三方库：仓库内导入 TaskPlan 时用同一份字段规则
做确定性检查，API 则把 ``TASKPLAN_JSON_SCHEMA`` 原样暴露给外部工具。
"""

from __future__ import annotations

from typing import Any

TASKPLAN_SCHEMA_VERSION = "1.0.0"
GENERATOR_NAME = "spec2plan-taskplan"
GENERATOR_VERSION = "1.0.0"

TASKPLAN_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://se-workflow.local/schema/taskplan-1.0.0.json",
    "title": "SE Workflow TaskPlan",
    "type": "object",
    "required": [
        "schema_version",
        "plan_id",
        "plan_version",
        "revision",
        "status",
        "generator",
        "lifecycle",
        "source",
        "tasks",
        "dependencies",
        "validation_result",
        "documents",
    ],
    "properties": {
        "schema_version": {"type": "string", "const": TASKPLAN_SCHEMA_VERSION},
        "plan_id": {"type": "string", "minLength": 1},
        "plan_version": {"type": "integer", "minimum": 1},
        "revision": {"type": "integer", "minimum": 1},
        "status": {"type": "string"},
        "generator": {
            "type": "object",
            "required": ["name", "version"],
            "properties": {
                "name": {"type": "string"},
                "version": {"type": "string"},
                "pipeline_schema_version": {"type": "string"},
            },
        },
        "lifecycle": {
            "type": "object",
            "required": ["state", "frozen"],
            "properties": {
                "state": {"type": "string"},
                "frozen": {"type": "boolean"},
                "frozen_at": {"type": "string"},
                "transitions": {"type": "array"},
            },
        },
        "source": {
            "type": "object",
            "required": ["document_id", "filename", "status", "context"],
            "properties": {
                "document_id": {"type": "string", "minLength": 1},
                "filename": {"type": "string", "minLength": 1},
                "status": {"type": "string"},
                "version": {},
                "context": {"type": "object"},
            },
        },
        "tasks": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "task_id",
                    "title",
                    "phase",
                    "requirement_ids",
                    "support_requirement_ids",
                    "verification_gap_requirement_ids",
                    "source_refs",
                ],
                "properties": {
                    "task_id": {"type": "string", "minLength": 1},
                    "stable_key": {"type": "string"},
                    "title": {"type": "string", "minLength": 1},
                    "phase": {
                        "enum": ["design", "implementation", "verification", "delivery"]
                    },
                    "requirement_ids": {"type": "array", "items": {"type": "string"}},
                    "support_requirement_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "verification_gap_requirement_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "source_refs": {"type": "array"},
                    "dependencies": {"type": "array", "items": {"type": "string"}},
                    "verification_method": {"type": "string"},
                    "verification_statement": {"type": "string"},
                    "verification_environment": {"type": "string"},
                    "verification_commands": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "verification_probes": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "evidence_required": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "scope_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "scope_known": {"type": "boolean"},
                    "write_scope": {"type": "string"},
                },
            },
        },
        "dependencies": {
            "type": "object",
            "required": ["nodes", "edges", "levels"],
            "properties": {
                "nodes": {"type": "array"},
                "edges": {"type": "array"},
                "levels": {"type": "object"},
            },
        },
        "validation_result": {
            "type": "object",
            "required": ["passed", "execution_ready", "checks"],
            "properties": {
                "passed": {"type": "boolean"},
                "execution_ready": {"type": "boolean"},
                "execution_gate": {"type": "object"},
                "approval": {
                    "type": ["object", "null"],
                    "properties": {
                        "decision": {"type": "string"},
                        "reviewer": {"type": "string"},
                        "scope": {"type": "string"},
                        "approved_at": {"type": "string"},
                        "note": {"type": "string"},
                        "basis": {"type": "string"},
                    },
                },
                "audit_status": {"type": "string"},
                "readiness_status": {"type": "string"},
                "release_status": {"type": "string"},
                "checks": {"type": "array"},
            },
        },
        "approval": {"type": ["object", "null"]},
        "documents": {"type": "object"},
        "delivery": {
            "type": "object",
            "properties": {
                "schema_version": {"type": "string"},
                "required": {"type": "array", "items": {"type": "string"}},
                "artifacts": {"type": "array"},
                "complete": {"type": "boolean"},
                "missing": {"type": "array", "items": {"type": "string"}},
                "bundle_sha256": {"type": "string"},
            },
        },
        "orchestration": {
            "type": "object",
            "properties": {
                "topology": {
                    "type": "object",
                    "description": (
                        "可选的组织拓扑建议；advisory=true 时不改变任务、依赖、"
                        "Agent 分配和 makespan。"
                    ),
                    "properties": {
                        "schema": {"type": "string"},
                        "advisory": {"type": "boolean"},
                        "does_not_change_plan": {"type": "boolean"},
                        "scale": {"type": "object"},
                        "integration_gate": {"type": "object"},
                        "blocks": {"type": "array"},
                        "handoffs": {"type": "array"},
                        "organization": {"type": "object"},
                        "policies": {"type": "object"},
                    },
                }
            },
        },
    },
}


def validate_taskplan(task_plan: Any) -> dict[str, Any]:
    """导入/冻结前的最小结构校验；返回原对象，失败抛 ValueError。

    对旧版 TaskPlan 做显式迁移（补 schema/lifecycle/support 分组），不把
    “旧文件缺字段”误判成业务数据错误；迁移后仍按 1.0 契约校验。
    """
    if not isinstance(task_plan, dict):
        raise ValueError("TaskPlan 必须是 JSON 对象")
    if task_plan.get("schema_version") == "2.0.0":
        raise ValueError("V2 必须使用工作流版本接口，不能按 V1 导入或覆盖审批")
    if not task_plan.get("tasks"):
        raise ValueError("TaskPlan.tasks 必须是非空数组")
    task_plan.setdefault("schema_version", TASKPLAN_SCHEMA_VERSION)
    task_plan.setdefault("plan_version", 1)
    task_plan.setdefault("revision", 1)
    task_plan.setdefault("status", "draft")
    task_plan.setdefault(
        "generator",
        {"name": GENERATOR_NAME, "version": "legacy", "pipeline_schema_version": ""},
    )
    task_plan.setdefault("plan_id", str(task_plan.get("source", {}).get("document_id") or "legacy-plan"))
    lifecycle = task_plan.get("lifecycle")
    if not isinstance(lifecycle, dict):
        task_plan["lifecycle"] = {
            "state": str(task_plan.get("status") or "draft"),
            "frozen": str(task_plan.get("status")) == "frozen",
            "frozen_at": "",
            "transitions": [],
        }
    source = task_plan.get("source")
    if not isinstance(source, dict):
        raise ValueError("TaskPlan.source 必须是对象")
    source.setdefault("document_id", task_plan["plan_id"])
    source.setdefault("filename", f"{source['document_id']}.md")
    source.setdefault("status", "unknown")
    if not isinstance(source.get("context"), dict):
        source["context"] = {}
    dependencies = task_plan.get("dependencies")
    if not isinstance(dependencies, dict):
        dependencies = {}
        task_plan["dependencies"] = dependencies
    dependencies.setdefault("nodes", [
        str(task.get("task_id")) for task in task_plan["tasks"] if task.get("task_id")
    ])
    dependencies.setdefault("edges", [])
    dependencies.setdefault("levels", {})
    validation = task_plan.get("validation_result")
    if not isinstance(validation, dict):
        validation = {}
        task_plan["validation_result"] = validation
    validation.setdefault("passed", False)
    validation.setdefault("execution_ready", False)
    validation.setdefault("checks", [])
    task_plan.setdefault("documents", {})
    for index, task in enumerate(task_plan.get("tasks") or [], start=1):
        if not isinstance(task, dict):
            raise ValueError(f"TaskPlan.tasks[{index}] 必须是对象")
        for key in ("requirement_ids", "support_requirement_ids",
                    "verification_gap_requirement_ids", "source_refs"):
            if not isinstance(task.get(key), list):
                task[key] = []
        task.setdefault("stable_key", "")
        task.setdefault("title", str(task.get("task_id") or f"T{index:02d}"))
        task.setdefault("phase", "implementation")
        if not str(task.get("task_id") or "").strip():
            raise ValueError(f"TaskPlan.tasks[{index}].task_id 不能为空")
        if not str(task.get("title") or "").strip():
            raise ValueError(f"TaskPlan.tasks[{index}].title 不能为空")
        if str(task.get("phase")) not in {"design", "implementation", "verification", "delivery"}:
            task["phase"] = "implementation"
    return task_plan


def freeze_taskplan(task_plan: dict[str, Any], *, note: str = "") -> dict[str, Any]:
    """把 TaskPlan 置为冻结状态；冻结后编辑/重排必须创建新修订版。"""
    from datetime import datetime

    validate_taskplan(task_plan)
    lifecycle = dict(task_plan.get("lifecycle") or {})
    if lifecycle.get("frozen"):
        return task_plan
    # 冻结结论必须服务端重算：随包携带的 validation_result 可能伪造或过期；
    # 仅保留服务端已记录的人工放行，其余结论一律重新计算。
    from .taskplan import recompute_validation

    existing_approval = (task_plan.get("validation_result") or {}).get("approval")
    recompute_validation(
        task_plan,
        approval=existing_approval if isinstance(existing_approval, dict) else None,
        note="冻结重算：审计结论以服务端重算为准",
    )
    lifecycle = dict(task_plan.get("lifecycle") or {})
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lifecycle.update(
        {
            "state": "frozen",
            "frozen": True,
            "frozen_at": now,
            "transitions": list(lifecycle.get("transitions") or [])
            + [{"state": "frozen", "at": now, "note": note or "计划冻结"}],
        }
    )
    task_plan["lifecycle"] = lifecycle
    task_plan["status"] = "frozen"
    task_plan["updated_at"] = now
    return task_plan
