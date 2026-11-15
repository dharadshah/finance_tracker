"""
Mutual fund advisor chat.

Each request rebuilds the portfolio context from the database (holdings,
allocation, FIFO tax lots), puts it in the system prompt and sends the chat
history to Groq. The server keeps no chat state; the page sends the history.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from groq import Groq
from sqlalchemy import select

from finance_tracker.config import settings
from finance_tracker.constants.advisor_chat import (
    ADVISOR_MAX_TOKENS,
    ADVISOR_MODEL,
    ADVISOR_REASONING_EFFORT,
    ADVISOR_SYSTEM_PROMPT,
    ADVISOR_TEMPERATURE,
    MAX_HISTORY_MESSAGES,
    MAX_USER_MESSAGE_CHARS,
    AdvisorMessages,
    ChatRole,
)
from finance_tracker.constants.tax_rules import (
    ASSUMED_SLAB_RATE,
    EQUITY_LTCG_RATE,
    EQUITY_STCG_RATE,
    LTCG_ANNUAL_EXEMPTION,
    NON_EQUITY_LTCG_RATE,
)
from finance_tracker.database import get_session
from finance_tracker.models.user_profile import UserProfile
from finance_tracker.services.advisor_context_builder import (
    AdvisorContextBuilder,
    InvestorProfile,
    rs,
)
from finance_tracker.services.portfolio_analyzer import PortfolioAnalysis, PortfolioAnalyzer
from finance_tracker.services.tax_lot_calculator import PortfolioTaxSummary, TaxLotCalculator

logger = logging.getLogger(__name__)


class AdvisorError(Exception):
    """A problem the user can act on (bad input, no data, no API key)."""


class AdvisorUnavailableError(Exception):
    """The LLM call failed."""


@dataclass
class ChatTurn:
    role:    str
    content: str


@dataclass
class AdvisorSnapshot:
    analysis: PortfolioAnalysis
    tax:      PortfolioTaxSummary
    context:  str


@dataclass
class AdvisorReply:
    reply:        str
    model:        str
    generated_at: datetime


class AdvisorChatService:

    def __init__(
        self,
        analyzer: PortfolioAnalyzer | None = None,
        tax_calculator: TaxLotCalculator | None = None,
        context_builder: AdvisorContextBuilder | None = None,
        client: Groq | None = None,
    ):
        self._analyzer = analyzer or PortfolioAnalyzer()
        self._tax_calculator = tax_calculator or TaxLotCalculator()
        self._context_builder = context_builder or AdvisorContextBuilder()
        self._client = client

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def snapshot(self, owner: str) -> AdvisorSnapshot:
        analysis = self._analyzer.analyze(owner)
        nav_by_holding = {
            (h.folio_number, h.scheme_name): h.current_nav for h in analysis.holdings
        }
        tax = self._tax_calculator.calculate(nav_by_holding)
        context = self._context_builder.build(analysis, tax, self._load_profile(owner))
        return AdvisorSnapshot(analysis=analysis, tax=tax, context=context)

    def chat(self, owner: str, history: list[ChatTurn]) -> AdvisorReply:
        self._validate(history)
        snap = self.snapshot(owner)
        if not snap.analysis.holdings:
            raise AdvisorError(AdvisorMessages.NO_HOLDINGS.format(owner=owner))

        messages = [{"role": ChatRole.SYSTEM, "content": self._system_prompt(owner, snap.context)}]
        messages += [
            {"role": t.role, "content": t.content.strip()}
            for t in history[-MAX_HISTORY_MESSAGES:]
        ]

        reply = self._call_llm(messages)
        return AdvisorReply(reply=reply, model=ADVISOR_MODEL, generated_at=datetime.now())

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate(history: list[ChatTurn]) -> None:
        if not history or not history[-1].content.strip():
            raise AdvisorError(AdvisorMessages.EMPTY_MESSAGE)
        if history[-1].role != ChatRole.USER:
            raise AdvisorError(AdvisorMessages.LAST_MUST_BE_USER)
        if len(history[-1].content) > MAX_USER_MESSAGE_CHARS:
            raise AdvisorError(AdvisorMessages.MESSAGE_TOO_LONG.format(limit=MAX_USER_MESSAGE_CHARS))

    @staticmethod
    def _system_prompt(owner: str, context: str) -> str:
        return ADVISOR_SYSTEM_PROMPT.format(
            owner=owner,
            context=context,
            equity_ltcg=f"{EQUITY_LTCG_RATE * 100:.1f}",
            equity_stcg=f"{EQUITY_STCG_RATE * 100:.0f}",
            non_equity_ltcg=f"{NON_EQUITY_LTCG_RATE * 100:.1f}",
            exemption=rs(LTCG_ANNUAL_EXEMPTION).replace("Rs ", ""),
            slab=f"{ASSUMED_SLAB_RATE * 100:.0f}",
        )

    def _get_client(self) -> Groq:
        if self._client is None:
            if not settings.groq_api_key:
                raise AdvisorError(AdvisorMessages.NO_API_KEY)
            self._client = Groq(api_key=settings.groq_api_key)
        return self._client

    def _call_llm(self, messages: list[dict]) -> str:
        client = self._get_client()
        try:
            response = client.chat.completions.create(
                model=ADVISOR_MODEL,
                messages=messages,
                temperature=ADVISOR_TEMPERATURE,
                max_completion_tokens=ADVISOR_MAX_TOKENS,
                reasoning_effort=ADVISOR_REASONING_EFFORT,
            )
        except Exception as exc:
            logger.error("Advisor LLM call failed: %s", exc)
            raise AdvisorUnavailableError(AdvisorMessages.LLM_FAILED.format(error=exc)) from exc

        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise AdvisorUnavailableError(AdvisorMessages.EMPTY_REPLY)
        return content

    @staticmethod
    def _load_profile(owner: str) -> InvestorProfile | None:
        with get_session() as session:
            p = session.execute(
                select(UserProfile).where(UserProfile.owner == owner)
            ).scalar()
            if not p:
                return None
            return InvestorProfile(
                owner=p.owner,
                age=p.age,
                risk_tolerance=p.risk_tolerance,
                investment_horizon=p.investment_horizon,
                notes=p.notes,
            )
