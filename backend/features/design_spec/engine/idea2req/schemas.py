from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

Text = Annotated[str, Field(min_length=1)]
Items = Annotated[list[Text], Field(min_length=1)]
Ratio = Annotated[float, Field(ge=0, le=1)]
Score = Annotated[StrictInt, Field(ge=1, le=5)]
Version = Annotated[int, Field(ge=1)]


def utc_now() -> datetime:
    return datetime.now(UTC)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


class IdeaField(StrEnum):
    TITLE = "title"
    BACKGROUND = "background"
    GOALS = "goals"
    TARGET_USERS = "target_users"
    PAIN_POINTS = "pain_points"
    SCENARIOS = "scenarios"
    SCOPE = "scope"
    CONSTRAINTS = "constraints"
    STAKEHOLDERS = "stakeholders"
    SUCCESS_CRITERIA = "success_criteria"


class IdeaFact(Model):
    value: Text
    quote: Text


class DocumentFacts(Model):
    fields: dict[IdeaField, list[IdeaFact]]


class InputReference(Model):
    input_id: Text
    name: Text
    source: Literal["document", "directory", "zip", "data"]
    size: int
    sha256: Text
    parsed_at: datetime
    count: int
    characters: int = 0
    commit: Text | None = None
    skipped: int = 0
    batches: int = 1
    risks: list[Text] = Field(default_factory=list)


class DocumentLocation(Model):
    document_id: Text
    location: Text
    part: int


class DocumentSource(DocumentLocation):
    source_id: Text
    filename: Text
    sha256: Text
    quote: Text


class DocumentCitation(DocumentLocation):
    field: IdeaField
    fact: IdeaFact


class PendingIdeaItem(Model):
    field: IdeaField
    summary: Text
    blocking_reason: Literal["scope", "constraint", "acceptance", "technical"] | None = None


class IdeaCorrection(Model):
    field: IdeaField
    prior_value: Text
    quote: Text


DataNeedNecessity = Literal["required", "optional", "runtime", "uncertain"]
DataNeedStatus = Literal["pending", "provided", "generated", "skipped", "not_needed"]


class DataNeedDraft(Model):
    name: Text
    purpose: Text
    fields: list[Text] = Field(default_factory=list)
    necessity: DataNeedNecessity = "uncertain"
    evidence: Text | None = None
    provided_file: Text | None = None


class DataNeed(DataNeedDraft):
    need_id: Text
    status: DataNeedStatus = "pending"
    asset_id: Text | None = None


class DataAsset(Model):
    asset_id: Text
    input_id: Text
    name: Text
    origin: Literal["user", "generated"]
    need_id: Text | None = None
    fields: list[Text] = Field(default_factory=list)
    rows: int = 1
    sample: list[Text] = Field(default_factory=list)
    sha256: Text | None = None


class DataChoice(Model):
    need_id: Text
    action: Literal["provide", "generate", "skip", "not_needed"]
    input_id: Text | None = None
    decision_id: Text | None = None


class SampleDataDraft(Model):
    rows: list[dict[Text, Text]]


class IdeaDraft(Model):
    fields: dict[IdeaField, list[IdeaFact]]
    questions: dict[IdeaField, Text] = Field(default_factory=dict)
    assumptions: list[Text] = Field(default_factory=list)
    pending_items: list[PendingIdeaItem] = Field(default_factory=list)
    corrections: list[IdeaCorrection] = Field(default_factory=list)
    resolved_pending: dict[Text, Text] = Field(default_factory=dict)
    alternative_request: Text | None = None


class ClarificationAnswer(Model):
    field: IdeaField
    question: Text | None = None
    answer: Text
    decision_id: Text | None = None


AnalysisProfile = Literal["quick", "standard", "rigorous"]


class RoutedIdeaDraft(IdeaDraft):
    suggested_profile: AnalysisProfile | None = Field(default=None, description="只在需要更深入的分析时建议升级。")


class IdeaAnalysisDraft(IdeaDraft):
    data_needs: list[DataNeedDraft] = Field(default_factory=list)


class RoutedIdeaAnalysisDraft(IdeaAnalysisDraft):
    suggested_profile: AnalysisProfile | None = Field(default=None, description="只在需要更深入的分析时建议升级。")


class ProfileDecision(Model):
    recommended: AnalysisProfile
    selected: AnalysisProfile
    requested: AnalysisProfile | None = None
    suggested: AnalysisProfile | None = None
    reasons: Items
    risks: list[Text]
    revision: int


class IdeaBrief(IdeaDraft):
    idea_id: Text = "IDEA-001"
    completeness: Ratio
    missing_fields: list[IdeaField]
    confirmed_constraints: list[Text]

    def source_facts(self) -> dict[str, tuple[IdeaField, IdeaFact]]:
        return {
            f"{self.idea_id}/{field.value}/{index}": (field, fact)
            for field, facts in self.fields.items() for index, fact in enumerate(facts, 1)
        }


class Topic(StrEnum):
    GOALS = "goals"
    USER_NEEDS = "user_needs"
    SCOPE = "scope"
    FEASIBILITY = "feasibility"
    CONSTRAINTS = "constraints"
    COST = "cost"
    RISKS = "risks"
    ACCEPTANCE = "acceptance"


class TopicDraft(Model):
    topic: Topic
    title: Text
    question: Text
    specialists: list[Literal["user_advocate", "domain_expert", "test_expert", "security_reviewer"]] = Field(default_factory=list)
    source_ids: list[Text] = Field(default_factory=list)


class AgendaDraft(Model):
    items: list[TopicDraft]
    expansion_reason: Text | None = None


class AgendaItem(TopicDraft):
    agenda_id: Text
    rounds: int = 0
    status: Literal["open", "in_progress", "consensus", "vote", "chair", "human", "deferred", "superseded"] = "open"
    termination_reason: str | None = None
    stop_reason: str | None = None
    message_count: int = 0
    tokens: int = 0
    active_seconds: float = 0
    time_limit_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reopens: Text | None = None
    round_fingerprint: str | None = None
    unchanged_rounds: int = 0


Position = Literal["accept", "accept_with_change", "block", "needs_information"]
ProposalStance = Literal["propose"]
ChallengeStance = Literal["support", "object", "question", "clarify"]
DecisionMode = Literal["consensus", "vote", "chair"]
DISCUSSANTS = ("proposer", "critic", "domain_expert", "user_advocate")


