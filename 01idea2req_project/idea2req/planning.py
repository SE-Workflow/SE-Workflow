import json
import re
from collections import defaultdict
from collections.abc import Iterator

from .evaluation import check_solution, recommended_sections, review_material
from .schemas import (
    SOLUTION_SECTIONS, DecisionLink, IssuePlanBatch, MappingRepair, MeetingRecord, OpenIssue, Scorecard,
    SolutionDirections, SolutionProposal,
)

BATCH_SIZE = 6
BATCH_CHARACTERS = 4500
PARALLEL_BATCHES = 2
MAPPING_BATCH_CHARACTERS = 5500
MAPPING_BATCH_SIZE = 4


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
                      for item in meeting.consensus],
        "open_issues": examples,
        "open_issue_counts": counts,
    }


def check_directions(directions: SolutionDirections) -> None:
    identifiers = {item.option_id for item in directions.options}
    if len(identifiers) != len(directions.options):
        raise ValueError("两种方案方向各需一个不同的 option_id")
    if directions.recommended_option_id not in identifiers:
        raise ValueError("recommended_option_id 须使用本次 options 中的编号")


def mapping_repair_targets(errors: list[str], meeting: MeetingRecord) -> list[str]:
    known = {item.decision_id for item in meeting.consensus} | {item.issue_id for item in meeting.open_issues}
    targets = set()
    for error in errors:
        references = re.findall(r"(?<![A-Za-z0-9_-])(?:DEC|OI)-[0-9]+(?![A-Za-z0-9_-])", error)
        if not references or references[0] not in known:
            return []
        # The leading issue ID identifies the plan to edit. Later references provide context.
        if references[0].startswith("OI-"):
            targets.add(references[0])
        else:
            targets.update(identifier for identifier in references if identifier.startswith("DEC-") and identifier in known)
    return sorted(targets)


def editable_mapping_sections(proposal: SolutionProposal) -> list[str]:
    return [identifier for identifier, value in proposal.sections().items()
            if isinstance(value, str) or (isinstance(value, list) and all(isinstance(item, str) for item in value))]


def _mapping_issue_check(issues: list[dict], plans: list[dict], sections: dict) -> dict:
    return {
        "check_id": "/".join(item["issue_id"] for item in issues), "kind": "issues", "issues": issues,
        "plans": plans, "sections": {plan["section_id"]: sections[plan["section_id"]] for plan in plans},
    }


def split_mapping_batch(payload: dict) -> dict[str, dict]:
    checks = payload["checks"]
    if len(checks) > 1:
        middle = len(checks) // 2
        parts = [checks[:middle], checks[middle:]]
    else:
        check, = checks
        if check["kind"] != "issues":
            return {}
        issues = check["issues"]
        if len(issues) < 2:
            return {}
        middle = len(issues) // 2
        parts = [
            [_mapping_issue_check(issues[:middle], check["plans"][:middle], check["sections"])],
            [_mapping_issue_check(issues[middle:], check["plans"][middle:], check["sections"])],
        ]
    return {"、".join(check["check_id"] for check in part): payload | {"checks": part} for part in parts}


def mapping_batches(requests: dict[str, dict], splits: set[str]) -> dict[str, dict]:
    batches = {}
    for identifier, payload in requests.items():
        children = split_mapping_batch(payload) if identifier in splits else {}
        if children:
            batches.update(mapping_batches(children, splits))
        else:
            batches[identifier] = payload
    return batches


