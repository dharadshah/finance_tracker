"""
Stock reinvestment tracker.

Redemption  = bank credits categorized as Dividends, Interest or
              Redemption > Stock Refund / Stock Redemption
Investment  = all stock buy trades from stock_transactions
Net         = Redemption - Investment (positive = not yet reinvested)
"""

from collections import defaultdict
from datetime import datetime as dt

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from finance_tracker.constants.stock_reinvestment import (
    DIVIDEND_CATEGORIES,
    REDEMPTION_CATEGORIES,
    STOCK_REDEMPTION_CATEGORIES,
)
from finance_tracker.database import get_session
from finance_tracker.models.account import Account
from finance_tracker.models.investment import StockTransaction
from finance_tracker.models.transaction import Transaction

router = APIRouter(prefix="/api/stock-reinvestment", tags=["stock_reinvestment"])


class StockReinvestmentRow(BaseModel):
    month_key:   str
    month_label: str
    investment:  float   # stock buys
    dividends:   float
    interest:    float
    stock_redemption: float   # bank credits categorised Stock Refund / Stock Redemption
    redemption:  float   # dividends + interest + stock redemption
    net:         float   # redemption - investment


@router.get("/summary", response_model=list[StockReinvestmentRow])
def get_stock_reinvestment_summary(owner: str | None = None):
    with get_session() as session:
        monthly = defaultdict(
            lambda: {"investment": 0.0, "dividends": 0.0, "interest": 0.0, "stock_redemption": 0.0}
        )

        # Stock buys
        buy_stmt = select(StockTransaction)
        if owner:
            buy_stmt = buy_stmt.join(
                Account, Account.id == StockTransaction.account_id
            ).where(Account.owner == owner)

        for t in session.execute(buy_stmt).scalars().all():
            if (t.trade_type or "").lower() != "buy":
                continue
            key = t.trade_date.strftime("%Y-%m")
            monthly[key]["investment"] += float(t.amount)

        # Dividends, bank interest and stock redemptions from bank transactions
        bank_stmt = select(Transaction).where(
            Transaction.category.in_(REDEMPTION_CATEGORIES),
            Transaction.dr_cr == "CR",
        )
        if owner:
            bank_stmt = bank_stmt.join(
                Account, Account.id == Transaction.account_id
            ).where(Account.owner == owner)

        for t in session.execute(bank_stmt).scalars().all():
            key = t.txn_date.strftime("%Y-%m")
            if t.category in DIVIDEND_CATEGORIES:
                monthly[key]["dividends"] += float(t.amount)
            elif t.category in STOCK_REDEMPTION_CATEGORIES:
                monthly[key]["stock_redemption"] += float(t.amount)
            else:
                monthly[key]["interest"] += float(t.amount)

        result = []
        for key in sorted(monthly.keys(), reverse=True):
            m = monthly[key]
            redemption = m["dividends"] + m["interest"] + m["stock_redemption"]
            result.append(StockReinvestmentRow(
                month_key=key,
                month_label=dt.strptime(key, "%Y-%m").strftime("%b %Y"),
                investment=m["investment"],
                dividends=m["dividends"],
                interest=m["interest"],
                stock_redemption=m["stock_redemption"],
                redemption=redemption,
                net=redemption - m["investment"],
            ))

        return result