class Speech(Model):
    stance: Literal[ProposalStance, ChallengeStance, "synthesize"]
    claim: Text
    rationale: Text
    evidence: list[Text] = Field(default_factory=list)
    proposed_change: Text | None = None
    confidence: Ratio
    refs: list[Text] = Field(
        default_factory=list,
        description="只填写 data.allowed_ref_ids 中的发言或决策编号。没有可引用的编号时填空数组 []。",
    )
    position: Position | None = None
    responses: dict[str, Text] = Field(
        default_factory=dict,
        description="修订提案的改动。键使用 data.respondable_objection_ids 中的编号。其他阶段填写 {}。",
    )
    confirmed_objections: list[Text] = Field(
        default_factory=list,
        description="仅当 position 为 accept 时，从 data.confirmable_objection_ids 选择已解决的意见。其余情况填写 []。",
    )


class ProposalSpeech(Speech):
    stance: ProposalStance  # pyright: ignore[reportIncompatibleVariableOverride]
    position: Literal["accept"]  # pyright: ignore[reportGeneralTypeIssues, reportIncompatibleVariableOverride]


class ChallengeSpeech(Speech):
    stance: ChallengeStance  # pyright: ignore[reportIncompatibleVariableOverride]
    position: Position  # pyright: ignore[reportGeneralTypeIssues, reportIncompatibleVariableOverride]


class Utterance(Speech):
    utterance_id: Text
    agenda_item: Text
    round: Version
    speaker: Text
    role: Text
    phase: Literal["open", "propose", "revise", "challenge", "synthesize"]
    proposal_version: Version
    at: datetime = Field(default_factory=utc_now)


class OpenQuestion(Model):
    summary: Text
    decision_owner: Text
    refs: list[Text] = Field(default_factory=list, description="引用 current_utterance_ids 中的发言。无发言来源时填写 []。")
    critical: bool = False


class ConsensusAssessment(Model):
    decision: Text | None = Field(description="经复核支持的候选决策。依据不足时填 null。")
    basis: list[Text] = Field(
        default_factory=list,
        description="可选的补充发言编号，从 current_utterance_ids 选取。程序记录提案和主持归纳的编号。",
    )
    validated_resolutions: list[Text] = Field(default_factory=list, description="从 resolution_candidates 选择。")
    unverified_positions: list[Text] = Field(default_factory=list, description="从 position_utterance_ids 选择。")
    remaining_constraints: list[Text] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)
    rationale: Text | None = None
    assumptions: list[Text] = Field(default_factory=list)
    impacts: list[Text] = Field(default_factory=list)


class Dissent(Model):
    dissent_id: Text
    source_id: Text
    speaker: Text
    summary: Text
    status: Literal["open", "addressed", "adjudicated"]


class OpenIssue(Model):
    issue_id: Text
    agenda_id: Text
    summary: Text
    source_ids: list[Text]
    decision_owner: Text
    status: Literal["open", "deferred"]
    critical: bool = False


class ConsensusRecord(Model):
    decision_id: Text
    agenda_id: Text
    decision: Text
    proposal_version: Version
    basis: list[Text]
    dissent_ids: list[Text]
    open_issue_ids: list[Text]
    decided_by: Literal["consensus", "vote", "chair", "human"]
    human_decision_id: str | None = None
    status: Literal["confirmed", "superseded"] = "confirmed"
    participants: list[Text] = Field(default_factory=list)
    rationale: Text | None = None
    constraints: list[Text] = Field(default_factory=list)
    assumptions: list[Text] = Field(default_factory=list)
    impacts: list[Text] = Field(default_factory=list)
    supersedes: list[Text] = Field(default_factory=list)


class MeetingRecord(Model):
    idea_id: Text = "IDEA-001"
    agenda: list[AgendaItem] = Field(default_factory=list)
    transcript: list[Utterance] = Field(default_factory=list)
    consensus: list[ConsensusRecord] = Field(default_factory=list)
    open_issues: list[OpenIssue] = Field(default_factory=list)
    dissent: list[Dissent] = Field(default_factory=list)
    agenda_expansion_reason: Text | None = None
    issue_sequence: int = 0

    def next_issue_id(self) -> str:
        self.issue_sequence = max(self.issue_sequence, len(self.open_issues)) + 1
        return f"OI-{self.issue_sequence:03}"

    @property
    def active_decisions(self) -> list[ConsensusRecord]:
        return [record for record in self.consensus if record.status == "confirmed"]


class ExpertAdvice(Model):
    findings: Items


class Risk(Model):
    description: Text
    mitigation: Text


class CostEstimate(Model):
    resources: Items
    basis: Text
    assumptions: Items


_OPTION_ID_PATTERN = r"[A-Z][A-Z0-9_-]*"
OptionId = Annotated[str, Field(pattern=rf"^{_OPTION_ID_PATTERN}$")]


class SolutionOptionDetails(Model):
    goals: Items
    scope_in: Items
    scope_out: Items
    core_functions: Items
    architecture: Text
    process: Items
    technology: Items
    implementation: Items
    dependencies: Items
    cost_estimate: CostEstimate
    risks: Annotated[list[Risk], Field(min_length=1)]
    advantages: Items
    disadvantages: Items
    acceptance: Items


class SolutionOption(SolutionOptionDetails):
    option_id: OptionId
    name: Text


class OptionDirection(Model):
    option_id: OptionId
    name: Text
    approach: Text


Specialist = Literal["security", "cost", "compliance"]
Reviewer = Literal["product", "technical", "security", "cost", "compliance"]


class SolutionDirections(Model):
    options: Annotated[list[OptionDirection], Field(min_length=1, max_length=2)]
    comparison: list[Text] = Field(default_factory=list)
    recommended_option_id: Text
    recommendation_reason: Text
    alternative_reason: Text | None = None
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)


SOLUTION_SECTIONS = tuple(SolutionOptionDetails.model_fields)


class DecisionLink(Model):
    decision_id: Text
    section_id: Text
    implementation: Text


class SourceLink(Model):
    source_id: Text
    section_id: Text
    implementation: Text


class MappingRepairEvidence(Model):
    decision_id: Text
    evidence_ids: Items


