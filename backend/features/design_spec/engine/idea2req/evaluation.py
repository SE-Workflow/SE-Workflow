from collections import Counter
from decimal import Decimal
from typing import Any, Literal, cast
from unicodedata import normalize

from .config import ReviewSettings, Settings
from .idea import effective_facts
from .schemas import (
    REVIEWERS, DecisionLink, Dissent, FlowState, IdeaField, IssueDraft, IssueReviewDraft, IssueReviewResult,
    IssueReviewSubmission, IssueSubmission, MeetingRecord, Model, RemediationItem, ReviewDraft, ReviewEvidence,
    Reviewer, ReviewIssue, ReviewResult, Scorecard, SolutionProposal, SourceLink,
)

DOCUMENT_REVIEW_SECTIONS = ("comparison", "recommendation_reason")
FACT_MAPPING_FIELDS = {IdeaField.GOALS, IdeaField.TARGET_USERS, IdeaField.SCOPE,
                       IdeaField.SUCCESS_CRITERIA, IdeaField.CONSTRAINTS}
BLOCKING_SEVERITIES = {"blocking", "blocker", "major"}
SEVERITY_RANK = {"suggestion": 0, "minor": 1, "non_blocking": 1, "major": 2, "blocker": 3, "blocking": 3}


def normalized_issue(text: str) -> str:
    return " ".join(normalize("NFKC", text).split()).rstrip("。.!！?？")


def issue_groups(reviews) -> list[tuple[ReviewIssue, list[str], list[str]]]:
    groups = {}
    for review in reviews:
        if not isinstance(review, IssueReviewResult):
            continue
        for issue in review.issues:
            key = (issue.target_section, normalized_issue(issue.description))
            groups.setdefault(key, []).append((issue, review.reviewer))
    result = []
    for entries in groups.values():
        issue = max(entries, key=lambda entry: (entry[0].status == "open", SEVERITY_RANK[entry[0].severity]))[0]
        result.append((issue, list(dict.fromkeys(role for _, role in entries)),
                       list(dict.fromkeys(row.issue_id for row, _ in entries))))
    return result


def recommended_sections(proposal: SolutionProposal) -> set[str]:
    prefix = proposal.recommended_option_id + "."
    return {section for section in proposal.sections() if section.startswith(prefix)}


def allowed_review_ids(history: list[Scorecard]) -> set[str]:
    ids = {review.review_id for card in history for review in card.reviews}
    ids.update(issue.issue_id for card in history for review in card.reviews
               if isinstance(review, IssueReviewResult) for issue in review.issues)
    return ids


