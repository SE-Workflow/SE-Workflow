from collections import Counter
from decimal import Decimal
from typing import Any

from .config import ReviewSettings
from .schemas import (
    REVIEWERS, Dissent, MeetingRecord, Model, RemediationItem, ReviewDraft, ReviewEvidence,
    ReviewResult, Scorecard, SolutionProposal,
)

DOCUMENT_REVIEW_SECTIONS = ("comparison", "recommendation_reason")


def recommended_sections(proposal: SolutionProposal) -> set[str]:
    prefix = proposal.recommended_option_id + "."
    return {section for section in proposal.sections() if section.startswith(prefix)}


def check_solution(proposal: SolutionProposal, meeting: MeetingRecord,
                   history: list[Scorecard]) -> list[str]:
    errors = []
    if len({option.option_id for option in proposal.options}) != len(proposal.options):
        errors.append("备选方案编号重复")
    if len({option.name.casefold() for option in proposal.options}) != len(proposal.options):
        errors.append("备选方案名称重复")
    approaches = {(option.architecture, tuple(option.scope_in), tuple(option.process))
                  for option in proposal.options}
    if len(approaches) != len(proposal.options):
        errors.append("备选方案须体现架构、范围或业务流程的实际差异")
    section_ids = set(proposal.sections())
    recommended = recommended_sections(proposal)
    if not recommended:
        errors.append("推荐方案编号不存在")
    decisions = {item.decision_id for item in meeting.consensus}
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

    review_ids = {review.review_id for scorecard in history for review in scorecard.reviews}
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


def review_material(proposal: SolutionProposal) -> tuple[dict, dict[str, ReviewEvidence]]:
    """Index original wording in one proposal version and preserve its section structure."""
    catalog: dict[str, ReviewEvidence] = {}

    def attach_ids(value: Any, section_id: str) -> Any:
        if isinstance(value, str):
            identifier = f"E{len(catalog) + 1:03}"
            catalog[identifier] = ReviewEvidence(section_id=section_id, quote=value)
            return {identifier: value}
        if isinstance(value, Model):
            value = value.model_dump(mode="json")
        if isinstance(value, dict):
            return {key: attach_ids(entry, section_id) for key, entry in value.items()}
        if isinstance(value, list):
            return [attach_ids(entry, section_id) for entry in value]
        return value

    contents = {section: getattr(proposal, section) for section in DOCUMENT_REVIEW_SECTIONS} | proposal.sections()
    material = {
        "proposal_id": proposal.proposal_id, "version": proposal.version,
        "recommended_option_id": proposal.recommended_option_id,
        "options": [option.model_dump(mode="json", include={"option_id", "name"}) for option in proposal.options],
        "sections": {section_id: attach_ids(value, section_id) for section_id, value in contents.items()},
        "decision_links": [link.model_dump(mode="json") for link in proposal.decision_links],
    }
    return material, catalog


def check_review_evidence(draft: ReviewDraft, catalog: dict[str, ReviewEvidence], accepted_sections: set[str]) -> None:
    if any(identifier not in catalog for identifier in draft.evidence_ids):
        raise ValueError("evidence_ids 须从 data.proposal.sections 中原样选取实际证据编号")
    if not any(catalog[identifier].section_id in accepted_sections for identifier in draft.evidence_ids):
        raise ValueError("至少选择一条来自推荐方案、备选比较或推荐理由的证据")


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
        scorecard_id=f"SC-{proposal.version:03}", proposal_version=proposal.version, reviews=reviews,
        weighted_score=float(weighted), threshold=settings.threshold, spread=spread, max_spread=settings.max_spread,
        passed=not reasons, reasons=reasons, remediation=remediation, dissent=dissent, summary="等待评审主持汇总",
    )
