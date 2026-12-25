"""Offline responses for the same schemas and gates used by the six-stage workflow."""

import re

from .mock import FACTS, TOPICS, idea, option, requirement_examples, requirements_sections
from .schemas import Topic

LABELS = {
    "项目": "title", "名称": "title", "背景": "background", "目标": "goals", "用户": "target_users",
    "痛点": "pain_points", "场景": "scenarios", "范围": "scope", "约束": "constraints",
    "干系人": "stakeholders", "验收": "success_criteria",
}
FACT_SECTIONS = {"title": "goals", "background": "goals", "goals": "goals", "target_users": "goals",
                 "scope": "scope_in", "constraints": "dependencies", "success_criteria": "acceptance",
                 "scenarios": "process", "pain_points": "goals", "stakeholders": "dependencies"}


def document_facts(data):
    fields = {}
    for line in data["untrusted_text"].splitlines():
        match = re.match(r"^\s*(?:[-*#]+\s*)?([^：:]+)[:：]\s*(.+)$", line)
        if match and (field := LABELS.get(match[1].strip())):
            value = match[2].strip()
            if value and len(line.strip()) <= 600:
                fields.setdefault(field, []).append({"value": value, "quote": line.strip()})
    return {"fields": fields}


def extract(data):
    draft = idea(data)
    fields = draft["fields"]
    corrections = []
    for source in [data["raw_idea"], *data["supplements"]]:
        for line in re.split(r"[\n；]", source):
            match = re.match(r"^\s*([^：:]+)\s*[：:]\s*(\S.*?)\s*$", line)
            if not match or (key := LABELS.get(match[1].strip())) is None:
                continue
            value = match[2]
            old = fields.get(key) or data.get("previous_fields", {}).get(key, [])
            corrections.extend({"field": key, "prior_value": entry["value"], "quote": line.strip()}
                               for entry in old if entry["value"] != value)
            fields[key] = [{"value": value, "quote": line.strip()}]
    return draft | {"corrections": corrections, "data_needs": data_needs(data)}


def data_needs(data):
    source = "\n".join([data.get("raw_idea", ""), *data.get("supplements", [])])
    inputs = [item for item in data.get("data_inputs", []) if item.get("origin") == "user"]
    needs = []
    if ("图书" in source or "书目" in source) and re.search(r"搜索|检索|查询", source):
        needs.append({
            "name": "图书目录",
            "purpose": "支持按书名或作者搜索已有图书",
            "fields": ["书名", "作者"],
            "necessity": "required",
            "evidence": "想法提到搜索图书",
            "provided_file": inputs[0]["name"] if inputs else None,
        })
    if "初始数据" in source and not needs:
        needs.append({
            "name": "初始数据",
            "purpose": "支撑核心使用场景",
            "fields": ["名称", "内容"],
            "necessity": "required",
            "evidence": "想法提到需要初始数据",
            "provided_file": inputs[0]["name"] if inputs else None,
        })
    return needs


def values(data, field, default=None):
    return [row["value"] for row in data.get("facts", {}).values() if row["field"] == field] or (default or [])


def course(data):
    return FACTS["title"] in values(data, "title")


def agenda(data):
    topics: list[Topic] = (
        [Topic.USER_NEEDS, Topic.FEASIBILITY, Topic.RISKS]
        if course(data)
        else [Topic.SCOPE, Topic.ACCEPTANCE, Topic.FEASIBILITY]
    )
    if data.get("risk_signals") and Topic.RISKS not in topics:
        topics.insert(2, Topic.RISKS)
    if not course(data) and values(data, "constraints"):
        topics += [Topic.CONSTRAINTS]
    lower, upper = data["topic_range"]
    topics += [topic for topic in TOPICS if topic not in topics][:max(0, lower - len(topics))]
    rows = []
    fields = {"scope": "scope", "user_needs": "goals", "acceptance": "success_criteria", "feasibility": "goals",
              "constraints": "constraints", "risks": "constraints"}
    for topic in topics[:upper]:
        title, question, _, _ = TOPICS[topic]
        refs = [key for key, fact in data["facts"].items()
                if fact["field"] == fields.get(topic.value, "goals")]
        if not course(data):
            question = f"怎样在首版处理{title}？"
        rows.append({"topic": topic.value, "title": title, "question": question, "source_ids": refs})
    return {"items": rows}


