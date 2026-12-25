"""Issue identity and proof of resolution for core runs."""
import re

from .artifacts import latest
from .evaluation import BLOCKING_SEVERITIES, issue_groups, normalized_issue
from .planning import proposal_sections
from .schemas import LedgerIssue, RequirementsBody


def outstanding(state, stage):
    return [row for row in state.issue_ledger if row.stage == stage and row.status != "closed"]


def blocked(state, stage):
    return any(row.severity in BLOCKING_SEVERITIES for row in outstanding(state, stage))


def observe(state, limits, stage, item, origin, category, message, refs, severity="blocker"):
    key = normalized_issue(message)
    for row in outstanding(state, stage):
        if (row.origin == origin and row.category == category and normalized_issue(row.description) == key):
            row.last_checked_version = row.target_version = item.version
            row.target_artifact = item.artifact_id
            row.evidence_refs = list(dict.fromkeys(row.evidence_refs + refs))
            row.status = "open"
            return row
    row = LedgerIssue(
        issue_id=f"ISS-{len(state.issue_ledger)+1:04}", stage=stage, origin=origin, category=category,
        source_ref=refs[0], evidence_refs=refs, severity=severity, description=message,
        target_artifact=item.artifact_id, target_version=item.version, opened_version=item.version,
        last_checked_version=item.version, max_attempts=limits.max_issue_attempts,
        requirement_ids=re.findall(r"(?<![A-Z])(?:FR|NFR)-\d+", message),
        design_ids=re.findall(r"(?<![A-Z])DES-\d+", message),
    )
    state.issue_ledger.append(row)
    return row


def close(state, row, version, evidence, resolution):
    if row.status == "closed" or not evidence or any(other.closure_evidence == evidence for other in state.issue_ledger):
        return False
    row.status = "closed"
    row.closed_version = row.last_checked_version = version
    row.closure_evidence = evidence
    row.resolution = resolution
    return True


def record_review(state, limits, card):
    item = latest(state, "proposal")
    assert item is not None
    current = proposal_sections(state.proposals[-1])
    for issue, reviewers, ids in issue_groups(card.reviews):
        if issue.status == "open":
            row = observe(state, limits, "review", item, "review", issue.target_section,
                          issue.description, ids, issue.severity)
            if issue.severity in BLOCKING_SEVERITIES:
                row.severity = issue.severity
            continue
        # Only an explicit recheck of the original finding on a changed,
        # still-present section can resolve it. Omitted findings stay open.
        for row in outstanding(state, "review"):
            if row.origin != "review" or row.source_ref not in ids or row.category != issue.target_section:
                continue
            previous = proposal_sections(state.proposals[row.target_version - 1])
            if row.category not in current or item.version <= row.target_version:
                continue
            if issue.change_request:
                superseded = {decision.decision_id for decision in state.meeting.consensus
                              if decision.status == "superseded"}
                decisions = superseded.intersection(issue.change_request.source_ids)
                if decisions and any(decision.action in {"return-discussion", "return-idea"}
                                     for decision in state.human_decisions):
                    proof = f"{card.scorecard_id}:decision:{','.join(sorted(decisions))}"
                    if close(state, row, item.version, proof, "人工复议后独立复核通过"):
                        continue
            for key in [row.category, *issue.affected_sections]:
                if key in current and key in previous and previous[key] != current[key]:
                    proof = f"{item.artifact_id}:{item.digest}:{key}"
                    if close(state, row, item.version, proof, f"{card.scorecard_id} 复核通过 {reviewers}"):
                        break


def record_checks(state, limits, stage, item, errors, origin="host", *, evidence=None):
    # A failed or skipped validation cannot certify that a former error disappeared.
    for message in errors:
        refs = [f"{item.artifact_id}:{item.digest}"]
        if evidence and message in evidence:
            refs.append(evidence[message])
        observe(state, limits, stage, item, origin, stage, message, refs)
    if errors:
        return
    ids = set()
    if stage in {"requirements", "design"}:
        ids.update(req.requirement_id for req in state.specs[-1].requirements)
    if stage == "design":
        ids.update(module.design_id for module in state.designs[-1].modules)
    for row in outstanding(state, stage):
        if row.origin != origin:
            continue
        if not set(row.requirement_ids + row.design_ids) <= ids:
            row.status = "blocked"
            continue
        if origin == "semantic" and stage == "design":
            from .spec_v2 import module_material

            old, current = state.designs[row.target_version - 1], state.designs[-1]
            if (old.sections == current.sections and old.requirements_digest == current.requirements_digest
                    and all(module_material(old, key) == module_material(current, key) for key in row.design_ids)):
                row.status = "blocked"
                continue
        elif origin == "semantic":
            # A changed verdict on identical requirements is not a repair.
            fields = set(RequirementsBody.model_fields) | {"requirements"}
            lifecycle = {"requirements": {"__all__": {"status", "version"}}}
            prior = state.specs[row.target_version - 1].model_dump(include=fields, exclude=lifecycle)
            if prior == state.specs[-1].model_dump(include=fields, exclude=lifecycle):
                row.status = "blocked"
                continue
        if item.version > row.target_version:
            proof = f"{item.artifact_id}:{item.digest}:{origin}:{normalized_issue(row.description)}"
            close(state, row, item.version, proof, f"{origin} 原检查通过")


def accept_feedback(state, stage, record):
    accepted = []
    for row in outstanding(state, stage):
        if row.severity not in BLOCKING_SEVERITIES:
            proof = f"{record.decision_id}:{record.spec_digest}:{row.issue_id}"
            target = latest(state, stage)
            assert target is not None
            if close(state, row, target.version, proof, record.note):
                row.human_override = record.decision_id
                accepted.append(row.issue_id)
    return accepted
