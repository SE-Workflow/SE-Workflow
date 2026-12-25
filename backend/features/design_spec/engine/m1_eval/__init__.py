"""Offline M1 evaluation boundary. Only the test runner should import this package."""
from .cases import Case, load_cases
from .scoring import score

__all__ = ["Case", "load_cases", "score"]
