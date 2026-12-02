"""
StockPlanSetting: per-owner settings of the stock plan used by the Stock Rebalance
agent. baseline_amount is the working portfolio size the sector targets apply to;
empty means the current market value of the holdings.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class StockPlanSetting(Base):

    __tablename__ = "stock_plan_settings"

    id:              Mapped[int]             = mapped_column(primary_key=True, autoincrement=True)
    owner:           Mapped[str]             = mapped_column(String(100), nullable=False, unique=True)
    baseline_amount: Mapped[Decimal | None]  = mapped_column(Numeric(14, 2), nullable=True)
    updated_at:      Mapped[datetime]        = mapped_column(DateTime, nullable=False)
