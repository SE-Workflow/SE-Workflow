from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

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


class IdeaDraft(Model):
    fields: dict[IdeaField, list[IdeaFact]]
    questions: dict[IdeaField, Text] = Field(default_factory=dict)
    assumptions: list[Text] = Field(default_factory=list)


class IdeaBrief(IdeaDraft):
    idea_id: Text = "IDEA-001"
    completeness: Ratio
    missing_fields: list[IdeaField]
    confirmed_constraints: list[Text]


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


class AgendaDraft(Model):
    items: Annotated[list[TopicDraft], Field(min_length=8, max_length=8)]


class AgendaItem(TopicDraft):
    agenda_id: Text
    rounds: int = 0
    status: Literal["open", "in_progress", "consensus", "vote", "chair", "human", "deferred"] = "open"
    termination_reason: str | None = None
    stop_reason: str | None = None
    message_count: int = 0
    tokens: int = 0
    active_seconds: float = 0
    time_limit_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)


Position = Literal["accept", "accept_with_change", "block"]
DecisionMode = Literal["consensus", "vote", "chair"]
DISCUSSANTS = ("proposer", "critic", "domain_expert", "user_advocate")


class Speech(Model):
    stance: Literal["propose", "support", "object", "question", "clarify", "synthesize"]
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


class MeetingRecord(Model):
    idea_id: Text = "IDEA-001"
    agenda: list[AgendaItem] = Field(default_factory=list)
    transcript: list[Utterance] = Field(default_factory=list)
    consensus: list[ConsensusRecord] = Field(default_factory=list)
    open_issues: list[OpenIssue] = Field(default_factory=list)
    dissent: list[Dissent] = Field(default_factory=list)


class ExpertAdvice(Model):
    findings: Items


class Risk(Model):
    description: Text
    mitigation: Text


class CostEstimate(Model):
    resources: Items
    basis: Text
    assumptions: Items


OptionId = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_-]*$")]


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


class SolutionDirections(Model):
    options: Annotated[list[OptionDirection], Field(min_length=2, max_length=2)]
    comparison: Items
    recommended_option_id: Text
    recommendation_reason: Text


SOLUTION_SECTIONS = tuple(SolutionOptionDetails.model_fields)


class DecisionLink(Model):
    decision_id: Text
    section_id: Text
    implementation: Text


class MappingRepairEvidence(Model):
    decision_id: Text
    evidence_ids: Items


class MappingRepairAddition(Model):
    decision_id: Text
    section_id: Text
    text: Text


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
    issue_plans: dict[str, IssuePlanDetails] = Field(default_factory=dict)


class ReviewResponse(Model):
    review_id: Text
    section_ids: Items
    change: Text


class SolutionLinks(Model):
    decision_links: list[DecisionLink]
    review_responses: list[ReviewResponse] = Field(default_factory=list)


class SolutionOutline(SolutionLinks):
    options: Annotated[list[SolutionOption], Field(min_length=2)]
    comparison: Items
    recommended_option_id: Text
    recommendation_reason: Text


class SolutionDraft(SolutionOutline):
    issue_plans: list[IssuePlan]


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
    reviews: list[ReviewResult]
    weighted_score: float
    threshold: float
    spread: int
    max_spread: int
    passed: bool
    reasons: list[Text]
    dissent: list[Dissent]
    remediation: list[RemediationItem]
    summary: Text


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
    boundaries: Items


class FunctionalRequirement(FunctionalRequirementContent, RequirementDetails):
    kind: Literal["FR"]


class NonfunctionalRequirementContent(RequirementContent):
    category: Literal["performance", "security", "compatibility", "usability", "reliability",
                      "maintainability", "scalability", "other"]


class NonfunctionalRequirement(NonfunctionalRequirementContent, RequirementDetails):
    kind: Literal["NFR"]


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


class RequirementPlan(Model):
    kind: Literal["FR", "NFR"]
    name: Text
    intent: Text
    source_ids: Items
    solution_sections: Items


class RequirementsPlan(Model):
    items: Annotated[list[RequirementPlan], Field(min_length=2)]


class RequirementsWork(Model):
    version: Version
    proposal_version: Version
    sections: SpecSections | None = None
    scope: SpecScope | None = None
    design: SpecDesign | None = None
    body: SpecBodyWork = Field(default_factory=SpecBodyWork)
    plan: RequirementsPlan | None = None
    requirements: dict[int, RequirementDraft] = Field(default_factory=dict)
    # Accepted when loading snapshots created before single-item generation.
    split_items: set[int] = Field(default_factory=set, exclude=True)


class GateAssessment(Model):
    errors: list[Text]


class SpecValidationWork(Model):
    version: Version
    results: dict[str, GateAssessment] = Field(default_factory=dict)


class MappingValidationWork(Model):
    fingerprint: Text
    results: dict[str, GateAssessment] = Field(default_factory=dict)
    split_batches: set[Text] = Field(default_factory=set)
    required_issue_ids: set[Text] = Field(default_factory=set)
    repair_on_resume: bool = False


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
                    "reject-solution", "cancel"]
    actor: Text
    note: Text
    target: Text
    at: datetime = Field(default_factory=utc_now)


class RequirementsSpec(SpecSections):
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


class Stage(StrEnum):
    INITIALIZED = "INITIALIZED"
    IDEA_CLARIFICATION = "IDEA_CLARIFICATION"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    DISCUSSION = "DISCUSSION"
    CONSENSUS_CHECK = "CONSENSUS_CHECK"
    HUMAN_ESCALATION = "HUMAN_ESCALATION"
    SOLUTION_GENERATION = "SOLUTION_GENERATION"
    SOLUTION_VALIDATION = "SOLUTION_VALIDATION"
    INDEPENDENT_REVIEW = "INDEPENDENT_REVIEW"
    REVIEW_AGGREGATION = "REVIEW_AGGREGATION"
    SOLUTION_REVISION = "SOLUTION_REVISION"
    REQUIREMENTS_GENERATION = "REQUIREMENTS_GENERATION"
    REQUIREMENTS_VALIDATION = "REQUIREMENTS_VALIDATION"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RunMetrics(Model):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_calls: int = 0
    model_failures: int = 0
    invalid_outputs: int = 0
    stage_seconds: dict[str, float] = Field(default_factory=dict)


class FlowState(Model):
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
    pending_reviews: list[ReviewResult] = Field(default_factory=list)
    scorecards: list[Scorecard] = Field(default_factory=list)
    specs: list[RequirementsSpec] = Field(default_factory=list)
    requirements_work: RequirementsWork | None = None
    spec_validation_work: SpecValidationWork | None = None
    human_decisions: list[HumanDecision] = Field(default_factory=list)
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

    @property
    def agenda_item(self) -> AgendaItem | None:
        if self.agenda_index < len(self.meeting.agenda):
            return self.meeting.agenda[self.agenda_index]
        return None