class MappingAddition(Model):
    section_id: Text
    text: Text


class MappingRepairAddition(MappingAddition):
    decision_id: Text


class SourceMappingRepairAddition(MappingAddition):
    source_id: Text


class IssuePlan(Model):
    issue_id: Text
    section_id: Text
    treatment: Text
    impact: Text
    risk: Text
    decision_owner: Text
    status: Literal["open", "deferred"]


class IssuePlanDetails(Model):
    section: Text
    treatment: Text
    impact: Text
    risk: Text


class IssuePlanBatch(Model):
    plans: dict[str, IssuePlanDetails]


class MappingRepair(Model):
    evidence: list[MappingRepairEvidence] = Field(default_factory=list)
    additions: list[MappingRepairAddition] = Field(default_factory=list)
    source_evidence: dict[Text, Items] = Field(default_factory=dict)
    source_additions: list[SourceMappingRepairAddition] = Field(default_factory=list)
    issue_plans: dict[str, IssuePlanDetails] = Field(default_factory=dict)


class MappingRepairSelection(Model):
    evidence_ids: list[Text] = Field(default_factory=list, description="需要新关联的正文证据编号")
    remove_evidence_ids: list[Text] = Field(default_factory=list, description="removable_evidence 中可删除的证据编号")
    additions: list[MappingAddition] = Field(default_factory=list)


class MappingRepairById(Model):
    repairs: dict[Text, MappingRepairSelection] = Field(default_factory=dict)
    issue_plans: dict[str, IssuePlanDetails] = Field(default_factory=dict)
    replacements: dict[Text, Text] = Field(default_factory=dict)


class SolutionEvidenceLinks(Model):
    decision_evidence: dict[Text, Items] | None = None
    source_evidence: dict[Text, Items] | None = None


class SolutionAddition(MappingAddition):
    source_ids: list[Text] = Field(default_factory=list)


class SolutionTextPatch(Model):
    additions: list[SolutionAddition] = Field(
        default_factory=list, description="给本轮允许追加的字符串章节或字符串数组章节补充正文。",
    )
    replacements: dict[Text, Text] = Field(
        default_factory=dict, description="键为本轮目录中的正文证据编号，值为替换后的完整正文条目。",
    )
    explanation: Text
    full_revision_reason: Text | None = None


class SolutionPatch(SolutionEvidenceLinks, SolutionTextPatch):
    sections: dict[Text, Any] = Field(
        default_factory=dict, description="键为允许修改的章节编号，值为保持原数据类型的整章正文。",
    )
    decision_links: list[DecisionLink] | None = None
    source_links: list[SourceLink] | None = None


class ReviewResponse(Model):
    review_id: Text
    section_ids: Items
    change: Text


class SolutionLinkSelections(SolutionEvidenceLinks):
    review_responses: list[ReviewResponse] = Field(default_factory=list)


class SolutionLinks(Model):
    decision_links: list[DecisionLink]
    review_responses: list[ReviewResponse] = Field(default_factory=list)
    source_links: list[SourceLink] = Field(default_factory=list)


class SolutionOutline(SolutionLinks):
    options: Annotated[list[SolutionOption], Field(min_length=1)]
    comparison: list[Text] = Field(default_factory=list)
    recommended_option_id: Text
    recommendation_reason: Text
    alternative_reason: Text | None = None
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)

    def sections(self, *, mode: Literal["python", "json"] = "python") -> dict[str, Any]:
        if mode == "json":
            return {
                f"{option.option_id}.{key}": value
                for option in self.options
                for key, value in option.model_dump(mode="json", exclude={"option_id", "name"}).items()
            }
        return {
            f"{option.option_id}.{key}": getattr(option, key)
            for option in self.options
            for key in SOLUTION_SECTIONS
        }


class SolutionDraft(SolutionOutline):
    issue_plans: list[IssuePlan]


CoreProposalSectionId = Annotated[Text, Field(
    pattern=rf"^{_OPTION_ID_PATTERN}\.(?:{'|'.join(SOLUTION_SECTIONS)})$",
    description="使用证据目录中的实际章节编号，例如 OPT-A.core_functions。",
)]


class CoreIssuePlan(IssuePlan):
    section_id: CoreProposalSectionId


class CoreProposalDraft(Model):
    option: SolutionOption
    comparison: list[Text] = Field(default_factory=list)
    recommendation_reason: Text
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)


class CoreProposalLinks(SolutionLinkSelections):
    issue_plans: list[CoreIssuePlan]


class SolutionWork(Model):
    version: Version
    advice: dict[str, ExpertAdvice] = Field(default_factory=dict)
    directions: SolutionDirections | None = None
    options: dict[str, SolutionOption] = Field(default_factory=dict)
    outline: SolutionOutline | None = None
    issue_plans: dict[str, IssuePlan] = Field(default_factory=dict)


class SolutionProposal(SolutionDraft):
    proposal_id: Text
    version: Version
    revision_reason: Text
    validation_errors: list[Text] = Field(default_factory=list)
    revised_sections: list[Text] = Field(default_factory=list)
    project_context: dict[str, list[Text]] = Field(default_factory=dict)


class Dimension(StrEnum):
    BUSINESS = "business"
    TECHNICAL = "technical"
    SECURITY = "security"
    COST = "cost"
    USER_EXPERIENCE = "user_experience"


REVIEWERS = {
    Dimension.BUSINESS: "business_reviewer",
    Dimension.TECHNICAL: "technical_reviewer",
    Dimension.SECURITY: "security_reviewer",
    Dimension.COST: "cost_reviewer",
    Dimension.USER_EXPERIENCE: "user_reviewer",
}
ISSUE_REVIEWERS = {
    "product": "business_reviewer",
    "technical": "technical_reviewer",
    "security": "security_reviewer",
    "cost": "cost_reviewer",
    "compliance": "compliance_reviewer",
}


class ReviewEvidence(Model):
    section_id: Text
    quote: Text


class ReviewScoring(Model):
    score: Score
    overall_score: Score
    rationale: Text
    blocker: StrictBool
    improvement_suggestion: Text


class ReviewDraft(ReviewScoring):
    evidence_ids: Items = Field(description="从 data.proposal.sections 中选取真实的证据编号，例如 E001。")


