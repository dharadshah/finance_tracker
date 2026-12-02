"""
Stock reinvestment tracker.

Redemption  = bank credits categorized as Dividends, Interest or
              Redemption > Stock Refund / Stock Redemption
Investment  = all stock buy trades from stock_transactions
Net         = Redemption - Investment (positive = not yet reinvested)
"""

from fastapi import APIRouter
from pydantic import BaseModel

from finance_tracker.database import get_session
from finance_tracker.services.stock_reinvestment import stock_reinvestment_summary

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
        return [StockReinvestmentRow(**row) for row in stock_reinvestment_summary(session, owner)]
