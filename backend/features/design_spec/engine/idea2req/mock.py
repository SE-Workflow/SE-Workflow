"""课程管理案例的离线模型。AutoGen 团队、门禁和持久化仍走常规执行路径。"""

import asyncio
import json
from collections import defaultdict

from autogen_core.models import CreateResult, RequestUsage
from autogen_ext.models.replay import ReplayChatCompletionClient

from .schemas import Topic

TOPICS = {
    Topic.GOALS: ("项目目标", "首版应给学生提供哪些核心价值？",
                  "首版集中管理课程、作业、考试和学习计划，每项能力可独立演示。", "goals"),
    Topic.USER_NEEDS: ("用户需求", "学生最常用的操作需要哪些支持？",
                       "支持日历查看课程、作业状态切换、考试提醒和按任务生成可编辑学习计划。", "core_functions"),
    Topic.SCOPE: ("功能范围", "首版怎样界定功能边界？",
                  "首版支持移动端手动录入，学校账号、校方课表同步和协作功能延期。", "scope_in"),
    Topic.FEASIBILITY: ("技术可行性", "怎样让首版无需外部接口也可使用？",
                        "用移动端本地持久化和系统本地通知实现，校方接口列为后续调研。", "architecture"),
    Topic.CONSTRAINTS: ("项目约束", "需要约束哪些数据和权限？",
                        "学习数据保存在设备本地，通知按系统授权运行，产品提供清空数据入口。", "risks"),
    Topic.COST: ("成本与资源", "如何限定首版工作量和资源假设？",
                 "先完成本地首版的四项验收，按功能拆分工作量，开发工期与成本待确认。", "cost_estimate"),
    Topic.RISKS: ("潜在风险", "如何处理提醒权限和任务冲突？",
                  "拒绝通知权限时显示应用内待办和启用入口，冲突和不可排入任务保持可见。", "process"),
    Topic.ACCEPTANCE: ("验收标准", "怎样复验首版的主要任务？",
                       "以课程冲突检测、作业状态切换、考试提醒和可编辑学习计划作为端到端验收。", "acceptance"),
}

FACTS = {
    "title": "智能课程管理系统",
    "background": "学生分散使用课程表、备忘录和闹钟，遇到课程调整时需要重复维护",
    "goals": "帮助学生管理课程表、记录作业、提醒考试时间，并根据学习任务生成个性化学习计划",
    "target_users": "大学生",
    "pain_points": "作业截止时间遗漏、考试忘记设置提醒和任务冲突难以识别",
    "scenarios": "学期初录入课表、每周规划学习和考试前复习",
    "scope": "帮助学生管理课程表、记录作业、提醒考试时间，并根据学习任务生成个性化学习计划",
    "constraints": "首版使用移动端本地存储和手动录入，暂不接入学校账号或校方课表接口",
    "stakeholders": "大学生试用者、项目开发者和项目验收人",
    "success_criteria": "通过课程冲突检测、作业状态切换、考试提醒和可编辑学习计划四项验收",
}


def idea(data: dict) -> dict:
    source = "\n".join([data["raw_idea"], *data["supplements"]])
    return {"fields": {field: [{"value": quote, "quote": quote}]
                       for field, quote in FACTS.items() if quote in source}}


def agenda(data: dict) -> dict:
    topics = TOPICS if data["mode"] == "legacy" else (
        Topic.USER_NEEDS, Topic.FEASIBILITY, Topic.RISKS,
    )
    return {"items": [{"topic": topic, "title": TOPICS[topic][0], "question": TOPICS[topic][1]}
                      for topic in topics]}