class ReviewAssessment(ReviewScoring):
    evidence: Annotated[list[ReviewEvidence], Field(min_length=1)]


class ReviewResult(ReviewAssessment):
    review_id: Text
    reviewer: Text
    proposal_version: Version
    dimension: Dimension
    weight: Ratio


class ChangeRequest(Model):
    source_ids: Items
    impact: Text


class ReviewFindingDetails(Model):
    severity: Literal["blocking", "non_blocking", "blocker", "major", "minor", "suggestion"]
    description: Text
    suggested_fix: Text
    related_decisions: list[Text] = Field(default_factory=list)
    affected_sections: list[Text] = Field(default_factory=list)
    change_request: ChangeRequest | None = None
    arbitration_reason: Text | None = None


class ReviewFinding(ReviewFindingDetails):
    target_section: Text


class IssueDraft(ReviewFinding):
    evidence_ids: Items


class ReviewIssue(ReviewFinding):
    issue_id: Text
    evidence: list[ReviewEvidence]
    status: Literal["open", "resolved"] = "open"
    reviewer: Reviewer | None = None
    target_artifact: Text | None = None
    target_version: Version | None = None


class IssueReviewDraft(Model):
    verdict: Literal["pass", "needs_revision"]
    issues: list[IssueDraft]
    issue_checks: dict[str, Literal["open", "resolved"]] = Field(default_factory=dict)
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)


class IssueEvidenceSelection(Model):
    evidence_ids: list[Text] = Field(description="首项为主证据，其余引用须出自同一章。缺少可核实证据时返回空列表。")


class IssueEvidenceTarget(Model):
    section_id: Text | None = Field(description="有正文依据的候选章节编号。候选章节均无依据时返回 null。")


class IssueSubmission(ReviewFindingDetails, IssueEvidenceSelection):
    evidence_ids: list[Text] = Field(
        default_factory=list,
        description="首项为决定目标章节的主证据，其余均为该章节内的补充证据。",
    )

    @model_validator(mode="before")
    @classmethod
    def discard_reported_section(cls, data: Any) -> Any:
        if isinstance(data, dict) and "target_section" in data:
            return {key: value for key, value in data.items() if key != "target_section"}
        return data


class IssueReviewSubmission(Model):
    issues: list[IssueSubmission]
    issue_checks: dict[str, Literal["open", "resolved"]] = Field(default_factory=dict)
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def discard_reported_verdict(cls, data: Any) -> Any:
        if isinstance(data, dict) and "verdict" in data:
            return {key: value for key, value in data.items() if key != "verdict"}
        return data


class IssueReviewWork(Model):
    proposal_version: Version
    submission: IssueReviewSubmission
    pending_evidence: dict[int, Text] = Field(default_factory=dict)


class IssueReviewResult(Model):
    review_id: Text
    reviewer: Reviewer
    proposal_version: Version
    verdict: Literal["pass", "needs_revision"]
    issues: list[ReviewIssue]
    reviewed_sections: Items
    reused_from_version: Version | None = None
    required_specialists: dict[Specialist, Text] = Field(default_factory=dict)

    @property
    def evidence(self) -> list[ReviewEvidence]:
        return [evidence for issue in self.issues for evidence in issue.evidence if issue.status == "open"]


class RemediationItem(Model):
    remediation_id: Text
    review_id: Text
    action: Text
    blocker: bool
    section_ids: Items


class ReviewSummary(Model):
    summary: Text


class Scorecard(Model):
    scorecard_id: Text
    proposal_version: Version
    reviews: list[ReviewResult | IssueReviewResult]
    weighted_score: float | None = None
    threshold: float | None = None
    spread: int | None = None
    max_spread: int | None = None
    passed: bool
    reasons: list[Text]
    dissent: list[Dissent]
    remediation: list[RemediationItem]
    summary: Text
    required_reviewers: list[Reviewer] = Field(default_factory=list)
    verdict: Literal["approved", "conditional_approval", "rejected"] | None = None

    @property
    def open_review_issues(self) -> list[ReviewIssue]:
        return [issue for review in self.reviews if isinstance(review, IssueReviewResult)
                for issue in review.issues if issue.status == "open"]


class Overview(Model):
    product_name: Text
    owners: Items
    target_users: Items
    core_value: Text
    scope_in: Items
    scope_out: Items


class Background(Model):
    context: Text
    pain_points: Items
    scenarios: Items
    goals: Items
    success_criteria: Items


class Interaction(Model):
    structure: Text
    operation_flow: Items
    logic: Text
    normal_state: Text
    loading_state: Text
    error_state: Text
    key_operations: Items


class TechnicalDesign(Model):
    architecture: Text
    stack: Items
    modules: Items
    data_flow: Items
    key_logic: Items
    dependencies: Items


class RequirementContent(Model):
    description: Text
    priority: Literal["P0", "P1", "P2"]
    acceptance: Items


class RequirementDetails(RequirementContent):
    name: Text
    source_ids: list[Text]
    solution_sections: list[Text]


class FunctionalRequirementContent(RequirementContent):
    module: Text
    preconditions: Items
    inputs: Items
    outputs: Items
    normal_flow: Items
    business_rules: Items
    error_handling: Items
    boundaries: Items = Field(description="本条功能的适用范围、排除项或限制条件，至少一项。")


class FunctionalRequirement(FunctionalRequirementContent, RequirementDetails):
    kind: Literal["FR"]


class NonfunctionalRequirementContent(RequirementContent):
    category: Literal["performance", "security", "compatibility", "usability", "reliability",
                      "maintainability", "scalability", "other"]


class NonfunctionalRequirement(NonfunctionalRequirementContent, RequirementDetails):
    kind: Literal["NFR"]
    preconditions: list[Text] = Field(default_factory=list)
    normal_flow: list[Text] = Field(default_factory=list)
    error_handling: list[Text] = Field(default_factory=list)


class CoreNonfunctionalRequirementContent(NonfunctionalRequirementContent):
    preconditions: Items
    normal_flow: Items
    error_handling: Items


class CoreNonfunctionalRequirement(CoreNonfunctionalRequirementContent, NonfunctionalRequirement):
    pass


RequirementDraft = Annotated[FunctionalRequirement | NonfunctionalRequirement, Field(discriminator="kind")]


