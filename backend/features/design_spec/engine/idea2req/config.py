import math
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator

from .schemas import AnalysisProfile, DISCUSSANTS, DecisionMode, Dimension, IdeaField, Model, Reviewer, Text, Topic

ROOT = Path(__file__).resolve().parents[1]


class ModelSettings(Model):
    name: Text = "gpt-4o-mini"
    base_url: str | None = None
    version: str | None = None
    seed: int | None = None
    timeout_seconds: float = Field(default=90, gt=0)
    retries: int = Field(default=2, ge=0, le=5)
    retry_delay_seconds: float = Field(default=0.5, ge=0, le=30)

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str | None) -> str | None:
        if value is not None:
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or not url.hostname:
                raise ValueError("base_url 应为 HTTP(S) 地址")
            if url.username or url.password or url.query or url.fragment:
                raise ValueError("base_url 应使用普通 API 基地址，密钥请通过环境变量提供")
        return value


class WorkflowSettings(Model):
    profile: AnalysisProfile | None = None
    project_kind: Literal["new", "existing"] = "new"
    quick_max_chars: int = Field(default=180, ge=1)
    rigorous_min_chars: int = Field(default=1500, ge=2)
    rigorous_min_documents: int = Field(default=2, ge=1)
    rigorous_min_files: int = Field(default=100, ge=1)
    spec_schema_version: Literal[1, 2] = 2
    mode: Literal["core", "lightweight", "legacy"] = "lightweight"
    completeness_threshold: float = Field(default=0.8, gt=0, le=1)
    required_core_fields: list[IdeaField] = Field(
        default_factory=lambda: [IdeaField.GOALS, IdeaField.TARGET_USERS, IdeaField.SCOPE, IdeaField.SUCCESS_CRITERIA],
        min_length=1,
    )
    max_idea_clarification_rounds: int = Field(default=2, ge=1)
    target_min_topics: int = Field(default=3, ge=0)
    target_max_topics: int = Field(default=5, ge=1)
    allow_topic_expansion: bool = True
    max_discussion_rounds: int = Field(default=3, ge=1)
    max_agenda_messages: int = Field(default=60, ge=1)
    max_agenda_tokens: int = Field(default=2_000_000, ge=1)
    max_agenda_seconds: float = Field(default=900, gt=0)
    decision_mode: DecisionMode = "consensus"
    expert_veto_topics: list[Topic] = Field(default_factory=lambda: [Topic.CONSTRAINTS, Topic.RISKS])
    vote_threshold: float = Field(default=0.67, gt=0.5, le=1)
    vote_weights: dict[str, int] = Field(
        default_factory=lambda: dict(zip(DISCUSSANTS, (1, 1, 2, 1), strict=True))
    )
    max_review_revisions: int = Field(default=2, ge=0)
    max_validation_revisions: int = Field(default=2, ge=0)
    max_design_revisions: int = Field(default=2, ge=0)
    max_issue_attempts: int = Field(default=2, ge=0)
    max_auto_revisions: int = Field(default=6, ge=0)
    max_stalled_revisions: int = Field(default=2, ge=1)
    max_human_reopens: int = Field(default=1, ge=0)
    max_unchanged_rounds: int = Field(default=2, ge=1)
    max_stage_calls: int = Field(default=300, ge=1)
    max_context_chars: int = Field(default=500_000, ge=4000)
    max_output_tokens: int = Field(default=10000, ge=256, le=32768)
    recent_discussion_turns: int = Field(default=4, ge=0)
    full_discussion_context: bool = False
    requirements_semantic_review: bool = False
    # Production gates are enabled by default. This switch is useful for internal dry runs.
    proposal_confirmation: bool = True

    @model_validator(mode="after")
    def valid_topic_targets(self) -> "WorkflowSettings":
        if self.quick_max_chars >= self.rigorous_min_chars:
            raise ValueError("快速分析的字数上限必须低于严格分析的字数下限")
        if self.target_min_topics > self.target_max_topics:
            raise ValueError("议题数量的目标下限不能超过目标上限")
        return self

    @field_validator("required_core_fields")
    @classmethod
    def unique_core_fields(cls, fields: list[IdeaField]) -> list[IdeaField]:
        if len(set(fields)) != len(fields):
            raise ValueError("核心澄清字段不能重复")
        return fields

    @field_validator("vote_weights")
    @classmethod
    def valid_votes(cls, weights: dict[str, int]) -> dict[str, int]:
        if set(weights) != set(DISCUSSANTS) or any(weight <= 0 for weight in weights.values()):
            raise ValueError("投票权重必须覆盖四位讨论成员并且均为正整数")
        return weights


