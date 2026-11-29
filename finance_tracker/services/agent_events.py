"""
AgentEvent: one progress update from an agent run (see constants/agent_events.py).
The LLM client emits them through an `on_event` callback; the Rebalance stream
endpoint forwards them to the page as JSON lines.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass


@dataclass
class AgentEvent:
    type:    str
    tool:    str | None = None
    text:    str | None = None
    summary: str | None = None
    ok:      bool | None = None
    round:   int | None = None
    input:   dict | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


EventSink = Callable[[AgentEvent], None]


def emit(sink: EventSink | None, event: AgentEvent) -> None:
    """Send an event if anyone listens; a failing listener never stops the agent."""
    if sink is None:
        return
    try:
        sink(event)
    except Exception:       # noqa: BLE001 - progress display must not break the run
        pass
