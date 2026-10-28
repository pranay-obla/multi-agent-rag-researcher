"""Per-node trace log: collects routing decisions, LLM calls, tool calls and errors, and streams each
event to the client as it happens (LangGraph custom stream)."""

import time
from dataclasses import dataclass, field

from langgraph.config import get_stream_writer


def _parent_writer():
    try:
        return get_stream_writer()
    except RuntimeError:  # outside a graph run (unit tests, scripts)
        return None


@dataclass
class RunLog:
    """Created inside a graph node, so `writer` is the parent graph's stream writer; middleware running
    inside a worker's own agent graph writes through it too."""

    node: str
    events: list[dict] = field(default_factory=list)
    llm_calls: list[dict] = field(default_factory=list)
    writer: object = field(default_factory=_parent_writer)

    def emit(self, event: dict) -> dict:
        event = {"node": self.node, "t": round(time.time(), 3), **event}
        self.events.append(event)
        if self.writer:
            self.writer(event)
        return event
