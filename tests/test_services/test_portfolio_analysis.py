"""
Tests for the analysis engine ported from Dhara_portfolio.py: FIFO with
corporate actions, XIRR, Nifty comparison, period changes, Yahoo parsing and
NAV-verified fund matching.
"""

from datetime import date, timedelta

import pytest

from finance_tracker.services.fifo_engine import ActionKind, FifoAction, Trade, run_fifo
from finance_tracker.services.market_data_service import SchemeMatcher, YahooChartClient
from finance_tracker.services.return_math import PriceSeries, lot_returns, period_changes, pme_xirr, xirr


def buy(key, d, qty, price, seq=0):
    return Trade(key, d, seq, "buy", qty, qty * price)


def sell(key, d, qty, price, seq=1):
    return Trade(key, d, seq, "sell", qty, qty * price)


# ── FIFO ──────────────────────────────────────────────────────────────────────

def test_fifo_sells_oldest_lot_first_and_flags_long_term():
    r = run_fifo([buy("A", date(2023, 1, 2), 10, 100), buy("A", date(2024, 6, 3), 10, 200),
                  sell("A", date(2024, 8, 1), 15, 300)])
    assert [(s.qty, s.cost, s.long_term) for s in r.sales] == [(10, 1000, True), (5, 1000, False)]
    assert [(l.qty, l.unit_cost) for l in r.lots] == [(5, 200)]


def test_fifo_unmatched_sale_has_no_cost():
    r = run_fifo([sell("A", date(2024, 1, 2), 5, 100)])
    assert r.sales[0].unmatched and r.sales[0].cost is None


def test_split_keeps_cost_and_buy_date():
    r = run_fifo([buy("OLD", date(2022, 6, 28), 7, 880)],
                 [FifoAction(date(2022, 7, 28), ActionKind.RENAME, "OLD", "NEW", 10)])
    lot = r.lots[0]
    assert lot.key == "NEW" and lot.qty == pytest.approx(70) and lot.cost == pytest.approx(6160)
    assert lot.buy_date == date(2022, 6, 28)


def test_merge_pays_fraction_in_cash():
    r = run_fifo([buy("HDFC", date(2022, 10, 3), 6, 2500)],
                 [FifoAction(date(2023, 7, 13), ActionKind.MERGE, "HDFC", "HDFCBANK", 1.68)])
    assert sum(l.qty for l in r.lots) == pytest.approx(10)
    assert sum(l.cost for l in r.lots) == pytest.approx(15000 * 10 / 10.08)


def test_trades_after_merge_follow_the_alias():
    r = run_fifo([buy("DVR", date(2023, 1, 2), 10, 100), sell("DVR", date(2024, 10, 1), 7, 150)],
                 [FifoAction(date(2024, 9, 1), ActionKind.MERGE, "DVR", "TM", 0.7)])
    assert not r.lots and not r.sales[0].unmatched and r.sales[0].key == "TM"


def test_demerger_moves_cost_share_and_floors_new_shares():
    r = run_fifo([buy("ITC", date(2024, 3, 21), 16, 400)],
                 [FifoAction(date(2025, 1, 6), ActionKind.DEMERGER, "ITC", "HOTELS", 0.1, 0.1351)])
    by_key = {l.key: l for l in r.lots}
    assert by_key["ITC"].qty == 16 and by_key["ITC"].cost == pytest.approx(6400 * 0.8649)
    assert by_key["HOTELS"].qty == pytest.approx(1)
    assert by_key["HOTELS"].buy_date == date(2024, 3, 21)


# ── Returns ───────────────────────────────────────────────────────────────────

def test_xirr_doubling_in_one_year_is_100_percent():
    assert xirr([(date(2023, 1, 1), -100), (date(2024, 1, 1), 200)]) == pytest.approx(100, abs=0.5)


def test_xirr_needs_money_in_and_out():
    import math
    assert math.isnan(xirr([(date(2023, 1, 1), -100)]))


def test_pme_matches_benchmark_growth():
    bench = PriceSeries([(date(2023, 1, 1), 100.0), (date(2024, 1, 1), 110.0)])
    assert pme_xirr([(date(2023, 1, 1), -1000)], bench, date(2024, 1, 1)) == pytest.approx(10, abs=0.2)


def test_lot_returns_short_holding_uses_simple_percent():
    today = date(2024, 6, 1)
    bench = PriceSeries([(date(2024, 1, 1), 100.0), (today, 105.0)])
    mine, ref = lot_returns([(date(2024, 1, 1), 1000)], 1200, bench, today)
    assert mine == pytest.approx(20) and ref == pytest.approx(5)


def test_period_changes():
    end = date(2026, 11, 13)
    s = PriceSeries([(end - timedelta(days=400), 50.0), (end - timedelta(days=365), 80.0),
                     (end - timedelta(days=7), 95.0), (end, 100.0)])
    ch = period_changes(s)
    assert ch["1 Year"] == pytest.approx(25) and ch["1 Week"] == pytest.approx(100 / 95 * 100 - 100)


# ── Market data parsing and matching ──────────────────────────────────────────

def test_yahoo_parsing(monkeypatch):
    payload = {"chart": {"result": [{
        "meta": {"gmtoffset": 19800},
        "timestamp": [1700000000, 1700086400, 1700172800],
        "indicators": {"quote": [{"close": [100.0, None, 102.5]}], "adjclose": [{"adjclose": [99.0, None, 101.0]}]},
        "events": {"splits": {"1700086400": {"date": 1700086400, "numerator": 10, "denominator": 1}}},
    }]}}

    class Resp:
        def raise_for_status(self): pass
        def json(self): return payload

    monkeypatch.setattr("finance_tracker.services.market_data_service.httpx.get", lambda *a, **k: Resp())
    closes, splits = YahooChartClient().history("X.NS", date(2023, 1, 1))
    assert [v for _, v in closes] == [100.0, 102.5]
    assert splits[0][1] == 10.0
    adj, _ = YahooChartClient().history("X.NS", date(2023, 1, 1), adjusted=True)
    assert [v for _, v in adj] == [99.0, 101.0]


class FakeMfapi:
    def __init__(self, histories):
        self.histories = histories

    def history(self, code):
        return {"scheme_name": f"code {code}", "scheme_category": "Equity Scheme - Small Cap Fund"}, self.histories[code]


def test_matcher_accepts_only_nav_verified_candidate():
    schemes = [(1, "Quant Small Cap Fund - Growth Option - Direct Plan"),
               (2, "Quant Small Cap Fund - Growth Option - Direct Plan (lookalike)"),
               (3, "Quant Small Cap Fund - Regular Plan - Growth")]
    hist = {1: [(date(2026, 1, 1), 250.0)], 2: [(date(2026, 1, 1), 199.5)], 3: [(date(2026, 1, 1), 190.0)]}
    m = SchemeMatcher(FakeMfapi(hist)).match("Quant Small Cap Growth Direct Plan", date(2026, 1, 5), 200.0, schemes)
    assert m.code == 2 and m.status == "verified"


def test_matcher_rejects_when_no_nav_agrees():
    schemes = [(1, "Quant Small Cap Fund - Growth Option - Direct Plan")]
    m = SchemeMatcher(FakeMfapi({1: [(date(2026, 1, 1), 250.0)]})).match(
        "Quant Small Cap Growth Direct Plan", date(2026, 1, 5), 200.0, schemes)
    assert m.code is None and m.status.startswith("unverified")
