"""
Streams an agent run to the page as JSON lines: round, thinking, text,
tool_started, tool_done, then one report or error line. Closing the connection
(the page's Stop button) stops the agent. Used by the MF and stock rebalance pages.

    return stream_agent(http_request, lambda token, on_event: build_report(...), map_error)

The job runs in a worker thread and returns the report as a JSON-ready dict.
map_error turns an exception into (HTTP status, message), or None for a bug.
"""

import asyncio
import json
import logging
import queue
from collections.abc import Callable

from fastapi import Request
from fastapi.responses import StreamingResponse

from finance_tracker.constants.agent_events import STREAM_MEDIA_TYPE, STREAM_POLL_SECONDS, AgentEventType
from finance_tracker.services.agent_events import AgentEvent, EventSink
from finance_tracker.services.cancellation import CancelToken
from finance_tracker.services.cancellation import registry as cancel_registry

logger = logging.getLogger(__name__)

AgentJob = Callable[[CancelToken, EventSink], dict]
ErrorMapper = Callable[[Exception], tuple[int, str] | None]


def stream_agent(http_request: Request, job: AgentJob, map_error: ErrorMapper) -> StreamingResponse:
    events: queue.Queue = queue.Queue()
    token = cancel_registry.register(None)
    done = object()

    def run() -> None:
        try:
            report = job(token, events.put)
            events.put(AgentEvent(AgentEventType.REPORT, text=json.dumps(report, default=str)))
        except Exception as exc:                      # noqa: BLE001 - reported to the page below
            mapped = map_error(exc)
            if mapped is None:
                logger.exception("Agent run failed")
                mapped = (500, str(exc))
            events.put(AgentEvent(AgentEventType.ERROR, ok=False, summary=mapped[1], round=mapped[0]))
        finally:
            events.put(done)

    async def lines():
        asyncio.get_running_loop().run_in_executor(None, run)
        try:
            finished = False
            while not finished:
                batch = []
                while True:
                    try:
                        item = events.get_nowait()
                    except queue.Empty:
                        break
                    if item is done:
                        finished = True
                        break
                    batch.append(item)
                for line in coalesce(batch):
                    yield line
                if not finished:
                    if await http_request.is_disconnected():
                        break
                    await asyncio.sleep(STREAM_POLL_SECONDS)
        finally:
            token.cancel()          # stops the agent if the page went away; no-op when it finished
            cancel_registry.release(token)

    return StreamingResponse(lines(), media_type=STREAM_MEDIA_TYPE)


def coalesce(batch: list) -> list[str]:
    """JSON lines for a batch of events, merging runs of thinking or text chunks."""
    out: list[dict] = []
    for e in batch:
        if e.type == AgentEventType.REPORT:
            out.append({"type": e.type, "report": json.loads(e.text)})
            continue
        if e.type == AgentEventType.ERROR:
            out.append({"type": e.type, "status": e.round, "detail": e.summary})
            continue
        d = e.as_dict()
        if out and e.type in (AgentEventType.THINKING, AgentEventType.TEXT) and out[-1]["type"] == e.type:
            out[-1]["text"] += d.get("text", "")
        else:
            out.append(d)
    return [json.dumps(d, default=str) + "\n" for d in out]