def discussion_turn(role: str, data: dict) -> dict:
    topic, phase = data["agenda"]["topic"], data["phase"]
    discussion_round = data["proposal_version"]
    title, question, decision, _ = TOPICS[topic]
    transcript = data["transcript"]
    current = [turn for turn in transcript if turn["round"] == discussion_round]
    proposal = next((turn for turn in current if turn["speaker"] == "proposer"), None)
    reflects_objection = topic == Topic.RISKS and discussion_round == 1
    base = {
        "stance": "support", "claim": decision, "confidence": 0.85,
        "rationale": "该约束可在移动端本地首版的对应场景中验证。",
        "evidence": ["课堂案例的首版范围与四项演示验收"],
        "refs": [proposal["utterance_id"]] if proposal else [],
    }
    if phase == "open":
        return base | {"stance": "clarify", "claim": question,
                       "rationale": f"本轮限于{title}，结合已提供的移动端首版信息判断。"}
    if phase in {"propose", "revise"}:
        claim = "为考试安排系统本地通知，并显示时间冲突。" if reflects_objection else decision
        pending = data["pending_objections"]
        return base | {"stance": "propose", "claim": claim, "position": "accept",
                       "refs": pending, "responses": dict.fromkeys(pending, decision)}
    if phase == "synthesize":
        claim = decision if not reflects_objection else "本地通知存在权限拒绝场景，下一轮须补充可见的替代路径。"
        return base | {"stance": "synthesize", "claim": claim,
                       "refs": [entry["utterance_id"] for entry in current if entry["phase"] != "open"]}
    if role == "critic" and reflects_objection:
        return base | {"stance": "object", "position": "accept_with_change",
                       "claim": "拒绝通知权限后没有提醒替代路径。",
                       "rationale": "学生可能以为提醒仍会送达，考试信息需要在应用内可见。",
                       "proposed_change": "在权限关闭时显示应用内待办和重新启用入口。"}
    if role == "critic":
        responses = proposal["responses"] if proposal else {}
        change_ids = [turn["utterance_id"] for turn in transcript
                      if turn["speaker"] == role and turn["utterance_id"] in responses]
        return base | {
            "position": "accept", "claim": "本轮确认该方案的异常路径可验证。",
            "rationale": "可以用同一条输入在正常和异常状态下复验本轮提案的行为。",
            "confirmed_objections": change_ids,
        }
    if role == "domain_expert" and topic == Topic.FEASIBILITY:
        return base | {"stance": "clarify", "position": "accept",
                       "claim": "校方课表接口可用性待确认，首版手动录入可以独立运行。",
                       "rationale": "先用本地模型验证流程，校方授权和接口文档留作后续调研。"}
    if role == "domain_expert":
        return base | {"position": "accept", "claim": "接受本轮方案，依赖以本地能力为主。",
                       "rationale": "现有方案可用手工数据验证，后续接入外部能力需要单独确认。"}
    return base | {"position": "accept", "claim": "接受本轮方案，学生可从常见任务入口验证。",
                   "rationale": "学生可自行查看更改结果，并用演示场景完成验收。"}


def consensus(data: dict) -> dict:
    turns = data["current_turns"]
    proposal = next(turn for turn in turns if turn["speaker"] == "proposer")
    synthesis = next((turn for turn in turns if turn["phase"] == "synthesize"), proposal)
    result = {
        "decision": None if any(turn["position"] == "accept_with_change" for turn in turns) else synthesis["claim"],
        "basis": [proposal["utterance_id"], synthesis["utterance_id"]],
        "validated_resolutions": data["resolution_candidates"],
        "rationale": proposal["rationale"],
    }
    if data["agenda"]["topic"] == Topic.FEASIBILITY:
        expert = next(turn for turn in turns if turn["speaker"] == "domain_expert")
        result["open_questions"] = [{
            "summary": "校方课表接口的可用性及授权方式待确认，首版继续使用手动录入。",
            "decision_owner": "项目负责人（待确认）", "refs": [expert["utterance_id"]],
        }]
    return result


