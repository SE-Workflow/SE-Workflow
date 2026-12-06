import math
import os
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator

from .schemas import DISCUSSANTS, DecisionMode, Dimension, Model, Text, Topic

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
    completeness_threshold: float = Field(default=0.8, gt=0, le=1)
    max_discussion_rounds: int = Field(default=3, ge=1)
    max_agenda_messages: int = Field(default=60, ge=1)
    max_agenda_tokens: int = Field(default=200_000, ge=1)
    max_agenda_seconds: float = Field(default=900, gt=0)
    decision_mode: DecisionMode = "consensus"
    expert_veto_topics: list[Topic] = Field(default_factory=lambda: [Topic.CONSTRAINTS, Topic.RISKS])
    vote_threshold: float = Field(default=0.67, gt=0.5, le=1)
    vote_weights: dict[str, int] = Field(
        default_factory=lambda: dict(zip(DISCUSSANTS, (1, 1, 2, 1), strict=True))
    )
    max_review_revisions: int = Field(default=3, ge=0)
    max_validation_revisions: int = Field(default=2, ge=0)

    @field_validator("vote_weights")
    @classmethod
    def valid_votes(cls, weights: dict[str, int]) -> dict[str, int]:
        if set(weights) != set(DISCUSSANTS) or any(weight <= 0 for weight in weights.values()):
            raise ValueError("投票权重必须覆盖四位讨论成员并且均为正整数")
        return weights


class ReviewSettings(Model):
    threshold: float = Field(default=3.8, ge=1, le=5)
    max_spread: int = Field(default=2, ge=0, le=4)
    weights: dict[Dimension, float] = Field(default_factory=lambda: dict(zip(
        Dimension, (0.20, 0.25, 0.20, 0.15, 0.20), strict=True
    )))

    @field_validator("weights")
    @classmethod
    def valid_weights(cls, weights: dict[Dimension, float]) -> dict[Dimension, float]:
        if set(weights) != set(Dimension) or not all(0 < weight <= 1 for weight in weights.values()):
            raise ValueError("应为五个评审维度配置有效的正权重")
        if not math.isclose(math.fsum(weights.values()), 1, rel_tol=0, abs_tol=1e-9):
            raise ValueError("评审权重之和必须为 100%")
        return weights


class Settings(Model):
    model: ModelSettings = Field(default_factory=ModelSettings)
    workflow: WorkflowSettings = Field(default_factory=WorkflowSettings)
    review: ReviewSettings = Field(default_factory=ReviewSettings)

    @model_validator(mode="after")
    def valid_times(self) -> "Settings":
        values = (self.model.timeout_seconds, self.model.retry_delay_seconds, self.workflow.max_agenda_seconds)
        if not all(map(math.isfinite, values)):
            raise ValueError("时间配置必须为有限数值")
        return self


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
    # 根目录 .env 是主项目唯一的用户配置；01idea2req_project/.env 仅保留给独立运行。
    root_env = ROOT.parent / ".env"
    if root_env.is_file():
        load_dotenv(root_env)
    load_dotenv(ROOT / ".env")


def api_key() -> str | None:
    return (
        os.getenv("MODEL_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("LLM_API_KEY")
    )
