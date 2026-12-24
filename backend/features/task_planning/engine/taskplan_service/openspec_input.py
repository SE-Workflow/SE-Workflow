"""Read-only source adapter. CLI runs on an isolated OpenSpec tree, never the repository."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from spec2plan.pipeline import validate_verification_plan
from .acceptance_contract import validate_acceptance_contract
from .handoff import build_context
from .granularity import check_options
from .sdd_input import MODULE_HEAD, SDD_TITLE, parse_module1_sdd

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
CAP = rf"{SLUG}(?:/{SLUG})*"
RID = r"(?:[A-Z][A-Za-z0-9]*-)+\d+(?:-\d+)*"


def digest(value):
    raw = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _slug(value):
    require(
        isinstance(value, str) and re.fullmatch(SLUG, value) and len(value) <= 100,
        f"非法 change 或 schema 标识 {value!s}，应使用 kebab-case",
    )
    return value


def _clean_files(files):
    require(
        isinstance(files, dict) and 0 < len(files) <= 200,
        "请提供一个完整 change 目录，最多 200 个文件",
    )
    result = {}
    for name, text in files.items():
        require(
            isinstance(name, str)
            and len(name) < 400
            and all(
                part not in {"", ".", ".."} and re.fullmatch(r"[\w. ()-]+", part)
                for part in name.split("/")
            ),
            f"非法文件路径 {name}",
        )
        require(
            isinstance(text, str) and text.strip() and "\0" not in text, f"{name} 为空或不是文本"
        )
        require(name.endswith((".md", ".yaml", ".yml")), f"不支持的规格文件 {name}")
        require(name.casefold() not in result, f"重复文件 {name}")
        result[name.casefold()] = name
    require(sum(len(v) for v in files.values()) <= 2_000_000, "规格总长度超过 2000000 字符")
    return dict(files)


def _headings(text):
    # Mask comments and fenced code without moving actual headings into another section.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    fence = None
    lines = []
    for line in text.splitlines():
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if mark and not fence:
            fence = mark[1]
        elif fence:
            if line.strip().startswith(fence):
                fence = None
        else:
            lines.append(line)
    require(not fence and "<!--" not in text, "Markdown 代码块或注释未闭合")
    return "\n".join(lines)


def _section(text, name, level=2, optional=False):
    marks = "#" * level
    found = re.findall(
        rf"^{marks}[ \t]+{re.escape(name)}[ \t]*\n(.*?)(?=^#{{1,{level}}} |\Z)",
        text + "\n",
        re.M | re.S,
    )
    require(len(found) <= 1, f"重复章节 {name}")
    body = found[0].strip() if found else ""
    require(optional or body, f"缺少 Markdown 章节或内容 {marks} {name}")
    return body


def _yaml(text):
    require(
        len(text) < 100000 and not re.search(r"(^|\s)[&*][\w-]+", text),
        "不支持 YAML 引用或过长配置",
    )
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("OpenSpec YAML 格式错误") from exc
    require(isinstance(data, dict), "OpenSpec YAML 必须为对象")
    return data


def _tree(payload, files):
    roots = [
        n[: -len("proposal.md")]
        for n in files
        if n.split("/")[-1] == "proposal.md" and "schemas/" not in n
    ]
    require(len(roots) == 1, "请选择一个 change，必须包含唯一的 proposal.md")
    root = roots[0]
    parts = root.rstrip("/").split("/")
    change = _slug(parts[-1] or payload.get("change_id") or "import-change")
    require(payload.get("change_id", change) == change, "change_id 与目录名冲突")
    home = root.split("changes/")[0] if "changes/" in root else None
    tree = {}
    aliases = {}
    for name, data in files.items():
        if name.startswith(root) and not (not root and name.startswith("openspec/")):
            rel = name[len(root) :]
            path = f"changes/{change}/{rel}"
            aliases[rel] = name
        elif (
            home is not None
            and name.startswith(home)
            and name[len(home) :].startswith(("specs/", "schemas/", "config.yaml"))
        ):
            path = name[len(home) :]
        elif name.startswith("openspec/"):
            path = name[len("openspec/") :]
        else:
            raise ValueError(f"文件不在 change 或 OpenSpec 目录中 {name}")
        require(
            path.startswith((f"changes/{change}/", "specs/", "schemas/")) or path == "config.yaml",
            f"请只导入一个 change 和相关基线、配置及模板，发现额外文件 {name}",
        )
        require(path not in tree, f"重复文件 {path}")
        tree[path] = data
    require("design.md" in aliases, "缺少 design.md")
    require(
        any(re.fullmatch(rf"specs/{CAP}/spec.md", n) for n in aliases),
        "缺少 specs/<capability>/spec.md",
    )
    return change, tree, aliases


def _proposal(why, scope, impact, cap):
    return (
        f"# Proposal\n\n## Why\n{why}\n\n## What Changes\n- {scope}\n\n"
        f"## Capabilities\n### New Capabilities\n- `{cap}`: {scope}\n"
        f"### Modified Capabilities\n\n## Impact\n{impact}\n"
    )


def _single(payload):
    text = payload.get("spec_text", "")
    name = payload.get("source_name") or "design.md"
    require(isinstance(name, str) and re.fullmatch(r"[\w. ()-]+", name), "来源文件名非法")
    require(isinstance(text, str) and len(text) <= 2_000_000, "规格正文类型或长度无效")
    combined = {
        "spec": payload.get("spec")
        if isinstance(payload.get("spec"), dict)
        else payload.get("requirements_spec"),
        "handoff": payload.get("handoff") or payload.get("design_handoff"),
    }
    if text.lstrip().startswith("{"):
        combined = json.loads(text)
        require(isinstance(combined, dict), "交接内容必须是 JSON 对象")
    sdd = parse_module1_sdd(text, source_name=name)
    combined_spec = combined.get("handoff") or combined.get("design_handoff") or combined.get("spec") or combined.get("requirements_spec")
    if sdd is None and text.strip() and not combined_spec:
        sdd_intent = bool(
            SDD_TITLE.search(text)
            or re.search(r"(?m)^#\s*软件设计规格\b", text)
            or (
                MODULE_HEAD.search(text)
                and not re.search(
                    r"(?m)^#{1,6}\s+(?:Context|Goals / Non-Goals|Decisions|Risks / Trade-offs|(?:ADDED |MODIFIED |REMOVED |RENAMED )?Requirements|Requirement:|Scenario:)\s*$",
                    text,
                )
            )
        )
        if sdd_intent:
            raise ValueError(
                "模块 1 SDD 格式无效：需要 # 软件设计规格 SDD-###、## 模块划分、"
                "### DES-### 模块，且每个模块至少包含 **职责**、**接口**、"
                "**依赖模块**、**关联需求**（关联 FR/NFR 编号）和 **验收**。"
            )
    handoff = sdd.handoff if sdd else combined.get("handoff") or combined.get("design_handoff")
    spec = sdd.spec if sdd else combined.get("spec") or combined.get("requirements_spec")
    if not spec and "requirements" in combined:
        spec = combined
    change = _slug(payload.get("change_id") or "import-design")
    if spec or handoff:
        return _adapt_m1(payload, spec, handoff, change, name, text, sdd)
    require(
        text.strip(),
        "请粘贴模块 1 SDD 标准文档（# 软件设计规格 SDD-### + ### DES-### + **关联需求** + **验收**）"
        "或 OpenSpec 风格文本（## Context / ## Goals / Non-Goals / ## Decisions / ## Requirements / "
        "### Requirement: / #### Scenario:）；不支持其他自定义 Markdown。",
    )
    clean = _headings(text)
    has_openspec_heading = re.search(
        r"(?m)^#{1,6}\s+(?:Context|Goals / Non-Goals|Decisions|Risks / Trade-offs|"
        r"(?:ADDED |MODIFIED |REMOVED |RENAMED )?Requirements|Requirement:|Scenario:)\s*$",
        clean,
    )
    require(
        has_openspec_heading,
        "请粘贴模块 1 SDD 标准文档（# 软件设计规格 SDD-### + ### DES-### + **关联需求** + **验收**）"
        "或 OpenSpec 风格文本（## Context / ## Goals / Non-Goals / ## Decisions / ## Requirements / "
        "### Requirement: / #### Scenario:）；不支持其他自定义 Markdown。",
    )
    context = _section(clean, "Context")
    goals = _section(clean, "Goals / Non-Goals")
    decisions = _section(clean, "Decisions")
    marker = re.search(r"^## (?:ADDED )?Requirements\s*$", clean, re.M)
    require(marker, "独立 design.md 缺少 Requirements 和可验证场景，请补充或导入完整 change")
    delta = clean[marker.start() :].replace("## Requirements", "## ADDED Requirements", 1)
    files = {
        "proposal.md": _proposal(context, goals, decisions, "design-contract"),
        "design.md": text,
        "specs/design-contract/spec.md": "# Spec Delta\n\n## Purpose\n" + context + "\n\n" + delta,
    }
    return change, files, {name: text}, {"origin": "single", "original_name": name}, {}


def _adapt_m1(payload, spec, handoff, change, name, text, sdd):
    require(
        isinstance(spec, dict) and isinstance(handoff, dict),
        "交接需同时提供 RequirementsSpec 和 DesignHandoff",
    )
    project = (
        spec.get("run_id")
        or spec.get("project_id")
        or handoff.get("workflow_id")
        or handoff.get("run_id")
    )
    require(
        all(
            not x or x == project
            for x in (spec.get("project_id"), handoff.get("workflow_id"), handoff.get("run_id"))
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
    ctx = build_context(handoff=handoff, spec=spec)
    require(
        not ctx.design_derived and ctx.requirements and ctx.design_content,
        "缺少实际设计模块、设计正文或需求",
    )
    links = {
        q.requirement_id: [
            m.design_id for m in ctx.design_modules if q.requirement_id in m.requirement_ids
        ]
        for q in ctx.requirements
    }
    require(len(links) == len(ctx.requirements) == len(spec["requirements"]), "需求编号重复或缺失")
    require(
        len({m.design_id for m in ctx.design_modules}) == len(ctx.design_modules), "重复设计编号"
    )
    for m in ctx.design_modules:
        require(
            m.requirement_ids and set(m.requirement_ids) <= links.keys(),
            f"{m.design_id} 关联未知需求或未绑定",
        )
    for key, values in ctx.traceability.items():
        require(key in links and set(links[key]) == set(values), f"{key} 与设计追溯表冲突")
    if handoff.get("requirement_ids"):
        require(set(handoff["requirement_ids"]) == links.keys(), "设计和需求清单不一致")
    extra = payload.get("acceptance_contract") or {}
    if extra:
        extra = validate_acceptance_contract(extra)["requirements"]
        require(extra.keys() <= links.keys(), "验收契约包含未知需求")
    goal = " / ".join(ctx.goals) or ctx.core_value or ctx.project_name
    purpose = (
        goal
        + "。本能力依据交接中的功能和非功能需求实现系统行为，用原规格逐项登记的验收用例核对输入、预期输出和边界条件。"
    )
    delta = ["# Spec Delta", "## Purpose", purpose, "## ADDED Requirements"]
    for q in ctx.requirements:
        rid = q.requirement_id
        require(links[rid] and q.description, f"{rid} 未绑定设计或缺少描述")
        statement = q.description
        if sdd and len("System SHALL " + statement) > 500:
            # SDD 职责是多条设计细节的合并。只取完整分句作概要，全文仍在 design.md。
            summary = re.split(r"[；。]", statement, maxsplit=1)[0]
            if not summary or len(summary) > 380:
                summary = "实现该需求对应的模块职责"
            statement = f"{summary}。完整职责见 design.md 中 {'、'.join(links[rid])} 的设计说明。"
        delta += [f"### Requirement: {rid} {q.name}", f"System SHALL {statement}"]
        cases = q.acceptance + extra.get(rid, [])
        require(cases, f"{rid} 缺少验收条件，请补充验收契约")
        for i, case in enumerate(cases, 1):
            aid = case.get("id") or f"AC-{rid}-{i:02}"
            when = " ".join(q.preconditions + q.inputs) or q.name
            delta += [f"#### Scenario: {aid}", f"- **WHEN** {when}", f"- **THEN** {case['text']}"]
    # Nest original SDD headings below Decisions. Keep the unmodified original for citation.
    design = re.sub(r"^(#{1,4}) ", r"##\1 ", handoff["design_content"], flags=re.M)
    design_name = handoff.get("source_file") or f"SDD-{ctx.design_version:03}.md"
    require(
        isinstance(design_name, str) and re.fullmatch(r"[\w. ()-]+", design_name),
        "交接设计文件名非法",
    )
    originals = (
        {name: text}
        if text
        else {
            f"RequirementsSpec-v{ctx.requirement_version:03}.json": json.dumps(
                spec, ensure_ascii=False, indent=2
            ),
            "DesignHandoff.json": json.dumps(handoff, ensure_ascii=False, indent=2),
        }
    )
    if not sdd:
        require(design_name not in originals, "交接 JSON 文件名与设计文件名冲突")
        originals[design_name] = handoff["design_content"]
    if extra:
        originals["acceptance-contract.json"] = json.dumps(
            payload["acceptance_contract"], ensure_ascii=False, indent=2
        )
    scope = "、".join(m.name for m in ctx.design_modules)
    constraint = "、".join(ctx.constraints) or "参见原始设计交接中的约束及验收条件。"
    files = {
        "proposal.md": _proposal(goal, scope, constraint, "handoff"),
        "design.md": f"# Design\n## Context\n{ctx.project_name}\n## Goals / Non-Goals\n{goal}\n"
        f"## Decisions\n{design}\n## Risks / Trade-offs\n{constraint}\n",
        "specs/handoff/spec.md": "\n\n".join(delta),
    }
    meta = dict(
        origin="sdd" if sdd else "handoff",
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
        or ("mock" if sdd and re.search(r"(?i)\bmock\b", text[:300]) else "unknown"),
        requirements_artifact_id=ctx.requirements_artifact_id,
        design_artifact_id=ctx.design_artifact_id,
    )
    return change, files, originals, meta, links


def validate_team(team, catalog):
    require(
        isinstance(team, list) and team and all(isinstance(k, str) and k.strip() for k in team),
        "project_agents 必须为非空字符串列表",
    )
    require(len(set(team)) == len(team), "project_agents 不得重复")
    unknown = set(team) - catalog.keys()
    require(not unknown, f"project_agents 未知 Agent {sorted(unknown)}")
    return set(team)


def prepare(payload, *, catalog=None):
    nested = payload.get("options", {})
    require(isinstance(nested, dict), "options 必须为对象")
    payload = {
        **{k: nested[k] for k in ("project_agents", "enable_skill_sharing") if k in nested},
        **payload,
    }
    if "project_agents" in payload:
        if catalog is None:
            from .graph_schedule import directory

            catalog = directory()
        validate_team(payload["project_agents"], catalog)
    check_options(payload)
    for key in ("auto_revise", "release_required", "enable_skill_sharing"):
        require(isinstance(payload.get(key, False), bool), f"{key} 必须为布尔值")
    if "files" in payload:
        originals = _clean_files(payload["files"])
        change, tree, aliases = _tree(payload, originals)
        files = {rel: originals[fn] for rel, fn in aliases.items()}
        meta, links = {"origin": "change"}, {}
    else:
        change, files, originals, meta, links = _single(payload)
        tree = {f"changes/{change}/{n}": data for n, data in files.items()}
    for name in ["proposal.md", "design.md", *(n for n in files if n.startswith("specs/"))]:
        require(
            re.search(r"^#{1,6} +\S", _headings(files[name]), re.M), f"{name} 缺少 Markdown 标题"
        )
    if "tasks.md" in files:
        checkboxes = re.findall(r"^\s*[-*] \[[ xX]\] (.*)$", _headings(files["tasks.md"]), re.M)
        require(
            checkboxes and all(re.match(r"\d+(?:\.\d+)+\s+\S", line) for line in checkboxes),
            "tasks.md 缺少编号任务清单",
        )
    metadata = payload.get("metadata", {})
    if isinstance(metadata, dict) and "project_agents" in metadata:
        meta["project_agents"] = metadata["project_agents"]
    if payload.get("resources"):
        meta["resources"] = payload["resources"]
    source_hash = digest(originals)
    controls = {}
    for file, text in files.items():
        if not text.startswith(("---\n", "---\r\n")):
            continue
        header = re.split(r"^---\s*$", text, flags=re.M)
        require(len(header) >= 3, f"{file} 元数据未闭合")
        info = _yaml(header[1])
        for key in ("project_id", "source_version", "change_id"):
            value = info.get(key, info.get("version") if key == "source_version" else None)
            if value is not None:
                require(
                    str(value).strip() and str(value) == str(controls.setdefault(key, value)),
                    f"{file} 的 {key} 冲突",
                )
    require(controls.get("change_id", change) == change, "change_id 冲突")
    project = payload.get("project_id") or meta.get("run_id") or controls.get("project_id", change)
    version = (
        payload.get("source_version")
        or controls.get("source_version")
        or (
            f"SRS-{meta['requirements_version']}/SDD-{meta['design_version']}"
            if links
            else source_hash[:16]
        )
    )
    for key, value in [("project_id", project), ("source_version", version)]:
        require(
            re.fullmatch(r"[\w./-]{1,128}", str(value))
            and str(value) == str(controls.get(key, value)),
            f"{key} 标识无效或与输入不一致",
        )
    require(not meta.get("run_id") or project == meta["run_id"], "上游项目 ID 不一致")
    if links:
        require(
            str(version) == f"SRS-{meta['requirements_version']}/SDD-{meta['design_version']}",
            "交接来源版本不一致",
        )
    if payload.get("project_name"):
        require(
            isinstance(payload["project_name"], str)
            and 0 < len(payload["project_name"].strip()) <= 200,
            "项目名称无效",
        )
    return dict(
        project_id=str(project),
        project_name=payload.get("project_name") or meta.get("project_name") or str(project),
        change_id=change,
        source_version=str(version),
        sha256=source_hash,
        metadata=meta,
        files=originals,
        tree=tree,
        design_links=links,
        requirements={},
        designs=[],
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
                "verification_plan",
                "scope_map",
                "acceptance_contract",
            )
            if payload.get(k)
        },
    )


def _cli(tree, change):
    here = Path(__file__).resolve()
    local = next(
        (
            parent / "node_modules/@fission-ai/openspec/bin/openspec.js"
            for parent in here.parents
            if (parent / "node_modules/@fission-ai/openspec/bin/openspec.js").is_file()
        ),
        None,
    )
    command = [shutil.which("node"), str(local)] if local is not None else [shutil.which("openspec")]
    require(command[0], "未安装 Node 或 OpenSpec CLI，请在项目根目录执行 npm ci 后重试")
    conf = _yaml(tree["config.yaml"]) if "config.yaml" in tree else {}
    marker = f"changes/{change}/.openspec.yaml"
    info = _yaml(tree[marker]) if marker in tree else {}
    require(
        all("store" not in obj and obj.get("skip_specs", False) is False for obj in (conf, info)),
        "不接受外部 store 或跳过规格验证",
    )
    schema = _slug(info.get("schema", conf.get("schema", "spec-driven")))
    custom = [p for p in tree if p.startswith("schemas/")]
    require(
        not any(p.startswith("schemas/spec-driven/") for p in custom), "不能覆盖默认 spec-driven"
    )
    if schema != "spec-driven":
        path = f"schemas/{schema}/schema.yaml"
        require(path in tree, f"缺少自定义 schema {path}")
        artifacts = _yaml(tree[path]).get("artifacts", [])
        require(
            isinstance(artifacts, list)
            and all(isinstance(a, dict) and isinstance(a.get("id"), str) for a in artifacts),
            "schema 产物定义无效",
        )
        require(
            {"proposal", "specs", "design", "tasks"} <= {a["id"] for a in artifacts},
            "项目 schema 缺少标准产物",
        )
        for row in artifacts:
            require(
                all(
                    isinstance(row.get(k), str)
                    and not row[k].startswith("/")
                    and ".." not in row[k]
                    and "\\" not in row[k]
                    for k in ("template", "generates")
                ),
                "schema 路径越界",
            )
    with tempfile.TemporaryDirectory(prefix="m5-openspec-") as folder:
        for path, body in tree.items():
            dest = Path(folder, "openspec", path)
            require(
                dest.resolve().is_relative_to(Path(folder, "openspec").resolve()),
                "非法 change 文件路径",
            )
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(body.encode())
        env = {
            "HOME": folder,
            "XDG_CONFIG_HOME": folder,
            "PATH": os.environ["PATH"],
            "OPENSPEC_TELEMETRY": "0",
            "NO_COLOR": "1",
            "CI": "1",
        }

        def run(*args):
            try:
                result = subprocess.run(
                    [*command, *args],
                    cwd=folder,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=25,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ValueError(
                    "OpenSpec CLI 无法运行或超过 25 秒，请检查 Node.js 和 npm ci"
                ) from exc
            require(
                result.returncode == 0,
                f"openspec {' '.join(args)}\n{(result.stdout + result.stderr)[:2800]}",
            )
            return result.stdout.strip()

        if schema != "spec-driven":
            run("schema", "validate", schema, "--json")
        report = run(
            "validate", change, "--type", "change", "--strict", "--json", "--no-interactive"
        )
        if any(p.startswith("specs/") for p in tree):
            run("validate", "--all", "--strict", "--no-interactive")
        return {"schema": schema, "cli": run("--version"), "report": json.loads(report)}


def _identifier(name, fallback):
    explicit = re.match(rf"({RID})(?:\s|[：:]|$)", name)
    return explicit[1] if explicit else fallback


def _cases(block, rid):
    cases = {}
    for title, body in re.findall(
        r"^#### Scenario:[ \t]+([^\n]+)\n(.*?)(?=^#### |\Z)", block + "\n", re.S | re.M
    ):
        aid = _identifier(title, f"{rid}/{title.strip()}")
        require(aid not in cases, f"{rid} 重复验收编号 {aid}")
        steps = re.findall(r"^[ \t]*[-*] *(?:\*\*)?(WHEN|THEN)(?:\*\*)?[ \t]+(.+)$", body, re.M)
        require(
            [k for k, _ in steps][:2] == ["WHEN", "THEN"] and all(s.strip() for _, s in steps),
            f"{rid} 场景 {title} 缺少完整 WHEN/THEN",
        )
        cases[aid] = body.strip()
    require(cases, f"{rid} 缺少 #### Scenario 和验收条件")
    return cases


def _catalog(source, files):
    proposal = _headings(files["proposal.md"])
    design = _headings(files["design.md"])
    for part in ("Context", "Goals / Non-Goals", "Decisions", "Risks / Trade-offs"):
        _section(design, part)
    source["goal"] = _section(proposal, "Why")
    source["scope"] = _section(proposal, "What Changes")
    _section(proposal, "Impact")
    capabilities = _section(proposal, "Capabilities")

    def declared(kind):
        rows = _section(capabilities, kind + " Capabilities", 3, True)
        return re.findall(rf"^[ \t]*[-*] +`?({CAP})`?(?=[:： \t]|$)", rows, re.M)

    new, modified = declared("New"), declared("Modified")
    require(len(new + modified) == len(set(new + modified)), "新增和修改的能力重复或冲突")
    deltas = {p[6:-8] for p in files if p.startswith("specs/") and p.endswith("/spec.md")}
    require(
        deltas and deltas == set(new + modified),
        f"proposal.md 的能力和规格目录不一致 {sorted(deltas ^ set(new + modified))}",
    )
    requirements = {}
    seen = set()
    for cap in sorted(deltas):
        path = f"specs/{cap}/spec.md"
        baseline = source["tree"].get(path)
        require(
            bool(baseline) == (cap in modified),
            f"{cap} 新增 / 修改与基线不一致，修改能力需一并导入 openspec/specs",
        )
        text = _headings(files[path])
        parts = re.findall(
            r"^## (ADDED|MODIFIED|REMOVED|RENAMED) Requirements[ \t]*\n(.*?)(?=^## |\Z)",
            text + "\n",
            re.S | re.M,
        )
        require(parts, f"{path} 缺少增量规格章节")
        for op, section in parts:
            require(cap in modified or op == "ADDED", f"{path} 新能力只能 ADDED")
            blocks = re.findall(
                r"^### Requirement:[ \t]+([^\n]+)\n(.*?)(?=^### |\Z)", section, re.S | re.M
            )
            if op == "RENAMED":
                blocks = [
                    (name, section) for name in re.findall(r"FROM:.*?Requirement: (.+)", section)
                ]
            require(blocks, f"{path} 缺少 ### Requirement")
            for title, block in blocks:
                rid = _identifier(title, f"{cap}/{title.strip()}")
                require(rid not in requirements, f"{path} 需求重复或冲突 {rid}")
                if baseline:
                    names = re.findall(r"^### Requirement: (.+)$", _headings(baseline), re.M)
                    exists = title in names
                    if op == "MODIFIED":
                        require(exists, f"{rid} 修改的需求标题在基线中不存在")
                    if op == "ADDED":
                        require(
                            not exists and rid not in {_identifier(n, f"{cap}/{n}") for n in names},
                            f"{rid} 已存在于基线，请改用 MODIFIED",
                        )
                if op in ("REMOVED", "RENAMED"):
                    if op == "REMOVED":
                        require(
                            "Reason" in block and "Migration" in block,
                            f"{rid} 缺少删除原因和迁移方案",
                        )
                    original = re.search(
                        rf"^### Requirement: {re.escape(title)}\n(.*?)(?=^###? |\Z)",
                        _headings(baseline),
                        re.M | re.S,
                    )
                    require(original, f"{rid} 不存在于基线")
                    block = original[1]
                desc = block.split("####")[0].strip()
                require(re.search(r"\b(SHALL|MUST)\b", desc), f"{rid} 正文缺少 SHALL/MUST")
                cases = _cases(block, rid)
                require(not seen.intersection(cases), f"{rid} 验收编号与其他需求重复")
                seen.update(cases)
                requirements[rid] = dict(
                    name=title, operation=op, file=path, statement=desc, acceptance=cases
                )
    source["requirements"] = requirements
    links = source["design_links"]
    if links:
        require(links.keys() == requirements.keys(), "适配后需求 ID 发生变化，请检查原始需求编号")
        source["designs"] = sorted({key for values in links.values() for key in values})
    else:
        ds = re.findall(r"(?<![\w-])(?:DES|DESIGN|ADR)-[\w-]+", design)
        source["designs"] = sorted(set(ds)) or ["design.md#Decisions"]
    return len(requirements), len(seen)


def requires_release(source):
    """Also recognize scope in snapshots catalogued before release detection was added."""
    if source.get("options", {}).get("release_required"):
        return True
    # Only explicit delivery scope counts. Incidental rollback notes are not a release mandate.
    scope = [source.get("scope", "")]
    for requirement in source.get("requirements", {}).values():
        if requirement.get("operation") not in {"REMOVED", "RENAMED"}:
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


def validate_openspec(source):
    change = source["change_id"]
    prefix = f"changes/{change}/"
    files = {k[len(prefix) :]: v for k, v in source["tree"].items() if k.startswith(prefix)}
    reqs, cases = _catalog(source, files)
    if requires_release(source):
        source["options"]["release_required"] = True
    return {**_cli(source["tree"], change), "requirements": reqs, "scenarios": cases}


def semantic_checks(source):
    seen = {}
    vague = (
        r"(?i)\b(TBD|TODO|TBC|as appropriate)\b|待定|待补充|视情况而定|酌情处理|尽可能快|适当优化"
    )
    for rid, req in source["requirements"].items():
        statement = req["statement"]
        require(
            not re.search(vague, statement + "\n" + "\n".join(req["acceptance"].values())),
            f"{rid} 包含无法验证的占位或模糊描述",
        )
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
