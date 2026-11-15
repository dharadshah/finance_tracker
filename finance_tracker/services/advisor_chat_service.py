"""
Advisor chats (Groq).

- AdvisorChatService: mutual funds. Context = holdings, allocation and FIFO
  tax lots (AdvisorContextBuilder) plus everything the MF Portfolio Analysis
  page shows (returns vs the Nifty 50, moves, categories, capital gains).
- StockAdvisorChatService: Zerodha stocks. Context = everything the Stock
  Analysis page shows plus the risk profile.

Each request rebuilds the context from the database. The server keeps no chat
state; the page sends the history.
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
    STOCK_ADVISOR_SYSTEM_PROMPT,
    AdvisorMessages,
    ChatRole,
)
from finance_tracker.constants.portfolio_analysis import Benchmark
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
from finance_tracker.services.analysis_context_formatter import AnalysisContextFormatter
from finance_tracker.services.portfolio_analytics import AssetType, PortfolioAnalysisService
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


def _tax_placeholders() -> dict:
    return {
        "equity_ltcg": f"{EQUITY_LTCG_RATE * 100:.1f}",
        "equity_stcg": f"{EQUITY_STCG_RATE * 100:.0f}",
        "non_equity_ltcg": f"{NON_EQUITY_LTCG_RATE * 100:.1f}",
        "exemption": rs(LTCG_ANNUAL_EXEMPTION).replace("Rs ", ""),
        "slab": f"{ASSUMED_SLAB_RATE * 100:.0f}",
    }


# ------------------------------------------------------------------
# Shared base
# ------------------------------------------------------------------

class BaseAdvisorChat:
    """Validation, the Groq call and profile loading shared by both advisors."""

    PROMPT: str = ""
    NO_HOLDINGS_MESSAGE: str = AdvisorMessages.NO_HOLDINGS

    def __init__(self, client: Groq | None = None,
                 analysis_service: PortfolioAnalysisService | None = None,
                 analysis_formatter: AnalysisContextFormatter | None = None):
        self._client = client
        self._analysis = analysis_service or PortfolioAnalysisService()
        self._formatter = analysis_formatter or AnalysisContextFormatter()

    def chat(self, owner: str, history: list[ChatTurn], benchmark: str = Benchmark.TOTAL) -> AdvisorReply:
        self._validate(history)
        context = self.build_context(owner, benchmark)
        if context is None:
            raise AdvisorError(self.NO_HOLDINGS_MESSAGE.format(owner=owner))

        system = self.PROMPT.format(owner=owner, context=context, **_tax_placeholders())
        messages = [{"role": ChatRole.SYSTEM, "content": system}]
        messages += [{"role": t.role, "content": t.content.strip()} for t in history[-MAX_HISTORY_MESSAGES:]]
        reply = self._call_llm(messages)
        return AdvisorReply(reply=reply, model=ADVISOR_MODEL, generated_at=datetime.now())

    def build_context(self, owner: str, benchmark: str) -> str | None:
        """Plain-text portfolio context, or None when there are no holdings."""
        raise NotImplementedError

    def _analysis_page(self, asset: str, owner: str, benchmark: str) -> dict | None:
        try:
            return self._analysis.analyze(asset, owner, benchmark)
        except Exception as exc:
            logger.warning("Analysis page data failed for %s: %s", asset, exc)
            return None

    @staticmethod
    def _validate(history: list[ChatTurn]) -> None:
        if not history or not history[-1].content.strip():
            raise AdvisorError(AdvisorMessages.EMPTY_MESSAGE)
        if history[-1].role != ChatRole.USER:
            raise AdvisorError(AdvisorMessages.LAST_MUST_BE_USER)
        if len(history[-1].content) > MAX_USER_MESSAGE_CHARS:
            raise AdvisorError(AdvisorMessages.MESSAGE_TOO_LONG.format(limit=MAX_USER_MESSAGE_CHARS))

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
            p = session.execute(select(UserProfile).where(UserProfile.owner == owner)).scalar()
            if not p:
                return None
            return InvestorProfile(
                owner=p.owner,
                age=p.age,
                risk_tolerance=p.risk_tolerance,
                investment_horizon=p.investment_horizon,
                notes=p.notes,
            )


# ------------------------------------------------------------------
# Mutual funds
# ------------------------------------------------------------------

class AdvisorChatService(BaseAdvisorChat):

    PROMPT = ADVISOR_SYSTEM_PROMPT
    NO_HOLDINGS_MESSAGE = AdvisorMessages.NO_HOLDINGS

    def __init__(
        self,
        analyzer: PortfolioAnalyzer | None = None,
        tax_calculator: TaxLotCalculator | None = None,
        context_builder: AdvisorContextBuilder | None = None,
        client: Groq | None = None,
        analysis_service: PortfolioAnalysisService | None = None,
        analysis_formatter: AnalysisContextFormatter | None = None,
    ):
        super().__init__(client, analysis_service, analysis_formatter)
        self._analyzer = analyzer or PortfolioAnalyzer()
        self._tax_calculator = tax_calculator or TaxLotCalculator()
        self._context_builder = context_builder or AdvisorContextBuilder()

    def snapshot(self, owner: str) -> AdvisorSnapshot:
        analysis = self._analyzer.analyze(owner)
        nav_by_holding = {
            (h.folio_number, h.scheme_name): h.current_nav for h in analysis.holdings
        }
        tax = self._tax_calculator.calculate(nav_by_holding)
        context = self._context_builder.build(analysis, tax, self._load_profile(owner))
        return AdvisorSnapshot(analysis=analysis, tax=tax, context=context)

    def build_context(self, owner: str, benchmark: str = Benchmark.TOTAL) -> str | None:
        snap = self.snapshot(owner)
        if not snap.analysis.holdings:
            return None
        page = self._analysis_page(AssetType.FUNDS, owner, benchmark)
        page_text = (self._formatter.format(page, compact=True) if page and page["holdings"]
                     else AdvisorMessages.ANALYSIS_FAILED.format(error="no data"))
        return snap.context + "\n\n" + page_text


# ------------------------------------------------------------------
# Stocks
# ------------------------------------------------------------------

class StockAdvisorChatService(BaseAdvisorChat):

    PROMPT = STOCK_ADVISOR_SYSTEM_PROMPT
    NO_HOLDINGS_MESSAGE = AdvisorMessages.NO_STOCK_HOLDINGS

    def build_context(self, owner: str, benchmark: str = Benchmark.TOTAL) -> str | None:
        page = self._analysis_page(AssetType.STOCKS, owner, benchmark)
        if not page or not page["holdings"]:
            return None
        return self._formatter.format(page, self._load_profile(owner))