def option(option_id: str, revised: bool) -> dict:
    local = option_id == "A"
    return {
        "option_id": option_id,
        "name": "本地优先首版" if local else "本地首版加可选同步扩展",
        "goals": ["集中执行课程、作业、考试时间和学习计划四项学生任务"],
        "scope_in": ["移动端手工录入课表与任务", "考试提醒与计划编辑"]
        if local else ["本地四项能力", "首版验收完成后评估跨设备同步扩展"],
        "scope_out": ["学校账号接入", "校方课表实时同步", "多人协作"],
        "core_functions": ["带冲突检测的课程表", "作业及完成状态", "本地考试通知", "可编辑学习计划"],
        "architecture": ("移动端界面 → 应用服务 → 本地 SQLite 与系统通知接口" if local
                         else "移动端保留离线数据源，通过显式授权的增量适配器预留后续跨设备同步"),
        "process": ["录入课程或学习任务后校验冲突并保存",
                    "为考试设置系统提醒，权限关闭时保留应用内待办",
                    "按截止日期和可用时段生成计划并允许用户编辑"],
        "technology": ["移动端运行时与系统通知", "SQLite", "基于截止时间的本地排序"],
        "implementation": ["完成课程、作业和考试的数据模型", "实现权限降级、计划生成和验收用例",
                           "整理本地数据清理和版本迁移步骤"],
        "dependencies": ["目标移动系统的通知与存储权限", "试用者提供用于验收的虚拟课表数据"],
        "cost_estimate": {
            "resources": ["移动端实现、测试及维护工时待确认", "使用自有测试设备"],
            "basis": "按四项验收场景拆分工作量，暂以本地版本作为估算基线。",
            "assumptions": ["目标移动系统版本和投入工时待验收人确认"],
        },
        "risks": [
            {"description": "通知权限被关闭时无法显示系统考试提醒", "mitigation": "显示应用内待办"},
            {
                "description": "课程表及考试数据可能遗留在设备上",
                "mitigation": ("在设置中提供带确认的清空操作，清除本地记录并取消其计划通知。"
                               if revised else "在设置中提供清空端内记录的操作。"),
            },
        ],
        "advantages": ["无需校方授权即可验证首版"] if local else ["未来可服务更换设备的学生"],
        "disadvantages": ["设备之间不自动同步"] if local else ["同步冲突和授权验证增加后续维护成本"],
        "acceptance": ["课程时段重叠时显示冲突", "作业可在待完成与已完成间切换",
                       "在允许通知时创建考试提醒", "学习计划可编辑且不与已占用时段重叠"],
    }


def solution_directions(data: dict) -> dict:
    identifiers = ("A", "B") if data["mode"] == "legacy" else ("A",)
    return {
        "options": [{"option_id": item["option_id"], "name": item["name"], "approach": item["architecture"]}
                    for item in (option(key, False) for key in identifiers)],
        "comparison": ["A 将首版集中于本地验收，B 在完成首版后增加可选的跨设备同步设计。",
                       "A 依赖少、交付路径短。B 有后续同步价值，需要验证授权和冲突处理。"]
        if len(identifiers) > 1 else [],
        "recommended_option_id": "A",
        "recommendation_reason": "A 可以在没有校方接口的情况下完成明确的四项验收，适用于首版。",
    }


def solution_option(data: dict) -> dict:
    revised = any(item["review_id"].endswith("-security") or "-technical-" in item["review_id"]
                  for item in data["required_remediation"])
    details = option(data["direction"]["option_id"], revised)
    if data["mode"] == "lightweight":
        details["goals"] = ["为大学生集中管理课程表、作业、考试提醒和可编辑的学习计划。"]
    return {key: value for key, value in details.items() if key not in {"option_id", "name"}}


def solution_links(data: dict) -> dict:
    sections = {item["agenda_id"]: TOPICS[item["topic"]][3] for item in data["meeting"]["agenda"]}
    remediation_sections = {f"{option['option_id']}.{section}" for option in data["options"]
                            for section in data["available_sections"]}.union(data["document_sections"])
    prefix = data["recommended_option_id"] + "."
    responses = [{
        "review_id": item["review_id"],
        "section_ids": [section for section in item["section_ids"] if section in remediation_sections]
                       or [prefix + "risks"],
        "change": item["action"],
    } for item in data["required_remediation"]]
    decisions = data["meeting"]["consensus"]
    if data["mode"] == "legacy":
        return {"review_responses": responses, "decision_links": [
            {"decision_id": decision["decision_id"], "implementation": decision["decision"],
             "section_id": f"{entry['option_id']}.{sections.get(decision['agenda_id'], 'scope_in')}"}
            for decision in decisions for entry in data["options"]
        ]}

    by_section = defaultdict(list)
    for identifier, evidence in data["section_evidence"].items():
        by_section[evidence["section_id"]].append(identifier)
    source_fields = {"goals": ("goals",), "target_users": ("goals",), "scope": ("scope_in", "scope_out"),
                     "constraints": ("scope_in", "scope_out", "architecture"), "success_criteria": ("acceptance",)}
    return {
        "review_responses": responses,
        "decision_evidence": {decision["decision_id"]: [
            identifier for entry in data["options"]
            for identifier in by_section[f"{entry['option_id']}.{sections.get(decision['agenda_id'], 'scope_in')}"]
        ] for decision in decisions},
        "source_evidence": {key: [identifier for section in source_fields[key.split("/")[1]]
                                  for identifier in by_section[prefix + section]]
                            for key in data["source_facts"] if key.split("/")[1] in source_fields},
    }


