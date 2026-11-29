"""
The current NAV of a mutual fund, from the same sources, in the same order, as
the MF Analysis page:

1. The cached AMFI daily NAV of the verified scheme match (market data refresh),
   if it is recent enough.
2. Kuvera's NAV from the last transaction import (may be stale).
3. mf_nav_history (older NAV fetcher), matched by scheme name.

No quote means no NAV is stored; callers value the holding at cost.
Used by the advisor summary (PortfolioAnalyzer) and the advisor tools.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import NavSource
from finance_tracker.constants.portfolio_analysis import STALE_PRICE_DAYS
from finance_tracker.models.investment import MFNavHistory, MFTransaction
from finance_tracker.services.market_data_service import MarketDataRepository, fund_key


@dataclass
class NavQuote:
    nav:    float
    date:   date | None
    source: str


class FundNavResolver:

    def __init__(self, session: Session, today: date | None = None):
        self._session = session
        self._today = today or date.today()

    def resolve(self, schemes: set[str]) -> dict[str, NavQuote]:
        """scheme name -> latest NAV, using the first source that has one."""
        out: dict[str, NavQuote] = {}
        session = self._session
        repo = MarketDataRepository(session)
        keys = {s: fund_key(s) for s in schemes}
        info = repo.series_info(list(keys.values()))
        cached = repo.load_history(list(keys.values()),
                                   since=self._today - timedelta(days=STALE_PRICE_DAYS * 4))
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