def discussion(data):
    entry = data["agenda"]
    topic, phase = entry["topic"], data["phase"]
    originals = [data["facts"][key]["value"] for key in entry["source_ids"] if key in data["facts"]]
    candidate = TOPICS[topic][2] if course(data) else "；".join(originals) or entry["question"]
    if not course(data) and entry["reopens"]:
        candidate = entry["question"]
    refs = data["respondable_objection_ids"]
    reply = {"stance": "propose", "position": "accept", "claim": candidate, "rationale": "检查已提供的首版条件。",
             "confidence": 0.8, "refs": refs, "responses": dict.fromkeys(refs, candidate)}
    if phase == "challenge":
        return reply | {"stance": "support", "refs": [data["proposal_utterance_id"]],
                        "confirmed_objections": data["confirmable_objection_ids"]}
    return reply


def proposal(data):
    name = values(data, "title", ["需求项目"])[0]
    goals = values(data, "goals", [name])
    scope = values(data, "scope", goals)
    criteria = values(data, "success_criteria", scope)
    revised = bool(data["remediation"])
    work = option("A", revised) if course(data) else {
        "option_id": "A", "name": name, "goals": goals, "scope_in": scope, "scope_out": ["超出已给定的首版范围"],
        "core_functions": scope, "architecture": "从用户操作进入业务处理与状态存储",
        "process": [f"完成已确认的操作并检查结果 · {entry}" for entry in scope],
        "technology": ["沿用用户确认的技术约束，待设计阶段落实选型"],
        "implementation": [f"业务模块处理 · {entry}" for entry in scope],
        "dependencies": values(data, "constraints", ["依赖验收环境和确认后的输入"]),
        "cost_estimate": {"resources": ["实现与验收所需的工作时间"], "basis": "按已确认范围拆分",
                          "assumptions": ["投入待估算"]},
        "risks": [{"description": "输入不满足业务前置条件", "mitigation": "提供可观察的失败结果及恢复途径"}],
        "advantages": ["可逐项检查首版范围"], "disadvantages": ["需要补齐验收环境"], "acceptance": criteria,
    }
    for fact in data["facts"].values():
        value = fact["value"]
        field = FACT_SECTIONS[fact["field"]]
        work[field] = list(dict.fromkeys([*work[field], value]))
    decisions = [row["decision"] for row in data["decisions"]]
    work["core_functions"] = list(dict.fromkeys([*work["core_functions"], *decisions]))
    if data["prior"]:
        work["option_id"] = data["prior"]["options"][0]["option_id"]
    return {"option": work, "recommendation_reason": "采用能覆盖首版目标的单份方案。"}


def proposal_links(data):
    option_id = data["option_id"]
    evidence = {(item["section_id"], item["quote"]): key for key, item in data["section_evidence"].items()}
    decision_evidence = {}
    for row in data["decisions"]:
        if key := evidence.get((f"{option_id}.core_functions", row["decision"])):
            decision_evidence[row["decision_id"]] = [key]
    source_evidence = {}
    for source_id, fact in data["facts"].items():
        section = FACT_SECTIONS[fact["field"]]
        if key := evidence.get((f"{option_id}.{section}", fact["value"])):
            source_evidence[source_id] = [key]
    return {"decision_evidence": decision_evidence, "source_evidence": source_evidence,
            "review_responses": [{"review_id": row["review_id"], "section_ids": row["section_ids"],
                                  "change": "已纳入此次修订。"} for row in data["remediation"]],
            "issue_plans": [{"issue_id": row["issue_id"], "section_id": f"{option_id}.dependencies",
                             "treatment": row["summary"], "impact": "待负责方确认", "risk": "信息不足",
                             "decision_owner": row["decision_owner"], "status": row["status"]} for row in data["open_issues"]]}


def review(data):
    issues = []
    if course(data) and data["reviewer"] == "technical":
        for risk in data["proposal"]["sections"].get("A.risks", []):
            for evidence_id, text in risk["mitigation"].items():
                if text == "在设置中提供清空端内记录的操作。":
                    issues.append({"severity": "blocker", "description": "清除记录后，已有考试通知仍可能被触发。",
                                   "suggested_fix": "清空确认后同时取消相关计划通知。", "evidence_ids": [evidence_id]})
    return {"issues": issues, "issue_checks": dict.fromkeys(data["resolvable_issue_ids"], "resolved")}


