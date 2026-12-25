"""Read-only source adapter for module 1 SDD documents and approved design handoffs."""

from __future__ import annotations

import hashlib
import json
import re

from .acceptance_contract import (
    validate_acceptance_contract,
    validate_verification_plan,
)
from .granularity import check_options
from .handoff import build_context
from .sdd_input import MODULE_HEAD, SDD_TITLE, parse_module1_sdd

SAFE_NAME = re.compile(r"[\w. ()-]+")
PROJECT_ID = re.compile(r"[\w./-]{1,128}")


def digest(value):
    raw = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _markdown(text, label="规格正文"):
    require(
        isinstance(text, str) and text.strip() and "\0" not in text,
        f"{label}为空或不是文本",
    )
    require(len(text) <= 2_000_000, f"{label}超过 2000000 字符")
    without_comments = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    require("<!--" not in without_comments, "Markdown 注释未闭合")
    fence = None
    for line in without_comments.splitlines():
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if mark and not fence:
            fence = mark[1]
        elif fence and line.strip().startswith(fence):
            fence = None
    require(not fence, "Markdown 代码块未闭合")
    return text


def _source_name(value):
    name = str(value or "design-v001.md").strip()
    require(
        isinstance(name, str) and len(name) < 200 and SAFE_NAME.fullmatch(name),
        f"非法文件名 {value!s}",
    )
    return name


def _originals_for_sdd(name, text):
    return {name: text}


def _originals_for_handoff(payload, spec, handoff, ctx):
    design_name = _source_name(
        payload.get("source_name")
        or handoff.get("source_file")
        or f"SDD-{ctx.design_version:03}.md"
    )
    originals = {
        f"RequirementsSpec-v{ctx.requirement_version:03}.json": json.dumps(
            spec, ensure_ascii=False, indent=2
        ),
        "DesignHandoff.json": json.dumps(handoff, ensure_ascii=False, indent=2),
    }
    require(design_name not in originals, "交接 JSON 文件名与设计文件名冲突")
    originals[design_name] = _markdown(handoff["design_content"], "交接设计正文")
    return originals, design_name


def _requirement_rows(ctx, extra, design_name, sdd_based):
    rows = {}
    links = {
        q.requirement_id: [
            m.design_id for m in ctx.design_modules if q.requirement_id in m.requirement_ids
        ]
        for q in ctx.requirements
    }
    require(len(links) == len(ctx.requirements), "需求编号重复或缺失")
    require(
        len({m.design_id for m in ctx.design_modules}) == len(ctx.design_modules), "重复设计编号"
    )
    for module in ctx.design_modules:
        require(
            module.requirement_ids and set(module.requirement_ids) <= links.keys(),
            f"{module.design_id} 关联未知需求或未绑定",
        )
    for key, values in ctx.traceability.items():
        require(key in links and set(links[key]) == set(values), f"{key} 与设计追溯表冲突")
    if ctx.design_modules:
        require(all(links.values()), "存在未绑定设计模块的需求")
    extra_cases = validate_acceptance_contract(extra)["requirements"] if extra else {}
    require(extra_cases.keys() <= links.keys(), "验收契约包含未知需求")
    for q in ctx.requirements:
        rid = q.requirement_id
        require(links[rid] and q.description, f"{rid} 未绑定设计或缺少描述")
        statement = q.description
        if sdd_based and len(statement) > 500:
            summary = re.split(r"[；。]", statement, maxsplit=1)[0]
            if not summary or len(summary) > 380:
                summary = "实现该需求对应的模块职责"
            statement = (
                f"{summary}。完整职责见 {design_name} 中 "
                f"{'、'.join(links[rid])} 的设计说明。"
            )
        acceptance = {}
        cases = list(q.acceptance) + list(extra_cases.get(rid, []))
        require(cases, f"{rid} 缺少验收条件，请补充验收契约")
        for index, case in enumerate(cases, 1):
            aid = str(case.get("id") or f"AC-{rid}-{index:02d}")
            require(aid not in acceptance, f"{rid} 重复验收编号 {aid}")
            acceptance[aid] = str(case["text"])
        name = q.name if q.name.startswith(rid) else f"{rid} {q.name}"
        rows[rid] = {
            "name": name,
            "file": design_name,
            "statement": statement,
            "acceptance": acceptance,
        }
    return rows, links


