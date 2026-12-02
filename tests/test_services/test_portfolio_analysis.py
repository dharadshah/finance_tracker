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


# ── Advisor context from the analysis pages ───────────────────────────────────

def _analysis(asset="stocks"):
    holding = {
        "name": "INFY", "label": "INFY", "category": "Stock", "house": "Direct stocks", "equity": True,
        "units": 10.0, "avg_cost": 1400.0, "price": 1500.0, "price_source": "Yahoo", "price_date": "2026-11-13",
        "stale": False, "value": 15000.0, "invested": 14000.0, "gain": 1000.0, "gain_pct": 7.1,
        "purchase_date": "2024-01-01", "first_buy": "2024-01-01", "years_held": 2.9, "annualized": 2.5,
        "bench": 12.0, "under_1yr": False, "unreal_st": 0.0, "unreal_lt": 1000.0,
        "changes": {"1 Month": -3.0, "1 Year": 5.0}, "has_history": True, "weight_pct": 100.0,
    }
    soon = (date.today() + timedelta(days=30)).isoformat()
    return {
        "asset": asset, "as_of": date.today().isoformat(),
        "benchmark": {"label": "Nifty 50 total return (NIFTYBEES)", "last_date": "2026-11-13"},
        "summary": {"value": 15000.0, "invested": 14000.0, "gain": 1000.0, "gain_pct": 7.1,
                    "realized": 500.0, "xirr": 2.5, "bench_xirr": 12.0},
        "holdings": [holding], "category_gaps": [],
        "current_fy": {"fy": "FY 2026-27", "stcg": 0.0, "ltcg": 500.0, "exemption_left": 124500.0},
        "gains_by_fy": [{"fy": "FY 2026-27", "stcg": 0.0, "ltcg": 500.0, "non_equity": 0.0,
                         "taxable_ltcg": 0.0, "est_tax": 0.0}],
        "sales": [{"fy": "FY 2026-27", "sell_date": "2026-06-01", "name": "TCS", "qty": 1.0,
                   "buy_date": "2024-01-01", "gain": 500.0, "term": "Long term"}],
        "lots_turning_long_term": [{"name": "INFY", "units": 2.0, "gain": 200.0, "long_term_from": soon}],
        "observations": ["INFY is 100% of your stocks."], "data_checks": [],
        "applied_actions": [{"date": "2022-07-28", "action": "split", "from": "TATASTEEL", "to": "TATASTEEL",
                             "note": "Split 1:10"}],
    }


def test_formatter_includes_every_page_section():
    from finance_tracker.services.analysis_context_formatter import AnalysisContextFormatter
    text = AnalysisContextFormatter().format(_analysis())
    for part in ("STOCK ANALYSIS PAGE", "INFY", "vs Nifty +12.0%", "gap -9.5", "1 Month -3.0%",
                 "tax-free LTCG still available", "SALES IN FY 2026-27", "TURNING LONG TERM",
                 "OBSERVATIONS", "CORPORATE ACTIONS APPLIED", "Split 1:10"):
        assert part in text, part


def test_formatter_compact_mode_drops_duplicated_detail():
    from finance_tracker.services.analysis_context_formatter import AnalysisContextFormatter
    text = AnalysisContextFormatter().format(_analysis("mutual-funds"), compact=True)
    assert "RETURNS vs NIFTY 50" in text and "avg cost" not in text and "SALES IN" not in text


def test_stock_advisor_sends_page_context_to_llm():
    from finance_tracker.services.advisor_chat_service import ChatTurn, StockAdvisorChatService
    from finance_tracker.services.llm_client import LLMReply
    captured = {}

    class Client:
        def complete(self, system, messages, max_tokens, temperature=None, cancel=None):
            captured.update(system=system, messages=messages)
            return LLMReply(text="advice", model="claude-test")

    class FakeAnalysis:
        def analyze(self, asset, owner, benchmark):
            captured["benchmark"] = benchmark
            return _analysis()

    svc = StockAdvisorChatService(client=Client(), analysis_service=FakeAnalysis())
    svc._load_profile = lambda owner: None
    reply = svc.chat("Dhara", [ChatTurn("user", "What should I sell?")], "price")
    system = captured["system"]
    assert reply.reply == "advice" and reply.model == "claude-test" and captured["benchmark"] == "price"
    assert captured["messages"] == [{"role": "user", "content": "What should I sell?"}]
    assert "SEBI-registered" in system and "STOCK ANALYSIS PAGE" in system and "{" not in system.split("=== PORTFOLIO")[0]


def test_stock_advisor_without_holdings_is_a_clear_error():
    from finance_tracker.services.advisor_chat_service import AdvisorError, ChatTurn, StockAdvisorChatService

    class Empty:
        def analyze(self, *a):
            return {**_analysis(), "holdings": []}

    with pytest.raises(AdvisorError, match="No stock holdings"):
        StockAdvisorChatService(client=object(), analysis_service=Empty()).chat("X", [ChatTurn("user", "hi")])


