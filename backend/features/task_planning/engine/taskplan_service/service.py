"""Shared M5 V2 formal workflow service."""

from .graph_workflow import Workflow, initial


def available() -> bool:
    """V2 工作流依赖是否可用。"""
    try:
        from . import graph_contract, graph_workflow  # noqa: F401
    except ImportError:  # pragma: no cover - 安装损坏时的兜底
        return False
    return True


def advance_workflow(state, request, base=None, **context):
    """Run the reserved transition. The store persists progress before every long-running step."""
    return Workflow(**context).run(state, request, base)


def start_workflow(payload, *, generate=True, **context):
    """Run strict input gates and, when requested, generate up to human confirmation."""
    request = {"action": "new", "input": payload, "generate": generate}
    return advance_workflow(initial(None, request), request, **context)