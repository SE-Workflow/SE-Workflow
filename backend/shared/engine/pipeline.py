"""生成流水线：需求 → 阶段一任务分解 → 阶段二 Agent 编排 → 统一流程图。

真实模式：两阶段都走 LLM；任一步失败且允许 Mock 时自动降级。
Mock 模式：复用规则引擎生成同等结构，保证无 Key 也能完整演示。

降级策略：
- 阶段一失败 → 整个方案回退 Mock，结果页显示降级原因；
- 阶段二失败 → 保留 LLM 分解出的真实任务，编排回退为规则串行；
- 禁止 Mock（LLM_ALLOW_MOCK=false）时，把错误抛给页面 / API 友好展示。
"""

from __future__ import annotations

import logging
import time

from backend.shared.config import Settings, load_settings
from .agent_document import generate_agent_document
from .decompose import DecomposeStage
from .llm_client import LLMClient, LLMError
from .llm_json import StageError, StageResult
from .mock import build_mock
from .orchestrate import OrchestrateStage
from .orchestrator_bridge import (
    ExternalOrchestrationError,
    ExternalOrchestrationResult,
    orchestrate as orchestrate_external,
)
from .schema import build_plan, fallback_orchestration

LOGGER = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    """生成失败，需要展示给用户的错误。"""

    def __init__(self, message: str, *, hint: str = "", detail: str = "", status: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.detail = detail
        self.status = status

    def as_dict(self) -> dict:
        return {"error": self.message, "hint": self.hint, "detail": self.detail, "status": self.status}


def _call_trace(stage: str, result: StageResult, status: str = "ok") -> dict:
    return {
        "stage": stage,
        "status": status,
        "attempts": result.attempts,
        "latency_ms": result.latency_ms,
        "usage": result.usage,
    }


def _failure_trace(stage: str, exc: Exception) -> dict:
    attempts = getattr(exc, "attempts", 0)
    return {
        "stage": stage,
        "status": "error",
        "attempts": attempts,
        "latency_ms": 0,
        "error": getattr(exc, "message", str(exc))[:300],
    }


def _reason(exc: Exception) -> str:
    message = getattr(exc, "message", str(exc))
    hint = getattr(exc, "hint", "")
    return f"{message}{('。' + hint) if hint else ''}"


def generate(
    requirement: str,
    *,
    settings: Settings | None = None,
    force_mock: bool = False,
) -> dict:
    """生成一份可直接 JSON 序列化的统一流程图方案。"""
    raw = (requirement or "").strip()
    if not raw:
        raise PipelineError("请先输入需求内容", hint="可以点击示例快速填充。", status=400)
    if len(raw) > 20000:
        raise PipelineError("需求文本过长（超过 20000 字）", hint="请精简后再试。", status=400)

    settings = settings or load_settings()
    if not force_mock and not settings.configured and not settings.allow_mock:
        raise PipelineError(
            "未配置 LLM_API_KEY，且 LLM_ALLOW_MOCK=false",
            hint="请在 .env 中填入 Key，或把 LLM_ALLOW_MOCK 改为 true 使用 Mock 演示。",
            status=400,
        )

    started = time.perf_counter()
    warnings: list[str] = []
    llm_calls: list[dict] = []
    degraded = False
    degraded_reason = ""
    engine = "llm"

    decomposition: dict
    orchestration: dict
    external_result: ExternalOrchestrationResult | None = None

    use_mock = force_mock or settings.mock_active
    if use_mock:
        engine = "mock"
        decomposition, mock_orchestration = build_mock(raw)
        # Mock 的任务/依赖已经由规则引擎给出；仍交给外部 HEFT 引擎做统一调度，
        # 这样 Mock 结果和正式编排使用同一套指标、阶段与看板。
        try:
            external_result = orchestrate_external(
                raw,
                decomposition["tasks"],
                settings=settings,
                use_llm=False,
                edges=mock_orchestration.get("edges") or [],
            )
            orchestration = external_result.legacy
            warnings.extend(external_result.warnings)
        except ExternalOrchestrationError as exc:
            LOGGER.warning("Mock 模式下外部编排失败，沿用规则编排：%s", exc.message)
            orchestration = mock_orchestration
            warnings.append(f"外部 HEFT 编排不可用，已沿用规则编排：{exc.message}")

        if force_mock:
            warnings.append("已按请求使用 Mock 演示模式（未调用大模型）。")
        elif not settings.configured:
            warnings.append("未检测到 LLM_API_KEY：当前为 Mock 规则演示模式。在 .env 中配置 Key 后重启即可接入真实大模型。")
        else:
            warnings.append("LLM_MOCK_MODE=true：当前强制使用 Mock 演示模式。")
    else:
        client = LLMClient(settings)
        try:
            stage_one = DecomposeStage(client, settings).run(raw)
            decomposition = stage_one.value
            llm_calls.append(_call_trace("decompose", stage_one))
            LOGGER.info(
                "任务分解完成：%s 个任务，%s 次尝试，%s ms",
                len(decomposition["tasks"]),
                stage_one.attempts,
                stage_one.latency_ms,
            )
        except (LLMError, StageError) as exc:
            llm_calls.append(_failure_trace("decompose", exc))
            if not settings.allow_mock:
                raise PipelineError(
                    f"任务分解失败：{_reason(exc)}",
                    hint=getattr(exc, "hint", "") or "如暂时无法调用模型，可在 .env 中设置 LLM_ALLOW_MOCK=true 使用 Mock 演示。",
                    detail=getattr(exc, "raw_text", "")[:800],
                ) from exc
            LOGGER.warning("阶段一失败，回退 Mock：%s", _reason(exc))
            engine = "mock"
            degraded = True
            degraded_reason = f"LLM 任务分解失败，已回退 Mock：{_reason(exc)}"
            warnings.append(degraded_reason)
            decomposition, mock_orchestration = build_mock(raw)
            try:
                external_result = orchestrate_external(
                    raw,
                    decomposition["tasks"],
                    settings=settings,
                    use_llm=False,
                    edges=mock_orchestration.get("edges") or [],
                )
                orchestration = external_result.legacy
                warnings.extend(external_result.warnings)
            except ExternalOrchestrationError as orchestration_exc:
                orchestration = mock_orchestration
                warnings.append(
                    f"外部 HEFT 编排不可用，已沿用规则编排：{orchestration_exc.message}"
                )
        else:
            try:
                external_result = orchestrate_external(
                    raw,
                    decomposition["tasks"],
                    settings=settings,
                    use_llm=True,
                    edges=decomposition.get("edges") or [],
                )
                orchestration = external_result.legacy
                engine = "external-orchestrator"
                warnings.extend(external_result.warnings)
                attempts = int(external_result.meta.get("llm_attempts") or 1)
                latency = int(external_result.meta.get("duration_ms") or 0)
                llm_calls.append(
                    {
                        "stage": "orchestrate",
                        "status": "ok",
                        "engine": "agent-orchestrator",
                        "attempts": attempts,
                        "latency_ms": latency,
                        "usage": {},
                    }
                )
                LOGGER.info(
                    "外部 HEFT 编排完成：%s 条边，%s 个阶段，%s 次 LLM 提示，%s ms",
                    len(orchestration["edges"]),
                    len(orchestration["stages"]),
                    attempts,
                    latency,
                )
            except ExternalOrchestrationError as exc:
                # 外部引擎（含其 LLM 提示）失败时，仍保留原有 LLM 编排作为兜底，
                # 避免用户因为新模块异常而拿不到任何可执行方案。
                LOGGER.warning("外部编排失败，回退原 LLM 编排：%s", exc.message)
                try:
                    stage_two = OrchestrateStage(client, settings).run(raw, decomposition["tasks"])
                    orchestration = stage_two.value
                    engine = "llm-fallback"
                    degraded = True
                    degraded_reason = f"外部 HEFT 编排失败，已回退原 LLM 编排：{exc.message}"
                    warnings.append(degraded_reason)
                    llm_calls.append(_call_trace("orchestrate-fallback", stage_two))
                except (LLMError, StageError) as fallback_exc:
                    llm_calls.append(_failure_trace("orchestrate-fallback", fallback_exc))
                    engine = "llm-fallback"
                    degraded = True
                    degraded_reason = (
                        f"外部 HEFT 编排失败，原 LLM 编排也失败，已回退规则串行："
                        f"{exc.message}；{_reason(fallback_exc)}"
                    )
                    warnings.append(degraded_reason)
                    orchestration = fallback_orchestration(decomposition["tasks"])

    orchestrator_meta = None
    # Mock 模式下只要外部 HEFT 真实执行成功（orchestration 取自 external_result），
    # 就应如实记录编排元信息，便于在结果页证明“模块3 编排了模块2 的任务”。
    # 仅当 HEFT 不可用、external_result 为 None 时才保持为空。
    if external_result is not None:
        orchestrator_meta = {
            "name": "agent-orchestrator",
            "version": "1.2.0",
            "mode": external_result.mode,
            "policy": external_result.plan.policy.value,
            "metrics": external_result.metrics,
            "warnings": list(external_result.warnings),
        }

    plan = build_plan(
        requirement=raw,
        decomposition=decomposition,
        orchestration=orchestration,
        meta={
            "engine": engine,
            "model": settings.model,
            "base_url": settings.base_url,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "degraded": degraded,
            "degraded_reason": degraded_reason,
            "llm_calls": llm_calls,
            "orchestrator": orchestrator_meta,
            "orchestration_config": (
                external_result.meta.get("config") if external_result is not None else None
            ),
            "orchestration_summary": (
                external_result.meta.get("summary") if external_result is not None else ""
            ),
        },
        warnings=warnings,
        orchestration_snapshot=(
            external_result.plan.to_dict() if external_result is not None else None
        ),
    )
    plan["agent_document"] = generate_agent_document(plan)
    return plan
