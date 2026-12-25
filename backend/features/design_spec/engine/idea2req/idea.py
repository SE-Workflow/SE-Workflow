import re
from collections.abc import Sequence

from .clarification import normalize_pending, normalize_summary
from .config import WorkflowSettings
from .schemas import (
    AgendaDraft, AgendaItem, ClarificationAnswer, DataNeed, FlowState, IdeaBrief, IdeaDraft, IdeaFact,
    IdeaField, PendingIdeaItem, Topic,
)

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


def _unique_question_text(text: str) -> str:
    pieces = [piece.strip() for piece in re.split(r"(?<=[?？])\s*|\n+", text) if piece.strip()]
    seen: set[str] = set()
    unique: list[str] = []
    for piece in pieces:
        key = normalize_summary(piece)
        if key and key not in seen:
            seen.add(key)
            unique.append(piece)
    return " ".join(unique) or text.strip()


def build_brief(
    draft: IdeaDraft,
    user_inputs: list[str],
    *,
    previous: IdeaBrief | None = None,
    settings: WorkflowSettings | None = None,
    document_quotes: list[str] | None = None,
    clarification_answers: Sequence[ClarificationAnswer] = (),
    clarification_rounds: int = 0,
) -> IdeaBrief:
    limits = settings or WorkflowSettings()
    lightweight = limits.mode != "legacy"
    supplements = user_inputs[1:]
    answered = {answer.field for answer in clarification_answers if answer.answer.strip()}

    def has_source(fact: IdeaFact) -> bool:
        return fact.value in fact.quote and (fact.quote in (document_quotes or [])
                                            or any(fact.quote in original for original in user_inputs))

    fields: dict[IdeaField, list[IdeaFact]] = {}
    assumptions = list(draft.assumptions)
    ungrounded_pending: list[PendingIdeaItem] = []
    for field, facts in draft.fields.items():
        for fact in facts:
            if fact.value in UNKNOWN_VALUES:
                continue
            if has_source(fact):
                if fact not in fields.setdefault(field, []):
                    fields[field].append(fact)
            elif lightweight:
                ungrounded_pending.append(PendingIdeaItem(field=field, summary=fact.value))
            else:
                assumptions.append(f"{field.value} 待确认：{fact.value}")
    corrections = set()
    if previous:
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
    corrected_fields = {field for field, _ in corrections}
    new_pending = []
    for item in [*draft.pending_items, *ungrounded_pending]:
        if item.field in answered and item.field not in corrected_fields:
            continue
        quote = draft.resolved_pending.get(item.summary)
        if quote and any(quote in text for text in supplements):
            continue
        new_pending.append(item)
    previous_pending = []
    if previous and lightweight:
        for item in previous.pending_items:
            if item.field in answered or not item.blocking_reason:
                continue
            quote = draft.resolved_pending.get(item.summary)
            if quote and any(quote in text for text in supplements):
                continue
            previous_pending.append(item)
    pending = normalize_pending([*previous_pending, *new_pending])
    if lightweight and clarification_rounds >= limits.max_idea_clarification_rounds:
        pending = [item.model_copy(update={"blocking_reason": None}) for item in pending]
    missing = [field for field in IdeaField if field not in fields]
    needed = set(missing)
    if lightweight:
        needed.intersection_update(limits.required_core_fields)
        needed.update(item.field for item in pending if item.blocking_reason)
    questions = {}
    for field in IdeaField:
        if field not in needed:
            continue
        gaps = [item.summary for item in pending if item.field == field and item.blocking_reason]
        question = draft.questions.get(field)
        if not question:
            question = "请确认" + "、".join(gaps) if lightweight and gaps else QUESTIONS[field]
        question = _unique_question_text(question)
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


def complete(brief: IdeaBrief, settings: WorkflowSettings, data_needs: Sequence[DataNeed] = ()) -> bool:
    if settings.mode != "legacy":
        return (not [need for need in data_needs
                     if need.status == "pending" and need.necessity in {"required", "uncertain"}]
                and not set(settings.required_core_fields).intersection(brief.missing_fields)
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
