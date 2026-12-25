import json
import re
from collections import defaultdict
from dataclasses import dataclass

from .idea import brief_context, effective_facts
from .planning import planning_meeting
from .schemas import (
    Background, FlowState, Interaction, OpenIssue, Overview, RequirementPlan, RequirementPlanBatch, RequirementsPlan,
    RequirementsSpec, SpecDesign, SpecPoints, SpecScope, TechnicalDesign,
)
from .traceability import trace_sections


BODY_CHAPTERS = {
    "scope": ("goals", "scope_in", "scope_out", "core_functions", "acceptance", "dependencies", "cost_estimate", "risks"),
    "design": ("scope_in", "scope_out", "core_functions", "architecture", "process", "technology", "implementation",
               "dependencies", "acceptance"),
}

SPEC_BODY_PARTS = {
    "overview": (Overview, "产品概述", ("goals", "scope_in", "scope_out")),
    "background": (Background, "需求背景", ("goals", "acceptance")),
    "constraints": (SpecPoints, "约束", ("scope_out", "core_functions", "technology", "dependencies")),
    "assumptions": (SpecPoints, "假设", ("dependencies", "cost_estimate", "risks")),
    "interaction": (Interaction, "交互说明", ("scope_in", "core_functions", "process", "acceptance")),
    "technical": (TechnicalDesign, "技术方案", ("architecture", "technology", "implementation", "dependencies")),
}

OUTLINE_BATCH_CHARACTERS = 5000
OUTLINE_BATCH_SOURCES = 6


@dataclass(frozen=True)
class RequirementLink:
    source_id: str
    section_id: str
    quote: str


def requirements_context(state: FlowState) -> tuple[dict, dict]:
    """Supply source text once and use section IDs to connect requirements to it."""
    proposal = state.proposals[-1]
    card = state.scorecards[-1]
    prefix = proposal.recommended_option_id + "."
    sections = {key: value for key, value in proposal.sections(mode="json").items() if key.startswith(prefix)}
    meeting = planning_meeting(state.meeting, examples_per_agenda=1)
    decisions, reviews = trace_sections(state)
    sources = {key: sorted(refs & sections.keys()) for key, refs in (decisions | reviews).items()
               if refs & sections.keys()}
    brief = brief_context(state)
    fields = {key: [fact["value"] for fact in values] for key, values in brief["fields"].items()}
    direct_sources = {key: fact.model_dump(mode="json") for key, (_, fact) in effective_facts(state).items()
                      if key in sources}
    issues = [{
        "issue_id": issue["issue_id"], "summary": issue["summary"], "status": issue["status"],
        "critical": issue["critical"],
    } for issue in meeting["open_issues"]]
    material = {
        "brief": {"fields": fields, "confirmed_constraints": brief["confirmed_constraints"],
                  "assumptions": brief["assumptions"]},
        "direct_sources": direct_sources,
        "meeting": {"agenda": meeting["agenda"], "consensus": [{
            "agenda_id": record.agenda_id, "decision_id": record.decision_id, "decision": record.decision,
            "human_decision_id": record.human_decision_id,
        } for record in state.meeting.active_decisions], "open_issues": issues},
        "proposal": {"proposal_id": proposal.proposal_id, "version": proposal.version,
                     "recommended_option_id": proposal.recommended_option_id},
        "scorecard": {"scorecard_id": card.scorecard_id, "weighted_score": card.weighted_score,
                      "passed": card.passed},
        "human_decisions": [entry.model_dump(mode="json", exclude={"at"}) for entry in state.human_decisions
                            if entry.action in {"decide", "defer", "decide-review", "revise-review", "reject-spec", "reject-solution"}],
        "remediation": [entry.model_dump(mode="json") | {"section_ids": [
            key for key in entry.section_ids if key in sections
        ]} for entry in proposal.review_responses if set(entry.section_ids) & sections.keys()],
        "source_sections": sources,
        "feedback": state.spec_feedback,
    }
    return material, sections


def _primary_requirement_sources(material: dict) -> set[str]:
    return {entry["decision_id"] for entry in material["meeting"]["consensus"]} | set(material["direct_sources"]) | {
        entry["decision_id"] for entry in material["human_decisions"]
        if entry["action"] in {"decide", "defer", "decide-review"}
    }


