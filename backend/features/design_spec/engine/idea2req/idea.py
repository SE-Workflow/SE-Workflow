from .config import WorkflowSettings
from .schemas import AgendaDraft, AgendaItem, FlowState, IdeaBrief, IdeaDraft, IdeaFact, IdeaField, PendingIdeaItem, Topic

QUESTIONS = {
    IdeaField.TITLE: "这个项目希望用什么名称？",
    IdeaField.BACKGROUND: "项目由什么背景或现有流程触发？",
    IdeaField.GOALS: "优先希望解决哪些问题、取得哪些成果？",
    IdeaField.TARGET_USERS: "主要用户是谁？",
    IdeaField.PAIN_POINTS: "用户当前遇到的具体困难是什么？",
    IdeaField.SCENARIOS: "用户在什么情况下会使用这项服务？",
    IdeaField.SCOPE: "首版包含哪些能力，哪些排除在外？",
    IdeaField.CONSTRAINTS: "有哪些已知的投入、交付、隐私或平台约束？",
    IdeaField.STAKEHOLDERS: "哪些人提出、验收或维护该项目？",
    IdeaField.SUCCESS_CRITERIA: "能用哪些可执行的检查判断项目成功？",
}

REQUIRED = {
    IdeaField.TITLE, IdeaField.GOALS, IdeaField.TARGET_USERS, IdeaField.SCOPE, IdeaField.SUCCESS_CRITERIA,
}
UNKNOWN_VALUES = {"待确认", "未知", "暂无信息"}


def build_brief(draft: IdeaDraft, user_inputs: list[str], *, previous: IdeaBrief | None = None,
                settings: WorkflowSettings | None = None, document_quotes: list[str] | None = None) -> IdeaBrief:
    limits = settings or WorkflowSettings()
    lightweight = limits.mode != "legacy"

    def has_source(fact: IdeaFact) -> bool:
        return fact.value in fact.quote and (fact.quote in (document_quotes or [])
                                            or any(fact.quote in original for original in user_inputs))

    fields: dict[IdeaField, list[IdeaFact]] = {}
    assumptions = list(draft.assumptions)
    pending = list(draft.pending_items)
    for field, facts in draft.fields.items():
        for fact in facts:
            if fact.value in UNKNOWN_VALUES:
                continue
            if has_source(fact):
                if fact not in fields.setdefault(field, []):
                    fields[field].append(fact)
            elif lightweight:
                pending.append(PendingIdeaItem(field=field, summary=fact.value))
            else:
                assumptions.append(f"{field.value} 待确认：{fact.value}")
    if previous:
        supplements = user_inputs[1:]
        corrections = {(item.field, item.prior_value) for item in draft.corrections
                       if any(item.quote in text for text in supplements)
                       and any(entry.value != item.prior_value and entry.value in item.quote
                               for entry in fields.get(item.field, ()))}
        for field, facts in previous.fields.items():
            if lightweight or field not in fields:
                for fact in facts:
                    if (fact.value not in UNKNOWN_VALUES and has_source(fact)
                            and (field, fact.value) not in corrections):
                        if all(fact.value != entry.value for entry in fields.setdefault(field, [])):
                            fields[field].append(fact)
        if lightweight:
            for item in previous.pending_items:
                quote = draft.resolved_pending.get(item.summary)
                if not (quote and any(quote in text for text in supplements)):
                    pending.append(item)
    missing = [field for field in IdeaField if field not in fields]
    gaps_by_topic = {}
    for item in pending:
        key = (item.field, item.summary)
        if key not in gaps_by_topic or item.blocking_reason:
            gaps_by_topic[key] = item
    pending = list(gaps_by_topic.values())
    needed = set(missing)
    if lightweight:
        needed.intersection_update(limits.required_core_fields)
        needed.update(item.field for item in pending if item.blocking_reason)
    questions = {}
    for field in IdeaField:
        if field not in needed:
            continue
        gaps = [item.summary for item in pending if item.field == field and item.blocking_reason]
        question = draft.questions.get(field) or (
            "请确认" + "、".join(gaps) if lightweight and gaps else QUESTIONS[field]
        )
        if question.rstrip("？?。") not in {entry.rstrip("？?。") for entry in questions.values()}:
            questions[field] = question
    return IdeaBrief(
        fields=fields,
        questions=questions,
        assumptions=list(dict.fromkeys(assumptions)),
        pending_items=pending,
        completeness=len(fields) / len(IdeaField),
        missing_fields=missing,
        confirmed_constraints=[fact.value for fact in fields.get(IdeaField.CONSTRAINTS, [])],
        alternative_request=(draft.alternative_request if draft.alternative_request
                             and any(draft.alternative_request in text for text in user_inputs) else
                             previous.alternative_request if previous else None),
    )


def complete(brief: IdeaBrief, settings: WorkflowSettings) -> bool:
    if settings.mode != "legacy":
        return (not set(settings.required_core_fields).intersection(brief.missing_fields)
                and not any(item.blocking_reason for item in brief.pending_items))
    return brief.completeness >= settings.completeness_threshold and not REQUIRED.intersection(brief.missing_fields)


def check_agenda(draft: AgendaDraft, settings: WorkflowSettings | None = None) -> None:
    settings = settings or WorkflowSettings()
    if settings.mode == "legacy":
        if len(draft.items) != len(Topic) or {item.topic for item in draft.items} != set(Topic):
            raise ValueError("议程须覆盖八类主题，各出现一次")
        return
    questions = {"".join(item.question.casefold().split()).rstrip("？?。") for item in draft.items}
    if len(questions) != len(draft.items):
        raise ValueError("请合并重复的议题")
    if settings.mode == "core" and not draft.items:
        raise ValueError("请给出至少一个会影响实现或验收的议题")
    if len(draft.items) > settings.target_max_topics:
        if not settings.allow_topic_expansion:
            raise ValueError("当前配置要求合并相关议题，保留所有关键取舍")
        if not draft.expansion_reason:
            raise ValueError("超过默认议题数量时须填写保留这些关键议题的原因")


def build_agenda(draft: AgendaDraft) -> list[AgendaItem]:
    return [
        AgendaItem(agenda_id=f"AG-{i:03}", **item.model_dump())
        for i, item in enumerate(draft.items, start=1)
    ]


def effective_facts(state: FlowState) -> dict[str, tuple[IdeaField, IdeaFact]]:
    replaced = {key for decision in state.meeting.consensus for key in decision.supersedes}
    facts = state.brief.source_facts() if state.brief else {}
    return {key: entry for key, entry in facts.items() if key not in replaced}


def brief_context(state: FlowState) -> dict:
    assert state.brief is not None
    brief = state.brief.model_dump(mode="json")
    facts = effective_facts(state)
    fields = {}
    for field, fact in facts.values():
        fields.setdefault(field.value, []).append(fact.model_dump(mode="json"))
    brief["fields"] = fields
    brief["confirmed_constraints"] = [fact["value"] for fact in fields.get("constraints", [])]
    return brief