def solution_issues(data: dict) -> dict:
    return {"plans": {
        issue["issue_id"]: {
            "section": "dependencies",
            "treatment": "保持首版本地实现，开展资料核查后由项目负责人确认下一步。",
            "impact": "后续扩展的时间与集成边界",
            "risk": "外部授权及维护成本暂无法估计",
        } for issue in data["open_issues"]
    }}


def solution_mapping_repair(data: dict) -> dict:
    evidence = {}
    for link in data["decision_links"]:
        identifiers = link.get("evidence_ids") or [next(iter(data["sections"][link["section_id"]]))]
        evidence.setdefault(link["decision_id"], []).extend(identifiers)
    source_evidence = defaultdict(list)
    for link in data.get("source_links", []):
        identifiers = link.get("evidence_ids") or [next(iter(data["sections"][link["section_id"]]))]
        source_evidence[link["source_id"]].extend(identifiers)
    issue_plans = {
        plan["issue_id"]: {
            "section": plan["section_id"], "impact": plan["impact"], "risk": plan["risk"],
            "treatment": "按关联章节已有的本地首版范围核验，待项目负责人确认后记录是否需要调整。",
        }
        for plan in data.get("current_issue_plans", [])
    }
    if "repair_targets" in data:
        return {"repairs": {key: {"evidence_ids": ids} for key, ids in (evidence | source_evidence).items()},
                "issue_plans": issue_plans}
    return {"evidence": [{"decision_id": key, "evidence_ids": ids} for key, ids in evidence.items()],
            "source_evidence": dict(source_evidence), "issue_plans": issue_plans}


def review(data: dict) -> dict:
    dimension = data["dimension"]
    proposal = data["proposal"]
    sections = proposal["sections"]
    prefix = proposal["recommended_option_id"] + "."
    evidence = {
        "business": (sections[prefix + "goals"][0], "明确覆盖四项任务，可按场景检验项目价值。"),
        "technical": (sections[prefix + "architecture"], "首版组件和依赖清晰，可用本地数据测试。"),
        "security": (sections[prefix + "risks"][1]["mitigation"], "提供数据清除路径，且移除相应计划提醒。"),
        "cost": (sections[prefix + "cost_estimate"]["basis"], "估算依据具体，人员和工期仍待确认。"),
        "user_experience": (sections[prefix + "process"][1], "保留应用内待办有助于用户找回考试提醒。"),
    }
    citation, rationale = evidence[dimension]
    (identifier, quote), = citation.items()
    blocker = dimension == "security" and "取消" not in quote
    return {
        "score": 4 if blocker else (5 if dimension == "technical" else 4),
        "overall_score": 3 if blocker else 4,
        "evidence_ids": [identifier],
        "rationale": "方案提供本地数据清空入口，但缺少操作确认及取消已安排通知的策略。" if blocker else rationale,
        "blocker": blocker,
        "improvement_suggestion": ("在设置中提供带确认的清空操作，清除本地记录并取消其计划通知。"
                                   if blocker else "用对应的端到端用例确认该章节的实现。"),
    }


def issue_review(data: dict) -> dict:
    previous = data["open_review_issues"]
    proposal = data["proposal"]
    section = proposal["recommended_option_id"] + ".risks"
    risks = proposal["sections"].get(section)
    if data["reviewer"] != "technical" or not risks:
        return {"issues": [], "issue_checks": dict.fromkeys((p["issue_id"] for p in previous), "resolved")}
    (identifier, quote), = risks[1]["mitigation"].items()
    fixed = "取消" in quote and "确认" in quote
    issues = [{
        "severity": "blocking", "evidence_ids": [identifier],
        "description": "清空本地数据缺少操作确认及取消已安排通知的处理。",
        "suggested_fix": "清空前须确认，清除本地记录并取消其计划通知。",
    }] if not fixed and not previous else []
    return {"issues": issues, "issue_checks": dict.fromkeys((p["issue_id"] for p in previous), "resolved" if fixed else "open")}