def check_requirements_plan(plan: RequirementsPlan, material: dict) -> None:
    sources = material["source_sections"]
    decisions = material["meeting"]["consensus"]
    primary = _primary_requirement_sources(material)
    if {item.kind for item in plan.items} != {"FR", "NFR"}:
        raise ValueError("提纲须包含 FR 和 NFR")
    names = {(item.kind, item.name) for item in plan.items}
    if len(names) != len(plan.items):
        raise ValueError("提纲含重复的需求名称")
    covered = set()
    errors = []
    for item in plan.items:
        refs = set(item.source_ids)
        sections = set(item.solution_sections)
        known = refs & sources.keys()
        if unknown := refs - known:
            errors.append(f"{item.name} 引用了无有效映射的来源 " + "、".join(sorted(unknown)))
        if not known & primary:
            errors.append(f"{item.name} 缺少已映射的共识、人工裁决或用户原文")
        if disconnected := sorted(key for key in known if not sections.intersection(sources[key])):
            errors.append(f"{item.name} 的来源 " + "、".join(disconnected) + " 与所选章节不相连")
        if unsupported := sections - {section for key in known for section in sources[key]}:
            errors.append(f"{item.name} 的章节 " + "、".join(sorted(unsupported)) + " 无所选来源支持")
        covered.update(refs)
    missing = [entry["decision_id"] for entry in decisions if entry["decision_id"] not in covered
               and entry["human_decision_id"] not in covered]
    if missing:
        errors.append("提纲遗漏共识 " + "、".join(missing))
    if errors:
        raise ValueError("；".join(errors))


def index_requirement_links(source_sections: dict[str, list[str]],
                            quotes: dict[tuple[str, str], str] | None = None) -> dict[str, RequirementLink]:
    quotes = quotes or {}
    links = [RequirementLink(source, section, quotes.get((source, section), ""))
             for source, sections in source_sections.items() for section in sections]
    return {f"L{index:03}": link for index, link in enumerate(links, 1)}


def requirements_outline_links(state: FlowState, material: dict) -> dict[str, RequirementLink]:
    proposal = state.proposals[-1]
    primary = _primary_requirement_sources(material)
    decisions = material["meeting"]["consensus"]
    represented_human_ids = {entry["human_decision_id"] for entry in decisions if entry["human_decision_id"]}
    quotes = {(link.decision_id, link.section_id): link.implementation for link in proposal.decision_links}
    quotes.update({(link.source_id, link.section_id): link.implementation for link in proposal.source_links})
    sources = [entry["decision_id"] for entry in decisions]
    sources.extend(key for key in material["source_sections"] if key in primary and key not in sources
                   and key not in represented_human_ids)
    return index_requirement_links({source: material["source_sections"].get(source, []) for source in sources}, quotes)


def requirements_outline_batches(links: dict[str, RequirementLink]) -> list[list[str]]:
    grouped = defaultdict(list)
    for key, link in links.items():
        grouped[link.source_id].append(key)
    batches = []
    batch = []
    size = sources = 0
    for keys in grouped.values():
        characters = sum(len(links[key].quote) + 130 for key in keys)
        if batch and (sources == OUTLINE_BATCH_SOURCES or size + characters > OUTLINE_BATCH_CHARACTERS):
            batches.append(batch)
            batch, size, sources = [], 0, 0
        batch.extend(keys)
        size += characters
        sources += 1
    if batch:
        batches.append(batch)
    return batches


def split_requirements_outline(keys: list[str], links: dict[str, RequirementLink]) -> tuple[list[str], list[str]]:
    boundaries = [index for index in range(1, len(keys)) if links[keys[index - 1]].source_id != links[keys[index]].source_id]
    middle = min(boundaries, key=lambda index: abs(len(keys) / 2 - index)) if boundaries else len(keys) // 2
    return keys[:middle], keys[middle:]


