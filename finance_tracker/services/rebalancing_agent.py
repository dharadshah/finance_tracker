"""
Rebalance page report, written by the same mutual fund advisor as the MF Analysis
chat (AdvisorChatService): same model, prompt, portfolio context and read-only
tools. Only the task differs: produce a structured JSON report.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import date

from finance_tracker.constants.rebalancing import REBALANCE_TASK, REPORT_MAX_TOKENS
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

def parse_report_json(text: str) -> dict:
    """The JSON object in the reply, ignoring code fences or a sentence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The advisor reply contained no JSON report.")
    return json.loads(text[start:end + 1])


class RebalancingAgent:

    def __init__(self, advisor: AdvisorChatService | None = None):
        self._advisor = advisor

    def generate_report(self, analysis: PortfolioAnalysis) -> RebalancingReport:
        logger.info("Asking the MF advisor for a rebalancing report (owner=%s)", analysis.owner)
        try:
            advisor = self._advisor or AdvisorChatService()
            reply = advisor.run_task(analysis.owner, REBALANCE_TASK, max_tokens=REPORT_MAX_TOKENS)
            report = self._parse_response(parse_report_json(reply.reply), analysis)
        except Exception as exc:
            logger.error("Rebalancing report failed: %s", exc)
            report = RebalancingReport(
                owner=analysis.owner,
                report_date=date.today(),
                confidence_score=0,
                executive_summary="Analysis failed — please retry.",
                key_issues=[str(exc)],
                fund_recommendations=[],
                allocation_actions=[],
                advisor_explanation="",
                warnings=[f"Agent error: {exc}"],
            )
        return report

    # ------------------------------------------------------------------
    # Response parser
    # ------------------------------------------------------------------

    def _parse_response(
        self, raw: dict, analysis: PortfolioAnalysis
    ) -> RebalancingReport:
        fund_recs = [
            FundRecommendation(
                action=r.get("action", "HOLD"),
                fund_name=r.get("fund_name", ""),
                folio=r.get("folio"),
                reason=r.get("reason", ""),
                urgency=r.get("urgency", "medium"),
                tax_note=r.get("tax_note"),
                switch_to=r.get("switch_to"),
            )
            for r in raw.get("fund_recommendations", [])
        ]

        alloc_actions = [
            AllocationAction(
                asset_class=a.get("asset_class", ""),
                current_pct=float(a.get("current_pct", 0)),
                target_pct=float(a.get("target_pct", 0)),
                gap_pct=float(a.get("gap_pct", 0)),
                action=a.get("action", "MAINTAIN"),
                how=a.get("how", ""),
            )
            for a in raw.get("allocation_actions", [])
        ]

        return RebalancingReport(
            owner=analysis.owner,
            report_date=date.today(),
            confidence_score=int(raw.get("confidence_score", 50)),
            executive_summary=raw.get("executive_summary", ""),
            key_issues=raw.get("key_issues", []),
            fund_recommendations=fund_recs,
            allocation_actions=alloc_actions,
            advisor_explanation=raw.get("advisor_explanation", ""),
        )