"""
Stock reinvestment tracker: money received from stocks and interest against stock
purchases, by month. Used by the Stocks page tab and the stock rebalance agent.

Redemption  = bank credits categorized as Dividends, Interest or
              Redemption > Stock Refund / Stock Redemption
Investment  = all stock buy trades from stock_transactions
Net         = Redemption - Investment (positive = not yet reinvested)
"""

from collections import defaultdict
from datetime import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.stock_reinvestment import (
    DIVIDEND_CATEGORIES,
    REDEMPTION_CATEGORIES,
    STOCK_REDEMPTION_CATEGORIES,
)
from finance_tracker.models.account import Account
from finance_tracker.models.investment import StockTransaction
from finance_tracker.models.transaction import Transaction


def stock_reinvestment_summary(session: Session, owner: str | None = None) -> list[dict]:
    """One row per month, newest first."""
    monthly = defaultdict(
        lambda: {"investment": 0.0, "dividends": 0.0, "interest": 0.0, "stock_redemption": 0.0}
    )

    # Stock buys
    buy_stmt = select(StockTransaction)
    if owner:
        buy_stmt = buy_stmt.join(Account, Account.id == StockTransaction.account_id).where(Account.owner == owner)
    for t in session.execute(buy_stmt).scalars().all():
        if (t.trade_type or "").lower() != "buy":
            continue
        monthly[t.trade_date.strftime("%Y-%m")]["investment"] += float(t.amount)

    # Dividends, bank interest and stock redemptions from bank transactions
    bank_stmt = select(Transaction).where(
        Transaction.category.in_(REDEMPTION_CATEGORIES),
        Transaction.dr_cr == "CR",
    )
    if owner:
        bank_stmt = bank_stmt.join(Account, Account.id == Transaction.account_id).where(Account.owner == owner)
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
        result.append({
            "month_key": key,
            "month_label": dt.strptime(key, "%Y-%m").strftime("%b %Y"),
            "investment": m["investment"],
            "dividends": m["dividends"],
            "interest": m["interest"],
            "stock_redemption": m["stock_redemption"],
            "redemption": redemption,
            "net": redemption - m["investment"],
        })
    return result