def requirements_outline_context(material: dict, sections: dict, links: dict[str, RequirementLink],
                                 batch: str, previous: RequirementsSpec | None) -> dict:
    sources = {link.source_id for link in links.values()}
    decisions = [entry for entry in material["meeting"]["consensus"] if entry["decision_id"] in sources]
    human = [entry for entry in material["human_decisions"] if entry["decision_id"] in sources]
    agenda_ids = {entry["agenda_id"] for entry in decisions} | {entry["target"] for entry in human}
    excerpts = defaultdict(dict)
    complete_sections = set()
    for link in links.values():
        if link.quote:
            excerpts[link.section_id][link.quote] = None
        else:
            complete_sections.add(link.section_id)
    prefix = material["proposal"]["recommended_option_id"] + "."
    visible = {key: sections[key] if key in complete_sections else list(excerpts[key])
               for key in sorted({link.section_id for link in links.values()})}
    request = {
        "batch": batch, "proposal": material["proposal"], "sections": visible,
        "link_options": {key: {"source_id": link.source_id, "section_id": link.section_id}
                         for key, link in links.items()},
        "direct_sources": {key: fact["value"] for key, fact in material["direct_sources"].items() if key in sources},
        "meeting": {"agenda": [item for item in material["meeting"]["agenda"] if item["agenda_id"] in agenda_ids],
                    "consensus": decisions, "open_issues": material["meeting"]["open_issues"]},
        "human_decisions": human, "scope_out": sections[prefix + "scope_out"],
        "confirmed_constraints": material["brief"]["confirmed_constraints"],
        "remediation": [item for item in material["remediation"] if set(item["section_ids"]) & visible.keys()],
    }
    if previous and material["feedback"]:
        request["feedback"] = material["feedback"]
        request["previous_requirements"] = [
            {"requirement_id": entry.requirement_id, "kind": entry.details.kind, "name": entry.details.name,
             "intent": entry.details.description}
            for entry in previous.requirements if sources.intersection(entry.details.source_ids)
        ]
    return request


def resolve_requirement_links(link_ids: list[str], links: dict[str, RequirementLink], name: str) -> dict[str, list[str]]:
    if unknown := set(link_ids) - links.keys():
        raise ValueError(f"{name} 须使用本批 link_options 中的编号，收到 " + "、".join(sorted(unknown)))
    selected = [links[key] for key in link_ids]
    return {"source_ids": list(dict.fromkeys(link.source_id for link in selected)),
            "solution_sections": list(dict.fromkeys(link.section_id for link in selected))}


def resolve_requirements_outline(draft: RequirementPlanBatch, links: dict[str, RequirementLink],
                                 request: dict) -> list[RequirementPlan]:
    items = []
    covered = set()
    for item in draft.items:
        references = resolve_requirement_links(item.link_ids, links, item.name)
        items.append(RequirementPlan(kind=item.kind, name=item.name, intent=item.intent, **references))
        covered.update(references["source_ids"])
    if missing := {entry["decision_id"] for entry in request["meeting"]["consensus"]} - covered:
        raise ValueError("本批提纲遗漏共识 " + "、".join(sorted(missing)))
    if kind := request.get("required_kind"):
        if not items or any(item.kind != kind for item in items):
            raise ValueError(f"本批须生成 {kind} 条目")
    return items


def merge_requirements_outline(batches: list[list[RequirementPlan]]) -> list[RequirementPlan]:
    grouped = defaultdict(list)
    for batch in batches:
        for item in batch:
            grouped[item.kind, item.name].append(item)
    return [
        items[0].model_copy(update={
            "intent": "\n".join(dict.fromkeys(item.intent for item in items)),
            "source_ids": list(dict.fromkeys(key for item in items for key in item.source_ids)),
            "solution_sections": list(dict.fromkeys(key for item in items for key in item.solution_sections)),
        }) for items in grouped.values()
    ]


def reuse_requirements_plan(spec: RequirementsSpec, material: dict) -> RequirementsPlan | None:
    """Use the preceding outline when revising content against the same proposal."""
    if (spec.status != "invalid" or spec.traceability.errors or not material["feedback"]
            or spec.proposal_version != material["proposal"]["version"]):
        return None
    try:
        plan = RequirementsPlan(items=[
            RequirementPlan(
                kind=entry.details.kind, name=entry.details.name, intent=entry.details.description,
                source_ids=entry.details.source_ids, solution_sections=entry.details.solution_sections,
            )
            for entry in spec.requirements
        ])
        check_requirements_plan(plan, material)
    except ValueError:
        return None
    return plan


def requirement_feedback(feedback: list[str], requirement_id: str) -> list[str]:
    selected = []
    for error in feedback:
        targets = re.findall(r"\b(?:FR|NFR)-[0-9]+\b", error, re.ASCII)
        if not targets or requirement_id in targets:
            selected.append(error)
    return selected


