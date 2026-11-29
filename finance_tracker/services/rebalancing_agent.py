"""
Rebalance agent for the Rebalance page. It starts with no portfolio data and
calls its tools in order: targets (asset classes and buckets inside equity),
holdings, a NAV refresh when the NAVs are more than a day old, the FIFO tax
position and fund performance. It then writes a JSON report, parsed here with
tolerant field readers for the page.
"""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from finance_tracker.constants.advisor_chat import ChatRole, AdvisorMessages
from finance_tracker.constants.advisor_tools import ToolName
from finance_tracker.constants.llm import ANTHROPIC_SUMMARIZED_THINKING
from finance_tracker.constants.rebalancing import (
    AGENT_MAX_TOOL_ROUNDS,
    ALLOCATION_ACTIONS,
    NAV_MAX_AGE_DAYS,
    REBALANCE_AGENT_PROMPT,
    REBALANCE_AGENT_RULES,
    REBALANCE_AGENT_SCHEMA,
    REBALANCE_AGENT_TASK,
    DEFAULT_ALLOCATION_ACTION,
    DEFAULT_CONFIDENCE,
    DEFAULT_FUND_ACTION,
    DEFAULT_URGENCY,
    FUND_ACTIONS,
    REPORT_MAX_TOKENS,
    URGENCIES,
    RebalanceMessages,
)
from finance_tracker.services.advisor_chat_service import (
    AdvisorCancelled,
    AdvisorError,
    AdvisorUnavailableError,
    tax_placeholders,
)
from finance_tracker.services.advisor_tools import ToolRegistry, rebalance_agent_tools
from finance_tracker.services.agent_events import EventSink
from finance_tracker.services.cancellation import CancelToken
from finance_tracker.services.llm_client import (
    LLMCallError,
    LLMCancelled,
    LLMClient,
    LLMConfigError,
    get_llm_client,
)

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Output data classes
# ------------------------------------------------------------------

@dataclass
class FundRecommendation:
    action:        str          # HOLD / SWITCH / EXIT / ADD / REDUCE
    fund_name:     str
    folio:         str | None
    reason:        str
    urgency:       str          # high / medium / low
    tax_note:      str | None
    switch_to:     str | None   # if action == SWITCH


@dataclass
class AllocationAction:
    asset_class:   str
    current_pct:   float
    target_pct:    float
    gap_pct:       float
    action:        str          # INCREASE / DECREASE / MAINTAIN
    how:           str          # plain English — what to buy/sell


@dataclass
class RebalancingReport:
    owner:               str
    report_date:         date
    confidence_score:    int         # 0–100
    executive_summary:   str
    key_issues:          list[str]
    fund_recommendations: list[FundRecommendation]
    allocation_actions:  list[AllocationAction]
    advisor_explanation: str         # full narrative
    warnings:            list[str] = field(default_factory=list)
    agent_steps:         list[str] = field(default_factory=list)   # tools called, in order
    nav_refreshed:       bool = False
    model:               str = ""


# ------------------------------------------------------------------
# Agent
# ------------------------------------------------------------------

class RebalanceError(Exception):
    """The report could not be produced; the message says why."""


