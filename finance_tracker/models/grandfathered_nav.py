"""
NAV of a fund on 31 Jan 2018, the fair market value used for grandfathered cost
of equity units bought before 1 Feb 2018 (section 112A). Saved by the market
data refresh from the full AMFI history, keyed by the Kuvera scheme name.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class GrandfatheredNav(Base):

    __tablename__ = "grandfathered_navs"

    id:          Mapped[int]      = mapped_column(primary_key=True, autoincrement=True)
    scheme_name: Mapped[str]      = mapped_column(String(300), nullable=False, unique=True)
    nav:         Mapped[Decimal]  = mapped_column(Numeric(14, 4), nullable=False)
    nav_date:    Mapped[date]     = mapped_column(Date, nullable=False)
    amfi_code:   Mapped[int]      = mapped_column(Integer, nullable=False)
    updated_at:  Mapped[datetime] = mapped_column(DateTime, nullable=False)
