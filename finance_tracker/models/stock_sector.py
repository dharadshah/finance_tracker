"""
Stock sector allocation tables:
- StockSectorTarget: target share of the invested amount per sector and owner.
- StockSectorAssignment: the sector a symbol counts toward, when you set one.
See constants/stock_sectors.py.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class StockSectorTarget(Base):

    __tablename__ = "stock_sector_targets"
    __table_args__ = (UniqueConstraint("owner", "sector", name="uq_stock_sector_target"),)

    id:         Mapped[int]      = mapped_column(primary_key=True, autoincrement=True)
    owner:      Mapped[str]      = mapped_column(String(100), nullable=False)
    sector:     Mapped[str]      = mapped_column(String(60), nullable=False)
    target_pct: Mapped[Decimal]  = mapped_column(Numeric(5, 2), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class StockSectorAssignment(Base):

    __tablename__ = "stock_sector_assignments"

    id:         Mapped[int]      = mapped_column(primary_key=True, autoincrement=True)
    symbol:     Mapped[str]      = mapped_column(String(30), nullable=False, unique=True)
    sector:     Mapped[str]      = mapped_column(String(60), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
