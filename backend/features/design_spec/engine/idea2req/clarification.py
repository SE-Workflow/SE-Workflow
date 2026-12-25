"""Collect clarification answers and normalize pending idea items."""

import re
from collections.abc import Iterable

from .schemas import ClarificationAnswer, FlowState, HumanDecision, IdeaBrief, IdeaField, PendingIdeaItem

CLARIFICATION_LABELS = {
    "名称": IdeaField.TITLE,
    "背景": IdeaField.BACKGROUND,
    "目标": IdeaField.GOALS,
    "用户": IdeaField.TARGET_USERS,
    "痛点": IdeaField.PAIN_POINTS,
    "场景": IdeaField.SCENARIOS,
    "范围": IdeaField.SCOPE,
    "约束": IdeaField.CONSTRAINTS,
    "干系人": IdeaField.STAKEHOLDERS,
    "验收": IdeaField.SUCCESS_CRITERIA,
}

_PUNCTUATION = re.compile(r"[\s。；;，,、.！!？?：:（）()\[\]【】\"'“”‘’]+")
_NOTE_LINE = re.compile(r"^\s*([^：:]+)[：:]\s*(.+?)\s*$")


def normalize_summary(text: str) -> str:
    return _PUNCTUATION.sub("", text).casefold()


def _note_answers(decision: HumanDecision) -> list[ClarificationAnswer]:
    answers: list[ClarificationAnswer] = []
    for line in decision.note.splitlines():
        match = _NOTE_LINE.match(line)
        if match is None:
            continue
        field = CLARIFICATION_LABELS.get(match[1].strip())
        if field is None:
            continue
        answer = match[2].strip()
        if answer:
            answers.append(ClarificationAnswer(field=field, answer=answer, decision_id=decision.decision_id))
    return answers


def clarification_answers(state: FlowState) -> list[ClarificationAnswer]:
    """Prefer structured answers; fall back to the legacy field: answer note format."""
    answers = list(state.clarification_answers)
    covered = {answer.decision_id for answer in answers if answer.decision_id is not None}
    for decision in state.human_decisions:
        if decision.action != "clarify" or decision.decision_id in covered:
            continue
        answers.extend(_note_answers(decision))
    return answers


def clarification_rounds(state: FlowState) -> int:
    return sum(1 for decision in state.human_decisions if decision.action == "clarify")


def compact_supplement(note: str) -> str:
    """Drop frontend-generated question echoes from older clarification notes."""
    return "\n".join(
        line for line in note.splitlines() if "对应的提问（仅作上下文）" not in line
    ).strip()


def record_clarification_answers(
    state: FlowState, decision: HumanDecision, answers: list[dict] | None,
) -> None:
    if not answers:
        return
    for raw in answers:
        answer = raw if isinstance(raw, ClarificationAnswer) else ClarificationAnswer.model_validate(raw)
        answer = answer.model_copy(update={"decision_id": decision.decision_id})
        if answer not in state.clarification_answers:
            state.clarification_answers.append(answer)


def unresolved_blockers(previous: IdeaBrief | None, answered_fields: set[IdeaField]) -> list[PendingIdeaItem]:
    if previous is None:
        return []
    seen: set[tuple[IdeaField, str]] = set()
    result: list[PendingIdeaItem] = []
    for item in previous.pending_items:
        if not item.blocking_reason or item.field in answered_fields:
            continue
        key = (item.field, normalize_summary(item.summary))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def normalize_pending(items: Iterable[PendingIdeaItem]) -> list[PendingIdeaItem]:
    """Deduplicate paraphrases and keep at most one blocking item per field."""
    unique: dict[tuple[IdeaField, str], PendingIdeaItem] = {}
    order: list[tuple[IdeaField, str]] = []
    for item in items:
        key = (item.field, normalize_summary(item.summary))
        if not key[1]:
            continue
        if key not in unique:
            unique[key] = item
            order.append(key)
        elif item.blocking_reason and not unique[key].blocking_reason:
            unique[key] = item.model_copy(update={"blocking_reason": item.blocking_reason})
    result: list[PendingIdeaItem] = []
    blocked_fields: set[IdeaField] = set()
    for key in order:
        item = unique[key]
        if item.blocking_reason:
            if item.field in blocked_fields:
                continue
            blocked_fields.add(item.field)
        result.append(item)
    return result


def answered_fields(answers: Iterable[ClarificationAnswer]) -> set[IdeaField]:
    return {answer.field for answer in answers if answer.answer.strip()}
