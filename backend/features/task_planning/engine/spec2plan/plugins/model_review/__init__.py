"""模型复核可选插件。

顶层符号按需延迟加载，避免 M5 V2 仅使用 ``client`` 与 ``settings`` 时
连带导入 V1 离线复核模块 ``review.py``。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "LLMError": (".client", "LLMError"),
    "chat_completion": (".client", "chat_completion"),
    "parse_json_object": (".client", "parse_json_object"),
    "review_plan": (".review", "review_plan"),
    "ModelSettingsError": (".settings", "ModelSettingsError"),
    "ModelSettingsStore": (".settings", "ModelSettingsStore"),
    "default_settings_dir": (".settings", "default_settings_dir"),
}

if TYPE_CHECKING:
    from .client import LLMError, chat_completion, parse_json_object
    from .review import review_plan
    from .settings import ModelSettingsError, ModelSettingsStore, default_settings_dir

__all__ = [
    "LLMError",
    "ModelSettingsError",
    "ModelSettingsStore",
    "chat_completion",
    "default_settings_dir",
    "parse_json_object",
    "review_plan",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, attr)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