def _adapt_sdd(text, name, extra):
    _markdown(text)
    sdd = parse_module1_sdd(text, source_name=name)
    if sdd is None:
        if SDD_TITLE.search(text) or MODULE_HEAD.search(text):
            raise ValueError(
                "模块 1 SDD 格式无效：需要包含 `# 软件设计规格 SDD-###`、"
                "`### DES-###` 模块以及模块的 **职责**、**接口**、**依赖模块**、"
                "**关联需求**、**验收**，且至少有一条可追溯需求。"
            )
        raise ValueError(
            "请粘贴模块 1 SDD 标准文档（如 design-v001.md）："
            "`# 软件设计规格 SDD-###`、`### DES-###` 模块、**职责**、**接口**、"
            "**依赖模块**、**关联需求**、**验收**。不再支持其他格式的规格正文。"
        )
    spec, handoff = sdd.spec, sdd.handoff
    ctx = build_context(handoff=handoff, spec=spec)
    require(
        not ctx.design_derived and ctx.requirements and ctx.design_content,
        "缺少实际设计模块、设计正文或需求",
    )
    originals = _originals_for_sdd(name, text)
    requirements, links = _requirement_rows(ctx, extra, name, sdd_based=True)
    return (
        spec,
        handoff,
        ctx,
        originals,
        requirements,
        links,
        name,
        text,
        getattr(sdd, "document_id", ""),
    )


def _adapt_handoff(payload, spec, handoff, extra):
    require(isinstance(spec, dict) and isinstance(handoff, dict), "交接需同时提供需求规格和设计交接")
    project = (
        spec.get("run_id")
        or spec.get("project_id")
        or handoff.get("workflow_id")
        or handoff.get("run_id")
    )
    require(
        all(
            not value or value == project
            for value in (spec.get("project_id"), handoff.get("workflow_id"), handoff.get("run_id"))
        ),
        "交接项目 ID 冲突",
    )
    require(
        str(spec.get("version"))
        == str(handoff.get("requirements_version", handoff.get("requirement_version"))),
        "RequirementsSpec 和设计引用的需求版本不一致",
    )
    require(spec.get("version") and handoff.get("design_version"), "交接缺少需求或设计版本")
    require(spec.get("status") in (None, "approved", "frozen"), "交接需求尚未审批")
    require(
        handoff.get("status") in (None, "approved", "frozen", "completed")
        and handoff.get("source_status") in (None, "approved", "frozen", "unknown"),
        "交接设计尚未审批",
    )
    require(
        not spec.get("run_mode")
        or not handoff.get("run_mode")
        or spec["run_mode"] == handoff["run_mode"],
        "交接运行模式冲突",
    )
    _markdown(str(handoff.get("design_content") or ""), "交接设计正文")
    ctx = build_context(handoff=handoff, spec=spec)
    require(
        not ctx.design_derived and ctx.requirements and ctx.design_content,
        "缺少实际设计模块、设计正文或需求",
    )
    originals, design_name = _originals_for_handoff(payload, spec, handoff, ctx)
    requirements, links = _requirement_rows(ctx, extra, design_name, sdd_based=False)
    return (
        spec,
        handoff,
        ctx,
        originals,
        requirements,
        links,
        design_name,
        "",
        "",
    )


