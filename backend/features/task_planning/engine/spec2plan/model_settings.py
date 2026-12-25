"""向后兼容入口：模型设置已移至 ``plugins.model_review``。"""

from .plugins.model_review.settings import (  # noqa: F401
    ModelSettingsError,
    ModelSettingsStore,
    default_settings_dir,
)

__all__ = ["ModelSettingsError", "ModelSettingsStore", "default_settings_dir"]
