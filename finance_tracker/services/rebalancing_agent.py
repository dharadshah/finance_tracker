"""
Rebalance page report, written by the same mutual fund advisor as the MF Analysis
chat (AdvisorChatService): same model, prompt, portfolio context and read-only
tools. Only the task differs: produce a structured JSON report.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date

from finance_tracker.constants.rebalancing import (
    ALLOCATION_ACTIONS,
    DEFAULT_ALLOCATION_ACTION,
    DEFAULT_CONFIDENCE,
    DEFAULT_FUND_ACTION,
    DEFAULT_URGENCY,
    FUND_ACTIONS,
    REBALANCE_TASK,
    REPORT_MAX_TOKENS,
    URGENCIES,
    RebalanceMessages,
)
from finance_tracker.services.advisor_chat_service import AdvisorChatService
from finance_tracker.services.portfolio_analyzer import PortfolioAnalysis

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

    def __init__(self, advisor: AdvisorChatService | None = None):
        self._advisor = advisor

    def generate_report(self, analysis: PortfolioAnalysis) -> RebalancingReport:
        """Raises AdvisorError (setup problem), AdvisorUnavailableError (LLM call failed)
        or RebalanceError (reply unusable), each with a message for the page."""
        logger.info("Asking the MF advisor for a rebalancing report (owner=%s)", analysis.owner)
        advisor = self._advisor or AdvisorChatService()
        reply = advisor.run_task(analysis.owner, REBALANCE_TASK, max_tokens=REPORT_MAX_TOKENS)
        if reply.truncated:
            raise RebalanceError(RebalanceMessages.CUT_OFF.format(limit=REPORT_MAX_TOKENS))
        report = self._parse_response(parse_report_json(reply.reply), analysis)
        logger.info("Rebalancing report ready: %d fund actions, tools used %s",
                    len(report.fund_recommendations), reply.tools_used)
        return report

    def _parse_response(self, raw: dict, analysis: PortfolioAnalysis) -> RebalancingReport:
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
            owner=analysis.owner,
            report_date=date.today(),
            confidence_score=max(0, min(100, confidence)),
            executive_summary=_text(raw.get("executive_summary")),
            key_issues=[t for t in (_text(i) for i in _list(raw.get("key_issues"))) if t],
            fund_recommendations=fund_recs,
            allocation_actions=alloc_actions,
            advisor_explanation=_text(raw.get("advisor_explanation")),
        )