def parse_report_json(text: str) -> dict:
    """The JSON object in the reply, ignoring code fences or a sentence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise RebalanceError(RebalanceMessages.NO_JSON)
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise RebalanceError(RebalanceMessages.BAD_JSON.format(error=exc)) from exc
    if not isinstance(data, dict):
        raise RebalanceError(RebalanceMessages.NO_JSON)
    return data


# -- tolerant field readers: the model's JSON is not always exactly as asked ----

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _text(value, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, dict):          # e.g. {"issue": "..."} instead of a string
        return "; ".join(f"{v}" for v in value.values() if v is not None)
    return str(value).strip()


def _optional_text(value) -> str | None:
    text = _text(value)
    return text if text and text.lower() not in ("null", "none", "n/a") else None


def _number(value, default: float = 0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = _NUMBER.search(_text(value).replace(",", ""))
    return float(match.group()) if match else default


def _choice(value, options: tuple[str, ...], default: str) -> str:
    text = _text(value)
    return next((o for o in options if o.lower() == text.lower()), default)


def _list(value) -> list:
    return value if isinstance(value, list) else []


class RebalancingAgent:
    """Tool-calling agent: it gathers targets, holdings, NAVs, tax and performance through
    its tools (rebalance_agent_tools) and writes the report from what they return."""

    def __init__(self, client: LLMClient | None = None, tools: ToolRegistry | None = None,
                 today: Callable[[], date] = date.today):
        self._client = client
        self._tools = tools
        self._today = today

    def generate_report(self, owner: str, cancel: CancelToken | None = None,
                        on_event: EventSink | None = None) -> RebalancingReport:
        """Raises AdvisorError (setup problem), AdvisorUnavailableError (LLM call failed)
        or RebalanceError (reply unusable), each with a message for the page."""
        client = self._get_client()
        if not client.supports_tools:
            raise RebalanceError(RebalanceMessages.NO_TOOLS)
        tools = self._tools if self._tools is not None else rebalance_agent_tools()
        system = (REBALANCE_AGENT_PROMPT + REBALANCE_AGENT_SCHEMA + REBALANCE_AGENT_RULES).format(
            owner=owner, today=self._today().isoformat(), max_age=NAV_MAX_AGE_DAYS, **tax_placeholders())
        task = [{"role": ChatRole.USER, "content": REBALANCE_AGENT_TASK.format(owner=owner)}]

        logger.info("Rebalance agent started (owner=%s)", owner)
        try:
            reply = client.complete_with_tools(system, task, tools, max_tokens=REPORT_MAX_TOKENS,
                                               cancel=cancel, max_rounds=AGENT_MAX_TOOL_ROUNDS,
                                               on_event=on_event, thinking=ANTHROPIC_SUMMARIZED_THINKING)
        except LLMCancelled as exc:
            raise AdvisorCancelled(AdvisorMessages.STOPPED) from exc
        except LLMCallError as exc:
            raise AdvisorUnavailableError(AdvisorMessages.LLM_FAILED.format(error=exc)) from exc
        if reply.truncated:
            raise RebalanceError(RebalanceMessages.CUT_OFF.format(limit=REPORT_MAX_TOKENS))
        if not reply.tools_used:
            raise RebalanceError(RebalanceMessages.NO_TOOL_CALLS)

        report = self._parse_response(parse_report_json(reply.text), owner)
        report.agent_steps = list(reply.tools_used)
        report.nav_refreshed = ToolName.REFRESH_FUND_NAVS in reply.tools_used
        report.model = reply.model
        logger.info("Rebalance agent done: steps %s, %d fund actions", report.agent_steps,
                    len(report.fund_recommendations))
        return report

    def _get_client(self) -> LLMClient:
        if self._client is None:
            try:
                self._client = get_llm_client()
            except LLMConfigError as exc:
                raise AdvisorError(str(exc)) from exc
        return self._client

    def _parse_response(self, raw: dict, owner: str) -> RebalancingReport:
        fund_recs = [
            FundRecommendation(
                action=_choice(r.get("action"), FUND_ACTIONS, DEFAULT_FUND_ACTION),
                fund_name=_text(r.get("fund_name")),
                folio=_optional_text(r.get("folio")),
                reason=_text(r.get("reason")),
                urgency=_choice(r.get("urgency"), URGENCIES, DEFAULT_URGENCY),
                tax_note=_optional_text(r.get("tax_note")),
                switch_to=_optional_text(r.get("switch_to")),
            )
            for r in _list(raw.get("fund_recommendations")) if isinstance(r, dict)
        ]
        alloc_actions = [
            AllocationAction(
                asset_class=_text(a.get("asset_class")),
                current_pct=_number(a.get("current_pct")),
                target_pct=_number(a.get("target_pct")),
                gap_pct=_number(a.get("gap_pct"),
                                _number(a.get("current_pct")) - _number(a.get("target_pct"))),
                action=_choice(a.get("action"), ALLOCATION_ACTIONS, DEFAULT_ALLOCATION_ACTION),
                how=_text(a.get("how")),
            )
            for a in _list(raw.get("allocation_actions")) if isinstance(a, dict)
        ]
        confidence = int(round(_number(raw.get("confidence_score"), DEFAULT_CONFIDENCE)))
        return RebalancingReport(
            owner=owner,
            report_date=self._today(),
            confidence_score=max(0, min(100, confidence)),
            executive_summary=_text(raw.get("executive_summary")),
            key_issues=[t for t in (_text(i) for i in _list(raw.get("key_issues"))) if t],
            fund_recommendations=fund_recs,
            allocation_actions=alloc_actions,
            advisor_explanation=_text(raw.get("advisor_explanation")),
        )