def mapping_validation_requests(proposal: SolutionProposal, meeting: MeetingRecord, *,
                                required_issue_ids: set[str] | None = None) -> dict[str, dict]:
    """Build review requests around the claims and the actual text they refer to."""
    sections = proposal.sections(mode="json")
    grouped = defaultdict(list)
    for link in proposal.decision_links:
        section = sections[link.section_id]
        quotes = section if isinstance(section, list) else [section]
        parts = [link.implementation] if link.implementation in quotes else link.implementation.splitlines()
        record = {"section_id": link.section_id}
        if parts and all(part in quotes for part in parts):
            record["source_quotes"] = parts
        else:
            record.update(implementation=link.implementation, section_text=section)
        grouped[link.decision_id, link.section_id.split(".", 1)[0]].append(record)

    decisions = {item.decision_id: item.decision for item in meeting.consensus}
    checks = [
        {"check_id": f"{decision_id}/{option_id}", "kind": "decision", "decision_id": decision_id,
         "decision": decisions[decision_id], "option_id": option_id,
         "is_recommended": option_id == proposal.recommended_option_id, "links": mappings}
        for (decision_id, option_id), mappings in sorted(grouped.items())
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

    def add(batch: list[dict]) -> None:
        identifier = "、".join(item["check_id"] for item in batch)
        requests[identifier] = {"proposal": metadata, "checks": batch}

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


def repair_mapping(proposal: SolutionProposal, repair: MappingRepair, affected: list[str],
                   meeting: MeetingRecord, history: list[Scorecard]) -> SolutionProposal:
    decisions = {item.decision_id for item in meeting.consensus}.intersection(affected)
    issues = {item.issue_id for item in meeting.open_issues}.intersection(affected)
    if not affected or set(affected) != decisions | issues:
        raise ValueError("局部修复须使用本流程已有的决策或未决事项编号")
    if missing := issues - repair.issue_plans.keys():
        raise ValueError("issue_plans 缺少待修未决事项 " + "、".join(sorted(missing)))
    if extra := repair.issue_plans.keys() - issues:
        raise ValueError("issue_plans 包含本次无需修复的未决事项 " + "、".join(sorted(extra)))

    sections = proposal.sections()
    editable = set(editable_mapping_sections(proposal))
    catalog = review_material(proposal)[1] if decisions else {}
    links = defaultdict(list)
    additions = defaultdict(list)
    for item in repair.evidence:
        if item.decision_id not in decisions:
            raise ValueError(f"评审反馈未涉及决策 {item.decision_id}")
        for identifier in item.evidence_ids:
            evidence = catalog.get(identifier)
            if evidence is None or evidence.section_id not in sections:
                raise ValueError(f"决策 {item.decision_id} 须引用 sections 中已有的方案正文证据编号")
            links[item.decision_id, evidence.section_id].append(evidence.quote)
    for item in repair.additions:
        if item.decision_id not in decisions or item.section_id not in editable:
            raise ValueError("补充内容须对应本次待修决策及 editable_sections 中的章节")
        additions[item.section_id].append(item.text)
        links[item.decision_id, item.section_id].append(item.text)
    if missing := decisions - {decision_id for decision_id, _ in links}:
        raise ValueError("缺少待修决策的真实出处 " + "、".join(sorted(missing)))

    changes = defaultdict(dict)
    for section_id, entries in additions.items():
        option_id, field = section_id.split(".", 1)
        original = sections[section_id]
        if isinstance(original, list):
            changes[option_id][field] = list(dict.fromkeys([*original, *entries]))
        else:
            changes[option_id][field] = "\n".join(dict.fromkeys([original, *entries]))
    options = [option.model_copy(update=changes.get(option.option_id, {})) for option in proposal.options]
    decision_links = [link for link in proposal.decision_links if link.decision_id not in decisions]
    decision_links.extend(DecisionLink(decision_id=decision_id, section_id=section_id,
                                       implementation="\n".join(dict.fromkeys(quotes)))
                          for (decision_id, section_id), quotes in links.items())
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

    subject = "和".join(name for ids, name in ((decisions, "决策映射"), (issues, "未决事项建议")) if ids)
    version = proposal.version + 1
    updated = proposal.model_copy(update={
        "options": options, "decision_links": decision_links, "issue_plans": issue_plans, "version": version,
        "proposal_id": f"SP-{version:03}", "revision_reason": f"局部修复 {proposal.proposal_id} 的{subject}",
        "validation_errors": [],
    })
    if errors := check_solution(updated, meeting, history):
        raise ValueError("。".join(errors))
    return updated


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
