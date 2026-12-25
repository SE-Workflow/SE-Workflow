import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .config import Settings
from .evaluation import (
    DOCUMENT_REVIEW_SECTIONS, check_run_solution, index_section_evidence, links_without_original_quotes,
    original_quote_items, recommended_sections, review_material, section_quote_sets, solution_quote_errors,
)
from .idea import effective_facts
from .schemas import (
    SOLUTION_SECTIONS, DecisionLink, FlowState, IdeaFact, IdeaField, IssuePlanBatch, MappingEvidenceAssessment,
    MappingRepair, MappingRepairById,
    MappingRepairSelection, MeetingRecord, OpenIssue, ReviewResponse, ReviewEvidence, SolutionDirections,
    SolutionOptionDetails, SolutionPatch, SolutionProposal, SolutionTextPatch, SourceLink,
)

BATCH_SIZE = 6
BATCH_CHARACTERS = 4500
PARALLEL_BATCHES = 2
MAPPING_BATCH_CHARACTERS = 5500
MAPPING_BATCH_SIZE = 4
DECISION_SPLIT_MIN_CHARACTERS = 180
DECISION_MAX_PARTS = 3


def issue_input(issue: OpenIssue) -> dict:
    return issue.model_dump(mode="json", exclude={"source_ids"})


def planning_meeting(meeting: MeetingRecord, *, examples_per_agenda: int = 2) -> dict:
    """Give downstream agents the current decisions and a compact view of the agenda."""
    grouped = defaultdict(list)
    for issue in meeting.open_issues:
        grouped[issue.agenda_id].append(issue)
    examples, counts = [], {}
    for agenda_id, issues in grouped.items():
        counts[agenda_id] = {"total": len(issues), "critical": sum(issue.critical for issue in issues)}
        for issue in sorted(issues, key=lambda item: not item.critical)[:examples_per_agenda]:
            entry = issue_input(issue)
            if len(entry["summary"]) > 240:
                entry["summary"] = entry["summary"][:240] + "…"
            examples.append(entry)
    return {
        "agenda": [item.model_dump(mode="json", include={"agenda_id", "topic", "title", "status"})
                   for item in meeting.agenda],
        "consensus": [item.model_dump(mode="json", exclude={"basis", "dissent_ids", "open_issue_ids"})
                      for item in meeting.active_decisions],
        "open_issues": examples,
        "open_issue_counts": counts,
    }


def check_directions(directions: SolutionDirections, *, legacy: bool = False, max_options: int = 2,
                     alternative_requested: bool = False) -> None:
    identifiers = {item.option_id for item in directions.options}
    if len(identifiers) != len(directions.options):
        raise ValueError("各方案方向须使用不同的 option_id")
    if legacy and len(identifiers) != 2:
        raise ValueError("legacy 流程需要两种方案方向")
    if not legacy and len(identifiers) > max_options:
        raise ValueError("生成的方案数超过配置上限")
    if alternative_requested and max_options > 1 and len(identifiers) == 1:
        raise ValueError("用户明确要求备选方案，请提供两种可区分的方向")
    if len(identifiers) > 1:
        if not directions.comparison or (not legacy and not directions.alternative_reason):
            raise ValueError("备选方案须说明为何需要扩展及实际取舍")
        if len({item.approach.casefold() for item in directions.options}) != len(identifiers):
            raise ValueError("备选方案须有不同的实施方向")
    elif not legacy:
        directions.recommended_option_id = directions.options[0].option_id
        directions.alternative_reason = None
    if directions.recommended_option_id not in identifiers:
        raise ValueError("recommended_option_id 须使用本次 options 中的编号")


def mapping_repair_targets(errors: list[str], meeting: MeetingRecord, source_ids: set[str] | None = None) -> list[str]:
    known = {item.decision_id for item in meeting.active_decisions} | {item.issue_id for item in meeting.open_issues}
    known.update(source_ids or ())
    targets = set()
    for error in errors:
        check = re.match(r"(DEC-[0-9]+)/[A-Z][A-Z0-9_-]*(?:#[0-9]+)?[：:]", error)
        if check:
            if check[1] not in known:
                return []
            targets.add(check[1])
            continue
        references = re.findall(r"(?<![A-Za-z0-9_-])(?:(?:DEC|OI)-[0-9]+|IDEA-[0-9]+/[a-z_]+/[0-9]+)"
                                r"(?![A-Za-z0-9_-])", error)
        if not references or references[0] not in known:
            return []
        if references[0].startswith("DEC-"):
            targets.update(identifier for identifier in references if identifier.startswith("DEC-") and identifier in known)
        else:
            targets.add(references[0])
    return sorted(targets)


def _can_append_section_text(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, list) and all(isinstance(item, str) for item in value))


def appendable_sections(sections: dict[str, Any]) -> list[str]:
    return [identifier for identifier, value in sections.items() if _can_append_section_text(value)]


def editable_mapping_sections(proposal: SolutionProposal) -> list[str]:
    return appendable_sections(proposal.sections())


def _mapping_issue_check(issues: list[dict], plans: list[dict], sections: dict) -> dict:
    return {
        "check_id": "/".join(item["issue_id"] for item in issues), "kind": "issues", "issues": issues,
        "plans": plans, "sections": {plan["section_id"]: sections[plan["section_id"]] for plan in plans},
    }


