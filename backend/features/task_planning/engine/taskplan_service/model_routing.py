"""Purpose routing for the shared encrypted model provider store."""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime
from typing import Any

from spec2plan.plugins.model_review.client import MAX_OUTPUT_TOKENS
from spec2plan.plugins.model_review.settings import (
    ModelSettingsError,
    ModelSettingsStore,
)

ROUTING_FORMAT = "spec2plan-model-routing-v1"
ROUTING_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")

PURPOSE_CATALOG: dict[str, dict[str, Any]] = {
    "spec_semantic_review": {"label": "设计语义审查", "description": "核对需求、设计和可验证验收。"},
    "task_graph_generation": {"label": "任务图生成", "description": "直接生成完整任务图。"},
    "task_graph_revision": {"label": "任务图修订", "description": "按审查问题或人工要求返回完整修订图。"},
    "task_graph_review": {"label": "任务图独立审查", "description": "独立请求复核任务图，阻塞问题禁止排期。"},
    "blocking_repair": {
        "label": "阻塞修复提案",
        "description": "任一阶段阻塞后生成待人工确认的修复提案，或向人工提问。",
    },
    "spec_insights": {
        "label": "规格理解与澄清",
        "description": "抽取候选需求、验收缺口和规格歧义；只作为提案，不写回 TaskPlan。",
    },
    "plan_review": {
        "label": "独立计划评审",
        "description": "在确定性计划生成后找漏项、假依赖和弱验收；不改变审计分数或任务图。",
    },
}

_ALLOWED_SPECIAL_PROVIDERS = {"auto", "env"}
_ROUTE_FIELDS = {"provider_id", "model", "temperature", "max_tokens", "timeout_seconds"}