def prepare(payload, *, catalog=None):
    require(isinstance(payload, dict), "输入必须为 JSON 对象")
    nested = payload.get("options", {})
    require(isinstance(nested, dict), "options 必须为对象")
    payload = {**nested, **payload}
    require(
        "files" not in payload,
        "不再支持目录或多文件规格输入，请粘贴模块 1 标准 SDD 文档（spec_text）",
    )
    for key in ("auto_revise", "enable_skill_sharing", "release_required", "staged_generation"):
        require(isinstance(payload.get(key, False), bool), f"{key} 必须为布尔值")
    for key in ("granularity_mode",):
        require(payload.get(key) is None or isinstance(payload[key], str), f"{key} 类型无效")
    check_options(payload)
    if catalog is not None:
        require(isinstance(catalog, dict) and catalog, "Agent 目录为空")
        if "project_agents" in payload:
            validate_team(payload["project_agents"], catalog)
    elif "project_agents" in payload:
        team = payload["project_agents"]
        require(
            isinstance(team, list)
            and team
            and all(isinstance(k, str) and k.strip() for k in team),
            "project_agents 必须为非空字符串列表",
        )
        require(len(set(team)) == len(team), "project_agents 不得重复")
    meta = payload.get("metadata")
    require(meta is None or isinstance(meta, dict), "metadata 必须为对象")
    meta = dict(meta or {})
    handoff_input = payload.get("handoff") or payload.get("design_handoff")
    spec_input = payload.get("spec") or payload.get("requirements_spec")
    extra = payload.get("acceptance_contract") or {}
    if handoff_input is not None or spec_input is not None:
        (
            spec,
            handoff,
            ctx,
            originals,
            requirements,
            links,
            name,
            text,
            document_id,
        ) = _adapt_handoff(payload, spec_input, handoff_input, extra)
        sdd_based = False
    else:
        text = payload.get("spec_text")
        require(isinstance(text, str), "请提供模块 1 SDD 文档正文 spec_text")
        name = _source_name(payload.get("source_name"))
        (
            spec,
            handoff,
            ctx,
            originals,
            requirements,
            links,
            name,
            text,
            document_id,
        ) = _adapt_sdd(text, name, extra)
        sdd_based = True
    for value in originals.values():
        require(isinstance(value, str), "原始文件必须为文本")
    require(sum(len(value) for value in originals.values()) <= 2_000_000, "规格总长度超过 2000000 字符")
    if extra:
        originals["acceptance-contract.json"] = json.dumps(
            payload["acceptance_contract"], ensure_ascii=False, indent=2
        )
    source_hash = digest(originals)
    project = (
        payload.get("project_id")
        or meta.get("run_id")
        or ctx.run_id
        or handoff.get("workflow_id")
        or spec.get("project_id")
        or document_id
        or "SDD-plan"
    )
    project = str(project)
    require(PROJECT_ID.fullmatch(project), f"project_id 标识无效 {project!s}")
    require(not meta.get("run_id") or project == meta["run_id"], "上游项目 ID 不一致")
    if ctx.run_id:
        require(project == ctx.run_id, "交接项目 ID 不一致")
    version = (
        payload.get("source_version")
        or f"SRS-{ctx.requirement_version}/SDD-{ctx.design_version}"
    )
    require(
        PROJECT_ID.fullmatch(str(version)), "source_version 标识无效"
    )
    require(
        str(version) == f"SRS-{ctx.requirement_version}/SDD-{ctx.design_version}",
        "交接来源版本不一致",
    )
    if payload.get("project_name"):
        require(
            isinstance(payload["project_name"], str)
            and 0 < len(payload["project_name"].strip()) <= 200,
            "项目名称无效",
        )
    goal = " / ".join(ctx.goals) or ctx.core_value or ctx.project_name
    scope = "、".join(module.name for module in ctx.design_modules)
    sources_meta = dict(
        meta,
        origin="sdd" if sdd_based else "handoff",
        run_id=project or handoff.get("workflow_id"),
        original_name=name,
        project_name=ctx.project_name,
        requirements_version=ctx.requirement_version,
        design_version=ctx.design_version,
        design_digest=handoff.get("design_digest"),
        approval_id=spec.get("approval_id"),
        design_approval_id=handoff.get("design_approval_id"),
        approval_status=spec.get("status", "unknown"),
        design_status=handoff.get("status")
        or ("approved" if handoff.get("design_approval_id") else "unknown"),
        run_mode=handoff.get("run_mode")
        or spec.get("run_mode")
        or ("mock" if sdd_based and re.search(r"(?i)\bmock\b", text[:300]) else "unknown"),
        requirements_artifact_id=ctx.requirements_artifact_id,
        design_artifact_id=ctx.design_artifact_id,
    )
    source = dict(
        project_id=project,
        project_name=payload.get("project_name") or ctx.project_name or project,
        source_version=str(version),
        sha256=source_hash,
        metadata=sources_meta,
        files=originals,
        design_links={rid: list(values) for rid, values in links.items()},
        requirements=requirements,
        designs=sorted({d for values in links.values() for d in values}),
        options={
            k: payload[k]
            for k in (
                "granularity",
                "granularity_mode",
                "auto_refine",
                "auto_revise",
                "enable_skill_sharing",
                "project_agents",
                "release_required",
                "staged_generation",
                "verification_plan",
                "scope_map",
                "acceptance_contract",
            )
            if payload.get(k)
        },
        goal=goal,
        scope=scope,
    )
    if requires_release(source):
        source["options"]["release_required"] = True
    return source


