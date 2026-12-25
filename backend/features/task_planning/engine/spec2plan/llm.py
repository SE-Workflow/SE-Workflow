"""向后兼容入口：LLM 客户端已移至 ``plugins.model_review.client``。"""

from .plugins.model_review.client import (  # noqa: F401
    LLMError,
    chat_completion,
    model_endpoint,
    parse_json_object,
)

__all__ = ["LLMError", "chat_completion", "model_endpoint", "parse_json_object"]