class ReviewSettings(Model):
    default_reviewers: list[Reviewer] = Field(default_factory=lambda: ["product", "technical"])
    partial_revision: bool = True
    partial_recheck: bool = True
    threshold: float = Field(default=3.8, ge=1, le=5)
    max_spread: int = Field(default=2, ge=0, le=4)
    weights: dict[Dimension, float] = Field(default_factory=lambda: dict(zip(
        Dimension, (0.20, 0.25, 0.20, 0.15, 0.20), strict=True
    )))

    @field_validator("default_reviewers")
    @classmethod
    def valid_reviewers(cls, roles: list[Reviewer]) -> list[Reviewer]:
        if len(set(roles)) != len(roles) or not {"product", "technical"} <= set(roles):
            raise ValueError("默认评审须包含互相独立的产品与技术角色，且角色不能重复")
        return roles

    @field_validator("weights")
    @classmethod
    def valid_weights(cls, weights: dict[Dimension, float]) -> dict[Dimension, float]:
        if set(weights) != set(Dimension) or not all(0 < weight <= 1 for weight in weights.values()):
            raise ValueError("应为五个评审维度配置有效的正权重")
        if not math.isclose(math.fsum(weights.values()), 1, rel_tol=0, abs_tol=1e-9):
            raise ValueError("评审权重之和必须为 100%")
        return weights


class ProposalSettings(Model):
    max_option_count: int = Field(default=2, ge=1, le=2)


class Settings(Model):
    model: ModelSettings = Field(default_factory=ModelSettings)
    workflow: WorkflowSettings = Field(default_factory=WorkflowSettings)
    proposal: ProposalSettings = Field(default_factory=ProposalSettings)
    review: ReviewSettings = Field(default_factory=ReviewSettings)

    @classmethod
    def for_run(cls, configuration: dict) -> "Settings":
        # Snapshots created before workflow modes must resume with their original rules.
        workflow = {"mode": "legacy", "spec_schema_version": 1} | configuration.get("workflow", {})
        # Some archived Studio snapshots carry job-specific timeouts and a
        # larger token limit. Keep the stored configuration intact.
        model = dict(configuration.get("model", {}))
        model.pop("job_timeouts", None)
        if workflow.get("max_output_tokens") == 50_000:
            workflow = ArchivedWorkflowSettings.model_validate(workflow)
        return cls.model_validate(configuration | {"workflow": workflow, "model": model})

    @model_validator(mode="after")
    def valid_times(self) -> "Settings":
        values = (self.model.timeout_seconds, self.model.retry_delay_seconds, self.workflow.max_agenda_seconds)
        if not all(map(math.isfinite, values)):
            raise ValueError("时间配置必须为有限数值")
        return self


class ArchivedWorkflowSettings(WorkflowSettings):
    max_output_tokens: int = Field(ge=256, le=50_000)


def load_settings(path: Path) -> Settings:
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    settings = Settings.model_validate({} if data is None else data).model_dump()
    # 独立运行时用 MODEL_*；接入主项目时允许直接复用根目录 .env 的 LLM_*。
    for env_names, field in (
        (("MODEL_NAME", "LLM_MODEL"), "name"),
        (("MODEL_BASE_URL", "LLM_BASE_URL"), "base_url"),
    ):
        value = next((os.getenv(name) for name in env_names if os.getenv(name)), "")
        if value:
            settings["model"][field] = value
    return Settings.model_validate(settings)


def load_environment() -> None:
    # 项目根目录 .env 是主项目的用户配置；功能内 engine/.env 保留给独立运行。
    root_env = Path(__file__).resolve().parents[5] / ".env"
    if root_env.is_file():
        load_dotenv(root_env)
    load_dotenv(ROOT / ".env")


def api_key() -> str | None:
    return (
        os.getenv("MODEL_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("LLM_API_KEY")
    )