def solution_revision(data: dict) -> dict:
    prefix = data["recommended_option_id"] + "."
    if data.get("revision_mode") == "text_edits":
        evidence_id, = data["sections"][prefix + "risks"][1]["mitigation"]
        mitigation = option(data["recommended_option_id"], True)["risks"][1]["mitigation"]
        return {"replacements": {evidence_id: mitigation}, "explanation": "清空前增加确认，并取消对应的已安排通知。"}
    decisions = data["human_decisions"]
    if not data["required_remediation"] and decisions and decisions[-1]["action"] == "reject-solution":
        section = prefix + "cost_estimate"
        estimate = data["sections"][section]
        basis = "按实施、测试和维护三个工作包记录工时，再提交验收人确认。"
        return {"sections": {section: estimate | {"basis": basis}}, "explanation": "补充成本估算和确认依据。"}
    return {"sections": {prefix + "risks": option(data["recommended_option_id"], True)["risks"]},
            "explanation": "清空前增加确认，并取消对应的已安排通知。"}


def requirements_plan(data: dict) -> dict:
    by_agenda = {item["agenda_id"]: item["topic"] for item in data["meeting"]["agenda"]}
    by_topic = {by_agenda.get(record["agenda_id"], Topic.SCOPE): record["decision_id"]
                for record in data["meeting"]["consensus"]}
    options = data.get("link_options")
    if options is None:
        links = data["source_sections"]
    else:
        links = defaultdict(list)
        for item in options.values():
            links[item["source_id"]].append(item["section_id"])
    for entry in data["human_decisions"]:
        if entry["action"] == "defer" and entry["target"] in by_agenda and entry["decision_id"] in links:
            by_topic.setdefault(by_agenda[entry["target"]], entry["decision_id"])
    responses = {item["review_id"]: item["section_ids"] for item in data["remediation"]}
    original_fields = {
        Topic.GOALS: "goals", Topic.USER_NEEDS: "target_users", Topic.SCOPE: "scope",
        Topic.CONSTRAINTS: "constraints", Topic.FEASIBILITY: "constraints", Topic.COST: "constraints",
        Topic.ACCEPTANCE: "success_criteria", Topic.RISKS: "success_criteria",
    }

    def references(*topics, security=False) -> dict:
        ids = [by_topic[topic] for topic in topics if topic in by_topic]
        fields = {original_fields[topic] for topic in topics}
        ids.extend(key for key in data["direct_sources"] if key.split("/")[1] in fields)
        if not ids and by_topic and options is None:
            ids.append(next(iter(by_topic.values())))
        sections = [section for identifier in ids for section in links[identifier]]
        if security:
            prefix = data["proposal"]["recommended_option_id"] + "."
            for review_id, addressed in responses.items():
                relevant = [section for section in addressed if section.startswith(prefix)]
                if (review_id.endswith("-security") or "-technical-" in review_id) and relevant:
                    ids.append(review_id)
                    sections.extend(relevant)
        return {"source_ids": ids, "solution_sections": list(dict.fromkeys(sections))}

    items = [{
        "kind": entry["kind"], "name": entry["name"], "intent": entry["description"],
        **references(*topics, security=entry.get("category") == "security"),
    } for entry, topics in requirement_examples()]
    if options is None:
        return {"items": items}

    kind = data.get("required_kind")
    selected = [item for item in items if kind in {None, item["kind"]} and item["source_ids"]]
    if kind and not selected:
        sample = next(item for item in items if item["kind"] == kind)
        selected = [sample | {"source_ids": list(links), "solution_sections": []}]
    missing = {item["decision_id"] for item in data["meeting"]["consensus"]} - {
        key for item in selected for key in item["source_ids"]
    }
    if missing:
        if not selected:
            selected.append(items[0] | {"source_ids": [], "solution_sections": []})
        selected[0]["source_ids"].extend(sorted(missing))
    return {"items": [
        {key: item[key] for key in ("kind", "name", "intent")} | {
            "link_ids": [key for key, option in options.items() if option["source_id"] in item["source_ids"]]
        } for item in selected
    ]}


