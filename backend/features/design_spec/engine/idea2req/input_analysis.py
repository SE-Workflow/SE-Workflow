"""Bind validated evidence to a run and resume extraction at a saved part boundary."""
import re

from .inputs import SECRET, load_input
from .project_inputs import assess_project
from .schemas import DocumentCitation, DocumentFacts

_PRESENTATION = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-+*][ \t]+|\d+[.)][ \t]+)"
    r"|\*\*|__|~~|`",
    re.MULTILINE,
)


def _without_presentation(text: str) -> str:
    """Ignore only Markdown display syntax when matching a fact to its quote."""
    return _PRESENTATION.sub("", text).strip()


def bind_inputs(root, state):
    for key in state.document_ids:
        ref, _ = load_input(root, key)
        if ref.source != "document":
            raise ValueError("文档编号与输入类型不符")
        state.inputs.append(ref)
    if state.project_id:
        ref, rows = load_input(root, state.project_id)
        if ref.source == "document":
            raise ValueError("需要已完成基线分析的项目编号")
        state.inputs.append(ref)
        state.project_impact = assess_project(ref, rows, state.raw_idea)


def checked_documents(root, state) -> list[tuple[str, int, dict]]:
    parts = []
    data_ids = {asset.input_id for asset in state.data_assets}
    for key in state.document_ids:
        if key in data_ids:
            continue
        ref, rows = load_input(root, key)
        if ref not in state.inputs or ref.source != "document" or len(rows) != ref.count:
            raise ValueError("文档引用与原始输入不一致")
        parts.extend((key, index, row) for index, row in enumerate(rows, 1))
    return parts


def check_fact(fact, text):
    if fact.quote not in text or SECRET.search(fact.quote):
        raise ValueError("文档摘录与指定位置原文不符")
    if len(fact.quote) > 600:
        raise ValueError("请将文档引用缩短到 600 字以内")
    if fact.value not in fact.quote:
        if _without_presentation(fact.value) not in _without_presentation(fact.quote):
            raise ValueError("文档摘录与指定位置原文不符")
        # Keep downstream provenance checks exact: values must be literal
        # substrings of quotes. Markdown list/heading markers only affect how
        # the model renders a value; the citation remains the original text.
        fact.value = fact.quote


async def extract_documents(flow):
    state = flow.state
    parts = checked_documents(flow.store.path.parent, state)
    if not 0 <= state.document_cursor <= len(parts):
        raise ValueError("文档提取进度无效")
    saved = {(key, n): row for key, n, row in parts[:state.document_cursor]}
    for entry in state.document_citations:
        row = saved.get((entry.document_id, entry.part))
        if not row or row["location"] != entry.location:
            raise ValueError("文档引用位置无效")
        check_fact(entry.fact, row["text"])
    for key, n, document_row in parts[state.document_cursor:]:
        def verify(draft):
            for facts in draft.fields.values():
                for fact in facts:
                    check_fact(fact, document_row["text"])

        result = await flow._ask("idea_clarifier", "core_document", {
            "untrusted_text": document_row["text"], "part": n,
        }, DocumentFacts, check=verify)
        for field, facts in result.fields.items():
            for fact in facts:
                entry = DocumentCitation(document_id=key, part=n, field=field, fact=fact,
                                         location=document_row["location"])
                if entry not in state.document_citations:
                    state.document_citations.append(entry)
        state.document_cursor += 1
        flow._save("document_part", {"document_id": key, "part": n, "completed": state.document_cursor,
                                     "total": len(parts)})


def evidence(state):
    sources = state.brief.source_facts() if state.brief else {}
    refs = {ref.input_id: ref for ref in state.inputs}
    index = {(field, fact.value, fact.quote): key for key, (field, fact) in sources.items()}
    rows = []
    for c in state.document_citations:
        key = index.get((c.field, c.fact.value, c.fact.quote))
        if key:
            ref = refs[c.document_id]
            rows.append(dict(document_id=c.document_id, location=c.location, part=c.part, source_id=key,
                             filename=ref.name, sha256=ref.sha256, quote=c.fact.quote))
    return rows


def refresh_impact(root, state, supplements):
    if not state.project_id:
        return
    ref, rows = load_input(root, state.project_id)
    if ref not in state.inputs or ref.source == "document":
        raise ValueError("项目基线引用不一致")
    query = "\n".join([state.raw_idea, *supplements,
                       *(fact.value for _, fact in state.brief.source_facts().values())])
    state.project_impact = assess_project(ref, rows, query)
