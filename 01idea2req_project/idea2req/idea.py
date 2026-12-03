from .config import WorkflowSettings
from .schemas import AgendaDraft, AgendaItem, IdeaBrief, IdeaDraft, IdeaFact, IdeaField, Topic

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


def build_brief(draft: IdeaDraft, user_inputs: list[str], *, previous: IdeaBrief | None = None) -> IdeaBrief:
    def has_source(fact: IdeaFact) -> bool:
        return fact.value in fact.quote and any(fact.quote in original for original in user_inputs)

    fields: dict[IdeaField, list[IdeaFact]] = {}
    assumptions = list(draft.assumptions)
    for field, facts in draft.fields.items():
        for fact in facts:
            if fact.value in UNKNOWN_VALUES:
                continue
            if has_source(fact):
                fields.setdefault(field, []).append(fact)
            else:
                assumptions.append(f"{field.value} 待确认：{fact.value}")
    if previous:
        for field, facts in previous.fields.items():
            if field not in fields:
                confirmed = [fact for fact in facts if fact.value not in UNKNOWN_VALUES and has_source(fact)]
                if confirmed:
                    fields[field] = confirmed
    missing = [field for field in IdeaField if field not in fields]
    return IdeaBrief(
        fields=fields,
        questions={field: draft.questions.get(field, QUESTIONS[field]) for field in missing},
        assumptions=list(dict.fromkeys(assumptions)),
        completeness=len(fields) / len(IdeaField),
        missing_fields=missing,
        confirmed_constraints=[fact.value for fact in fields.get(IdeaField.CONSTRAINTS, [])],
    )


def complete(brief: IdeaBrief, settings: WorkflowSettings) -> bool:
    return brief.completeness >= settings.completeness_threshold and not REQUIRED.intersection(brief.missing_fields)


def check_agenda(draft: AgendaDraft) -> None:
    if set(item.topic for item in draft.items) != set(Topic):
        raise ValueError("议程须覆盖八类主题，各出现一次")


def build_agenda(draft: AgendaDraft) -> list[AgendaItem]:
    return [
        AgendaItem(agenda_id=f"AG-{i:03}", **item.model_dump())
        for i, item in enumerate(draft.items, start=1)
    ]