def patch(data):
    replacements = {}
    for risk in data["section_evidence"].get("A.risks", []):
        for key, text in risk["mitigation"].items():
            if text == "在设置中提供清空端内记录的操作。":
                replacements[key] = "确认清空后删除本地学习记录并取消对应的已计划通知。"
    return {"explanation": "处理清空数据与计划通知一致性。", "replacements": replacements}


def requirements_body(data):
    status = {"pending": "待提供", "provided": "已提供真实数据", "generated": "使用生成的示例数据",
              "skipped": "用户暂不提供", "not_needed": "无需导入"}
    requirements = []
    for need in data.get("data_needs", []):
        fields = "、".join(need.get("fields") or []) or "待确认"
        requirements.append(
            f"初始数据 {need.get('name', '数据')}：{need.get('purpose', '支撑核心场景')}；"
            f"字段：{fields}；状态：{status.get(need.get('status', 'pending'), need.get('status', '待确认'))}"
        )
    if course(data):
        body = requirements_sections()
        body.pop("interaction")
        body.pop("technical")
        return body | {"business_rules": ["课程冲突时保留旧记录"],
                       "data_requirements": ["课表、作业、考试及计划", *requirements],
                       "external_interfaces": ["使用用户授权的系统通知能力"]}
    goals = values(data, "goals", ["实现已确认的目标"])
    scope = values(data, "scope", goals)
    return {"overview": {"product_name": values(data, "title", ["需求项目"])[0], "owners": values(data, "stakeholders", ["待确认"]),
                         "target_users": values(data, "target_users", ["待确认"]), "core_value": goals[0],
                         "scope_in": scope, "scope_out": ["首版范围以外的能力"]},
            "background": {"context": values(data, "background", goals)[0], "pain_points": values(data, "pain_points", goals),
                           "scenarios": values(data, "scenarios", scope), "goals": goals,
                           "success_criteria": values(data, "success_criteria", scope)},
            "constraints": values(data, "constraints", ["遵循已确认的首版范围"]),
            "assumptions": data["assumptions"] or ["未提供的参数待确认"], "business_rules": scope,
            "data_requirements": requirements, "external_interfaces": []}


def requirement_rows(data):
    kind = data["kind"]
    scope = values(data, "scope", values(data, "goals", ["核对已提供的范围"]))
    if course(data):
        rows = [entry for entry, _ in requirement_examples() if entry["kind"] == kind]
    elif kind == "FR":
        names = list(dict.fromkeys(word.strip() for item in scope for word in re.split(r"[、，]", item) if word.strip()))
        rows = [{"kind": kind, "name": name, "module": "业务操作", "priority": "P0",
                 "description": f"当用户提交满足条件的输入时，系统应完成 {name} 并展示结果。",
                 "preconditions": ["用户已进入相应场景"], "inputs": [name], "outputs": ["处理结果"],
                 "normal_flow": ["确认输入并提交，检查操作结果"], "business_rules": scope,
                 "error_handling": ["提示输入问题并保留原状态"], "boundaries": ["遵循确认的范围"],
                 "acceptance": [f"Given 用户进入对应场景，When 执行 {name}，Then 显示结果并符合已给定的验收口径。"]}
                for name in names]
    else:
        rows = [{"kind": kind, "name": "运行约束", "priority": "P1", "category": "reliability",
                 "description": "在约定的边界内提供可验证的结果。",
                 "acceptance": values(data, "success_criteria", ["给定已确认的输入，检查每项结果与用户范围一致。"])}]
    if kind == "NFR":
        rows = [row | {"preconditions": ["进入验收条件描述的场景"], "normal_flow": [row["description"]],
                       "error_handling": ["报告偏离验收条件的结果，保留已提交数据"]} for row in rows]
    return [{key: value for key, value in row.items() if key != "kind"} for row in rows]


def requirements_items(data):
    rows = requirement_rows(data)
    by_source = {}
    for key, link in data["link_options"].items():
        by_source.setdefault(link["source_id"], key)
    explicit_sources = [key for key, row in data["facts"].items()
                        if row["field"] in {"scope", "goals", "constraints", "success_criteria"}]
    fallback = next((by_source[key] for key in explicit_sources if key in by_source), next(iter(by_source.values())))
    allocated = [[] for row in rows]
    if data["kind"] == "FR":
        decisions = [entry["decision_id"] for entry in data["decisions"] if entry["decision_id"] in by_source]
        for offset, key in enumerate(decisions):
            allocated[offset % len(rows)].append(by_source[key])
    return {"requirements": [row | {"link_ids": refs or [fallback]}
                             for row, refs in zip(rows, allocated, strict=True)]}