def _split_decision(check: dict) -> list[list[dict]]:
    decision = check["decision"]
    if "decision_context" in check or len(decision) < DECISION_SPLIT_MIN_CHARACTERS:
        return []
    clauses = [part for part in re.split(r"(?<=[；;。！？])", decision) if part.strip()]
    if len(clauses) < 2:
        return []
    count = min(DECISION_MAX_PARTS, len(clauses))
    parts = []
    for index in range(count):
        start = index * len(clauses) // count
        end = (index + 1) * len(clauses) // count
        parts.append([check | {"check_id": f"{check['check_id']}#{index + 1}",
                               "decision": "".join(clauses[start:end]), "decision_context": decision}])
    return parts


def _mapping_batch_subset(payload: dict, checks: list[dict]) -> dict:
    subset = payload | {"checks": checks}
    context = subset.pop("source_context", None)
    if not isinstance(context, dict):
        return subset
    sources = [check for check in checks if check["kind"] == "source" and "source_id" in check]
    if sources:
        fact_ids = {key for check in sources for key in [check["source_id"], *check["related_source_ids"]]}
        decision_ids = {key for check in sources for key in check["related_decision_ids"]}
        subset["source_context"] = {
            "facts": {key: fact for key, fact in context["facts"].items() if key in fact_ids},
            "decisions": {key: text for key, text in context["decisions"].items() if key in decision_ids},
        }
    return subset


def mapping_batch_feedback(payload: dict, errors: list[str]) -> list[str]:
    # Some saved reviews placed a pass conclusion in the errors array.
    feedback = []
    for error in errors:
        passed = re.fullmatch(
            r"(?P<summary>[^。！？；;]*已(?:完整)?覆盖[^。！？；;]*)[，,]\s*(?:未见|未发现)"
            r"(?:遗漏|缺漏)(?:或与[^。！？；;]+冲突|或冲突)?[。！!]?", error.strip()
        )
        if passed and not re.search(r"缺少|缺乏|缺失|但|仍需|不足|未覆盖|尚未|不一致|不符|无法|建议",
                                    passed["summary"]):
            continue
        feedback.append(error)
    checks = payload["checks"]
    if len(checks) != 1 or checks[0]["kind"] not in {"decision", "source"}:
        return feedback
    check, = checks
    identifier = check.get("source_id") or check["decision_id"]
    sections = {link["section_id"] for link in check["links"]}
    # A section-only finding in a single-source batch belongs to that source.
    attributed = []
    for error in feedback:
        chapter = re.match(r"\s*([A-Z][A-Z0-9_-]*\.[a-z_]+)\b", error)
        attributed.append(f"{identifier}：{error}" if chapter and chapter[1] in sections else error)
    return attributed


def mapping_finding_errors(payload: dict, assessment: MappingEvidenceAssessment,
                           catalog: dict[str, ReviewEvidence]) -> list[str]:
    checks = {check["check_id"]: check for check in payload["checks"] if check["kind"] != "issues"}
    issue_ids = {issue["issue_id"] for check in payload["checks"] for issue in check.get("issues", [])}
    if unknown := {finding.check_id for finding in assessment.findings} - checks.keys() - issue_ids:
        raise ValueError("findings 须使用本批复核编号 " + "、".join(sorted(unknown)))
    for finding in assessment.findings:
        if finding.kind not in {"missing_link", "irrelevant_evidence"}:
            continue
        check = checks.get(finding.check_id)
        if check is None or not finding.evidence_ids:
            raise ValueError("引用整改须注明当前来源和实际 evidence_ids")
        cited = {key for link in check["links"] for key in link.get("evidence_ids", [])}
        if finding.kind == "irrelevant_evidence":
            if set(finding.evidence_ids) - cited:
                raise ValueError("无关引用须来自本项 links 中已经关联的证据")
        else:
            cited_quotes = {(catalog[key].section_id, catalog[key].quote) for key in cited}
            if any(key not in catalog or catalog[key].section_id not in payload["section_evidence"]
                   or not catalog[key].section_id.startswith(check["option_id"] + ".")
                   or (catalog[key].section_id, catalog[key].quote) in cited_quotes for key in finding.evidence_ids):
                raise ValueError("补引证据须来自本方案可见正文且尚未关联到本项")
    errors = [f"{finding.check_id}：{finding.detail}" for finding in assessment.findings]
    if len(mapping_batch_feedback(payload, errors)) != len(errors):
        raise ValueError("findings 只填写需要整改的问题，通过时返回空数组")
    return errors


def split_mapping_batch(payload: dict, *, split_decisions: bool = False) -> dict[str, dict]:
    checks = payload["checks"]
    if len(checks) > 1:
        middle = len(checks) // 2
        parts = [checks[:middle], checks[middle:]]
    else:
        check, = checks
        if split_decisions and check["kind"] == "decision":
            parts = _split_decision(check)
        elif check["kind"] == "issues" and len(check["issues"]) > 1:
            issues = check["issues"]
            middle = len(issues) // 2
            parts = [
                [_mapping_issue_check(issues[:middle], check["plans"][:middle], check["sections"])],
                [_mapping_issue_check(issues[middle:], check["plans"][middle:], check["sections"])],
            ]
        else:
            return {}
    return {"、".join(check["check_id"] for check in part): _mapping_batch_subset(payload, part) for part in parts}


