"""
Interface for advisor tools and the registry that runs them.

A tool is a small read-only lookup against the local database. The LLM client
sends every tool's spec to the model, the model asks for a tool by name, and
ToolRegistry.execute runs it and returns JSON text for the model to read.
Errors are returned to the model as text (is_error=True) so it can retry or
explain, instead of failing the whole chat.

Tools that change data (request_patterns set) are offered only when the user's
latest message matches all their patterns, so the model cannot call them on its
own initiative: for_message() leaves them out of the request otherwise.
"""

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from finance_tracker.constants.advisor_tools import ToolMessages

logger = logging.getLogger(__name__)


def rupees(value: float) -> str:
    """Short rupee amount for summaries: Rs 77.29 L, Rs 2.36 Cr, Rs 48,000."""
    v = float(value or 0)
    if abs(v) >= 1e7:
        return f"Rs {v / 1e7:.2f} Cr"
    if abs(v) >= 1e5:
        return f"Rs {v / 1e5:.2f} L"
    return f"Rs {v:,.0f}"


class ToolError(Exception):
    """Bad input or nothing found. The message goes back to the model."""


@dataclass
class ToolResult:
    content:  str
    is_error: bool = False
    summary:  str | None = None     # one line for progress displays


class AdvisorTool(ABC):
    name:         str = ""
    description:  str = ""
    input_schema: dict = {}
    # Empty: a read-only tool, always offered. Otherwise all must match the user's message.
    request_patterns: tuple[str, ...] = ()

    @property
    def changes_data(self) -> bool:
        return bool(self.request_patterns)

    def requested_in(self, message: str) -> bool:
        return all(re.search(p, message, re.IGNORECASE) for p in self.request_patterns)

    def summarize(self, data: dict | list) -> str | None:
        """One-line description of a result for the progress display (optional)."""
        return None

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}

    @abstractmethod
    def run(self, args: dict) -> dict | list:
        """Return JSON-serialisable data. Raise ToolError for problems the model should see."""


class ToolRegistry:

    def __init__(self, tools: list[AdvisorTool]):
        self._tools = {t.name: t for t in tools}

    def __bool__(self) -> bool:
        return bool(self._tools)

    def for_message(self, message: str) -> "ToolRegistry":
        """The tools to offer for this user message: read tools, plus data-changing
        tools only when the message asks for them."""
        return ToolRegistry([t for t in self._tools.values()
                             if not t.changes_data or t.requested_in(message)])

    def read_only(self) -> "ToolRegistry":
        """Only the tools that never change data (for reports run without a user message)."""
        return ToolRegistry([t for t in self._tools.values() if not t.changes_data])

    def names(self) -> list[str]:
        return list(self._tools)

    def specs(self) -> list[dict]:
        return [t.spec() for t in self._tools.values()]

    def execute(self, name: str, args: dict | None) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(ToolMessages.UNKNOWN_TOOL.format(name=name), is_error=True)
        if not isinstance(args, dict):
            return ToolResult(ToolMessages.BAD_INPUT.format(name=name, error="expected an object"), is_error=True)
        try:
            data = tool.run(args)
        except ToolError as exc:
            return ToolResult(str(exc), is_error=True)
        except Exception as exc:
            logger.exception("Advisor tool %s failed", name)
            return ToolResult(ToolMessages.FAILED.format(name=name, error=exc), is_error=True)
        logger.info("Advisor tool %s(%s) ran", name, args)
        try:
            summary = tool.summarize(data)
        except Exception:       # noqa: BLE001 - a summary must never fail the tool
            summary = None
        # compact JSON: the model reads it the same, and every round re-sends it
        return ToolResult(json.dumps(data, default=str, separators=(",", ":")), summary=summary)
