"""
Stock corporate actions that change the shares held: splits, bonuses, ISIN
changes and demergers. Zerodha tradebooks do not contain these, so they
are recorded here and applied when stock holdings are rebuilt.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import Date, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class StockCorporateAction(Base):

    __tablename__ = "stock_corporate_actions"

    __table_args__ = (
        # One company can demerge into several on the same date: one row per new company
        UniqueConstraint("old_isin", "ex_date", "new_isin", name="uq_corporate_action"),
    )

    id:          Mapped[int]          = mapped_column(primary_key=True, autoincrement=True)
    symbol:      Mapped[str]          = mapped_column(String(30), nullable=False)
    old_isin:    Mapped[str]          = mapped_column(String(20), nullable=False)
    # Null when the ISIN does not change (a plain bonus)
    new_isin:    Mapped[str | None]   = mapped_column(String(20), nullable=True)
    ex_date:     Mapped[date]         = mapped_column(Date, nullable=False)
    action_type: Mapped[str]          = mapped_column(String(20), nullable=False)
    # Split/bonus: shares after the ex-date per share before it (split 1:10 -> 10, bonus 1:1 -> 2).
    # Demerger: new-company shares per parent share (1 for 10 -> 0.1).
    multiplier:  Mapped[Decimal]      = mapped_column(Numeric(12, 6), nullable=False)
    # Demerger only: symbol of the new company and the fraction of cost moved to it
    new_symbol:  Mapped[str | None]   = mapped_column(String(30), nullable=True)
    cost_share:  Mapped[Decimal | None] = mapped_column(Numeric(8, 6), nullable=True)
    notes:       Mapped[str | None]   = mapped_column(String(300), nullable=True)

    def __repr__(self) -> str:
        return f"<StockCorporateAction {self.symbol} {self.action_type} x{self.multiplier} on {self.ex_date}>"
