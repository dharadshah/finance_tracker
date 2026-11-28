"""
find_fund_holdings: where a mutual fund is held and what it is worth now.

Searches mf_holdings across every account and owner, so the answer can say
which portfolio (Kuvera, NJ India, ...) and folio hold the fund. Current value
uses the same NAV the MF Analysis page shows: the cached AMFI daily NAV first,
then Kuvera's NAV from the last import, then mf_nav_history, else cost.
"""

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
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
from finance_tracker.constants.portfolio_analysis import STALE_PRICE_DAYS
from finance_tracker.database import get_session
from finance_tracker.models.account import Account
from finance_tracker.models.investment import MFHolding, MFNavHistory, MFTransaction
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError
from finance_tracker.services.market_data_service import MarketDataRepository, fund_key

SessionFactory = Callable[[], AbstractContextManager[Session]]

_WORD = re.compile(r"[a-z0-9]+")


@dataclass
class NavQuote:
    nav:    float
    date:   date | None
    source: str


def name_tokens(text: str) -> set[str]:
    """Lower-case words of a fund name, synonyms expanded, filler words dropped."""
    words: list[str] = []
    for w in _WORD.findall(text.lower()):
        words.extend(FUND_NAME_SYNONYMS.get(w, w).split())
    return {w for w in words if w not in FUND_NAME_STOPWORDS}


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
            navs = self._resolve_navs(session, {h.scheme_name for h, _ in matches})

        holdings = [self._row(h, a, navs.get(h.scheme_name)) for h, a in matches if h.units > 0]
        holdings.sort(key=lambda r: r["current_value"], reverse=True)
        return {
            "query": query,
            "matches": len(holdings),
            "total_units": round(sum(r["units"] for r in holdings), 4),
            "total_current_value": round(sum(r["current_value"] for r in holdings), 2),
            "total_invested": round(sum(r["invested"] for r in holdings), 2),
            "holdings": holdings[:MAX_FUND_MATCHES],
        }

    def _resolve_navs(self, session: Session, schemes: set[str]) -> dict[str, NavQuote]:
        """scheme name -> latest NAV, using the first source that has one."""
        out: dict[str, NavQuote] = {}
        repo = MarketDataRepository(session)
        keys = {s: fund_key(s) for s in schemes}
        info = repo.series_info(list(keys.values()))
        cached = repo.load_history(list(keys.values()),
                                   since=self._today() - timedelta(days=STALE_PRICE_DAYS * 4))
        for s, key in keys.items():
            series, points = info.get(key), cached.get(key) or []
            if points and series and series.source_id:
                out[s] = NavQuote(points[-1][1], points[-1][0], NavSource.AMFI)

        missing = schemes - out.keys()
        if missing:
            rows = session.execute(
                select(MFTransaction.scheme_name, MFTransaction.txn_date, MFTransaction.current_nav)
                .where(MFTransaction.scheme_name.in_(missing), MFTransaction.current_nav.is_not(None))
                .order_by(MFTransaction.txn_date)
            ).all()
            for name, txn_date, nav in rows:            # later rows overwrite earlier ones
                out[name] = NavQuote(float(nav), txn_date, NavSource.KUVERA)

        missing = {s.lower().strip(): s for s in schemes - out.keys()}
        if missing:
            stmt = (select(MFNavHistory)
                    .where(func.lower(func.trim(MFNavHistory.scheme_name)).in_(list(missing)))
                    .order_by(MFNavHistory.nav_date))
            for r in session.execute(stmt).scalars():
                name = missing.get(r.scheme_name.lower().strip())
                if name:
                    out[name] = NavQuote(float(r.nav), r.nav_date, NavSource.NAV_HISTORY)
        return out

    @staticmethod
    def _row(h: MFHolding, a: Account, nav: NavQuote | None) -> dict:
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
