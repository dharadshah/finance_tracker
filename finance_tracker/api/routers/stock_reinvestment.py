"""
Stock reinvestment tracker.

Redemption  = bank credits categorized as Dividends or Interest
Investment  = all stock buy trades from stock_transactions
Net         = Redemption - Investment (positive = not yet reinvested)
"""

from collections import defaultdict
from datetime import datetime as dt

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from finance_tracker.database import get_session
from finance_tracker.models.account import Account
from finance_tracker.models.investment import StockTransaction
from finance_tracker.models.transaction import Transaction

router = APIRouter(prefix="/api/stock-reinvestment", tags=["stock_reinvestment"])

# Bank transaction categories that count as money available to reinvest
REDEMPTION_CATEGORIES = ("Dividends", "Interest")


class StockReinvestmentRow(BaseModel):
    month_key:   str
    month_label: str
    investment:  float   # stock buys
    dividends:   float
    interest:    float
    redemption:  float   # dividends + interest
    net:         float   # redemption - investment


@router.get("/summary", response_model=list[StockReinvestmentRow])
def get_stock_reinvestment_summary(owner: str | None = None):
    with get_session() as session:
        monthly = defaultdict(
            lambda: {"investment": 0.0, "dividends": 0.0, "interest": 0.0}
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

        # Dividends and bank interest from bank transactions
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
            if t.category == "Dividends":
                monthly[key]["dividends"] += float(t.amount)
            else:
                monthly[key]["interest"] += float(t.amount)

        result = []
        for key in sorted(monthly.keys(), reverse=True):
            m = monthly[key]
            redemption = m["dividends"] + m["interest"]
            result.append(StockReinvestmentRow(
                month_key=key,
                month_label=dt.strptime(key, "%Y-%m").strftime("%b %Y"),
                investment=m["investment"],
                dividends=m["dividends"],
                interest=m["interest"],
                redemption=redemption,
                net=redemption - m["investment"],
            ))

        return result