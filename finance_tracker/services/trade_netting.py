"""
Same-day netting of stock trades, the way Zerodha reports holdings.

When a stock is bought and sold on the same day, the matched quantity is an
intraday trade: it never touches the shares held overnight. Only the net
quantity is a delivery buy or sale. For example, selling 30 and buying 10 on
one day is 10 intraday plus a delivery sale of 20 (the 20 oldest shares).

Works with float or Decimal quantities, as long as one type is used throughout.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from finance_tracker.constants.stock_import import TradeType


class DayTrade(Protocol):
    key:    str
    day:    date
    side:   str
    qty:    Any
    amount: Any


@dataclass(frozen=True)
class DayNet:
    key:               str
    day:               date
    side:              str | None   # delivery side; None when everything was intraday
    qty:               Any          # delivery quantity
    amount:            Any          # delivery amount (rupees)
    intraday_qty:      Any
    intraday_cost:     Any          # what the intraday shares were bought for
    intraday_proceeds: Any          # what they were sold for
    last:              Any          # the day's last trade, for its symbol and the like


def net_same_day(trades: list[DayTrade]) -> list[DayNet]:
    """One DayNet per (key, day), in the order each pair first appears."""
    groups: dict[tuple[str, date], list[DayTrade]] = {}
    for t in trades:
        groups.setdefault((t.key, t.day), []).append(t)

    out = []
    for (key, day), items in groups.items():
        zero = items[0].qty * 0
        buy_qty = sum((t.qty for t in items if t.side == TradeType.BUY), zero)
        buy_amt = sum((t.amount for t in items if t.side == TradeType.BUY), zero)
        sell_qty = sum((t.qty for t in items if t.side != TradeType.BUY), zero)
        sell_amt = sum((t.amount for t in items if t.side != TradeType.BUY), zero)

        matched = min(buy_qty, sell_qty)
        in_cost = buy_amt * matched / buy_qty if matched else zero
        in_proceeds = sell_amt * matched / sell_qty if matched else zero
        if buy_qty > sell_qty:
            side, qty, amount = TradeType.BUY, buy_qty - matched, buy_amt - in_cost
        elif sell_qty > buy_qty:
            side, qty, amount = TradeType.SELL, sell_qty - matched, sell_amt - in_proceeds
        else:
            side, qty, amount = None, zero, zero
        out.append(DayNet(key, day, side, qty, amount, matched, in_cost, in_proceeds, items[-1]))
    return out