def check_solution(proposal: SolutionProposal, meeting: MeetingRecord,
                   history: list[Scorecard], *, source_facts: dict | None = None,
                   required_fields: frozenset[IdeaField] = frozenset(FACT_MAPPING_FIELDS)) -> list[str]:
    errors = []
    if len({option.option_id for option in proposal.options}) != len(proposal.options):
        errors.append("备选方案编号重复")
    if len({option.name.casefold() for option in proposal.options}) != len(proposal.options):
        errors.append("备选方案名称重复")
    approaches = {
        (option.architecture, tuple(option.scope_in), tuple(option.process), tuple(option.technology),
         option.cost_estimate.basis, tuple((risk.description, risk.mitigation) for risk in option.risks))
        for option in proposal.options
    }
    if len(approaches) != len(proposal.options):
        errors.append("备选方案须体现架构、范围、流程、成本或风险的实际差异")
    section_ids = set(proposal.sections())
    recommended = recommended_sections(proposal)
    if not recommended:
        errors.append("推荐方案编号不存在")
    decisions = {item.decision_id for item in meeting.active_decisions}
    links = {(link.decision_id, link.section_id) for link in proposal.decision_links}
    if len(links) != len(proposal.decision_links):
        errors.append("共识映射包含重复行")
    for decision, section in sorted(links):
        if decision not in decisions or section not in section_ids:
            errors.append(f"无效共识映射 {decision} → {section}")
    if missing := decisions - {decision for decision, section in links if section in recommended}:
        errors.append("推荐方案遗漏共识 " + ", ".join(sorted(missing)))
    for option in proposal.options:
        if decisions and not any(section.startswith(option.option_id + ".") for _, section in links):
            errors.append(f"方案 {option.option_id} 缺少共识映射")

    if source_facts is not None:
        if len(proposal.options) > 1 and (not proposal.alternative_reason or not proposal.comparison):
            errors.append("备选方案缺少扩展原因及实际取舍")
        source_links = {(link.source_id, link.section_id) for link in proposal.source_links}
        if len(source_links) != len(proposal.source_links):
            errors.append("原文映射包含重复行")
        required_facts = {key for key, (field, _) in source_facts.items() if field in required_fields}
        if missing := required_facts - {key for key, section in source_links if section in recommended}:
            errors.append("推荐方案遗漏用户原文 " + ", ".join(sorted(missing)))
        for key, section in sorted(source_links):
            if key not in source_facts or section not in section_ids:
                errors.append(f"无效原文映射 {key} → {section}")
        errors.extend(solution_quote_errors(*links_without_original_quotes(proposal)))

    issues = {issue.issue_id: issue for issue in meeting.open_issues}
    plans = {plan.issue_id: plan for plan in proposal.issue_plans}
    if len(plans) != len(proposal.issue_plans):
        errors.append("未决事项处理建议包含重复编号")
    if missing := set(issues) - plans.keys():
        errors.append("遗漏未决事项 " + ", ".join(sorted(missing)))
    for issue_id, plan in plans.items():
        if issue_id not in issues or plan.section_id not in recommended:
            errors.append(f"未决事项 {issue_id} 缺少有效的推荐方案章节")
        elif plan.status != issues[issue_id].status:
            errors.append(f"未决事项 {issue_id} 的状态与会议记录不一致")

    review_ids = allowed_review_ids(history)
    required = {item.review_id for scorecard in history for item in scorecard.remediation}
    responses = {item.review_id: item for item in proposal.review_responses}
    if len(responses) != len(proposal.review_responses):
        errors.append("整改响应包含重复评审编号")
    if missing := required - responses.keys():
        errors.append("遗漏历次必需整改 " + ", ".join(sorted(missing)))
    remediation_sections = section_ids.union(DOCUMENT_REVIEW_SECTIONS)
    for review_id, response in responses.items():
        if review_id not in review_ids:
            errors.append(f"整改响应引用了未知评审 {review_id}")
        if unknown := set(response.section_ids) - remediation_sections:
            errors.append(f"评审 {review_id} 引用了不存在的整改章节 {'、'.join(sorted(unknown))}")
    return errors


def check_run_solution(state: FlowState, proposal: SolutionProposal) -> list[str]:
    settings = Settings.for_run(state.configuration).workflow
    lightweight = settings.mode != "legacy"
    history = [card for card in state.scorecards if card.proposal_version < proposal.version]
    return check_solution(proposal, state.meeting, history, source_facts=effective_facts(state) if lightweight else None,
                          required_fields=frozenset(FACT_MAPPING_FIELDS | set(settings.required_core_fields)))


def original_quote_items(implementation: str, originals: set[str]) -> list[str]:
    if implementation in originals:
        return [implementation]
    lines = implementation.splitlines()
    if set(lines) <= originals:
        return lines
    if not any("\n" in quote for quote in originals):
        return []

    # An item may contain line breaks of its own. Match sequences of complete items.
    starts = [0, *(index + 1 for index, char in enumerate(implementation) if char == "\n")]
    end_of_text = len(implementation)
    paths: dict[int, list[str]] = {end_of_text + 1: []}
    for start in reversed(starts):
        for quote in originals:
            end = start + len(quote)
            if (end + 1 in paths and implementation.startswith(quote, start)
                    and (end == end_of_text or implementation[end] == "\n")):
                paths[start] = [quote, *paths[end + 1]]
                break
    return paths.get(0, [])


def index_section_evidence(contents: dict[str, Any], *, prefix: str = "E") -> tuple[dict, dict[str, ReviewEvidence]]:
    """Index complete text items while preserving the section structure."""
    catalog: dict[str, ReviewEvidence] = {}

    def attach_ids(value: Any, section_id: str) -> Any:
        if isinstance(value, str):
            identifier = f"{prefix}{len(catalog) + 1:03}"
            catalog[identifier] = ReviewEvidence(section_id=section_id, quote=value)
            return {identifier: value}
        if isinstance(value, Model):
            value = value.model_dump(mode="json")
        if isinstance(value, dict):
            return {key: attach_ids(entry, section_id) for key, entry in value.items()}
        if isinstance(value, list):
            return [attach_ids(entry, section_id) for entry in value]
        return value

    return {section_id: attach_ids(value, section_id) for section_id, value in contents.items()}, catalog


