"""模块 1 设计规格（SDD）→ M5 结构化输入。

模块 1 导出的设计规格是一份固定形状的 Markdown：

```
# 软件设计规格 SDD-001
## 目标与实现约束
## 系统架构与技术选型
## 模块划分
### DES-001 录入并检测课程冲突
**职责** ...
**接口** ...
**依赖模块** ...
**关联需求** - FR-001
**验收** - 尝试为……
## 需求与设计追溯
```

这份文档只给“关联需求 ID”，没有需求正文；如果按通用需求列表解析，会把
`DES-###` 或“关联需求”当成需求条目，验收也会全部丢失。这里把它还原成
模块 1 的结构化交接（design handoff + requirements spec），供 M5 V2 正式工作流
的 ``design_input.prepare`` 使用：验收只来自 ``**验收**`` 原文，不补造。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

SDD_TITLE = re.compile(r"^#\s*软件设计规格\s+(SDD-\d{3,})\s*$", re.MULTILINE)
SRS_REF = re.compile(r"SRS-(\d{3,})")
MODULE_HEAD = re.compile(r"^###\s+(DES-\d{3,})\s+(.+?)\s*$", re.MULTILINE)
SECTION_HEAD = re.compile(r"^##\s+(.+?)\s*$")
FIELD_HEAD = re.compile(r"^\*\*(.+?)\*\*\s*$")
BULLET = re.compile(r"^[-*+]\s+(.+?)\s*$")

# 字段名 → 设计模块属性
_FIELD_MAP = {
    "职责": "responsibilities",
    "接口": "interfaces",
    "依赖模块": "depends_on",
    "关联需求": "requirement_ids",
    "验收": "acceptance",
}


@dataclass
class Module1Design:
    """模块 1 设计规格的还原结果。"""

    handoff: dict[str, Any]
    spec: dict[str, Any]
    project_name: str = ""
    document_id: str = ""
    design_version: int = 1
    requirements_version: int = 1
    warnings: list[str] = field(default_factory=list)


def looks_like_module1_sdd(text: str) -> bool:
    return bool(SDD_TITLE.search(text)) and bool(MODULE_HEAD.search(text))


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _split_bullets(lines: list[str]) -> list[str]:
    values: list[str] = []
    buffer = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            if buffer:
                values.append(_norm(buffer))
                buffer = ""
            continue
        match = BULLET.match(line)
        if match:
            if buffer:
                values.append(_norm(buffer))
                buffer = ""
            values.append(_norm(match.group(1)))
            continue
        buffer = f"{buffer} {line}".strip()
    if buffer:
        values.append(_norm(buffer))
    return [item for item in values if item]


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _parse_modules(lines: list[str]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """返回模块列表和其他章节正文。"""
    modules: list[dict[str, Any]] = []
    sections: dict[str, list[str]] = {}
    current_section = ""
    current_module: dict[str, Any] | None = None
    current_field: list[str] | None = None

    for line in lines:
        section = SECTION_HEAD.match(line)
        if section:
            current_section = _norm(section.group(1))
            current_module = None
            current_field = None
            sections.setdefault(current_section, [])
            continue
        module = MODULE_HEAD.match(line)
        if module and ("模块" in current_section or not current_section):
            current_module = {
                "design_id": module.group(1),
                "name": _norm(module.group(2)),
                "responsibilities": [],
                "interfaces": [],
                "depends_on": [],
                "requirement_ids": [],
                "acceptance": [],
                "raw": [],
            }
            modules.append(current_module)
            current_field = None
            continue
        if current_module is not None:
            field = FIELD_HEAD.match(line)
            if field:
                key = _norm(field.group(1))
                current_field = (
                    current_module[_FIELD_MAP[key]]
                    if key in _FIELD_MAP
                    else current_module["raw"]
                )
                continue
            if current_field is not None:
                current_field.append(line)
            else:
                current_module["raw"].append(line)
            continue
        if current_section:
            sections.setdefault(current_section, []).append(line)

    for module in modules:
        for key in ("responsibilities", "interfaces", "depends_on", "acceptance"):
            module[key] = _unique(_split_bullets(module[key]))
        identifiers = " ".join(module["requirement_ids"] + module["raw"])
        module["requirement_ids"] = _unique(
            re.findall(r"[A-Z]{2,5}-\d{1,4}", identifiers)
        )
    return modules, {key: "\n".join(value) for key, value in sections.items()}


def _traceability_rows(section_text: str) -> list[tuple[str, str, str]]:
    """读取“需求与设计追溯”表格中的需求行；表头/分隔行自动跳过。"""
    rows: list[tuple[str, str, str]] = []
    for raw in section_text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells or not re.fullmatch(r"[A-Z]{2,5}-\d{1,4}", cells[0]):
            continue
        design_id = cells[1] if len(cells) > 1 else ""
        reason = cells[2] if len(cells) > 2 else ""
        if design_id and not re.fullmatch(r"DES-\d{3,}", design_id):
            design_id = ""
        rows.append((cells[0], design_id, reason))
    return rows


_AC = re.compile(r"(?<![A-Za-z0-9-])AC-([A-Z]{2,5}-\d{1,4})-(\d+)(?![A-Za-z0-9-])")
_REQ = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2,5}-\d{1,4})(?!\d)")
_NOTE = re.compile(r"^(?:待确认(?:项|信息|事项)?|缺失信息与假设|假设|备注|说明|风险|可验证方式)\s*[：:]")


def _acceptance_ids(text: str) -> list[str]:
    """SDD 的编号可并列、置于句末，或以同一需求内的连续范围表示。"""
    ids = []
    previous = None
    for match in _AC.finditer(text):
        if (previous and previous[1] == match[1]
                and text[previous.end():match.start()].strip() in {"至", "到", "~", "～"}):
            start, end = int(previous[2]), int(match[2])
            if not 0 < end - start <= 100:
                raise ValueError(f"验收编号范围无效或过大：{previous[0]} 至 {match[0]}")
            ids.extend(f"AC-{match[1]}-{n:0{len(previous[2])}d}" for n in range(start + 1, end))
        ids.append(match[0])
        previous = match
    return _unique(ids)


def _acceptance_entries(requirement_id: str, items: list[str]) -> list[dict[str, str]]:
    # 同一验收可由多个模块引用。M1 的模块验收可能以“AC-...：...”重述同一编号，
    # 保留每处原文并按编号合并，只生成一个对应场景，避免把模块级重述误判为冲突。
    evidence: dict[str, list[str]] = {}
    for index, text in enumerate(_unique(items), start=1):
        # 这些说明仍在原文和模块内供审查，不能充当可执行的验收场景。
        if _NOTE.match(text):
            continue
        ids = _acceptance_ids(text)
        if not ids:
            original = re.match(r"^((?:[A-Z][A-Za-z0-9]*-)+\d+(?:-\d+)*)(?=\s|[：:]|$)", text)
            # 无编号的可验证条目仅分配本地索引，避免冒充上游 AC 编号。
            if original and original[1] != requirement_id:
                ids = [original[1]]
            else:
                ids = [f"SDD-LOCAL-{requirement_id}-{index:02d}"]
        # 仅在明确逐项列举且数量相等时拆分，保留共享场景的完整描述。
        separate = re.search(r"[：:]\s*分别(?:覆盖|为|是)\s*[：:]?\s*(.+)", text)
        parts = re.split(r"、|；", separate[1].rstrip("。")) if separate else []
        criteria = dict(zip(ids, parts)) if len(parts) == len(ids) and all(parts) else {}
        for aid in ids:
            if _AC.fullmatch(aid) and not aid.startswith(f"AC-{requirement_id}-"):
                continue
            evidence.setdefault(aid, []).append(criteria.get(aid, text))
    return [{"id": aid, "text": "；".join(parts)} for aid, parts in evidence.items()]


def parse_module1_sdd(
    text: str,
    *,
    project_name: str = "",
    source_name: str = "",
) -> Module1Design | None:
    """识别模块 1 的 SDD Markdown；不匹配时返回 ``None``，不做猜测。"""
    if not looks_like_module1_sdd(text):
        return None
    title = SDD_TITLE.search(text)
    design_version = int(title.group(1).split("-")[-1]) if title else 1
    srs = SRS_REF.search(text)
    requirements_version = int(srs.group(1)) if srs else 1

    modules, sections = _parse_modules(text.splitlines())
    all_modules = modules
    modules = [module for module in modules if module.get("requirement_ids")]
    if not modules:
        return None

    constraints = _unique(
        _split_bullets(sections.get("目标与实现约束", "").splitlines())
    )
    design_sections = {
        key: value.strip()
        for key, value in sections.items()
        if key not in {"模块划分", "需求与设计追溯", "目标与实现约束"} and value.strip()
    }

    spec_requirements: list[dict[str, Any]] = []
    traceability: dict[str, list[str]] = {}
    by_requirement: dict[str, dict[str, Any]] = {}
    for module in modules:
        linked = set(module["requirement_ids"])
        for req_id in module["requirement_ids"]:
            traceability.setdefault(req_id, []).append(module["design_id"])
            bucket = by_requirement.setdefault(
                req_id,
                {
                    "ids": [],
                    "names": [],
                    "responsibilities": [],
                    "acceptance": [],
                },
            )
            bucket["ids"].append(module["design_id"])
            bucket["names"].append(module["name"])
            for field_name in ("responsibilities", "acceptance"):
                for line in module[field_name]:
                    owners = linked.intersection(_REQ.findall(line))
                    if not owners or req_id in owners:
                        bucket[field_name].append(line)

    for req_id, bucket in by_requirement.items():
        acceptance = _unique(bucket["acceptance"])
        name = bucket["names"][0] if bucket["names"] else f"需求 {req_id}"
        description = "；".join(_unique(bucket["responsibilities"])) or (
            f"由设计模块 {'、'.join(_unique(bucket['ids']))} 实现。"
        )
        kind = "nonfunctional" if req_id.startswith(("NFR", "QR", "CON")) else "functional"
        spec_requirements.append(
            {
                "requirement_id": req_id,
                "details": {
                    "name": name,
                    "description": description,
                    "priority": "P1",
                    "module": bucket["ids"][0],
                    "kind": kind,
                },
                "tests": _acceptance_entries(req_id, acceptance),
                "scope_paths": [],
            }
        )

    trace_gaps: list[str] = []
    for req_id, design_id, reason in _traceability_rows(
        sections.get("需求与设计追溯", "")
    ):
        if req_id in by_requirement:
            if design_id and design_id not in traceability.get(req_id, []):
                traceability.setdefault(req_id, []).append(design_id)
            continue
        trace_gaps.append(req_id)
        if design_id:
            traceability.setdefault(req_id, []).append(design_id)
        kind = "nonfunctional" if req_id.startswith(("NFR", "QR", "CON")) else "functional"
        spec_requirements.append(
            {
                "requirement_id": req_id,
                "details": {
                    "name": f"需求 {req_id}",
                    "description": reason
                    or "设计规格追溯表登记了该需求，但没有对应的设计模块与验收。",
                    "priority": "P1",
                    "module": "",
                    "kind": kind,
                },
                "tests": [],
                "scope_paths": [],
            }
        )

    design_modules = []
    for module in all_modules:
        design_modules.append(
            {
                "design_id": module["design_id"],
                "name": module["name"],
                "requirement_ids": module["requirement_ids"],
                "responsibilities": module["responsibilities"],
                "interfaces": module["interfaces"],
                "depends_on": [
                    item
                    for item in module["depends_on"]
                    if re.fullmatch(r"DES-\d{3,}", item)
                ],
                "acceptance": module["acceptance"],
                "scope_paths": [],
            }
        )

    handoff = {
        "project_name": project_name,
        "run_id": "",
        "requirement_version": requirements_version,
        "design_version": design_version,
        "design_artifact_id": f"SDD-{design_version:03d}",
        "requirements_artifact_id": f"SRS-{requirements_version:03d}",
        "design_content": text,
        "constraints": constraints,
        "design_modules": design_modules,
        "traceability": traceability,
        "requirement_ids": list(by_requirement),
        "design_sections": design_sections,
        "source_status": "unknown",
        "source_file": source_name,
        "source_metadata": {"input_kind": "module1-sdd-markdown"},
        "design_derived": False,
    }
    spec = {
        "project_id": "",
        "version": requirements_version,
        "overview": {
            "product_name": project_name or "软件设计规格",
            "core_value": "",
            "target_users": [],
            "scope_in": [],
            "scope_out": [],
        },
        "constraints": constraints,
        "requirements": spec_requirements,
    }
    warnings = []
    orphan = [
        module["design_id"]
        for module in all_modules
        if not module.get("requirement_ids")
    ]
    if trace_gaps:
        warnings.append(
            "需求与设计追溯表中的以下需求没有对应设计模块："
            + "、".join(trace_gaps)
            + "；已保留需求条目并把验收标为缺口。"
        )
    if orphan:
        warnings.append(
            "以下设计模块没有标注“关联需求”，未生成对应需求条目，保持缺口："
            + "、".join(orphan)
            + "。"
        )
    if not any(entry["tests"] for entry in spec_requirements):
        warnings.append(
            "模块 1 设计规格的模块未写显式“验收”：需求验收保持缺口，不补造。"
        )
    return Module1Design(
        handoff=handoff,
        spec=spec,
        project_name=project_name,
        document_id=f"SDD-{design_version:03d}",
        design_version=design_version,
        requirements_version=requirements_version,
        warnings=warnings,
    )