class AcceptanceTest(Model):
    test_id: Text
    criterion: Text


class Requirement(Model):
    requirement_id: Text
    details: RequirementDraft
    tests: list[AcceptanceTest]


class SpecScope(Model):
    overview: Overview
    background: Background
    constraints: Items
    assumptions: Items


class RequirementsBody(SpecScope):
    business_rules: list[Text]
    data_requirements: list[Text]
    external_interfaces: list[Text]


class SpecDesign(Model):
    interaction: Interaction
    technical: TechnicalDesign


class SpecSections(SpecDesign, SpecScope):
    """Complete specification body."""


class SpecBodyWork(Model):
    overview: Overview | None = None
    background: Background | None = None
    constraints: Items | None = None
    assumptions: Items | None = None
    interaction: Interaction | None = None
    technical: TechnicalDesign | None = None


class SpecPoints(Model):
    items: Items


class RequirementsDraft(SpecSections):
    requirements: Annotated[list[RequirementDraft], Field(min_length=2)]


class CoreRequirementsDraft(RequirementsBody):
    requirements: Annotated[list[RequirementDraft], Field(min_length=2)]


class RequirementBatch(Model):
    requirements: Annotated[list[RequirementDraft], Field(min_length=1)]


class CoreRequirementLinkSelection(Model):
    name: Text
    link_ids: Items = Field(description="从 data.link_options 选择的已批准来源与方案章节配对编号。")


class FunctionalRequirementSelection(FunctionalRequirementContent, CoreRequirementLinkSelection):
    pass


class NonfunctionalRequirementSelection(CoreNonfunctionalRequirementContent, CoreRequirementLinkSelection):
    pass


class FunctionalRequirementBatch(Model):
    requirements: Annotated[list[FunctionalRequirementSelection], Field(min_length=1)]


class NonfunctionalRequirementBatch(Model):
    requirements: Annotated[list[NonfunctionalRequirementSelection], Field(min_length=1)]


class RequirementIntent(Model):
    kind: Literal["FR", "NFR"]
    name: Text
    intent: Text


class RequirementPlan(RequirementIntent):
    source_ids: Items
    solution_sections: Items


class CoreRequirementPlanSelection(CoreRequirementLinkSelection):
    intent: Text


class CoreRequirementPlanBatch(Model):
    items: Annotated[list[CoreRequirementPlanSelection], Field(min_length=1)]


class RequirementPlanSelection(RequirementIntent):
    link_ids: Items


class RequirementPlanBatch(Model):
    items: list[RequirementPlanSelection]


class RequirementsPlan(Model):
    items: Annotated[list[RequirementPlan], Field(min_length=2)]


class RequirementsOutlineWork(Model):
    batches: dict[str, list[RequirementPlan]] = Field(default_factory=dict)
    split_batches: set[str] = Field(default_factory=set)


class RequirementsWork(Model):
    version: Version
    proposal_version: Version
    sections: SpecSections | None = None
    scope: SpecScope | None = None
    design: SpecDesign | None = None
    body: SpecBodyWork = Field(default_factory=SpecBodyWork)
    plan: RequirementsPlan | None = None
    outline: RequirementsOutlineWork | None = None
    requirements: dict[int, RequirementDraft] = Field(default_factory=dict)
    # Accepted when loading snapshots created before single-item generation.
    split_items: set[int] = Field(default_factory=set, exclude=True)
    core_body: RequirementsBody | None = None
    core_batches: dict[str, list[RequirementDraft]] = Field(default_factory=dict)
    core_plans: dict[str, list[RequirementPlan]] = Field(default_factory=dict)


class GateAssessment(Model):
    errors: list[Text]


class MappingFinding(Model):
    check_id: Text
    kind: Literal["missing_coverage", "conflict", "unsupported_commitment", "irrelevant_evidence"]
    detail: Text


class MappingAssessment(Model):
    findings: list[MappingFinding]


class MappingEvidenceFinding(MappingFinding):
    kind: Literal["missing_link", "missing_coverage", "conflict", "unsupported_commitment", "irrelevant_evidence"]  # pyright: ignore[reportIncompatibleVariableOverride]
    evidence_ids: list[Text] = Field(default_factory=list, description="可直接补引的正文证据，或问题涉及的现有引用")


class MappingEvidenceAssessment(Model):
    findings: list[MappingEvidenceFinding]


class MappingLinkRelevance(Model):
    irrelevant_evidence_ids: list[Text]


class SpecValidationWork(Model):
    version: Version
    results: dict[str, GateAssessment] = Field(default_factory=dict)


class MappingValidationWork(Model):
    fingerprint: Text
    proposal_version: Version | None = None
    batch_ids: list[Text] = Field(default_factory=list)
    results: dict[str, GateAssessment] = Field(default_factory=dict)
    failures: dict[Text, Text] = Field(default_factory=dict)
    split_batches: set[Text] = Field(default_factory=set)
    required_issue_ids: set[Text] = Field(default_factory=set)
    repair_on_resume: bool = False
    check_fingerprints: dict[str, Text] = Field(default_factory=dict)
    link_findings: dict[str, list[MappingEvidenceFinding]] = Field(default_factory=dict)


class TraceRow(Model):
    requirement_id: Text
    idea_id: Text
    agenda_ids: list[Text]
    decision_ids: list[Text]
    human_decision_ids: list[Text]
    proposal_id: Text
    section_ids: list[Text]
    scorecard_id: Text
    review_ids: list[Text]
    test_ids: list[Text]
    input_source_ids: list[Text] = Field(default_factory=list)


class RemediationTrace(Model):
    review_id: Text
    prior_version: Version
    addressed_in: Text
    section_ids: Items
    change: Text


class TraceabilityMatrix(Model):
    spec_version: Version
    rows: list[TraceRow]
    reverse: dict[str, list[str]]
    remediations: list[RemediationTrace]
    coverage: Ratio
    errors: list[Text]


class HumanDecision(Model):
    decision_id: Text
    action: Literal["clarify", "decide", "defer", "revise-review", "approve", "reject-spec",
                    "reject-solution", "decide-review", "revise-spec", "cancel", "accept-idea",
                    "approve-proposal", "reject-proposal", "approve-review", "reject-review",
                    "approve-design", "reject-design", "revise-design", "return-discussion", "return-idea",
                    "edit-artifact"]
    actor: Text
    note: Text
    target: Text
    at: datetime = Field(default_factory=utc_now)
    spec_digest: str | None = None
    subject_id: Text | None = None