def mapping_batches(requests: dict[str, dict], splits: set[str], *, split_decisions: bool = False) -> dict[str, dict]:
    batches = {}
    for identifier, payload in requests.items():
        children = split_mapping_batch(payload, split_decisions=split_decisions) if identifier in splits else {}
        if children:
            batches.update(mapping_batches(children, splits, split_decisions=split_decisions))
        else:
            batches[identifier] = payload
    return batches


def _include_source_context(payload: dict, facts: dict[str, tuple[IdeaField, IdeaFact]], decisions: dict[str, str],
                            locations: dict[tuple[str, str], set[str]], *, same_field_only: bool) -> dict:
    checks = []
    included_sources = set()
    included_decisions = set()
    for check in payload["checks"]:
        if check["kind"] == "source":
            check = check.copy()
            source_id = check.pop("decision_id")
            check.pop("decision")
            option_id = check["option_id"]
            sections = locations[source_id, option_id]
            field, source = facts[source_id]
            cited_text = "\n".join(quote for link in check["links"] for quote in link.get("source_quotes", []))
            related_sources = [key for key, (other_field, fact) in facts.items()
                               if key != source_id and other_field == field
                               and (sections & locations.get((key, option_id), set())
                                    or source.value in fact.quote or fact.value in source.quote)]
            support_sections = sections.copy()
            if not same_field_only:
                related_sources.extend(key for key, (other_field, fact) in facts.items()
                                       if key != source_id and other_field != field
                                       and (source.quote == fact.quote
                                            or sections & locations.get((key, option_id), set())
                                            or (len(fact.value) >= 4 and fact.value in cited_text)))
                shared_quotes = {facts[key][1].quote for key in related_sources}
                related = set(related_sources)
                related_sources = [key for key, (_, fact) in facts.items()
                                   if key != source_id and (key in related or fact.quote in shared_quotes)]
                for key in related_sources:
                    support_sections.update(locations.get((key, option_id), set()))
            related_decisions = [key for key in decisions if support_sections & locations.get((key, option_id), set())]
            check.update(source_id=source_id, related_source_ids=related_sources, related_decision_ids=related_decisions)
            included_sources.add(source_id)
            included_sources.update(related_sources)
            included_decisions.update(related_decisions)
        checks.append(check)
    if not included_sources:
        return payload
    return payload | {"checks": checks, "source_context": {
        "facts": {key: facts[key][1].model_dump(mode="json") for key in sorted(included_sources)},
        "decisions": {key: decisions[key] for key in sorted(included_decisions)},
    }}


def mapping_validation_requests(proposal: SolutionProposal, meeting: MeetingRecord, *,
                                required_issue_ids: set[str] | None = None,
                                source_facts: dict[str, tuple[IdeaField, IdeaFact]] | None = None,
                                include_source_context: bool = True, same_field_only: bool = False) -> dict[str, dict]:
    """Build review requests around the claims and the actual text they refer to."""
    sections = proposal.sections(mode="json")
    originals = section_quote_sets(sections)
    grouped = defaultdict(list)
    claims = [(link.decision_id, link.section_id, link.implementation) for link in proposal.decision_links]
    claims.extend((link.source_id, link.section_id, link.implementation) for link in proposal.source_links)
    for claim_id, section_id, implementation in claims:
        section = sections[section_id]
        parts = original_quote_items(implementation, originals[section_id])
        record: dict[str, Any] = {"section_id": section_id}
        if parts:
            record["source_quotes"] = parts
        if not record.get("source_quotes") or source_facts is not None:
            record.update(implementation=implementation, section_text=section)
        grouped[claim_id, section_id.split(".", 1)[0]].append(record)

    decisions = {item.decision_id: item.decision for item in meeting.active_decisions}
    facts = source_facts or {}
    checks = [
        {"check_id": f"{key}/{option_id}", "kind": "decision" if key in decisions else "source",
         "decision_id": key, "decision": decisions[key] if key in decisions else facts[key][1].value,
         "option_id": option_id,
         "is_recommended": option_id == proposal.recommended_option_id, "links": mappings}
        for (key, option_id), mappings in sorted(grouped.items())
    ]
    examples = planning_meeting(meeting)["open_issues"]
    if required_issue_ids:
        sampled = {entry["issue_id"] for entry in examples}
        examples.extend(issue_input(item) for item in meeting.open_issues
                        if item.issue_id in required_issue_ids - sampled)
    plans = {item.issue_id: item for item in proposal.issue_plans}
    for start in range(0, len(examples), MAPPING_BATCH_SIZE):
        issues = examples[start:start + MAPPING_BATCH_SIZE]
        selected = [plans[item["issue_id"]].model_dump(mode="json") for item in issues]
        checks.append(_mapping_issue_check(issues, selected, sections))

    metadata = {"proposal_id": proposal.proposal_id, "version": proposal.version,
                "recommended_option_id": proposal.recommended_option_id}
    requests = {}
    locations = {key: {entry["section_id"] for entry in links} for key, links in grouped.items()}

    def add(batch: list[dict]) -> None:
        identifier = "、".join(item["check_id"] for item in batch)
        payload = {"proposal": metadata, "checks": batch}
        requests[identifier] = (_include_source_context(payload, facts, decisions, locations, same_field_only=same_field_only)
                                if include_source_context else payload)

    batch = []
    size = 0
    for check in checks:
        characters = len(json.dumps(check, ensure_ascii=False, separators=(",", ":")))
        if batch and (len(batch) == MAPPING_BATCH_SIZE or size + characters > MAPPING_BATCH_CHARACTERS):
            add(batch)
            batch, size = [], 0
        batch.append(check)
        size += characters
    if batch:
        add(batch)
    return requests