def validate_team(team, catalog):
    require(
        isinstance(team, list) and team and all(isinstance(k, str) and k.strip() for k in team),
        "project_agents 必须为非空字符串列表",
    )
    require(len(set(team)) == len(team), "project_agents 不得重复")
    unknown = set(team) - catalog.keys()
    require(not unknown, f"project_agents 未知 Agent {sorted(unknown)}")
    return set(team)


def validate_input(source):
    require(isinstance(source, dict) and isinstance(source.get("files"), dict), "来源数据无效")
    require(source["files"], "缺少原始规格文件")
    require(
        isinstance(source.get("requirements"), dict) and source["requirements"],
        "规格缺少可追溯需求",
    )
    cases = 0
    for rid, requirement in source["requirements"].items():
        require(isinstance(requirement.get("name"), str) and requirement["name"].strip(), f"{rid} 缺少名称")
        require(
            isinstance(requirement.get("statement"), str) and requirement["statement"].strip(),
            f"{rid} 缺少描述",
        )
        acceptance = requirement.get("acceptance")
        require(isinstance(acceptance, dict) and acceptance, f"{rid} 缺少验收条件")
        cases += len(acceptance)
    if requires_release(source):
        source["options"]["release_required"] = True
    return {
        "format": "module1-sdd",
        "source_file": source.get("metadata", {}).get("original_name", ""),
        "requirements": len(source["requirements"]),
        "scenarios": cases,
        "valid": True,
    }


def requires_release(source):
    if source.get("options", {}).get("release_required"):
        return True
    scope = [source.get("scope", "")]
    for requirement in source.get("requirements", {}).values():
        scope.append(f"{requirement.get('name', '')} {requirement.get('statement', '')}")
    return any(
        re.search(
            r"最终发布|打包发布|发布门禁|上线门禁|正式上线|生产部署|部署到生产|"
            r"生产发布|生产站点|发布检查|发布回滚|final release|deploy to production",
            clause,
            re.I,
        )
        and not re.search(
            r"不含|不包括|不包含|不涉及|无需|不要求|不在.{0,6}范围|不需要|不做|不负责|不支持|"
            r"不发布|不部署|不提供|不执行|不进行|不纳入|不适用|仅作示例|\b(?:no|not|exclude)\b",
            clause,
            re.I,
        )
        for text in scope
        for clause in re.split(r"[。；;\n]", text)
    )


try:
    from backend.shared.spec_readiness import VAGUE_PLACEHOLDER_PATTERN as _VAGUE_PATTERN
except ImportError:  # standalone spec2plan install outside monorepo
    _VAGUE_PATTERN = (
        r"(?i)\b(TBD|TODO|TBC|as appropriate)\b|待定|待补充|视情况而定|酌情处理|尽可能快|适当优化"
    )


def semantic_checks(source):
    seen = {}
    for rid, req in source["requirements"].items():
        statement = req["statement"]
        require(
            not re.search(_VAGUE_PATTERN, statement + "\n" + "\n".join(req["acceptance"].values())),
            f"{rid} 包含无法验证的占位或模糊描述",
        )
        # SDD 文档没有独立的需求正文，描述由共享职责条目合成；多个需求共用
        # 同一批职责时描述相同是正常现象，不能按“重复需求”拦截。
        if source.get("metadata", {}).get("origin") != "sdd":
            key = re.sub(r"\s+", "", statement).casefold()
            require(key not in seen, f"{rid} 和 {seen.get(key)} 需求内容重复")
            seen[key] = rid
    for key in ("scope_map", "acceptance_contract", "verification_plan"):
        opt = source["options"].get(key)
        if opt:
            if key == "verification_plan":
                opt = validate_verification_plan(opt)["requirements"]
            elif key == "acceptance_contract":
                opt = validate_acceptance_contract(opt)["requirements"]
            else:
                require(
                    isinstance(opt, dict)
                    and all(
                        isinstance(paths, list)
                        and all(isinstance(v, str) and v.strip() for v in paths)
                        for paths in opt.values()
                    ),
                    "写域格式错误",
                )
            require(opt.keys() <= source["requirements"].keys(), f"{key} 存在未知需求编号")