def section_quote_sets(contents: dict[str, Any]) -> dict[str, set[str]]:
    originals: dict[str, set[str]] = {section: set() for section in contents}
    for evidence in index_section_evidence(contents)[1].values():
        originals[evidence.section_id].add(evidence.quote)
    return originals


def links_without_original_quotes(proposal: SolutionProposal) -> tuple[list[DecisionLink], list[SourceLink]]:
    quotes = section_quote_sets(proposal.sections())

    def missing(link: DecisionLink | SourceLink) -> bool:
        return link.section_id in quotes and not original_quote_items(link.implementation, quotes[link.section_id])

    decisions = [link for link in proposal.decision_links if missing(link)]
    sources = [link for link in proposal.source_links if missing(link)]
    return decisions, sources


def solution_quote_errors(decision_links: list[DecisionLink], source_links: list[SourceLink]) -> list[str]:
    references = [(link.decision_id, link.section_id) for link in decision_links]
    references.extend((link.source_id, link.section_id) for link in source_links)
    return [f"{key} 的映射缺少 {section} 中的方案原文依据" for key, section in references]


def review_material(proposal: SolutionProposal, *, evidence_prefix: str = "E") -> tuple[dict, dict[str, ReviewEvidence]]:
    contents = {section: getattr(proposal, section) for section in DOCUMENT_REVIEW_SECTIONS} | proposal.sections()
    sections, catalog = index_section_evidence(contents, prefix=evidence_prefix)
    material = {
        "proposal_id": proposal.proposal_id, "version": proposal.version,
        "recommended_option_id": proposal.recommended_option_id,
        "options": [option.model_dump(mode="json", include={"option_id", "name"}) for option in proposal.options],
        "sections": sections,
        "decision_links": [link.model_dump(mode="json") for link in proposal.decision_links],
        "source_links": [link.model_dump(mode="json") for link in proposal.source_links],
    }
    return material, catalog


def check_review_evidence(draft: ReviewDraft, catalog: dict[str, ReviewEvidence], accepted_sections: set[str]) -> None:
    if any(identifier not in catalog for identifier in draft.evidence_ids):
        raise ValueError("evidence_ids 须从 data.proposal.sections 中原样选取实际证据编号")
    if not any(catalog[identifier].section_id in accepted_sections for identifier in draft.evidence_ids):
        raise ValueError("至少选择一条来自推荐方案、备选比较或推荐理由的证据")


def required_reviewers(settings: ReviewSettings, proposal: SolutionProposal,
                       reviews: list[ReviewResult | IssueReviewResult], prior: Scorecard | None) -> list[Reviewer]:
    reviewers = dict.fromkeys(settings.default_reviewers)
    if prior:
        reviewers.update(dict.fromkeys(prior.required_reviewers))
    reviewers.update(dict.fromkeys(proposal.required_specialists))
    for review in reviews:
        if isinstance(review, IssueReviewResult):
            reviewers.update(dict.fromkeys(review.required_specialists))
    return list(reviewers)


def check_issue_review_context(draft: IssueReviewSubmission | IssueReviewDraft, sections: set[str],
                               active_decisions: set[str], sources: set[str], recheck: dict[str, ReviewIssue]) -> None:
    if draft.issue_checks.keys() != recheck.keys():
        raise ValueError("issue_checks 须逐项核实本轮提供的未结意见")
    for issue in draft.issues:
        if set(issue.affected_sections) - sections:
            raise ValueError("评审意见的受影响章节须真实存在")
        if set(issue.related_decisions) - active_decisions:
            raise ValueError("评审意见引用了不存在或已替代的决定")
        if issue.change_request or issue.arbitration_reason:
            if issue.severity not in BLOCKING_SEVERITIES:
                raise ValueError("需要人工裁决的意见须标记为阻断或重大问题")
            if issue.change_request and set(issue.change_request.source_ids) - (active_decisions | sources):
                raise ValueError("变更请求须引用有效决定或用户原文")