def run_mapping_requests(state: FlowState, proposal: SolutionProposal, required_issue_ids: set[str], *,
                         include_source_context: bool = True, same_field_only: bool = False) -> dict:
    lightweight = Settings.for_run(state.configuration).workflow.mode == "lightweight"
    return mapping_validation_requests(proposal, state.meeting, required_issue_ids=required_issue_ids,
                                       source_facts=effective_facts(state) if lightweight else None,
                                       include_source_context=include_source_context, same_field_only=same_field_only)


def compact_mapping_request(payload: dict, indexed: dict, evidence_ids: dict[tuple[str, str], str]) -> dict:
    """Send each cited section once, while keeping the canonical material for checkpoint matching."""
    sections = dict.fromkeys(link["section_id"] for check in payload["checks"]
                             for link in check.get("links", []) if "source_quotes" in link)
    checks = []
    source_context = payload.get("source_context", {})
    facts = source_context.get("facts", {})
    for check in payload["checks"]:
        if "links" in check:
            links = []
            for link in check["links"]:
                section = link["section_id"]
                references = [(section, quote) for quote in link.get("source_quotes", [])]
                if references and all(reference in evidence_ids for reference in references):
                    links.append({"section_id": section, "evidence_ids": [evidence_ids[reference] for reference in references]})
                else:
                    links.append(link)
            check = check | {"links": links}
        if "source_id" in check:
            check = check | {"requirement": facts[check["source_id"]]["value"]}
        checks.append(check)
    request = payload | {"checks": checks, "section_evidence": {key: indexed[key] for key in sections}}
    if facts:
        # A verbatim extracted item can share its original sentence with other requirements.
        request["source_context"] = source_context | {
            "facts": {key: {"value": fact["value"]} if fact["value"] in fact["quote"] else fact
                      for key, fact in facts.items()}
        }
    return request


def mapping_repair_links(links: Iterable[DecisionLink | SourceLink],
                         sections: dict[str, dict[str, str]]) -> list[dict]:
    by_quote = {key: {quote: identifier for identifier, quote in section.items()} for key, section in sections.items()}
    rows = []
    for link in links:
        identifiers = by_quote.get(link.section_id, {})
        quotes = original_quote_items(link.implementation, set(identifiers))
        row = link.model_dump()
        if quotes:
            row.pop("implementation")
            row["evidence_ids"] = [identifiers[quote] for quote in quotes]
        rows.append(row)
    return rows


def _mapping_quotes(proposal: SolutionProposal) -> dict[tuple[str, str], frozenset[str]]:
    quotes = section_quote_sets(proposal.sections())
    links: list[tuple[str, DecisionLink | SourceLink]] = [
        (link.decision_id, link) for link in proposal.decision_links
    ]
    links.extend((link.source_id, link) for link in proposal.source_links)
    return {(key, link.section_id): frozenset(
        original_quote_items(link.implementation, quotes.get(link.section_id, set())) or [link.implementation]
    ) for key, link in links}


def _mapping_repair_selections(repair: MappingRepair | MappingRepairById, decisions: set[str],
                               sources: set[str]) -> dict[str, MappingRepairSelection]:
    if isinstance(repair, MappingRepairById):
        if extra := repair.repairs.keys() - decisions - sources:
            raise ValueError("repairs 包含本次无需修复的编号 " + "、".join(sorted(extra)))
        return repair.repairs.copy()

    selections = defaultdict(MappingRepairSelection)
    for item in repair.evidence:
        if item.decision_id not in decisions:
            raise ValueError(f"评审反馈未涉及决策 {item.decision_id}")
        selections[item.decision_id].evidence_ids.extend(item.evidence_ids)
    for item in repair.additions:
        if item.decision_id not in decisions:
            raise ValueError(f"评审反馈未涉及决策 {item.decision_id}")
        selections[item.decision_id].additions.append(item)
    for source_id, identifiers in repair.source_evidence.items():
        if source_id not in sources:
            raise ValueError(f"评审反馈未涉及用户原文 {source_id}")
        selections[source_id].evidence_ids.extend(identifiers)
    for item in repair.source_additions:
        if item.source_id not in sources:
            raise ValueError(f"评审反馈未涉及用户原文 {item.source_id}")
        selections[item.source_id].additions.append(item)
    return selections


def _append_section_text(original: Any, entries: list[str]) -> str | list[str]:
    if not _can_append_section_text(original):
        raise ValueError("仅可向正文段落或正文列表追加文本")
    if isinstance(original, str):
        paragraphs = set(original.split("\n"))
        return "\n".join([original, *(entry for entry in dict.fromkeys(entries)
                                      if entry != original and entry not in paragraphs)])
    return [*original, *(entry for entry in dict.fromkeys(entries) if entry not in original)]


