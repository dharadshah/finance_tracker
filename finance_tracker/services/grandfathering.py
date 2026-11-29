"""
Grandfathered cost for equity units bought before 1 Feb 2018 (section 112A):

    cost of acquisition = max(actual cost, min(FMV on 31 Jan 2018, sale value))

FMV is the fund's NAV on 31 Jan 2018 (or the last NAV before it), saved by the
market data refresh into grandfathered_navs.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.tax_rules import GRANDFATHERING_FMV_DATE
from finance_tracker.models.grandfathered_nav import GrandfatheredNav


def save_grandfathered_nav(session: Session, scheme_name: str, history: list, amfi_code: int,
                           now: datetime) -> bool:
    """Store the 31 Jan 2018 NAV from a full AMFI history. False if the fund is newer."""
    before = [(d, v) for d, v in history if d <= GRANDFATHERING_FMV_DATE and v]
    if not before:
        return False
    nav_date, nav = max(before)
    row = session.execute(select(GrandfatheredNav).where(GrandfatheredNav.scheme_name == scheme_name)).scalar()
    if row is None:
        row = GrandfatheredNav(scheme_name=scheme_name)
        session.add(row)
    row.nav, row.nav_date, row.amfi_code, row.updated_at = Decimal(str(nav)), nav_date, amfi_code, now
    return True


def load_grandfathered_navs(session: Session) -> dict[str, float]:
    """scheme name (lower case) -> NAV on 31 Jan 2018."""
    return {r.scheme_name.lower().strip(): float(r.nav)
            for r in session.execute(select(GrandfatheredNav)).scalars()}


def grandfathered_cost(units: float, actual_cost: float, fmv_nav: float, sale_value: float) -> float:
    """Cost of acquisition for units bought before 1 Feb 2018."""
    return max(actual_cost, min(units * fmv_nav, sale_value))