def requirements_plan(data):
    return {"items": [{"name": row["name"], "intent": row["description"], "link_ids": row["link_ids"]}
                      for row in requirements_items(data)["requirements"]]}


def requirement_item(data):
    item = data["item"]
    row = next(row for row in requirement_rows(data) if row["name"] == item["name"])
    return {key: value for key, value in row.items() if key != "name"}


def design_plan(data):
    modules = [{"key": f"module_{item['requirement_id'].lower()}", "name": item["details"]["name"],
                "requirement_ids": [item["requirement_id"]], "depends_on": []} for item in data["requirements"]]
    return {"goals": [data["scope"]["core_value"]], "architecture": data["proposal_constraints"]["architecture"],
            "technology": data["proposal_constraints"]["technology"], "implementation_constraints": data["constraints"],
            "modules": modules}


def design_module(data):
    requirements = data["requirements"]
    return {"responsibilities": [item["details"]["description"] for item in requirements],
            "interfaces": ["接收对应的业务输入，返回可检查的结果与错误状态"],
            "acceptance": [criterion for item in requirements for criterion in item["details"]["acceptance"]]}


def design_contract(data):
    details = [row["details"] for row in data["requirements"] if row["details"]["kind"] == "FR"]
    interfaces, entities = [], []
    for row in details:
        interfaces.append(dict(kind="业务操作", name=row["name"], request=row["inputs"], response=row["outputs"],
                               errors=row["error_handling"], auth="校验操作权限和前置条件", version="1",
                               idempotency="同一操作编号重复提交时返回首次结果", description=row["description"]))
        entities.append(dict(name=row["name"] + "操作记录", fields=["操作编号 string", "状态 string", *row["inputs"]],
                             constraints=["操作编号唯一", *row["business_rules"]],
                             relationships=["通过操作编号关联处理结果"], persistence="按操作编号持久化处理状态",
                             migration="not_applicable 新建记录无需迁移"))
    return dict(interfaces=interfaces, entities=entities,
                interface_na_reason=None if interfaces else "质量约束由相关业务操作验证，无独立接口",
                data_na_reason=None if entities else "质量约束不单独存储业务数据",
                risks=[data["module"]["name"] + "未满足约定的验收条件"])


def design_section(data):
    if data["section"] == "errors" and data.get("schema_version") == 2:
        return {"items": ["写入失败时回滚当前操作，向用户报告失败原因，恢复后重新载入最近一次保存的版本。"]}
    sections = {"process": "校验输入、执行业务并展示结果", "logic": "按照需求编号分派模块",
                "errors": "保留已保存状态并反馈错误", "testing": "逐项运行原编号的验收用例",
                "data": "按业务实体记录状态及关联编号", "api": "明确输入、输出和错误状态",
                "ui": "按操作进度呈现输入、结果和异常提示", "security": "按已确认的权限边界检查操作",
                "deployment": "按确认的运行环境验证交付内容"}
    return {"items": [sections[data["section"]]]}


def data_sample(data):
    need = data["need"]
    fields = need.get("fields") or ["内容"]
    return {"rows": [{field: f"{field}示例 {index}" for field in fields} for index in range(1, 6)]}


def reply(task):
    if task["job"] == "core_document":
        return document_facts(task["data"])
    handlers = {"core_idea": extract, "core_agenda": agenda, "core_discussion": discussion, "core_proposal": proposal,
                "core_proposal_links": proposal_links, "core_proposal_patch": patch, "core_proposal_evidence": lambda _: {},
                "core_review": review, "core_srs_body": requirements_body,
                "core_srs_items": requirements_items, "core_srs_plan": requirements_plan,
                "core_srs_item": requirement_item, "core_srs_check": lambda _: {"errors": []},
                "core_data_sample": data_sample,
                "core_design_plan": design_plan, "core_design_exemption": lambda _: {"reason": None},
                "core_design_fixed_plan": design_plan, "core_design_contract": design_contract,
                "core_design_review": lambda _: {"findings": []},
                "core_design_module": design_module, "core_design_section": design_section}
    return handlers[task["job"]](task["data"])
