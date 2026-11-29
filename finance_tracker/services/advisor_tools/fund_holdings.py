"""
find_fund_holdings: where a mutual fund is held and what it is worth now.

Searches mf_holdings across every account and owner, so the answer can say
which portfolio (Kuvera, NJ India, ...) and folio hold the fund. Current value
uses the same NAV the MF Analysis page shows (services/fund_navs.py).
"""

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import (
    FIND_FUND_HOLDINGS_DESCRIPTION,
    FIND_FUND_HOLDINGS_SCHEMA,
    FUND_NAME_STOPWORDS,
    FUND_NAME_SYNONYMS,
    MAX_FUND_MATCHES,
    NavSource,
    ToolMessages,
    ToolName,
)
from finance_tracker.database import get_session
from finance_tracker.models.account import Account, AccountType
from finance_tracker.models.investment import MFHolding
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError
from finance_tracker.services.fund_categories import FundCategory, FundCategoryResolver
from finance_tracker.services.fund_navs import FundNavResolver, NavQuote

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
            rows = session.execute(
                select(MFHolding, Account).join(Account, Account.id == MFHolding.account_id)
            ).all()
            matches = [(h, a) for h, a in rows if wanted <= name_tokens(h.scheme_name)]
            if not matches:
                raise ToolError(ToolMessages.NO_FUND_MATCH.format(query=query))
            navs = FundNavResolver(session, self._today()).resolve({h.scheme_name for h, _ in matches})
            categories = FundCategoryResolver(session)
            checked = self._portfolios_checked(session, rows)
            holdings = [self._row(h, a, navs.get(h.scheme_name), categories.resolve(h.scheme_name))
                        for h, a in matches if h.units > 0]
        holdings.sort(key=lambda r: r["current_value"], reverse=True)
        return {
            "query": query,
            "matches": len(holdings),
            "total_units": round(sum(r["units"] for r in holdings), 4),
            "total_current_value": round(sum(r["current_value"] for r in holdings), 2),
            "total_invested": round(sum(r["invested"] for r in holdings), 2),
            "holdings": holdings[:MAX_FUND_MATCHES],
            "portfolios_checked": checked,
        }

    @staticmethod
    def _portfolios_checked(session: Session, rows) -> list[dict]:
        """Every mutual fund portfolio, with how many holdings it has, so an answer can
        say a fund is not recorded on a platform rather than guess."""
        counts: dict[int, int] = {}
        for h, a in rows:
            counts[a.id] = counts.get(a.id, 0) + 1
        accounts = session.execute(
            select(Account).where(Account.account_type == AccountType.MF_FOLIO).order_by(Account.id)
        ).scalars().all()
        out = []
        for a in accounts:
            entry = {"portfolio": a.name, "platform": a.institution, "owner": a.owner,
                     "holdings_recorded": counts.get(a.id, 0)}
            if not counts.get(a.id):
                entry["note"] = ToolMessages.NO_HOLDINGS_IN_PORTFOLIO
            out.append(entry)
        return out

    @staticmethod
    def _row(h: MFHolding, a: Account, nav: NavQuote | None, category: FundCategory) -> dict:
        units = float(h.units)
        avg_nav = float(h.avg_nav)
        invested = float(h.invested_amount) if h.invested_amount is not None else units * avg_nav
        nav = nav or NavQuote(avg_nav, None, NavSource.COST)
        current_nav, nav_date = nav.nav, nav.date
        value = units * current_nav
        gain = value - invested
        row = {
            "owner": a.owner,
            "portfolio": a.name,
            "platform": a.institution,
            "folio": h.folio_number,
            "scheme_name": h.scheme_name,
            "category": category.sub_category,
            "asset_class": category.asset_class,
            "category_source": category.source,
            "units": round(units, 4),
            "average_nav": round(avg_nav, 4),
            "invested": round(invested, 2),
            "latest_nav": round(current_nav, 4),
            "nav_date": nav_date.isoformat() if nav_date else None,
            "nav_source": nav.source,
            "current_value": round(value, 2),
            "gain": round(gain, 2),
            "gain_pct": round(gain / invested * 100, 2) if invested else None,
            "holdings_last_updated": h.last_updated.isoformat() if h.last_updated else None,
        }
        if nav.source == NavSource.COST:
            row["note"] = ToolMessages.NAV_AT_COST
            row["gain"] = row["gain_pct"] = None
        return row
