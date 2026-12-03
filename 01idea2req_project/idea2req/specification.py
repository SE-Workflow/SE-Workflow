import json
import re
from collections import defaultdict

from .planning import planning_meeting
from .schemas import (
    Background, FlowState, Interaction, OpenIssue, Overview, RequirementPlan, RequirementsPlan, RequirementsSpec, SpecDesign,
    SpecPoints, SpecScope, TechnicalDesign,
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
    fields = {key: [fact.value for fact in values] for key, values in state.brief.fields.items()}
    issues = [{
        "issue_id": issue["issue_id"], "summary": issue["summary"], "status": issue["status"],
        "critical": issue["critical"],
    } for issue in meeting["open_issues"]]
    material = {
        "brief": {"fields": fields, "confirmed_constraints": state.brief.confirmed_constraints,
                  "assumptions": state.brief.assumptions},
        "meeting": {"agenda": meeting["agenda"], "consensus": [{
            "agenda_id": record.agenda_id, "decision_id": record.decision_id, "decision": record.decision,
            "human_decision_id": record.human_decision_id,
        } for record in state.meeting.consensus], "open_issues": issues},
        "proposal": {"proposal_id": proposal.proposal_id, "version": proposal.version,
                     "recommended_option_id": proposal.recommended_option_id},
        "scorecard": {"scorecard_id": card.scorecard_id, "weighted_score": card.weighted_score,
                      "passed": card.passed},
        "human_decisions": [entry.model_dump(mode="json", exclude={"at"}) for entry in state.human_decisions
                            if entry.action in {"decide", "defer", "revise-review", "reject-spec", "reject-solution"}],
        "remediation": [entry.model_dump(mode="json") | {"section_ids": [
            key for key in entry.section_ids if key in sections
        ]} for entry in proposal.review_responses if set(entry.section_ids) & sections.keys()],
        "source_sections": sources,
        "feedback": state.spec_feedback,
    }
    return material, sections


def check_requirements_plan(plan: RequirementsPlan, material: dict) -> None:
    sources = material["source_sections"]
    decisions = material["meeting"]["consensus"]
    primary = {entry["decision_id"] for entry in decisions} | {
        entry["decision_id"] for entry in material["human_decisions"] if entry["action"] in {"decide", "defer"}
    }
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
            errors.append(f"{item.name} 缺少 source_sections 中已映射的共识或人工裁决")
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
