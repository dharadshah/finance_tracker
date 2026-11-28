"""
Cancellation for long-running requests (advisor chats).

The page sends a request_id with each chat request. Pressing Stop calls the
cancel endpoint with that id (and also drops the HTTP request); the work in
progress checks its CancelToken between steps and while streaming the LLM
answer, and stops as soon as it sees the flag.
"""

import threading
import uuid


class OperationCancelled(Exception):
    """Raised inside a worker when its token has been cancelled."""


class CancelToken:

    def __init__(self, request_id: str):
        self.request_id = request_id
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise OperationCancelled(self.request_id)


class CancellationRegistry:
    """Tokens of requests currently running, by request id."""

    def __init__(self):
        self._tokens: dict[str, CancelToken] = {}
        self._lock = threading.Lock()

    def register(self, request_id: str | None = None) -> CancelToken:
        token = CancelToken(request_id or uuid.uuid4().hex)
        with self._lock:
            self._tokens[token.request_id] = token
        return token

    def cancel(self, request_id: str) -> bool:
        with self._lock:
            token = self._tokens.get(request_id)
        if token is None:
            return False
        token.cancel()
        return True

    def release(self, token: CancelToken) -> None:
        with self._lock:
            if self._tokens.get(token.request_id) is token:
                del self._tokens[token.request_id]


registry = CancellationRegistry()