class RequirementsSpec(SpecSections):
    document_sources: list[DocumentSource] = Field(default_factory=list)
    version: Version
    proposal_version: Version
    run_mode: Literal["model", "mock"]
    requirements: list[Requirement]
    status: Literal["pending_validation", "draft", "invalid", "rejected", "frozen"] = "draft"
    traceability: TraceabilityMatrix
    open_issues: list[OpenIssue]
    dissent: list[Dissent]
    risks: list[Risk]
    human_decisions: list[HumanDecision]
    authored_on: datetime = Field(default_factory=utc_now)
    authored_by: Text = "需求工程师 Agent"
    validation_errors: list[Text] = Field(default_factory=list)
    approval_id: str | None = None
    confirmed_sources: dict[str, IdeaFact] = Field(default_factory=dict)
    run_id: Text | None = None
    validation_digest: str | None = None
    # Historical SRSs include both fields. New SRSs put implementation details in DesignSpec.
    interaction: Interaction | None = None  # pyright: ignore[reportIncompatibleVariableOverride]
    technical: TechnicalDesign | None = None  # pyright: ignore[reportIncompatibleVariableOverride]
    business_rules: list[Text] = Field(default_factory=list)
    data_requirements: list[Text] = Field(default_factory=list)
    external_interfaces: list[Text] = Field(default_factory=list)
    workflow_profile: Literal["core"] | None = None


class DesignModulePlan(Model):
    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")]
    name: Text
    depends_on: list[Text]
    requirement_ids: Items


class DesignModuleContent(Model):
    responsibilities: Items
    interfaces: Items
    acceptance: Items


class DesignModuleDraft(DesignModulePlan, DesignModuleContent):
    pass


class DesignModule(DesignModuleDraft):
    design_id: Annotated[str, Field(pattern=r"^DES-[0-9]{3,}$")]


class DesignChange(Model):
    requirement_ids: Items
    conflict: Text
    suggestion: Text


DesignSection = Literal["process", "data", "api", "logic", "ui", "errors", "security", "testing", "deployment"]


class DesignOverview(Model):
    goals: Items
    architecture: Text
    technology: Items
    implementation_constraints: Items


class DesignPlan(DesignOverview):
    modules: Annotated[list[DesignModulePlan], Field(min_length=1)]
    section_ids: list[DesignSection] = Field(default_factory=list)
    change_requests: list[DesignChange] = Field(default_factory=list)


class DesignExemptionDecision(Model):
    reason: Text | None = Field(description="已批准材料支持无需软件实现时填写理由，需要实现时填写 null。")


class DesignWork(Model):
    contracts: dict[Text, "ModuleContracts"] = Field(default_factory=dict)
    version: Version
    requirements_version: Version
    requirements_digest: Text
    plan: DesignPlan | None = None
    exemption_decisions: dict[Text, DesignExemptionDecision] = Field(default_factory=dict)
    modules: dict[Text, DesignModuleContent] = Field(default_factory=dict)
    sections: dict[DesignSection, Items] = Field(default_factory=dict)


class DesignBody(DesignOverview):
    sections: dict[DesignSection, Items]
    exemptions: dict[Text, Text] = Field(default_factory=dict)
    change_requests: list[DesignChange] = Field(default_factory=list)


class DesignDraft(DesignBody):
    modules: Annotated[list[DesignModuleDraft], Field(min_length=1)]


class DesignSpec(DesignBody):
    version: Version
    requirements_version: Version
    modules: Annotated[list[DesignModule], Field(min_length=1)]
    traceability: dict[Text, list[Text]]


class DesignHandoff(Model):
    workflow_id: Text
    run_mode: Literal["model", "mock"]
    requirements_artifact_id: Text
    requirements_version: Version
    design_artifact_id: Text
    design_version: Version
    design_digest: Text
    design_approval_id: Text
    design_content: Text
    design_modules: list[DesignModule]
    requirement_ids: Items
    traceability: dict[Text, list[Text]]
    constraints: Items
    acceptance_criteria: dict[Text, Items]


ArtifactKind = Literal["idea", "discussion", "proposal", "review", "requirements", "requirements_review", "design", "handoff"]
ArtifactStatus = Literal["draft", "active", "approved", "rejected", "superseded", "stale"]


class ArtifactRef(Model):
    artifact_id: Text
    kind: ArtifactKind
    version: Version
    # Metadata present on both records and input references in older Studio exports.
    files: dict | None = None
    baseline: dict | None = None
    proposal_version: Version | None = None
    traceability: dict | None = None


class ArtifactRecord(ArtifactRef):
    workflow_id: Text
    status: ArtifactStatus
    input_artifacts: list[ArtifactRef]
    source_revision: Version
    digest: Text
    created_at: datetime = Field(default_factory=utc_now)
    validation_result: list[Text] = Field(default_factory=list)
    approval_info: HumanDecision | None = None


class Stage(StrEnum):
    INITIALIZED = "INITIALIZED"
    IDEA_CLARIFICATION = "IDEA_CLARIFICATION"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    DISCUSSION = "DISCUSSION"
    CONSENSUS_CHECK = "CONSENSUS_CHECK"
    HUMAN_ESCALATION = "HUMAN_ESCALATION"
    SOLUTION_GENERATION = "SOLUTION_GENERATION"
    SOLUTION_VALIDATION = "SOLUTION_VALIDATION"
    PROPOSAL_APPROVAL = "PROPOSAL_APPROVAL"
    INDEPENDENT_REVIEW = "INDEPENDENT_REVIEW"
    REVIEW_AGGREGATION = "REVIEW_AGGREGATION"
    REVIEW_APPROVAL = "REVIEW_APPROVAL"
    SOLUTION_REVISION = "SOLUTION_REVISION"
    REQUIREMENTS_GENERATION = "REQUIREMENTS_GENERATION"
    REQUIREMENTS_VALIDATION = "REQUIREMENTS_VALIDATION"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    DESIGN_GENERATION = "DESIGN_GENERATION"
    DESIGN_VALIDATION = "DESIGN_VALIDATION"
    DESIGN_APPROVAL = "DESIGN_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StageUsage(Model):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0


