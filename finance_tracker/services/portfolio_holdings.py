"""
Every mutual fund holding with its portfolio, platform, category, NAV and
current value, read the same way as the Mutual Funds and MF Analysis pages
(services/fund_navs.py for NAVs, services/fund_categories.py for categories).

Used by the advisor tools (find_fund_holdings, get_holdings, list_fund_categories,
get_allocation_targets).
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import NavSource, ToolMessages
from finance_tracker.models.account import Account, AccountType
from finance_tracker.models.investment import MFHolding
from finance_tracker.services.fund_categories import FundCategoryResolver
from finance_tracker.services.fund_navs import FundNavResolver, NavQuote


@dataclass
class HoldingRow:
    owner:           str
    portfolio:       str
    platform:        str
    folio:           str
    scheme_name:     str
    category:        str
    asset_class:     str
    category_source: str
    units:           float
    average_nav:     float
    invested:        float
    latest_nav:      float
    nav_date:        date | None
    nav_source:      str
    current_value:   float
    gain:            float | None     # None when no NAV is stored (valued at cost)
    gain_pct:        float | None
    last_updated:    date | None

    @property
    def at_cost(self) -> bool:
        return self.nav_source == NavSource.COST

    def as_dict(self) -> dict:
        row = asdict(self)
        for k in ("units", "average_nav", "latest_nav"):
            row[k] = round(row[k], 4)
        for k in ("invested", "current_value", "gain", "gain_pct"):
            row[k] = round(row[k], 2) if row[k] is not None else None
        row["nav_date"] = self.nav_date.isoformat() if self.nav_date else None
        row["last_updated"] = self.last_updated.isoformat() if self.last_updated else None
        if self.at_cost:
            row["note"] = ToolMessages.NAV_AT_COST
        return row


class PortfolioHoldingsReader:

    def __init__(self, session: Session, today: date | None = None):
        self._session = session
        self._today = today or date.today()

    def load(self, owner: str | None = None,
             scheme_filter: Callable[[str], bool] | None = None) -> list[HoldingRow]:
        """Holdings with units left, largest first. owner None = every owner."""
        stmt = select(MFHolding, Account).join(Account, Account.id == MFHolding.account_id)
        if owner:
            stmt = stmt.where(Account.owner == owner)
        rows = [(h, a) for h, a in self._session.execute(stmt).all()
                if h.units > 0 and (scheme_filter is None or scheme_filter(h.scheme_name))]
        navs = FundNavResolver(self._session, self._today).resolve({h.scheme_name for h, _ in rows})
        categories = FundCategoryResolver(self._session)
        out = [self._row(h, a, navs.get(h.scheme_name), categories) for h, a in rows]
        return sorted(out, key=lambda r: r.current_value, reverse=True)

    def portfolios_checked(self, owner: str | None = None) -> list[dict]:
        """Every mutual fund portfolio with how many holdings it has, so an answer can
        say a fund is not recorded on a platform rather than guess."""
        stmt = select(Account).where(Account.account_type == AccountType.MF_FOLIO).order_by(Account.id)
        if owner:
            stmt = stmt.where(Account.owner == owner)
        out = []
        for a in self._session.execute(stmt).scalars():
            count = len([h for h in a.mf_holdings if h.units > 0])
            entry = {"portfolio": a.name, "platform": a.institution, "owner": a.owner,
                     "holdings_recorded": count}
            if not count:
                entry["note"] = ToolMessages.NO_HOLDINGS_IN_PORTFOLIO
            out.append(entry)
        return out

    @staticmethod
    def _row(h: MFHolding, a: Account, nav: NavQuote | None, categories: FundCategoryResolver) -> HoldingRow:
        units, avg_nav = float(h.units), float(h.avg_nav)
        invested = float(h.invested_amount) if h.invested_amount is not None else units * avg_nav
        nav = nav or NavQuote(avg_nav, None, NavSource.COST)
        value = units * nav.nav
        at_cost = nav.source == NavSource.COST
        category = categories.resolve(h.scheme_name)
        return HoldingRow(
            owner=a.owner, portfolio=a.name, platform=a.institution, folio=h.folio_number,
            scheme_name=h.scheme_name, category=category.sub_category,
            asset_class=category.asset_class, category_source=category.source,
            units=units, average_nav=avg_nav, invested=invested,
            latest_nav=nav.nav, nav_date=nav.date, nav_source=nav.source, current_value=value,
            gain=None if at_cost else value - invested,
            gain_pct=None if at_cost or not invested else (value - invested) / invested * 100,
            last_updated=h.last_updated,
        )
