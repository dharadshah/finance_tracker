"""
Return calculations shared by the analysis pages, ported from
Dhara_portfolio.py: XIRR, the Nifty 50 for the same cash flows (public-market
equivalent), per-holding lot returns and period price changes.
"""

import bisect
import math
from datetime import date, timedelta

from finance_tracker.constants.portfolio_analysis import PERIODS
from finance_tracker.utils.dates import add_months, financial_year_start

NAN = float("nan")
Flows = list[tuple[date, float]]


class PriceSeries:
    """Sorted (date, value) points with 'value on or before' lookup."""

    def __init__(self, points: list[tuple[date, float]]):
        pts = sorted(points)
        self.dates = [d for d, _ in pts]
        self.values = [v for _, v in pts]

    def __len__(self) -> int:
        return len(self.dates)

    def at(self, day: date) -> float:
        i = bisect.bisect_right(self.dates, day) - 1
        return self.values[i] if i >= 0 else NAN

    @property
    def last(self) -> tuple[date, float] | None:
        return (self.dates[-1], self.values[-1]) if self.dates else None


def isnan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def xirr(flows: Flows) -> float:
    """Annualized internal rate of return in % for (date, amount) pairs.
    Money you put in is negative, money out / current value is positive."""
    f = [(d, float(a)) for d, a in flows if d is not None and a is not None and abs(float(a)) > 1e-9]
    if len(f) < 2 or not (any(a < 0 for _, a in f) and any(a > 0 for _, a in f)):
        return NAN
    t0 = min(d for d, _ in f)
    t = [(d - t0).days / 365.0 for d, _ in f]
    a = [v for _, v in f]

    def npv(r: float) -> float:
        try:
            return sum(v / (1.0 + r) ** ti for v, ti in zip(a, t))
        except (OverflowError, ZeroDivisionError):
            return NAN

    lo, hi = -0.99, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if isnan(f_lo) or isnan(f_hi) or math.isinf(f_lo) or math.isinf(f_hi) or (f_lo > 0) == (f_hi > 0):
        return NAN
    mid = lo
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if isnan(fm):
            return NAN
        if abs(fm) < 1e-7 or (hi - lo) < 1e-10:
            break
        if (fm > 0) == (f_lo > 0):
            lo, f_lo = mid, fm
        else:
            hi = mid
    return mid * 100


def pme_xirr(flows: Flows, bench: PriceSeries, today: date) -> float:
    """Nifty XIRR for the same cash flows: every rupee in buys Nifty units,
    every rupee out sells them."""
    if not flows or not len(bench):
        return NAN
    units = 0.0
    for d, a in flows:
        b = bench.at(d)
        if isnan(b) or b <= 0:
            return NAN
        units += -float(a) / b
    end = units * bench.at(today)
    if isnan(end) or end <= 0:
        return NAN
    return xirr(list(flows) + [(today, end)])


def lot_returns(lots: list[tuple[date, float]], value_now: float, bench: PriceSeries,
                today: date) -> tuple[float, float]:
    """(your return %, Nifty return %) for the open lots (buy_date, cost) of one holding.
    Held one year or more (amount-weighted): XIRR. Under a year: simple %, since
    annualizing a short period exaggerates it. Nifty = the same rupees on the same dates."""
    inv = sum(c for _, c in lots)
    if not lots or inv <= 0 or isnan(value_now) or not value_now:
        return NAN, NAN
    years = sum((today - d).days * c for d, c in lots) / inv / 365.25
    b_now = bench.at(today) if len(bench) else NAN
    b_then = [bench.at(d) if len(bench) else NAN for d, _ in lots]
    b_ok = not isnan(b_now) and all(not isnan(b) and b > 0 for b in b_then)
    b_val = sum(c * b_now / b for (_, c), b in zip(lots, b_then)) if b_ok else NAN
    if years < 1:
        mine = (value_now / inv - 1) * 100
        ref = (b_val / inv - 1) * 100 if b_ok else NAN
        return mine, ref
    flows = [(d, -c) for d, c in lots]
    mine = xirr(flows + [(today, value_now)])
    ref = xirr(flows + [(today, b_val)]) if b_ok else NAN
    return mine, ref


def period_changes(series: PriceSeries) -> dict[str, float]:
    """% change for each period, from the latest close back to the last close
    on or before the period start."""
    last = series.last
    if not last:
        return {}
    end, latest = last
    out = {}
    for label, days in PERIODS.items():
        if days == "ytd":
            ref = date(end.year, 1, 1) - timedelta(days=1)
        elif days == "fytd":
            ref = financial_year_start(end) - timedelta(days=1)
        else:
            ref = end - timedelta(days=days)
        past = series.at(ref)
        if not isnan(past) and past > 0:
            out[label] = (latest / past - 1.0) * 100.0
    return out


def long_term_from(buy_date: date, months: int = 12) -> date:
    """First day a lot counts as long term (held more than `months`)."""
    return add_months(buy_date, months) + timedelta(days=1)