def requirement_examples() -> list[tuple[dict, tuple[Topic, ...]]]:
    function_specs = [
        ("课程表", "录入并检测课程冲突", "课程名称、起止时间与上课地点", "课程记录或冲突提示",
         "学生确认前，重叠时段的课程不能覆盖既有记录。",
         "尝试为周二 09:30–10:30 写入课程，已有 09:00–10:00 时显示对应冲突且保留旧记录。",
         (Topic.GOALS, Topic.USER_NEEDS, Topic.SCOPE)),
        ("作业", "切换作业状态", "作业标题、截止时间、完成状态", "更新后的作业记录",
         "已完成作业保留原截止时间与完成状态。",
         "将一条待完成作业标为完成并重启应用，列表仍显示已完成，截止时间保持原值。",
         (Topic.USER_NEEDS,)),
        ("考试", "安排考试提醒", "考试时间和提前提醒时长", "通知计划或应用内待办",
         "未授权系统通知时仍应保存考试和应用内待办。",
         "关闭通知权限后保存一科考试，应用内待办可见，系统通知未被安排。",
         (Topic.RISKS, Topic.ACCEPTANCE)),
        ("学习计划", "生成可编辑计划", "学习任务、截止时间与可用时间段", "计划草案和未排入的任务",
         "排程按截止日期处理任务并避开已占用时段。",
         "输入一项 90 分钟任务及一段 60 分钟空闲时间，未排入项可见；修改空闲时间后可以重排。",
         (Topic.USER_NEEDS, Topic.ACCEPTANCE)),
    ]
    items = [
        ({
            "kind": "FR", "name": name, "module": module, "description": rule,
            "preconditions": ["用户已打开对应功能并可访问本地存储"],
            "inputs": [inputs], "outputs": [outputs],
            "normal_flow": ["填写并提交信息", "验证约束并刷新记录"],
            "business_rules": [rule],
            "error_handling": ["保存失败时显示错误并保留提交前的已保存数据"],
            "boundaries": ["时间格式无效或起止时间颠倒时阻止保存"],
            "priority": "P0", "acceptance": [criterion],
        }, topics) for module, name, inputs, outputs, rule, criterion, topics in function_specs
    ]
    quality_specs = [
        ("security", "清除学习数据", "学生可清空课程、任务及考试提醒。",
         "创建课程和考试提醒后确认清除，记录列表为空且对应通知计划已被取消。", Topic.CONSTRAINTS),
        ("compatibility", "离线运行", "经确认的移动系统版本可离线使用四个模块。",
         "在一台目标测试设备开启飞行模式，完成四项验收。拒绝通知时应用内待办可用。", Topic.FEASIBILITY),
        ("reliability", "提醒失败可恢复", "通知不可用时保留考试记录与替代提示。",
         "关闭系统提醒后重新打开应用，原考试和应用内待办仍可查看。", Topic.RISKS),
        ("maintainability", "可版本化维护", "每个版本维护四项验收和数据库初始化步骤。",
         "在全新测试设备按版本说明初始化，四项验收可复验。", Topic.COST),
        ("performance", "计划生成响应时间", "候选响应目标为 2 秒内，设备和数据基线待确认。",
         "在验收前确认的测试设备与 20 条任务上运行 10 次，至少 9 次于 2 秒内得到草案。", Topic.ACCEPTANCE),
        ("usability", "模块入口清晰", "首屏能直接进入课表、作业、考试和学习计划。",
         "从首屏分别用一次操作进入四个功能模块。", Topic.USER_NEEDS),
        ("scalability", "外部数据源可扩展", "课程数据访问集中在存储接口，保留后续授权数据源接入空间。",
         "对课程存储接口替换成内存测试实现，课程新增和查询用例仍通过。", Topic.FEASIBILITY),
    ]
    items.extend(({
        "kind": "NFR", "name": name, "category": category, "description": description,
        "priority": "P1" if category == "performance" else "P0", "acceptance": [criterion],
    }, (topic,)) for category, name, description, criterion, topic in quality_specs)
    return items


def requirement_content(data: dict) -> dict:
    name = data["item"]["name"]
    entry = next(entry for entry, _ in requirement_examples() if entry["name"] == name)
    return {key: value for key, value in entry.items() if key not in {"name", "kind"}}


