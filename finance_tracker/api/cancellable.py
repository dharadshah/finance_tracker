"""
Runs a blocking job (an advisor chat) in a worker thread while watching for
Stop. The job is stopped when either:
- the page calls POST /api/advisor/cancel/{request_id}, or
- the browser drops the HTTP request (the page aborts it when Stop is pressed).
"""

import asyncio
from collections.abc import Callable
from typing import TypeVar

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from finance_tracker.constants.advisor_chat import CANCEL_POLL_SECONDS
from finance_tracker.services.cancellation import CancelToken, registry

T = TypeVar("T")


async def run_cancellable(http_request: Request, request_id: str | None,
                          job: Callable[[CancelToken], T]) -> T:
    token = registry.register(request_id)
    try:
        task = asyncio.ensure_future(run_in_threadpool(job, token))
        while True:
            done, _ = await asyncio.wait({task}, timeout=CANCEL_POLL_SECONDS)
            if done:
                return task.result()
            if not token.cancelled and await http_request.is_disconnected():
                token.cancel()
    finally:
        registry.release(token)