# ── Buybacks in capital gains ─────────────────────────────────────────────────

def _sale(sell, cost, proceeds, buyback, long_term=False):
    from datetime import date as _d
    from finance_tracker.constants.portfolio_analysis import BUYBACK_DIVIDEND_FROM
    from finance_tracker.utils.dates import financial_year_label
    return {"fy": financial_year_label(sell), "name": "X", "label": "X", "buy_date": _d(2024, 1, 10),
            "sell_date": sell, "qty": 1, "cost": cost, "proceeds": proceeds, "gain": proceeds - cost,
            "long_term": long_term, "unmatched": False, "equity": True, "buyback": buyback,
            "buyback_dividend": buyback and sell >= _d(*BUYBACK_DIVIDEND_FROM)}


def test_buybacks_before_oct_2024_are_exempt_after_are_dividend_plus_loss():
    from datetime import date as _d
    from finance_tracker.services.portfolio_analytics import PortfolioAnalysisService
    svc = PortfolioAnalysisService()
    old = svc._gains_by_fy([_sale(_d(2024, 3, 19), 7065, 10000, True), _sale(_d(2024, 3, 1), 100, 150, False)])
    fy24 = old[0]
    assert fy24["stcg"] == 50 and fy24["buyback_exempt_gain"] == 2935 and fy24["buyback_dividend"] == 0
    new = svc._gains_by_fy([_sale(_d(2025, 6, 2), 7065, 10000, True)])[0]
    assert new["stcg"] == -7065 and new["buyback_dividend"] == 10000
    assert PortfolioAnalysisService._sale_row(_sale(_d(2024, 3, 19), 7065, 10000, True))["term"].startswith("Buyback")


def test_bonus_shares_are_a_nil_cost_lot_dated_the_ex_date():
    from datetime import date as _d
    from finance_tracker.services.fifo_engine import ActionKind, FifoAction, Trade, run_fifo
    trades = [Trade("C", _d(2024, 1, 23), 0, "buy", 7, 5600.0), Trade("C", _d(2025, 7, 4), 1, "sell", 7, 4186.0)]
    bonus = FifoAction(_d(2025, 7, 4), ActionKind.BONUS, "C", None, 1.25, 0.0, "1:4", "bonus")
    res = run_fifo(trades, [bonus])
    assert [(l.qty, l.unit_cost, l.buy_date) for l in res.lots] == [(1.0, 0.0, _d(2025, 7, 4))]
    assert sum(s.cost for s in res.sales) == 5600.0        # the 7 sold shares keep their full cost


def test_several_demergers_on_one_date_use_published_shares():
    from types import SimpleNamespace
    from finance_tracker.services.corporate_actions import remaining_cost_shares
    published = [("VOGL", 0.2149), ("VEDPOWER", 0.1223), ("VAML", 0.0715), ("VISL", 0.0679)]
    rows = [SimpleNamespace(action_type="demerger", old_isin="VEDL", ex_date=date(2026, 4, 30), cost_share=s)
            for _, s in published]
    fractions = remaining_cost_shares(rows)
    actions = [FifoAction(date(2026, 4, 30), ActionKind.DEMERGER, "VEDL", key, 1.0, float(f))
               for (key, _), f in zip(published, fractions)]
    r = run_fifo([buy("VEDL", date(2023, 1, 27), 100, 300)], actions)
    by_key = {l.key: l for l in r.lots}
    for key, share in published:
        assert by_key[key].cost == pytest.approx(30000 * share)
        assert by_key[key].buy_date == date(2023, 1, 27)
    assert by_key["VEDL"].cost == pytest.approx(30000 * 0.5234)


def test_net_intraday_keeps_old_lots_and_records_intraday_sale():
    trades = [buy("BOB", date(2022, 9, 6), 20, 135), buy("BOB", date(2024, 10, 25), 20, 236),
              sell("BOB", date(2026, 9, 3), 30, 240, seq=2), buy("BOB", date(2026, 9, 3), 10, 241, seq=3)]
    r = run_fifo(trades, net_intraday=True)
    assert sum(l.qty for l in r.lots) == 20 and all(l.unit_cost == 236 for l in r.lots)
    intraday = [s for s in r.sales if s.intraday]
    assert len(intraday) == 1 and intraday[0].qty == 10
    assert intraday[0].gain == pytest.approx(10 * 240 - 10 * 241)
    delivery = [s for s in r.sales if not s.intraday]
    assert sum(s.qty for s in delivery) == 20 and all(s.buy_date == date(2022, 9, 6) for s in delivery)


def test_without_net_intraday_same_day_sale_uses_oldest_lots():
    trades = [buy("BOB", date(2022, 9, 6), 20, 135), buy("BOB", date(2026, 9, 3), 10, 241, seq=0),
              sell("BOB", date(2026, 9, 3), 30, 240, seq=1)]
    r = run_fifo(trades)
    assert sum(l.qty for l in r.lots) == 0 and not any(s.intraday for s in r.sales)