class RunMetrics(Model):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_calls: int = 0
    model_failures: int = 0
    invalid_outputs: int = 0
    stage_seconds: dict[str, float] = Field(default_factory=dict)
    stage_usage: dict[str, StageUsage] = Field(default_factory=dict)


RequirementId = Annotated[str, Field(pattern=r"^(FR|NFR)-[0-9]{3,}$")]
ModuleId = Annotated[str, Field(pattern=r"^DES-[0-9]{3,}$")]
AcceptanceId = Annotated[str, Field(pattern=r"^AC-(FR|NFR)-[0-9]{3,}-[0-9]{2,}$")]
V2_SECTIONS = ("process", "logic", "security", "errors", "testing")


class RequirementV2(Requirement):
    requirement_id: RequirementId
    verification_method: Text
    probe: Text
    evidence_required: Items
    decision_ids: list[Annotated[str, Field(pattern=r"^(DEC|HD)-[0-9]{3,}$")]]
    version: Version
    status: Literal["pending_validation", "draft", "invalid", "rejected", "frozen"]


class RequirementsSpecV2(RequirementsSpec):
    schema_version: Literal[2]
    requirements: Annotated[list[RequirementV2], Field(min_length=2)]  # pyright: ignore[reportIncompatibleVariableOverride]
    business_rules: list[Text]  # pyright: ignore[reportGeneralTypeIssues]
    data_requirements: list[Text]  # pyright: ignore[reportGeneralTypeIssues]
    external_interfaces: list[Text]  # pyright: ignore[reportGeneralTypeIssues]


class FixedDesignPlan(DesignOverview):
    modules: Annotated[list[DesignModulePlan], Field(min_length=1)]
    change_requests: list[DesignChange] = Field(default_factory=list)


class InterfaceContent(Model):
    kind: Text
    name: Text
    request: Items
    response: Items
    errors: Items
    auth: Text
    version: Text
    idempotency: Text
    description: Text


class InterfaceContract(InterfaceContent):
    interface_id: Annotated[str, Field(pattern=r"^API-[0-9]{3,}-[0-9]{2,}$")]
    module_id: ModuleId


class EntityContent(Model):
    name: Text
    fields: Items
    constraints: Items
    relationships: Items
    persistence: Text
    migration: Text


class DataContract(EntityContent):
    entity_id: Annotated[str, Field(pattern=r"^DATA-[0-9]{3,}-[0-9]{2,}$")]
    requirement_ids: Items


class ModuleContracts(Model):
    interfaces: list[InterfaceContent]
    interface_na_reason: Text | None
    entities: list[EntityContent]
    data_na_reason: Text | None
    risks: Items

    @model_validator(mode="after")
    def applicability(self):
        for rows, reason in [(self.interfaces, self.interface_na_reason), (self.entities, self.data_na_reason)]:
            if bool(rows) == bool(reason):
                raise ValueError("契约清单为空时必须说明不适用理由，有内容时理由须为 null")
            if len({row.name for row in rows}) != len(rows):
                raise ValueError("同模块契约名称重复")
        return self


class DesignModuleV2(DesignModule):
    responsibility: Text
    interface_ids: list[Text]
    data_ids: list[Text]
    acceptance_ids: Annotated[list[AcceptanceId], Field(min_length=1)]
    risks: Items
    evidence_refs: Items
    interface_na_reason: Text | None
    data_na_reason: Text | None


class NfrContract(Model):
    nfr_id: Annotated[str, Field(pattern=r"^NFR-[0-9]{3,}$")]
    category: Text
    target: Text
    measurement: Text
    verification_method: Text
    priority: Text
    requirement_id: Text


class VerificationPlan(Model):
    test_id: Annotated[str, Field(pattern=r"^TEST-(FR|NFR)-[0-9]{3,}-[0-9]{2,}$")]
    requirement_id: RequirementId
    acceptance_id: AcceptanceId
    type: Text
    description: Text
    probe: Text
    expected: Text
    evidence_required: Items
    phase: Text


class DesignDecision(Model):
    decision_id: Annotated[str, Field(pattern=r"^DEC-[0-9]{3,}$")]
    title: Text
    context: Text
    options: Items
    decision: Text
    rationale: Text
    consequences: Items
    status: Text
    related_requirement_ids: Items


class DesignConcern(Model):
    item_id: Annotated[str, Field(pattern=r"^ITEM-[0-9]{3,}$")]
    kind: Literal["risk", "assumption", "open_issue"]
    description: Text
    severity: Text
    owner: Text
    status: Text
    related_requirement_ids: Items
    mitigation: Text
    resolution: Text


class ProjectImpact(Model):
    status: Literal["not_applicable", "assessed"]
    reason: Text
    baseline: list[Text]
    impact: list[Text]


class IncrementalHandoff(DesignHandoff):
    project_impact: ProjectImpact


class DesignDraftV2(DesignDraft):
    contracts: dict[Text, ModuleContracts]


class DesignSpecV2(DesignSpec):
    schema_version: Literal[2]
    requirements_digest: Text
    scope_in: Items
    scope_out: Items
    modules: Annotated[list[DesignModuleV2], Field(min_length=1)]  # pyright: ignore[reportIncompatibleVariableOverride]
    interfaces: list[InterfaceContract]
    data_models: list[DataContract]
    nonfunctional: Annotated[list[NfrContract], Field(min_length=1)]
    verification_plan: Annotated[list[VerificationPlan], Field(min_length=1)]
    decisions: list[DesignDecision]
    concerns: Annotated[list[DesignConcern], Field(min_length=1)]
    project_impact: ProjectImpact
    handoff_checklist: Items
    exemptions: dict[Text, Text]  # pyright: ignore[reportGeneralTypeIssues]
    change_requests: list[DesignChange]  # pyright: ignore[reportGeneralTypeIssues]

    @model_validator(mode="after")
    def fixed_sections(self):
        if set(self.sections) != set(V2_SECTIONS):
            raise ValueError("设计必须包含全部固定叙述章节")
        return self


class DesignReviewFinding(Model):
    design_id: ModuleId
    requirement_id: RequirementId
    description: Text
    evidence: Text
    kind: Literal["repair", "conflict"]