class ModelRoutingError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _text(value: Any, field: str, *, maximum: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ModelRoutingError(400, "invalid_field_type", f"{field} 必须是字符串。")
    if len(value) > maximum:
        raise ModelRoutingError(400, "field_too_long", f"{field} 超过 {maximum} 字符。")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ModelRoutingError(400, "invalid_field", f"{field} 包含控制字符。")
    result = value.strip()
    if required and not result:
        raise ModelRoutingError(400, "empty_field", f"{field} 不能为空。")
    return result


def _default_state() -> dict[str, Any]:
    return {
        "revision": 0,
        "purposes": {purpose: {"provider_id": "auto"} for purpose in PURPOSE_CATALOG},
    }


class ModelRoutingStore:
    def __init__(self, settings: ModelSettingsStore | None = None):
        self.settings = settings or ModelSettingsStore()
        self.path = self.settings.directory / "model-routing.json"
        self._lock = threading.RLock()
        self._state: dict[str, Any] | None = None

    # ------------------------------------------------------------------ storage
    def _load(self) -> dict[str, Any]:
        if self._state is not None:
            return self._state
        if not self.path.is_file():
            self._state = _default_state()
            return self._state
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelRoutingError(500, "routing_unreadable", f"模型路由配置无法读取：{exc}") from exc
        if not isinstance(payload, dict):
            raise ModelRoutingError(500, "routing_format", "模型路由配置必须是 JSON 对象。")
        unknown = set(payload) - {"format", "revision", "purposes", "updated_at"}
        if unknown:
            raise ModelRoutingError(400, "unknown_field", "存在未知字段：" + "、".join(sorted(unknown)))
        if payload.get("format") != ROUTING_FORMAT:
            raise ModelRoutingError(500, "routing_format", "模型路由配置格式不受支持。")
        revision = payload.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ModelRoutingError(500, "routing_revision", "模型路由版本无效。")
        raw_purposes = payload.get("purposes")
        if not isinstance(raw_purposes, dict):
            raise ModelRoutingError(500, "routing_purposes", "purposes 必须是对象。")
        purposes = self._validate_purposes(raw_purposes)
        self._state = {
            "revision": revision,
            "purposes": purposes,
            "updated_at": str(payload.get("updated_at") or ""),
        }
        return self._state

    def reload(self) -> None:
        with self._lock:
            self._state = None

    def _provider_ids(self) -> set[str]:
        view = self.settings.view()
        return {str(row.get("id") or "") for row in view.get("providers") or []}

    def _validate_purposes(self, raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
        unknown = set(raw) - set(PURPOSE_CATALOG)
        if unknown:
            raise ModelRoutingError(400, "unknown_purpose", "未知用途：" + "、".join(sorted(unknown)))
        provider_ids = self._provider_ids()
        result = {purpose: {"provider_id": "auto"} for purpose in PURPOSE_CATALOG}
        for purpose, value in raw.items():
            if not isinstance(value, dict):
                raise ModelRoutingError(400, "invalid_route", f"{purpose} 路由必须是对象。")
            extra = set(value) - _ROUTE_FIELDS
            if extra:
                raise ModelRoutingError(400, "unknown_field", "路由存在未知字段：" + "、".join(sorted(extra)))
            provider_id = _text(value.get("provider_id", "auto"), "provider_id", maximum=64)
            if provider_id not in _ALLOWED_SPECIAL_PROVIDERS and provider_id not in provider_ids:
                raise ModelRoutingError(400, "provider_not_found", f"模型服务 {provider_id} 不存在。")
            row: dict[str, Any] = {"provider_id": provider_id}
            if value.get("model") not in (None, ""):
                row["model"] = _text(value.get("model"), "model", maximum=200)
            for key, cast, minimum, maximum in (
                ("temperature", float, 0.0, 2.0),
                ("max_tokens", int, 1, MAX_OUTPUT_TOKENS),
                ("timeout_seconds", int, 5, 600),
            ):
                if value.get(key) is None:
                    continue
                try:
                    number = cast(value[key])
                except (TypeError, ValueError) as exc:
                    raise ModelRoutingError(400, "invalid_route_option", f"{purpose}.{key} 必须是数字。") from exc
                if not minimum <= number <= maximum:
                    raise ModelRoutingError(
                        400,
                        "invalid_route_option",
                        f"{purpose}.{key} 超出范围 {minimum}-{maximum}。",
                    )
                row[key] = number
            result[purpose] = row
        return result

    def view(self) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            settings_view = self.settings.view()
            return {
                "revision": state["revision"],
                "updated_at": state.get("updated_at", ""),
                "purposes": state["purposes"],
                "catalog": PURPOSE_CATALOG,
                "providers": settings_view.get("providers") or [],
                "active_provider": settings_view.get("active_provider"),
                "settings_revision": settings_view.get("revision"),
                "settings_path": settings_view.get("settings_path"),
                "routing_path": str(self.path),
            }

    def save(self, payload: Any) -> dict[str, Any]:
        with self._lock:
            if not isinstance(payload, dict):
                raise ModelRoutingError(400, "invalid_object", "请求必须是 JSON 对象。")
            unknown = set(payload) - {"revision", "purposes"}
            if unknown:
                raise ModelRoutingError(400, "unknown_field", "存在未知字段：" + "、".join(sorted(unknown)))
            if "revision" not in payload or "purposes" not in payload:
                raise ModelRoutingError(400, "missing_field", "需要 revision 和 purposes。")
            revision = payload["revision"]
            if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
                raise ModelRoutingError(400, "invalid_revision", "revision 必须是非负整数。")
            current = self._load()
            if revision != current["revision"]:
                raise ModelRoutingError(409, "routing_conflict", "模型路由已被修改，请刷新后重试。")
            raw_purposes = payload.get("purposes")
            if not isinstance(raw_purposes, dict):
                raise ModelRoutingError(400, "routing_purposes", "purposes 必须是对象。")
            purposes = self._validate_purposes(raw_purposes)
            next_state = {
                "revision": current["revision"] + 1,
                "purposes": purposes,
                "updated_at": _now(),
            }
            self.settings.directory.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(f".model-routing-{secrets.token_hex(8)}.tmp")
            try:
                temp.write_text(
                    json.dumps(
                        {
                            "format": ROUTING_FORMAT,
                            "revision": next_state["revision"],
                            "purposes": purposes,
                            "updated_at": next_state["updated_at"],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                os.replace(temp, self.path)
            except OSError as exc:
                temp.unlink(missing_ok=True)
                raise ModelRoutingError(500, "routing_write_failed", f"模型路由写入失败：{exc}") from exc
            self._state = next_state
            return self.view()

    def resolve(self, purpose: str, provider_id: str | None = None) -> dict[str, Any]:
        """Resolve a purpose to a provider, with no secret material in errors."""
        if purpose not in PURPOSE_CATALOG:
            raise ModelRoutingError(400, "unknown_purpose", f"未知用途：{purpose}")
        with self._lock:
            state = self._load()
        selected = str(provider_id or "").strip() or str(
            (state["purposes"].get(purpose) or {}).get("provider_id") or "auto"
        )
        try:
            if selected == "auto":
                provider = self.settings.resolve(None)
                if provider is None and purpose in {"spec_semantic_review", "task_graph_generation",
                                                     "task_graph_revision", "task_graph_review",
                                                     "blocking_repair"}:
                    provider = self.settings.environment_provider()
            else:
                provider = self.settings.resolve(selected)
        except ModelSettingsError as exc:
            raise ModelRoutingError(exc.status, exc.code, exc.message) from exc
        if provider is None:
            raise ModelRoutingError(
                409,
                "model_not_configured",
                "没有可用的模型服务；请先在 /api/v1/model-providers 配置并提供 API Key。",
            )
        route = dict(state["purposes"].get(purpose) or {})
        if str(provider.get("id") or "") == selected or selected == "auto":
            for key in ("model", "temperature", "max_tokens", "timeout_seconds"):
                if route.get(key) is not None:
                    provider[key] = route[key]
        return provider


__all__ = [
    "ModelRoutingError",
    "ModelRoutingStore",
    "PURPOSE_CATALOG",
    "ROUTING_FORMAT",
]
