"""向后兼容入口：模型复核已移至 ``plugins.model_review.review``。"""

from .plugins.model_review.review import review_plan  # noqa: F401

__all__ = ["review_plan"]