def issue_review_verdict(
    draft: IssueReviewSubmission | IssueReviewDraft,
    recheck: dict[str, ReviewIssue],
) -> Literal["pass", "needs_revision"]:
    open_blocker = any(issue.severity in BLOCKING_SEVERITIES and draft.issue_checks.get(key, "open") == "open"
                       for key, issue in recheck.items())
    new_blocker = any(issue.severity in BLOCKING_SEVERITIES for issue in draft.issues)
    return "needs_revision" if open_blocker or new_blocker else "pass"


def issue_evidence_section(identifiers: list[str], catalog: dict[str, ReviewEvidence], scope: set[str]) -> str:
    if not identifiers:
        raise ValueError("待确认主证据编号")
    anchor = catalog.get(identifiers[0])
    if anchor is None or anchor.section_id not in scope:
        raise ValueError(f"主证据 {identifiers[0]} 不在本轮可见证据中")
    for ref in identifiers[1:]:
        evidence = catalog.get(ref)
        if evidence is None or evidence.section_id != anchor.section_id:
            raise ValueError(f"补充证据 {ref} 须与主证据同属 {anchor.section_id}")
    return anchor.section_id


def bind_issue_evidence(issue: IssueSubmission, catalog: dict[str, ReviewEvidence], scope: set[str]) -> IssueDraft:
    return IssueDraft(target_section=issue_evidence_section(issue.evidence_ids, catalog, scope), **issue.model_dump())


def check_issue_review(draft: IssueReviewDraft, catalog: dict[str, ReviewEvidence], scope: set[str],
                       sections: set[str], active_decisions: set[str], sources: set[str],
                       recheck: dict[str, ReviewIssue]) -> None:
    check_issue_review_context(draft, sections, active_decisions, sources, recheck)
    if draft.verdict != issue_review_verdict(draft, recheck):
        raise ValueError("verdict 须与尚未处理的阻断问题一致")
    seen = {(issue.target_section, issue.description) for issue in recheck.values()}
    for issue in draft.issues:
        key = (issue.target_section, issue.description)
        if key in seen:
            raise ValueError("已有意见请用 issue_checks 更新")
        seen.add(key)
        if issue.target_section not in scope:
            raise ValueError("评审意见须定位到本轮可见的章节")
        if any(ref not in catalog or catalog[ref].section_id != issue.target_section for ref in issue.evidence_ids):
            raise ValueError("evidence_ids 须引用目标章节中的原文证据")


def issue_review_result(draft: IssueReviewDraft, version: int, reviewer: Reviewer, scope: set[str],
                        catalog: dict[str, ReviewEvidence], prior: IssueReviewResult | None,
                        *, scoped: bool) -> IssueReviewResult:
    prior_issues = prior.issues if prior else []
    issues = [
        issue.model_copy(update={"status": draft.issue_checks.get(issue.issue_id, issue.status)})
        for issue in prior_issues
    ]
    issues.extend(
        ReviewIssue(issue_id=f"REV-{version:03}-{reviewer}-{index:02}",
                    evidence=[catalog[key] for key in dict.fromkeys(issue.evidence_ids)],
                    **issue.model_dump(exclude={"evidence_ids"}))
        for index, issue in enumerate(draft.issues, 1)
    )
    previous_open = {issue.issue_id: issue for issue in prior_issues if issue.status == "open"}
    return IssueReviewResult(
        review_id=f"RV-{version:03}-{reviewer}", reviewer=reviewer, proposal_version=version,
        verdict=issue_review_verdict(draft, previous_open), reviewed_sections=sorted(scope), issues=issues,
        reused_from_version=prior.proposal_version if prior and scoped else None,
        required_specialists=draft.required_specialists,
    )


