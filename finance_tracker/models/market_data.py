"""
Cached market data for the analysis pages: daily closes / NAVs for every
series (stocks, funds, Nifty 50), what each series is matched to, and split
events reported by Yahoo.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Float, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class MarketSeries(Base):
    """One price series: a stock (Yahoo ticker), a fund (AMFI code) or an index."""

    __tablename__ = "market_series"

    id:             Mapped[int]             = mapped_column(primary_key=True, autoincrement=True)
    series_key:     Mapped[str]             = mapped_column(String(340), nullable=False, unique=True)
    kind:           Mapped[str]             = mapped_column(String(10), nullable=False)
    name:           Mapped[str]             = mapped_column(String(300), nullable=False)
    source_id:      Mapped[str | None]      = mapped_column(String(40), nullable=True)   # ticker or AMFI code
    source_name:    Mapped[str | None]      = mapped_column(String(300), nullable=True)  # AMFI scheme name
    fund_house:     Mapped[str | None]      = mapped_column(String(200), nullable=True)
    category:       Mapped[str | None]      = mapped_column(String(200), nullable=True)
    match_status:   Mapped[str | None]      = mapped_column(String(120), nullable=True)
    match_score:    Mapped[float | None]    = mapped_column(Float, nullable=True)
    last_refreshed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error:     Mapped[str | None]      = mapped_column(String(300), nullable=True)


class MarketPriceHistory(Base):

    __tablename__ = "market_price_history"

    __table_args__ = (
        UniqueConstraint("series_key", "price_date", name="uq_market_price"),
        Index("ix_market_price_key_date", "series_key", "price_date"),
    )

    id:         Mapped[int]     = mapped_column(primary_key=True, autoincrement=True)
    series_key: Mapped[str]     = mapped_column(String(340), nullable=False)
    price_date: Mapped[date]    = mapped_column(Date, nullable=False)
    close:      Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)


class MarketSplitEvent(Base):
    """Split / bonus events from Yahoo, used only to flag unrecorded corporate actions."""

    __tablename__ = "market_split_events"

    __table_args__ = (
        UniqueConstraint("symbol", "ex_date", name="uq_market_split"),
    )

    id:      Mapped[int]   = mapped_column(primary_key=True, autoincrement=True)
    symbol:  Mapped[str]   = mapped_column(String(30), nullable=False)
    ex_date: Mapped[date]  = mapped_column(Date, nullable=False)
    ratio:   Mapped[float] = mapped_column(Float, nullable=False)   # shares after per share before
