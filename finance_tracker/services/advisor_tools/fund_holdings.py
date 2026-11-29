"""
find_fund_holdings: where a mutual fund is held and what it is worth now.

Searches mf_holdings across every account and owner, so the answer can say
which portfolio (Kuvera, NJ India, ...) and folio hold the fund. Rows come from
services/portfolio_holdings.py, the same NAVs and categories as the pages.
"""

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date

from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import (
    FIND_FUND_HOLDINGS_DESCRIPTION,
    FIND_FUND_HOLDINGS_SCHEMA,
    FUND_NAME_STOPWORDS,
    FUND_NAME_SYNONYMS,
    MAX_FUND_MATCHES,
    ToolMessages,
    ToolName,
    ToolSummaries,
)
from finance_tracker.database import get_session
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, rupees
from finance_tracker.services.portfolio_holdings import PortfolioHoldingsReader

SessionFactory = Callable[[], AbstractContextManager[Session]]

_WORD = re.compile(r"[a-z0-9]+")


def name_tokens(text: str) -> set[str]:
    """Lower-case words of a fund name, synonyms expanded, filler words dropped."""
    words: list[str] = []
    for w in _WORD.findall(text.lower()):
        words.extend(FUND_NAME_SYNONYMS.get(w, w).split())
    return {w for w in words if w not in FUND_NAME_STOPWORDS}


def match_schemes(query: str, scheme_names: list[str]) -> list[str]:
    """Scheme names containing every word of the query (an exact name wins outright)."""
    exact = [n for n in scheme_names if n.lower().strip() == query.lower().strip()]
    if exact:
        return exact[:1]
    wanted = name_tokens(query)
    return [n for n in scheme_names if wanted and wanted <= name_tokens(n)]


class FindFundHoldingsTool(AdvisorTool):
    name = ToolName.FIND_FUND_HOLDINGS
    description = FIND_FUND_HOLDINGS_DESCRIPTION
    input_schema = FIND_FUND_HOLDINGS_SCHEMA

    def __init__(self, session_factory: SessionFactory = get_session, today: Callable[[], date] = date.today):
        self._session_factory = session_factory
        self._today = today

    def run(self, args: dict) -> dict:
        query = str(args.get("fund_name") or "").strip()
        wanted = name_tokens(query)
        if not wanted:
            raise ToolError(ToolMessages.EMPTY_FUND_NAME)

        with self._session_factory() as session:
            reader = PortfolioHoldingsReader(session, self._today())
            rows = reader.load(scheme_filter=lambda name: wanted <= name_tokens(name))
            if not rows:
                raise ToolError(ToolMessages.NO_FUND_MATCH.format(query=query))
            checked = reader.portfolios_checked()
        holdings = [r.as_dict() for r in rows]
        return {
            "query": query,
            "matches": len(holdings),
            "total_units": round(sum(r.units for r in rows), 4),
            "total_current_value": round(sum(r.current_value for r in rows), 2),
            "total_invested": round(sum(r.invested for r in rows), 2),
            "holdings": holdings[:MAX_FUND_MATCHES],
            "portfolios_checked": checked,
        }

    def summarize(self, data: dict) -> str:
        return ToolSummaries.FIND.format(query=data["query"], count=data["matches"],
                                         value=rupees(data["total_current_value"]))