def aggregate_issues(reviews: list[ReviewResult | IssueReviewResult], proposal: SolutionProposal,
                     required: list[Reviewer], mapping_errors: list[str]) -> Scorecard:
    current = {review.reviewer: review for review in reviews if isinstance(review, IssueReviewResult)
               and review.proposal_version == proposal.version}
    reasons = []
    if set(current) != set(required) or len(reviews) != len(current):
        reasons.append("当前方案缺少有效的必要角色独立评审")
    if mapping_errors or proposal.validation_errors:
        reasons.append("决策或待定事项的方案映射未通过")
    blocking = [issue for issue, _, _ in issue_groups(current.values())
                if issue.severity in BLOCKING_SEVERITIES and issue.status == "open"]
    if blocking:
        reasons.append("尚有阻断问题 " + "、".join(issue.issue_id for issue in blocking))
    if not blocking and any(review.verdict != "pass" for review in current.values()):
        reasons.append("存在未确认通过的评审")
    return Scorecard(
        scorecard_id=f"SC-{proposal.version:03}", proposal_version=proposal.version,
        reviews=[current[role] for role in required if role in current], required_reviewers=required,
        passed=not reasons, reasons=reasons, dissent=[],
        summary="；".join(reasons) or "必要评审已完成，映射有效，阻断问题均已关闭",
        remediation=[RemediationItem(
            remediation_id=f"RM-{issue.issue_id.removeprefix('REV-')}", review_id=issue.issue_id,
            action=issue.suggested_fix, blocker=True,
            section_ids=list(dict.fromkeys([issue.target_section, *issue.affected_sections])),
        ) for issue in blocking],
    )


def passed_current_review(state: FlowState) -> bool:
    if not state.scorecards or not state.proposals:
        return False
    card, proposal = state.scorecards[-1], state.proposals[-1]
    if not card.passed or card.proposal_version != proposal.version or proposal.validation_errors:
        return False
    mapping_errors = check_run_solution(state, proposal)
    settings = Settings.for_run(state.configuration)
    if settings.workflow.mode == "legacy":
        return not mapping_errors
    required = required_reviewers(settings.review, proposal, card.reviews, card)
    return aggregate_issues(card.reviews, proposal, required, mapping_errors).passed


def aggregate(reviews: list[ReviewResult], proposal: SolutionProposal, settings: ReviewSettings,
              mapping_errors: list[str]) -> Scorecard:
    if Counter(review.dimension for review in reviews) != Counter(REVIEWERS.keys()):
        raise ValueError("每个评审维度必须有一条独立评分")
    for review in reviews:
        if (review.proposal_version != proposal.version or review.reviewer != REVIEWERS[review.dimension]
                or review.weight != settings.weights[review.dimension]):
            raise ValueError("评审身份、方案版本与权重必须和当前轮一致")
    reviews = sorted(reviews, key=lambda item: list(REVIEWERS).index(item.dimension))
    weighted = sum(Decimal(review.score) * Decimal(str(review.weight)) for review in reviews)
    weighted /= sum(Decimal(str(review.weight)) for review in reviews)
    lowest = min(review.overall_score for review in reviews)
    spread = max(review.overall_score for review in reviews) - lowest
    below_threshold = weighted < Decimal(str(settings.threshold))
    too_divided = spread > settings.max_spread
    reasons = []
    if below_threshold:
        reasons.append(f"加权评分 {weighted:.4f} 低于 {settings.threshold:g}")
    if any(review.blocker for review in reviews):
        reasons.append("存在阻断性评审意见")
    if too_divided:
        reasons.append(f"独立总体评分极差 {spread} 超过 {settings.max_spread}")
    if mapping_errors:
        reasons.append("共识或未决事项映射校验失败")
    remediation, dissent = [], []
    for review in reviews:
        required = (review.blocker or (below_threshold and review.score < settings.threshold)
                    or (too_divided and review.overall_score == lowest))
        if required:
            remediation.append(RemediationItem(
                remediation_id=f"RM-{review.review_id[3:]}", review_id=review.review_id,
                action=review.improvement_suggestion, blocker=review.blocker,
                section_ids=list(dict.fromkeys(item.section_id for item in review.evidence)),
            ))
        if required or review.score < 4:
            dissent.append(Dissent(
                dissent_id=f"DS-{review.review_id}", source_id=review.review_id, speaker=review.reviewer,
                summary=review.rationale, status="open",
            ))
    return Scorecard(
        scorecard_id=f"SC-{proposal.version:03}", proposal_version=proposal.version,
        reviews=cast(list[ReviewResult | IssueReviewResult], reviews),
        weighted_score=float(weighted), threshold=settings.threshold, spread=spread, max_spread=settings.max_spread,
        passed=not reasons, reasons=reasons, remediation=remediation, dissent=dissent, summary="等待评审主持汇总",
    )
