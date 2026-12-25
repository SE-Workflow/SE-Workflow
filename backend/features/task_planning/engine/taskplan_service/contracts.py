"""M5 的输入/输出契约。

设计原则：凡是从模块 1 带过来的结构化事实（需求、验收、设计模块、
追溯关系）都原样保留，不用正文解析去反推；解析只负责规格里本来就有的
叙述性内容。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DesignModule:
    """模块 1 的设计单元（DES-xxx）。"""

    design_id: str
    name: str
    requirement_ids: list[str] = field(default_factory=list)
    responsibilities: list[str] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    # 只承载设计模块显式声明的写作用域；没有就保持空，不能从模块名猜路径。
    scope_paths: list[str] = field(default_factory=list)


@dataclass
class RequirementFact:
    """模块 1 审批通过的一条需求及其验收契约。"""

    requirement_id: str
    name: str
    description: str = ""
    module: str = ""
    priority: str = "P1"
    kind: str = "FR"
    acceptance: list[dict[str, Any]] = field(default_factory=list)
    preconditions: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    normal_flow: list[str] = field(default_factory=list)
    business_rules: list[str] = field(default_factory=list)
    error_handling: list[str] = field(default_factory=list)
    boundaries: list[str] = field(default_factory=list)
    # 需求本身也可以显式给出写作用域；与设计模块取并集。
    scope_paths: list[str] = field(default_factory=list)

    def acceptance_text(self) -> str:
        return "；".join(
            str(item.get("text") or "").strip()
            for item in self.acceptance
            if str(item.get("text") or "").strip()
        )


@dataclass
class HandoffContext:
    """一次设计交接的完整上下文。

    ``design_content`` 保留原始 Markdown，便于审计与下载；M5 的输入文档
    由结构化字段重新编排，避免把 ``DES-001`` 标题误识别成需求 ID。
    """

    project_name: str
    run_id: str = ""
    requirement_version: int = 1
    design_version: int = 1
    design_artifact_id: str = ""
    requirements_artifact_id: str = ""
    design_digest: str = ""
    design_approval_id: str = ""
    run_mode: str = "core"
    core_value: str = ""
    goals: list[str] = field(default_factory=list)
    non_goals: list[str] = field(default_factory=list)
    target_users: list[str] = field(default_factory=list)
    scope_in: list[str] = field(default_factory=list)
    scope_out: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    design_modules: list[DesignModule] = field(default_factory=list)
    traceability: dict[str, list[str]] = field(default_factory=dict)
    requirements: list[RequirementFact] = field(default_factory=list)
    design_sections: dict[str, str] = field(default_factory=dict)
    design_content: str = ""
    design_derived: bool = False
    """没有审批设计时，按需求模块派生的 WBS 分组；不代表真实设计追溯。"""

    # 源文档控制信息：编辑/重排后仍要能回答“这是哪个版本、什么状态、
    # 哪个文件”。不能把来源状态硬编码成 approved。
    source_status: str = "unknown"
    source_sha256: str = ""
    source_file: str = ""
    source_encoding: str = "utf-8"
    source_spec_version: str = "unversioned"
    source_metadata: dict[str, Any] = field(default_factory=dict)

    def requirement_ids(self) -> list[str]:
        return [item.requirement_id for item in self.requirements]

    def acceptance_index(self) -> dict[str, list[dict[str, Any]]]:
        """需求 → 验收条目（ID 稳定，来自模块 1 的 tests）。

        验收条目中的命令/探针/环境原样保留；它们只是证据线索，不代表已经
        执行。没有显式命令时保持空，由任务契约标注人工取证。
        """
        result: dict[str, list[dict[str, Any]]] = {}
        for requirement in self.requirements:
            items = []
            for index, item in enumerate(requirement.acceptance, start=1):
                identifier = str(item.get("id") or "").strip()
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                entry: dict[str, Any] = {
                    "id": identifier or f"AC-{requirement.requirement_id}-{index:02d}",
                    "requirement_id": requirement.requirement_id,
                    "text": text,
                }
                for field_name in ("method", "environment", "commands", "probes"):
                    value = item.get(field_name)
                    if value not in (None, "", []):
                        entry[field_name] = value
                items.append(entry)
            result[requirement.requirement_id] = items
        return result

    def module_for_requirement(self, requirement_id: str) -> str:
        design_ids = self.traceability.get(requirement_id) or []
        if design_ids:
            return design_ids[0]
        for requirement in self.requirements:
            if requirement.requirement_id != requirement_id:
                continue
            for module in self.design_modules:
                if requirement.module and requirement.module == module.name:
                    return module.design_id
        return ""


@dataclass
class TaskPlanBundle:
    """M5 的一次完整输出。"""

    task_plan: dict[str, Any]
    documents: dict[str, str]
    warnings: list[str] = field(default_factory=list)