def repair_mapping(state: FlowState, proposal: SolutionProposal, repair: MappingRepair | MappingRepairById,
                   affected: list[str], *, replacement_sections: set[str] | None = None) -> SolutionProposal:
    decisions = {item.decision_id for item in state.meeting.active_decisions}.intersection(affected)
    issues = {item.issue_id for item in state.meeting.open_issues}.intersection(affected)
    lightweight = Settings.for_run(state.configuration).workflow.mode == "lightweight"
    sources = set(effective_facts(state)).intersection(affected) if lightweight else set()
    if not affected or set(affected) != decisions | issues | sources:
        raise ValueError("局部修复须使用本流程已有的决策、用户原文或未决事项编号")
    if missing := issues - repair.issue_plans.keys():
        raise ValueError("issue_plans 缺少待修未决事项 " + "、".join(sorted(missing)))
    if extra := repair.issue_plans.keys() - issues:
        raise ValueError("issue_plans 包含本次无需修复的未决事项 " + "、".join(sorted(extra)))

    sections = proposal.sections()
    editable = set(editable_mapping_sections(proposal))
    catalog = review_material(proposal)[1] if decisions or sources else {}
    selections = _mapping_repair_selections(repair, decisions, sources)
    if isinstance(repair, MappingRepairById):
        sections_by_id = defaultdict(dict)
        for identifier, item in catalog.items():
            sections_by_id[item.section_id][identifier] = item.quote
        existing = defaultdict(list)
        for field, keys, rows in (("decision_id", decisions, proposal.decision_links),
                                  ("source_id", sources, proposal.source_links)):
            for row in mapping_repair_links([row for row in rows if getattr(row, field) in keys], sections_by_id):
                existing[row[field]].extend(row.get("evidence_ids", []))
        for claim_id in sorted(decisions | sources):
            selection = selections.get(claim_id, MappingRepairSelection())
            removed = set(selection.remove_evidence_ids)
            if removed - set(existing[claim_id]) or removed.intersection(selection.evidence_ids):
                raise ValueError(f"{claim_id} 只能移除本项已有且未同时补引的证据")
            current = [key for key in existing[claim_id] if key not in removed]
            selections[claim_id] = selection.model_copy(update={"evidence_ids": [*current, *selection.evidence_ids]})
    original_proposal = proposal
    edited_sections = set()
    if isinstance(repair, MappingRepairById) and repair.replacements:
        edited = apply_solution_patch(state, proposal, SolutionTextPatch(
            replacements=repair.replacements, explanation="修正映射反馈指出的正文冲突",
        ), replacement_sections or set(), {})
        assert edited is not None
        edited_sections = {section for section, content in edited.sections().items() if content != sections[section]}
        sections = edited.sections()
        proposal = edited.model_copy(update={"version": proposal.version, "proposal_id": proposal.proposal_id})
        catalog = review_material(proposal)[1]
    links = defaultdict(list)
    additions = defaultdict(list)
    for claim_id, selection in selections.items():
        for identifier in selection.evidence_ids:
            evidence = catalog.get(identifier)
            if evidence is None or evidence.section_id not in sections:
                raise ValueError(f"{claim_id} 须引用 sections 中已有的方案正文证据编号")
            links[claim_id, evidence.section_id].append(evidence.quote)
        for addition in selection.additions:
            if addition.section_id not in editable:
                raise ValueError(f"{claim_id} 的补充内容须使用 editable_sections 中的章节")
            additions[addition.section_id].append(addition.text)
            links[claim_id, addition.section_id].append(addition.text)
    if missing := (decisions | sources) - {key for key, _ in links}:
        raise ValueError("缺少待修决策或用户原文的真实出处 " + "、".join(sorted(missing)))

    changes = defaultdict(dict)
    expanded_text = {}
    for section_id, entries in additions.items():
        option_id, field = section_id.split(".", 1)
        original_text = sections[section_id]
        updated_text = _append_section_text(original_text, entries)
        if updated_text != original_text:
            edited_sections.add(section_id)
        changes[option_id][field] = updated_text
        if isinstance(updated_text, str):
            expanded_text[section_id] = updated_text
    options = [option.model_copy(update=changes.get(option.option_id, {})) for option in proposal.options]

    def refresh_quote(link: DecisionLink | SourceLink) -> DecisionLink | SourceLink:
        section = link.section_id
        if section in expanded_text and original_quote_items(link.implementation, {sections[section]}):
            return link.model_copy(update={"implementation": expanded_text[section]})
        return link

    decision_links = [refresh_quote(link) for link in proposal.decision_links if link.decision_id not in decisions]
    source_links = [refresh_quote(link) for link in proposal.source_links if link.source_id not in sources]
    for (claim_id, section), quotes in links.items():
        implementation = expanded_text.get(section) or "\n".join(dict.fromkeys(quotes))
        if claim_id in decisions:
            decision_links.append(DecisionLink(decision_id=claim_id, section_id=section, implementation=implementation))
        else:
            source_links.append(SourceLink(source_id=claim_id, section_id=section, implementation=implementation))
    issue_plans = []
    recommended = recommended_sections(proposal)
    option_prefix = proposal.recommended_option_id + "."
    for plan in proposal.issue_plans:
        details = repair.issue_plans.get(plan.issue_id)
        if details is None:
            issue_plans.append(plan)
            continue
        section_id = option_prefix + details.section.removeprefix(option_prefix)
        if section_id not in recommended:
            raise ValueError(f"{plan.issue_id} 只能关联推荐方案已有的章节")
        updated_plan = plan.model_copy(update={"section_id": section_id, **details.model_dump(exclude={"section"})})
        if updated_plan == plan:
            raise ValueError(f"{plan.issue_id} 的处理建议仍与待修版本相同")
        issue_plans.append(updated_plan)

    subject = "和".join(name for ids, name in ((decisions, "决策映射"), (sources, "用户原文映射"),
                                              (issues, "未决事项建议")) if ids)
    version = proposal.version + 1
    revised_sections = edited_sections | {
        plan.section_id for plan in issue_plans if plan.issue_id in issues
    }
    if not lightweight:
        revised_sections.update(section for _, section in links)
    updated = proposal.model_copy(update={
        "options": options, "decision_links": decision_links, "source_links": source_links, "issue_plans": issue_plans,
        "version": version,
        "proposal_id": f"SP-{version:03}", "revision_reason": f"局部修复 {proposal.proposal_id} 的{subject}",
        "validation_errors": [],
    })
    if errors := check_run_solution(state, updated):
        raise ValueError("。".join(errors))
    if lightweight:
        before, after = _mapping_quotes(original_proposal), _mapping_quotes(updated)
        revised_sections.update(key[1] for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        if not revised_sections:
            raise ValueError("请修正反馈涉及的正文或引用，当前方案与待修版本相同")
    updated.revised_sections = sorted(revised_sections)
    return updated


# Scope, functionality and acceptance can depend on one another. Design chapters
# also depend on their actual dependency, implementation and technology sections.
SECTION_DEPENDENTS = {
    "goals": ("scope_in", "scope_out", "acceptance"),
    "scope_in": ("scope_out", "core_functions", "process", "acceptance"),
    "scope_out": ("scope_in", "core_functions", "acceptance"),
    "core_functions": ("process", "acceptance"),
    "architecture": ("technology", "implementation", "dependencies", "risks"),
    "technology": ("architecture", "implementation", "dependencies"),
    "dependencies": ("architecture", "implementation", "risks"),
    "acceptance": ("scope_in", "core_functions", "process"),
}


def proposal_sections(proposal: SolutionProposal) -> dict:
    return proposal.sections(mode="json") | {key: getattr(proposal, key) for key in DOCUMENT_REVIEW_SECTIONS}


def related_sections(proposal: SolutionProposal, targets: set[str], sources: set[str]) -> set[str]:
    links = [(link.decision_id, link.section_id) for link in proposal.decision_links]
    links.extend((link.source_id, link.section_id) for link in proposal.source_links)
    related = sources | {key for key, section in links if section in targets}
    linked = {section for key, section in links if key in related}
    result = targets | linked
    for section in tuple(result):
        option, _, field = section.partition(".")
        result.update(f"{option}.{chapter}" for chapter in SECTION_DEPENDENTS.get(field, ()))
    return result & proposal_sections(proposal).keys()


def mapping_rows_from_evidence(selections: dict[str, list[str]], catalog: dict[str, ReviewEvidence],
                               key_name: str, active_ids: set[str]) -> list[dict[str, str]]:
    grouped = defaultdict(list)
    for key, identifiers in selections.items():
        if key not in active_ids:
            raise ValueError(f"未知映射来源 {key}")
        for identifier in identifiers:
            evidence = catalog.get(identifier)
            if evidence is None:
                raise ValueError(f"{key} 须使用 section_evidence 中的证据编号，收到 {identifier}")
            grouped[key, evidence.section_id].append(evidence.quote)
    return [{key_name: key, "section_id": section, "implementation": "\n".join(dict.fromkeys(quotes))}
            for (key, section), quotes in grouped.items()]


def _merge_mapping_rows(rows: list[dict[str, str]], key_name: str,
                        originals: dict[str, set[str]]) -> list[dict[str, str]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[key_name], row["section_id"]].append(row["implementation"])
    result = []
    for (key, section), implementations in grouped.items():
        implementation = implementations[0]
        if len(implementations) > 1:
            quotes = []
            for text in implementations:
                quotes.extend(original_quote_items(text, originals[section]) or [text])
            implementation = "\n".join(dict.fromkeys(quotes))
        result.append({key_name: key, "section_id": section, "implementation": implementation})
    return result


def _rewrite_section_text(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [_rewrite_section_text(entry, replacements) for entry in value]
    if isinstance(value, dict):
        if len(value) == 1:
            (identifier, entry), = value.items()
            # The index wraps each complete text item in its own evidence ID.
            if isinstance(entry, str) and isinstance(identifier, str) and re.fullmatch(r"E[0-9]{3,}", identifier):
                return replacements.get(identifier, entry)
        return {key: _rewrite_section_text(entry, replacements) for key, entry in value.items()}
    return value


def _validated_section_body(section: str, content: Any) -> Any:
    if section in DOCUMENT_REVIEW_SECTIONS:
        field = SolutionProposal.model_fields[section]
    else:
        field = SolutionOptionDetails.model_fields[section.split(".", 1)[1]]
    adapter = TypeAdapter(field.rebuild_annotation())
    try:
        validated = adapter.validate_python(_rewrite_section_text(content, {}), strict=True)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        location = "".join(f".{part}" for part in issue["loc"])
        expected = {"string_type": "应为字符串", "list_type": "应为数组", "model_type": "应为对象"}
        detail = expected.get(issue["type"], "须符合章节正文结构")
        raise ValueError(f"sections 中 {section}{location} {detail}。请参照 data.sections 中对应章节的正文结构") from error
    return adapter.dump_python(validated, mode="json")


class SolutionPatchEvidenceError(ValueError):
    def __init__(self, candidate: SolutionProposal, errors: list[str],
                 decision_links: list[DecisionLink], source_links: list[SourceLink]):
        super().__init__("。".join(errors))
        self.candidate = candidate
        self.decision_links = decision_links
        self.source_links = source_links


def finalize_solution_patch(previous: SolutionProposal, candidate: SolutionProposal,
                            remediation: dict[str, set[str]], explanation: str, *, text_only: bool = False) -> None:
    original = proposal_sections(previous)
    edited = {key for key, value in proposal_sections(candidate).items() if value != original[key]}

    def link_counts(links, key_name):
        return Counter((getattr(row, key_name), row.section_id, row.implementation) for row in links)

    for key_name, old_links, new_links in (
        ("decision_id", previous.decision_links, candidate.decision_links),
        ("source_id", previous.source_links, candidate.source_links),
    ):
        before, after = link_counts(old_links, key_name), link_counts(new_links, key_name)
        edited.update(section for _, section, _ in (before - after).keys() | (after - before).keys())

    if not edited:
        raise ValueError("局部整改须落实至少一处章节或映射变更")
    responses = {response.review_id: response for response in candidate.review_responses}
    for review_id, sections in remediation.items():
        affected = sections if text_only else related_sections(previous, sections, set())
        actual_changes = sorted(affected & edited)
        if not actual_changes:
            raise ValueError(f"整改 {review_id} 须修改关联章节或其映射")
        responses[review_id] = ReviewResponse(review_id=review_id, section_ids=actual_changes, change=explanation)
    candidate.review_responses = list(responses.values())
    candidate.revised_sections = sorted(related_sections(candidate, edited, set())
                                        | {section for sections in remediation.values() for section in sections})


def apply_solution_patch(state: FlowState, proposal: SolutionProposal, patch: SolutionTextPatch,
                         allowed: set[str], remediation: dict[str, set[str]], *,
                         accept_indexed_sections: bool = False) -> SolutionProposal | None:
    text_only = not isinstance(patch, SolutionPatch)
    if text_only:
        patch = SolutionPatch(**patch.model_dump())
    if patch.full_revision_reason:
        if patch.sections or patch.additions or patch.replacements or any(value is not None for value in (
            patch.decision_links, patch.source_links, patch.decision_evidence, patch.source_evidence,
        )):
            raise ValueError("申请整版重建时须单独给出无法局部维持一致性的原因")
        return None
    original = proposal_sections(proposal)
    allowed = allowed & original.keys()
    if set(patch.sections) - allowed:
        raise ValueError("sections 只能包含允许整改的实际章节编号")
    if text_only:
        material, evidence = review_material(proposal)
        indexed = material["sections"]
    else:
        indexed, evidence = index_section_evidence(original)
    replacement_sections = set()
    for identifier in patch.replacements:
        item = evidence.get(identifier)
        if item is None or item.section_id not in allowed:
            detail = f"replacements 须使用整改范围内的正文证据编号，收到 {identifier}"
            if identifier in allowed:
                identifiers = [key for key, entry in evidence.items() if entry.section_id == identifier]
                if identifiers:
                    detail += f"。{identifier} 的正文证据编号为 {', '.join(identifiers)}"
                if not text_only:
                    detail += f"。整章替换时在 sections 中使用 {identifier}，值为完整章节正文"
            raise ValueError(detail)
        replacement_sections.add(item.section_id)
    additions = defaultdict(list)
    appendable = allowed.intersection(appendable_sections(original))
    for addition in patch.additions:
        if addition.section_id not in allowed:
            raise ValueError(f"additions 只能补充整改范围内的章节，收到 {addition.section_id}")
        if addition.section_id not in appendable:
            detail = f"additions 的目标 {addition.section_id} 是结构化章节。已有正文可使用 replacements 修改"
            if not text_only:
                detail += "。新增结构化条目请通过 sections 提交完整章节"
            if appendable:
                detail += "。本轮可追加文本的章节为 " + ", ".join(sorted(appendable))
            raise ValueError(detail)
        additions[addition.section_id].append(addition.text)
    if overlap := patch.sections.keys() & (replacement_sections | additions.keys()):
        raise ValueError("同一章节只能提交整章内容或正文编辑中的一种。冲突章节 " + ", ".join(sorted(overlap)))

    whole_sections = ({key: _validated_section_body(key, content) for key, content in patch.sections.items()}
                      if accept_indexed_sections else patch.sections)
    updates = whole_sections | {section: _rewrite_section_text(indexed[section], patch.replacements)
                                for section in sorted(replacement_sections)}
    for section, entries in additions.items():
        updates[section] = _append_section_text(updates.get(section, original[section]), entries)

    revised = proposal.model_dump(mode="json")
    for section, content in updates.items():
        if section in DOCUMENT_REVIEW_SECTIONS:
            revised[section] = content
        else:
            option_id, field = section.split(".", 1)
            next(item for item in revised["options"] if item["option_id"] == option_id)[field] = content

    sections = proposal.sections(mode="json")
    revised_quotes = section_quote_sets({key: updates.get(key, value) for key, value in sections.items()})
    catalog = {}
    prior_quotes = defaultdict(set)
    quote_changes = defaultdict(list)
    for identifier, item in evidence.items():
        section = item.section_id
        if section not in sections or section not in allowed:
            continue
        prior_quotes[section].add(item.quote)
        quote = patch.replacements.get(identifier, item.quote)
        if isinstance(original[section], str) and section not in patch.sections:
            quote = updates.get(section, quote)
        if quote != item.quote:
            quote_changes[section, item.quote].append(quote)
            item = item.model_copy(update={"quote": quote})
        catalog[identifier] = item

    def refresh_quote(row: dict[str, str]) -> dict[str, str]:
        section, text = row["section_id"], row["implementation"]
        if section not in prior_quotes or not quote_changes or original_quote_items(text, revised_quotes[section]):
            return row
        parts = original_quote_items(text, prior_quotes[section])
        if not parts:
            return row
        quotes = []
        for quote in parts:
            updated = quote_changes.get((section, quote)) if quote not in revised_quotes[section] else None
            quotes.extend(updated or [quote])
        return row | {"implementation": "\n".join(dict.fromkeys(quotes))}

    active_decisions = {item.decision_id for item in state.meeting.active_decisions}
    active_sources = set(effective_facts(state))
    supplied_ids = {key for addition in patch.additions for key in addition.source_ids}
    if unknown := supplied_ids - (active_decisions | active_sources):
        raise ValueError("正文补充引用了未知映射来源 " + "、".join(sorted(unknown)))
    if any(addition.source_ids and addition.section_id not in sections for addition in patch.additions):
        raise ValueError("正文补充的来源映射只能指向方案正文的实际章节")

    for field, key_name, links, selections, active in (
        ("decision_links", "decision_id", patch.decision_links, patch.decision_evidence,
         active_decisions),
        ("source_links", "source_id", patch.source_links, patch.source_evidence, active_sources),
    ):
        kept = [refresh_quote(row) for row in revised[field]
                if row[key_name] in active and row["section_id"] in sections]
        replacements = [link.model_dump(mode="json") for link in links or []]
        if any(row["section_id"] not in allowed or row["section_id"] not in sections for row in replacements):
            raise ValueError(f"{field} 只能重建本次整改范围内的正文映射")
        if selections is not None:
            replacements.extend(mapping_rows_from_evidence(selections, catalog, key_name, active))
            replaced_ids = {row[key_name] for row in replacements}
            kept = [row for row in kept if row["section_id"] not in allowed or row[key_name] not in replaced_ids]
        elif links is not None:
            kept = [row for row in kept if row["section_id"] not in allowed]
        supplemental = []
        for addition in patch.additions:
            updated = updates[addition.section_id]
            quote = updated if isinstance(updated, str) else addition.text
            supplemental.extend({key_name: key, "section_id": addition.section_id, "implementation": quote}
                                for key in addition.source_ids if key in active)
        revised[field] = _merge_mapping_rows([*kept, *replacements, *supplemental], key_name, revised_quotes)

    number = proposal.version + 1
    candidate = SolutionProposal.model_validate(revised | {
        "version": number, "proposal_id": f"SP-{number:03}", "validation_errors": [],
        "revision_reason": f"局部整改 {proposal.proposal_id} · {patch.explanation}",
    })
    finalize_solution_patch(proposal, candidate, remediation, patch.explanation, text_only=text_only)
    if errors := check_run_solution(state, candidate):
        missing_decisions, missing_sources = links_without_original_quotes(candidate)
        if (errors == solution_quote_errors(missing_decisions, missing_sources)
                and all(link.section_id in allowed for link in (*missing_decisions, *missing_sources))):
            raise SolutionPatchEvidenceError(candidate, errors, missing_decisions, missing_sources)
        raise ValueError("。".join(errors))
    return candidate


def issue_batches(issues: list[OpenIssue]) -> Iterator[list[OpenIssue]]:
    batch = []
    characters = 0
    for issue in issues:
        if batch and (len(batch) == BATCH_SIZE or characters + len(issue.summary) > BATCH_CHARACTERS):
            yield batch
            batch, characters = [], 0
        batch.append(issue)
        characters += len(issue.summary)
    if batch:
        yield batch


def check_issue_batch(response: IssuePlanBatch, issues: list[OpenIssue], option_id: str) -> None:
    missing = [item.issue_id for item in issues if item.issue_id not in response.plans]
    if missing:
        raise ValueError(f"plans 缺少本批次的未决编号 {', '.join(missing)}")
    for item in issues:
        details = response.plans[item.issue_id]
        section = details.section.removeprefix(option_id + ".")
        if section not in SOLUTION_SECTIONS:
            raise ValueError(f"{item.issue_id} 的 section 须从 data.available_sections 选取")
        details.section = section
