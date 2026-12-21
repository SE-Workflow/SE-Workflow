"""Shared formal generation service. V1 offline imports remain available for old SDK clients."""

from .graph_workflow import Workflow, initial
from .legacy_preview import (  # noqa: F401  V1 synchronous SDK compatibility
    _verification_map,
    available,
    generate_from_handoff,
    generate_from_spec,
)


def advance_workflow(state, request, base=None, **context):
    """Run the reserved transition. The store persists progress before every long-running step."""
    return Workflow(**context).run(state, request, base)


def start_workflow(payload, *, generate=True, **context):
    """Run strict input gates and, when requested, generate up to human confirmation."""
    request = {"action": "new", "input": payload, "generate": generate}
    return advance_workflow(initial(None, request), request, **context)