class DesignReview(Model):
    findings: list[DesignReviewFinding]


class DesignHandoffV2(DesignHandoff):
    schema_version: Literal[2]
    requirements_digest: Text
    requirements_approval_id: Text
    design_contracts: DesignSpecV2
    requirement_acceptance: dict[Text, Items]
    verification_plan: list[VerificationPlan]
    evidence_refs: dict[Text, Items]
    project_impact: ProjectImpact
    risks_and_open_items: list[DesignConcern]


class DataHandoffMixin(Model):
    data_assets: list[DataAsset] = Field(default_factory=list)


class DesignHandoffWithData(DesignHandoff, DataHandoffMixin):
    pass


class IncrementalHandoffWithData(IncrementalHandoff, DataHandoffMixin):
    pass


class DesignHandoffV2WithData(DesignHandoffV2, DataHandoffMixin):
    pass


class LedgerIssue(Model):
    issue_id: Text
    stage: Text
    origin: Literal["review", "host", "semantic", "human"]
    source_ref: Text
    severity: Text
    category: Text
    requirement_ids: list[Text] = Field(default_factory=list)
    design_ids: list[Text] = Field(default_factory=list)
    target_artifact: Text
    target_version: Version
    description: Text
    evidence_refs: list[Text] = Field(min_length=1)
    status: Literal["open", "fixing", "pending_verification", "closed", "blocked"] = "open"
    attempts: int = 0
    max_attempts: int
    opened_version: Version
    last_checked_version: Version
    closed_version: Version | None = None
    resolution: str | None = None
    closure_evidence: str | None = None
    human_override: str | None = None


class LoopUsage(Model):
    automatic: dict[str, int] = Field(default_factory=dict)
    human: dict[str, int] = Field(default_factory=dict)
    reopens: list[dict] = Field(default_factory=list)
    pending_stage: str | None = None
    stalled: int = 0
    last_closed: int = 0
    last_added: int = 0
    last_progress: str | None = None
    stop_reason: str | None = None
    failures: list[dict] = Field(default_factory=list)


class FlowState(Model):
    inputs: list[InputReference] = Field(default_factory=list)
    document_cursor: int = 0
    document_citations: list[DocumentCitation] = Field(default_factory=list)
    data_needs: list[DataNeed] = Field(default_factory=list)
    data_assets: list[DataAsset] = Field(default_factory=list)
    data_choices: list[DataChoice] = Field(default_factory=list)
    project_impact: ProjectImpact | None = None
    issue_ledger: list[LedgerIssue] = Field(default_factory=list)
    loop_usage: LoopUsage = Field(default_factory=LoopUsage)
    schema_version: Literal[1, 2] = 1
    profile: AnalysisProfile = "standard"
    profile_history: list[ProfileDecision] = Field(default_factory=list)
    project_kind: Literal["new", "existing"] = "new"
    document_ids: list[Text] = Field(default_factory=list)
    project_id: Text | None = None
    # Preserve known v1 extension data without allowing arbitrary unknown fields.
    change: dict | None = None
    readonly: bool = False
    configured_stage: str | None = None
    budget_override_baselines: dict = Field(default_factory=dict)
    rule_report: dict | None = None
    core_proposal_draft_work: dict | None = None
    core_proposal_links_work: dict | None = None
    issue_review_batches: dict = Field(default_factory=dict)
    review_choices: dict = Field(default_factory=dict)
    run_id: Text
    raw_idea: Text
    mode: Literal["model", "mock"]
    configuration: dict[str, Any]
    libraries: dict[str, str]
    stage: Stage = Stage.INITIALIZED
    revision: int = 0
    brief: IdeaBrief | None = None
    meeting: MeetingRecord = Field(default_factory=MeetingRecord)
    agenda_index: int = 0
    round_started: bool = False
    round_notes: list[Text] = Field(default_factory=list)
    round_constraints: list[Text] = Field(default_factory=list)
    round_open_questions: list[OpenQuestion] = Field(default_factory=list)
    resolved_objections: list[Text] = Field(default_factory=list)
    proposals: list[SolutionProposal] = Field(default_factory=list)
    solution_work: SolutionWork | None = None
    core_proposal_draft: CoreProposalDraft | None = None
    pending_reviews: list[ReviewResult | IssueReviewResult] = Field(default_factory=list)
    issue_review_work: dict[Reviewer, IssueReviewWork] = Field(default_factory=dict)
    scorecards: list[Scorecard] = Field(default_factory=list)
    specs: list[RequirementsSpecV2 | RequirementsSpec] = Field(default_factory=list)
    requirements_work: RequirementsWork | None = None
    spec_validation_work: SpecValidationWork | None = None
    human_decisions: list[HumanDecision] = Field(default_factory=list)
    clarification_answers: list[ClarificationAnswer] = Field(default_factory=list)
    escalation: Literal["discussion", "review"] | None = None
    review_revisions: int = 0
    mapping_revisions: int = 0
    mapping_repair_ids: list[Text] = Field(default_factory=list)
    mapping_validation_work: MappingValidationWork | None = None
    spec_revisions: int = 0
    solution_reason: Text = "初次方案生成"
    spec_feedback: list[Text] = Field(default_factory=list)
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    error: str | None = None
    failed_stage: Stage | None = None
    recoverable: bool = False
    artifacts: list[ArtifactRecord] = Field(default_factory=list)
    designs: list[DesignSpecV2 | DesignSpec] = Field(default_factory=list)
    design_reviews: dict[Text, DesignReview] = Field(default_factory=dict)
    design_work: DesignWork | None = None
    design_feedback: list[Text] = Field(default_factory=list)
    proposal_feedback: list[Text] = Field(default_factory=list)
    idea_ruling: HumanDecision | None = None
    accepted_feedback: list[HumanDecision] = Field(default_factory=list)
    discussion_seed_version: Version | None = None

    @model_validator(mode="after")
    def consistent_schema(self):
        if any(getattr(item, "schema_version", 1) != self.schema_version for item in (*self.specs, *self.designs)):
            raise ValueError("运行与规格格式版本不一致")
        return self

    @property
    def agenda_item(self) -> AgendaItem | None:
        if self.agenda_index < len(self.meeting.agenda):
            return self.meeting.agenda[self.agenda_index]
        return None