def requirements_sections() -> dict:
    return {
        "overview": {
            "product_name": FACTS["title"], "owners": ["产品与研发负责人待确认"],
            "target_users": [FACTS["target_users"]], "core_value": "在一个移动端入口安排大学学习任务",
            "scope_in": ["课程表、作业、考试提醒和可编辑的学习计划"],
            "scope_out": ["学校账号接入、校方课表同步、多人协作"],
        },
        "background": {
            "context": FACTS["background"], "pain_points": [FACTS["pain_points"]],
            "scenarios": [FACTS["scenarios"]], "goals": [FACTS["goals"]],
            "success_criteria": [FACTS["success_criteria"]],
        },
        "interaction": {
            "structure": "移动端首屏展示四个模块和待办概览，设置页提供权限管理和清空数据。",
            "operation_flow": ["进入任务模块", "录入或更新信息", "核对保存结果及可能的冲突"],
            "logic": "冲突中止覆盖写入，已保存数据允许编辑。",
            "normal_state": "显示已保存数据和适用的提醒状态",
            "loading_state": "显示正在计算计划，保留已有计划",
            "error_state": "显示失败原因与可执行的恢复步骤",
            "key_operations": ["新增课程", "切换作业状态", "设置考试提醒", "生成计划", "清空学习数据"],
        },
        "technical": {
            "architecture": "移动界面 → 业务模块 → 仓储与 SQLite，通知走系统服务",
            "stack": ["移动端框架待选定", "SQLite", "操作系统本地通知"],
            "modules": ["课表冲突检测", "作业记录", "考试提醒", "学习计划"],
            "data_flow": ["录入后校验边界", "写入本地数据库", "读取入库数据并更新界面或通知"],
            "key_logic": ["用时间区间重叠判断冲突", "按截止时间与空闲时段生成草案"],
            "dependencies": ["系统通知权限", "移动设备本地存储"],
        },
        "constraints": [FACTS["constraints"], "系统通知须由用户授权"],
        "assumptions": ["开发工时、目标设备版本和性能基线待确认", "未提供面向学生的统计数据"],
    }


def reply(task: dict) -> dict:
    data = task["data"]
    if task["job"].startswith("core_"):
        from .core_mock import reply as core_reply

        return core_reply(task)
    match task["job"]:
        case "idea":
            return idea(data)
        case "agenda":
            return agenda(data)
        case "discussion_turn":
            return discussion_turn(task["role"], data)
        case "consensus":
            return consensus(data)
        case "solution_advice":
            finding = ("验证通知权限切换和 SQLite 数据保留。" if task["role"] == "technical_expert"
                       else "以四项首版验收冻结范围，校方对接留待决策。")
            return {"findings": [finding]}
        case "solution_directions":
            return solution_directions(data)
        case "solution_option":
            return solution_option(data)
        case "solution_links":
            return solution_links(data)
        case "solution_mapping_repair":
            return solution_mapping_repair(data)
        case "solution_revision":
            return solution_revision(data)
        case "solution_issues":
            return solution_issues(data)
        case "review":
            return review(data)
        case "issue_review":
            return issue_review(data)
        case "issue_evidence":
            return {"evidence_ids": []}
        case "issue_evidence_target":
            return {"section_id": None}
        case "review_summary":
            if data["scorecard"]["passed"]:
                return {"summary": "方案达到门禁，保留运维成本和校方接口的待确认项。"}
            return {"summary": "本轮未通过门禁，优先落实整改项后重新独立评审。"}
        case "requirements_plan":
            return requirements_plan(data)
        case "requirements_chapter":
            value = requirements_sections()[data["part"]]
            return {"items": value} if isinstance(value, list) else value
        case "requirements":
            return requirement_content(data)
        case "solution_mapping":
            return {"findings": []} if "section_evidence" in data else {"errors": []}
        case "solution_mapping_link_relevance":
            return {"irrelevant_evidence_ids": []}
        case "spec_validation":
            return {"errors": []}
        case other:
            raise ValueError(f"演示模型没有任务 {other}")


class MockModelClient(ReplayChatCompletionClient):
    def __init__(self):
        super().__init__([])

    async def answer(self, task: dict) -> dict | str:
        return reply(task)

    async def create(self, messages, **kwargs):
        await asyncio.sleep(0)
        task = json.loads(messages[-1].content)
        result = await self.answer(task)
        content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        return CreateResult(
            finish_reason="stop", content=content, cached=False,
            usage=RequestUsage(prompt_tokens=max(1, len(messages[-1].content) // 4),
                               completion_tokens=max(1, len(content) // 4)),
        )