def referenced_open_issues(issues: list[OpenIssue], request: dict) -> list[dict]:
    refs = set(re.findall(r"\bOI-[0-9]+\b", json.dumps(request, ensure_ascii=False), re.ASCII))
    return [issue.model_dump(mode="json", include={"issue_id", "summary", "status", "critical"})
            for issue in issues if issue.issue_id in refs]


def requirements_item_context(material: dict, sections: dict, refs: set[str], section_ids: set[str]) -> dict:
    """Keep local scope and the exact referenced chapters in each detail request."""
    prefix = material["proposal"]["recommended_option_id"] + "."
    needed = section_ids | {prefix + "scope_in", prefix + "scope_out", prefix + "acceptance"}
    return {
        "proposal": material["proposal"],
        "constraints": material["brief"]["confirmed_constraints"],
        "direct_sources": {key: material["direct_sources"][key] for key in sorted(refs)
                           if key in material["direct_sources"]},
        "sections": {key: sections[key] for key in sorted(needed)},
        "source_sections": {key: sorted(needed.intersection(material["source_sections"][key])) for key in sorted(refs)
                            if key in material["source_sections"]},
        "decisions": [entry for entry in material["meeting"]["consensus"]
                      if entry["decision_id"] in refs or entry["human_decision_id"] in refs],
        "human_decisions": [entry for entry in material["human_decisions"]
                            if entry["decision_id"] in refs or entry["action"] in {"reject-spec", "reject-solution"}],
        "remediation": [entry for entry in material["remediation"] if set(entry["section_ids"]) & section_ids],
    }


def requirements_body_context(material: dict, sections: dict, part: str) -> dict:
    prefix = material["proposal"]["recommended_option_id"] + "."
    relevant = {prefix + chapter: sections[prefix + chapter] for chapter in BODY_CHAPTERS[part]}
    return {
        "proposal": material["proposal"], "brief": material["brief"], "sections": relevant,
        "decisions": material["meeting"]["consensus"], "open_issues": material["meeting"]["open_issues"],
        "human_decisions": material["human_decisions"],
        "remediation": [item for item in material["remediation"] if set(item["section_ids"]) & relevant.keys()],
    }


def requirements_chapter_context(material: dict, sections: dict, part: str) -> dict:
    prefix = material["proposal"]["recommended_option_id"] + "."
    chapters = SPEC_BODY_PARTS[part][2]
    result = {
        "part": part,
        "proposal": material["proposal"],
        "brief": material["brief"],
        "sections": {prefix + chapter: sections[prefix + chapter] for chapter in chapters},
        "decisions": material["meeting"]["consensus"],
        "feedback": material["feedback"],
    }
    if part == "assumptions":
        result["open_issues"] = material["meeting"]["open_issues"]
        result["deferrals"] = [entry["note"] for entry in material["human_decisions"] if entry["action"] == "defer"]
    return result


def spec_validation_requests(state: FlowState, material: dict, sections: dict) -> dict[str, dict]:
    spec = state.specs[-1]
    groups = defaultdict(list)
    for requirement in spec.requirements:
        groups[requirement.details.kind].append(requirement)
    summary = [{"requirement_id": entry.requirement_id, "name": entry.details.name,
                "description": entry.details.description} for entry in spec.requirements]
    requests = {}
    for part, label, schema in (
        ("scope", "范围、背景与约束", SpecScope),
        ("design", "交互与技术", SpecDesign),
    ):
        requests[label] = {
            "part": part, "spec": spec.model_dump(mode="json", include=set(schema.model_fields)),
            "requirements": summary, **requirements_body_context(material, sections, part),
        }
        requests[label]["open_issues"] = referenced_open_issues(state.meeting.open_issues, requests[label])
    for kind in ("FR", "NFR"):
        rows = groups[kind]
        size = 2 if kind == "FR" else 3
        for start in range(0, len(rows), size):
            batch = rows[start:start + size]
            refs = {ref for entry in batch for ref in entry.details.source_ids}
            section_ids = {key for entry in batch for key in entry.details.solution_sections}
            label = "、".join(entry.requirement_id for entry in batch)
            requests[label] = {
                "part": "requirements",
                "requirements": [entry.model_dump(mode="json", exclude={"tests"}) for entry in batch],
                **requirements_item_context(material, sections, refs, section_ids),
            }
            requests[label]["open_issues"] = referenced_open_issues(state.meeting.open_issues, requests[label])
    return requests
