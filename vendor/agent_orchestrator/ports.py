"""端口（Ports）与可调配置。

采用六边形架构（Hexagonal Architecture）：编排核心只依赖抽象端口，不依赖
任何具体 LLM SDK / Web 框架。宿主程序把自己的客户端适配成 ``LLMPort``
即可注入，纯算法模式则完全不需要该端口。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from .network import NetworkModel


@runtime_checkable
class LLMPort(Protocol):
    """大模型对话端口。

    宿主侧只需提供一个满足该签名的对象（同步、输入消息列表、返回文本）。
    原项目 ``LLMClient`` 可通过 ``adapters.LLMClientAdapter`` 适配注入。
    """

    def complete(
        self,
        messages: list[dict],
        *,
        json_mode: bool = True,
        temperature: float = 0.2,
        max_tokens: int = 5000,
    ) -> str:
        """完成一次对话，返回模型生成的文本内容。"""
        ...


@dataclass
class WeightProfile:
    """Score 阶段各维度权重，总和不强制为 1，内部会归一化。

    工业调度中 EFT 通常是主导项，其余维度用于在多个候选 EFT 接近时破并。
    """

    eft: float = 0.55
    skill: float = 0.20
    locality: float = 0.15
    balance: float = 0.10
    cost: float = 0.0          # 成本维度默认 0（向后兼容），多目标时可调高

    def normalized(self) -> dict[str, float]:
        values = [self.eft, self.skill, self.locality, self.balance, self.cost]
        if any(float(value) < 0 for value in values):
            raise ValueError("评分权重不能为负数")
        total = sum(values)
        if total <= 0:
            return {
                "eft": 1.0, "skill": 0.0, "locality": 0.0,
                "balance": 0.0, "cost": 0.0,
            }
        return {
            "eft": self.eft / total,
            "skill": self.skill / total,
            "locality": self.locality / total,
            "balance": self.balance / total,
            "cost": self.cost / total,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "WeightProfile":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            eft=float(raw.get("eft", 0.55)),
            skill=float(raw.get("skill", 0.20)),
            locality=float(raw.get("locality", 0.15)),
            balance=float(raw.get("balance", 0.10)),
            cost=float(raw.get("cost", 0.0)),
        )


@dataclass
class OrchestrationConfig:
    """编排器的全局配置：权重、阈值、通信成本与策略开关。"""

    weights: WeightProfile = field(default_factory=WeightProfile)
    # 技能匹配的最低准入阈值；低于该值的 Agent 在 Filter 阶段被淘汰
    min_skill_score: float = 0.35
    # 跨 Agent 交接的固定通信成本（人天），同 Agent 交接为 0
    communication_cost: float = 0.5
    # 通信网络模型：显式 Agent 对延迟矩阵；为 None 时用 communication_cost 兜底
    network: NetworkModel | None = None
    # 尊重任务分解建议 Agent 的 EFT 容忍度：建议方案 EFT 不超过最优 EFT × (1+该值) 即沿用
    suggestion_tolerance: float = 0.15
    # 是否启用先验 Agent 强制沿用；False 时纯按多维加权总分选择（多目标探索用）
    honor_suggestion: bool = True
    # 当所有 Agent 都被过滤时是否放宽准入（fail-open），保证调度一定可完成
    fail_open: bool = True
    # 截止期处理：True 为硬约束（优先排除超期候选），False 为软约束（选最优并告警）
    enforce_deadline: bool = False
    # 是否对依赖边做传递规约（让图更清爽，不改变可达性）。
    # 默认关闭：任务分解/LLM 给出的显式依赖是审计依据，真实路径也都传 False；
    # 旧默认 True 与所有实际调用不一致，会让“同一个计划两种边集”。
    reduce_edges: bool = False
    # 阶段命名模板（可被宿主覆盖）
    stage_name_prefix: str = "阶段"

    def effective_network(self) -> NetworkModel:
        """返回实际生效的网络模型：显式矩阵优先，否则用固定通信成本兜底。"""
        if self.network is not None:
            return self.network
        return NetworkModel(default_latency=self.communication_cost)

    def to_dict(self) -> dict:
        return {
            "weights": self.weights.normalized(),
            "min_skill_score": self.min_skill_score,
            "communication_cost": self.communication_cost,
            "network": self.network.to_dict() if self.network else None,
            "suggestion_tolerance": self.suggestion_tolerance,
            "honor_suggestion": self.honor_suggestion,
            "fail_open": self.fail_open,
            "enforce_deadline": self.enforce_deadline,
            "reduce_edges": self.reduce_edges,
            "stage_name_prefix": self.stage_name_prefix,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "OrchestrationConfig":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            weights=WeightProfile.from_dict(raw.get("weights")),
            min_skill_score=float(raw.get("min_skill_score", 0.35)),
            communication_cost=float(raw.get("communication_cost", 0.5)),
            network=NetworkModel.from_dict(
                raw.get("network"),
                default_latency=float(raw.get("communication_cost", 0.5)),
            ),
            suggestion_tolerance=float(raw.get("suggestion_tolerance", 0.15)),
            honor_suggestion=bool(raw.get("honor_suggestion", True)),
            fail_open=bool(raw.get("fail_open", True)),
            enforce_deadline=bool(raw.get("enforce_deadline", False)),
            reduce_edges=bool(raw.get("reduce_edges", False)),
            stage_name_prefix=str(raw.get("stage_name_prefix") or "阶段"),
        )


DEFAULT_CONFIG = OrchestrationConfig()


def is_llm_port(obj: Any) -> bool:
    """运行时判断对象是否满足 LLMPort 协议。"""
    return isinstance(obj, LLMPort)
