"""
First-in-first-out lot matching with corporate actions, as Indian tax rules
require. Ported from run_fifo() in Dhara_portfolio.py.

Actions are applied at the start of their date, before that day's trades:
- split:    every lot's quantity times the ratio, unit cost divided by it
- rename:   lots move to another key (optionally with a ratio), e.g. an ISIN change
- merge:    like rename, but only whole shares convert (the fraction is paid in
            cash; every lot gives up its share of it)
- demerger: new lots in another key with the same buy dates, carrying
            cost_fraction of the cost; the parent keeps its units and the rest
            of the cost. Only whole new shares are credited.

With net_intraday, a stock bought and sold on the same day is netted first
(see trade_netting): the matched quantity is an intraday sale that does not
touch older lots, and only the net quantity is a delivery buy or sale.
"""

from dataclasses import dataclass, field
from datetime import date

from finance_tracker.services.trade_netting import net_same_day
from finance_tracker.utils.dates import add_months

_EPS = 1e-9
_UNMATCHED_EPS = 1e-3


class ActionKind:
    SPLIT = "split"
    BONUS = "bonus"     # new lot of whole bonus shares at nil cost, dated the ex-date
    RENAME = "rename"
    MERGE = "merge"
    DEMERGER = "demerger"


@dataclass(frozen=True)
class Trade:
    key:    str
    day:    date
    seq:    int        # order within the day
    side:   str        # "buy" / "sell"
    qty:    float
    amount: float      # rupees, positive
    buyback: bool = False   # shares tendered in a company buyback (taxed differently)


@dataclass(frozen=True)
class FifoAction:
    day:           date
    kind:          str
    src:           str
    dst:           str | None = None
    ratio:         float = 1.0
    cost_fraction: float = 0.0
    note:          str = ""
    label:         str = ""        # what happened, for display (split, bonus, merger ...)


@dataclass
class OpenLot:
    key:       str
    qty:       float
    unit_cost: float
    buy_date:  date

    @property
    def cost(self) -> float:
        return self.qty * self.unit_cost


@dataclass
class Sale:
    key:       str
    buy_date:  date | None
    sell_date: date
    qty:       float
    cost:      float | None
    proceeds:  float
    unmatched: bool
    buyback:   bool = False
    intraday:  bool = False    # bought and sold on the same day

    @property
    def gain(self) -> float | None:
        return None if self.cost is None else self.proceeds - self.cost

    @property
    def long_term(self) -> bool:
        return self.buy_date is not None and self.sell_date > add_months(self.buy_date, 12)


@dataclass
class AppliedAction:
    day:         date
    kind:        str
    src:         str
    dst:         str
    qty_before:  float
    note:        str


@dataclass
class FifoResult:
    lots:     list[OpenLot] = field(default_factory=list)
    sales:    list[Sale] = field(default_factory=list)
    applied:  list[AppliedAction] = field(default_factory=list)
    aliases:  dict[str, str] = field(default_factory=dict)


def _trim_fraction(lots: list[list]) -> list[list]:
    """Keep whole shares only (the fraction is paid in cash); every lot gives up
    its share of the fraction, so its cost leaves in proportion."""
    total = sum(l[0] for l in lots)
    whole = int(total + _EPS)
    if total - whole <= _EPS:
        return lots
    return [[l[0] * whole / total, l[1], l[2]] for l in lots] if whole > 0 else []


def net_intraday_trades(trades: list[Trade]) -> tuple[list[Trade], list[Sale]]:
    """Delivery trades after same-day netting, plus the intraday sales. Buyback
    tenders are never netted."""
    plain = [t for t in trades if not t.buyback]
    delivery = [t for t in trades if t.buyback]
    intraday = []
    for n in net_same_day(plain):
        if n.intraday_qty > _EPS:
            intraday.append(Sale(n.key, n.day, n.day, n.intraday_qty, n.intraday_cost,
                                 n.intraday_proceeds, False, False, True))
        if n.side is not None:
            delivery.append(Trade(n.key, n.day, n.last.seq, n.side, n.qty, n.amount))
    return delivery, intraday


def run_fifo(trades: list[Trade], actions: list[FifoAction] | None = None,
             net_intraday: bool = False) -> FifoResult:
    book: dict[str, list[list]] = {}          # key -> [[qty, unit_cost, buy_date], ...]
    result = FifoResult()
    if net_intraday:
        trades, result.sales = net_intraday_trades(trades)

    events = [(a.day, 0, i, a) for i, a in enumerate(actions or [])]
    events += [(t.day, 1, t.seq, t) for t in trades]
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    for day, kind, _, ev in events:
        if kind == 0:
            _apply_action(book, ev, result)
            continue

        t: Trade = ev
        key = t.key
        while key in result.aliases:
            key = result.aliases[key]
        if t.qty <= 0:
            continue
        unit = t.amount / t.qty
        lots = book.setdefault(key, [])
        if t.side == "buy":
            lots.append([t.qty, unit, day])
            continue
        remaining = t.qty
        while remaining > _EPS and lots:
            lot = lots[0]
            take = min(lot[0], remaining)
            result.sales.append(Sale(key, lot[2], day, take, take * lot[1], take * unit, False, t.buyback))
            lot[0] -= take
            remaining -= take
            if lot[0] <= _EPS:
                lots.pop(0)
        if remaining > _UNMATCHED_EPS:
            result.sales.append(Sale(key, None, day, remaining, None, remaining * unit, True, t.buyback))

    result.lots = [OpenLot(k, l[0], l[1], l[2]) for k, ls in book.items() for l in ls if l[0] > 1e-6]
    return result


def _apply_action(book: dict[str, list[list]], a: FifoAction, result: FifoResult) -> None:
    held = book.get(a.src, [])
    q_before = sum(l[0] for l in held)
    if not held or q_before <= 0:
        return
    if a.kind == ActionKind.BONUS:
        bonus = int(q_before * (a.ratio - 1) + _EPS)       # whole shares; fractions paid in cash
        if bonus > 0:
            held.append([float(bonus), 0.0, a.day])
    elif a.kind == ActionKind.SPLIT:
        for l in held:
            l[0] *= a.ratio
            l[1] /= a.ratio
    elif a.kind in (ActionKind.RENAME, ActionKind.MERGE):
        moved = [[l[0] * a.ratio, l[1] / a.ratio, l[2]] for l in held]
        if a.kind == ActionKind.MERGE:
            moved = _trim_fraction(moved)
        book[a.dst] = book.get(a.dst, []) + moved
        book[a.src] = []
        result.aliases[a.src] = a.dst
    elif a.kind == ActionKind.DEMERGER:
        new = [[l[0] * a.ratio, l[1] * a.cost_fraction / a.ratio, l[2]] for l in held]
        for l in held:
            l[1] *= (1 - a.cost_fraction)
        book[a.dst] = book.get(a.dst, []) + _trim_fraction(new)
    result.applied.append(AppliedAction(a.day, a.label or a.kind, a.src, a.dst or a.src, q_before, a.note))
