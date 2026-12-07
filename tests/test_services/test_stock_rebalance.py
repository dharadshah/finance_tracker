"""Tests for the stock rebalance agent: its data, tools, report builder, web search
handling in the LLM client, and the API."""

import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from finance_tracker.config import settings
from finance_tracker.constants.stock_rebalance import SectorStatus, StockToolName
from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.stock_sector import StockSectorTarget
from finance_tracker.models.transaction import Transaction
from finance_tracker.services.advisor_tools.stock_tools import stock_rebalance_tools, stock_review_tools
from finance_tracker.services.llm_client import AnthropicLLMClient, LLMCallError, LLMReply, get_llm_client
from finance_tracker.services.stock_rebalance_agent import (
    ReportBuilder,
    StockRebalanceAgent,
    StockRebalanceChat,
    StockRebalanceError,
)
from finance_tracker.services.stock_rebalance_data import StockRebalanceData, save_baseline

TODAY = date(2026, 12, 2)


def holding(name, value, invested, price=100.0, price_date="2026-12-01", **kw):
    return {"name": name, "units": value / price, "avg_cost": invested / (value / price), "price": price,
            "price_date": price_date, "price_source": "Yahoo", "value": value, "invested": invested,
            "gain": value - invested, "gain_pct": (value / invested - 1) * 100, "equity": True,
            "first_buy": "2023-01-02", "years_held": 3.9, "annualized": 12.0, "bench": 10.0,
            "unreal_st": 0.0, "unreal_lt": value - invested, "under_1yr": False,
            "changes": {"1 Month": 2.0, "1 Year": 15.0, "1 Day": 0.1}, **kw}


ANALYSIS = {
    "as_of": "2026-12-02",
    "summary": {"value": 100000.0, "invested": 80000.0, "gain": 20000.0, "gain_pct": 25.0, "realized": 1000.0,
                "xirr": 12.0, "bench_xirr": 11.0},
    "holdings": [
        holding("HDFCBANK", 30000.0, 25000.0, price=800.0),
        holding("LTM", 20000.0, 22000.0, price=4000.0, price_date="2026-11-13"),
        holding("PREMIERENE", 50000.0, 33000.0, price=850.0),
    ],
    "current_fy": {"fy": "FY 2026-27", "stcg": -500.0, "ltcg": 70000.0, "exemption_left": 55000.0},
    "gains_by_fy": [{"fy": "FY 2026-27", "exemption": 125000.0, "taxable_ltcg": 0.0, "est_tax": 0.0}],
    "lots_turning_long_term": [{"name": "LTM", "units": 1.0, "gain": 100.0, "long_term_from": "2026-12-20"},
                               {"name": "LTM", "units": 1.0, "gain": 50.0, "long_term_from": "2027-06-20"}],
    "observations": ["PREMIERENE is 50% of your stocks."],
    "data_checks": [],
}


class FakeAnalysis:
    def __init__(self):
        self.calls = 0

    def analyze(self, asset, owner, benchmark):
        self.calls += 1
        return ANALYSIS


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        s.add(Account(id=1, name="Bank", institution="HDFC", owner="Dhara", account_type="savings"))
        s.add_all([StockSectorTarget(owner="Dhara", sector=sec, target_pct=Decimal(str(p)), updated_at=TODAY)
                   for sec, p in (("Banking", 40), ("IT / Technology", 40), ("Solar & BESS Manufacturing", 20))])
        s.add(Transaction(account_id=1, txn_date=date(2026, 11, 5), description="DIV", amount=Decimal("1500"),
                          dr_cr="CR", category="Dividends"))
        s.commit()

    @contextmanager
    def factory():
        session = Session()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    return factory


@pytest.fixture
def data(session_factory):
    return StockRebalanceData("Dhara", entered_cash=10000.0, analysis_service=FakeAnalysis(),
                              session_factory=session_factory, refresher=lambda: NS(stocks_updated=3, stocks_failed=[],
                                                                                   errors=[], seconds=1.5),
                              today=lambda: TODAY)


def test_portfolio_weights_sectors_and_stale_prices(data):
    p = data.portfolio()
    rows = {r["symbol"]: r for r in p["holdings"]}
    assert rows["PREMIERENE"]["weight_pct"] == 50.0 and rows["HDFCBANK"]["sector"] == "Banking"
    assert rows["LTM"]["price_stale"] and not rows["HDFCBANK"]["price_stale"]
    assert p["stale_price_count"] == 1 and p["totals"]["current_value"] == 100000.0


def test_unknown_symbol_is_an_error_for_the_model(data):
    r = stock_rebalance_tools(data).execute(StockToolName.GET_PORTFOLIO, {"symbols": ["XYZ"]})
    assert r.is_error and "XYZ" in r.content


def test_sector_gaps_use_market_value_and_the_saved_targets(data):
    s = data.sectors()
    rows = {r["sector"]: r for r in s["sectors"]}
    assert rows["Banking"]["target_amount"] == 40000.0 and rows["Banking"]["gap_amount"] == 10000.0
    assert rows["Banking"]["status"] == SectorStatus.UNDER
    assert rows["Solar & BESS Manufacturing"]["status"] == SectorStatus.OVER
    assert rows["FMCG"]["status"] == SectorStatus.NO_TARGET and rows["FMCG"]["target_amount"] is None
    assert s["growth_theme"]["pct_of_portfolio"] == 50.0 and s["baseline_amount"] is None


def test_baseline_sets_the_target_amounts(data, session_factory):
    with session_factory() as session:
        save_baseline(session, "Dhara", 200000.0)
    rows = {r["sector"]: r for r in data.sectors()["sectors"]}
    assert rows["Banking"]["target_amount"] == 80000.0 and rows["Banking"]["gap_amount"] == 50000.0


def test_tax_lists_only_lots_turning_long_term_soon(data):
    t = data.tax(["LTM"])
    assert [lot["long_term_from"] for lot in t["lots_turning_long_term_soon"]] == ["2026-12-20"]
    assert t["realised_this_fy"]["ltcg_exemption_left"] == 55000.0


def test_cash_reports_the_entered_amount_and_pending_reinvestment(data):
    c = data.cash()
    assert c["entered_for_this_review"] == 10000.0 and c["pending_reinvestment"] == 1500.0


def test_refresh_clears_the_cached_analysis(data):
    data.portfolio()
    data.portfolio()
    assert data._analysis_service.calls == 1
    assert data.refresh_prices()["stocks_updated"] == 3
    data.portfolio()
    assert data._analysis_service.calls == 2


def test_write_tools_need_an_explicit_request(data):
    reg = stock_rebalance_tools(data)
    assert StockToolName.REFRESH_PRICES not in reg.for_message("what should I buy?").names()
    assert StockToolName.REFRESH_PRICES in reg.for_message("Please refresh the prices").names()
    assert StockToolName.SET_SECTOR in reg.for_message("Move LTM to the IT sector").names()
    assert StockToolName.REFRESH_PRICES in stock_review_tools(data).names()
    assert StockToolName.SET_SECTOR not in stock_review_tools(data).names()


def test_set_sector_rejects_unknown_sectors(data):
    r = stock_rebalance_tools(data).execute(StockToolName.SET_SECTOR, {"symbol": "LTM", "sector": "Software"})
    assert r.is_error and "Unknown sector" in r.content


# -- report ---------------------------------------------------------------------------------

RAW = {
    "summary": {"overview": "Concentrated in solar.", "major_risks": ["PREMIERENE is half the portfolio"]},
    "sector_notes": [{"sector": "Banking", "note": "Add to HDFC Bank."}],
    "stock_reviews": [{"symbol": "hdfcbank", "fundamentals": "ROE 15%", "valuation": "P/B 2.4",
                       "assessment": "accumulate", "reason": "Quality", "verified_online": True}],
    "actions": {"buy": [{"symbol": "HDFCBANK", "reason": "Underfunded banking"}], "sell": "none"},
    "deployment_plan": {"cash_available": 99999, "note": "Keep the rest",
                        "lines": [{"symbol": "HDFCBANK", "quantity": "11.7", "price": 700},
                                  {"symbol": "NEWCO", "quantity": 2, "price": 500, "sector": "FMCG"}]},
    "risks_and_questions": ["Semiconductor target not set"],
    "sources": [{"title": "Q2 results", "url": "https://example.com/q2", "date": "2026-10-20"}, {"title": "no url"}],
}


def test_report_takes_figures_from_the_tools(data):
    r = ReportBuilder(data, TODAY).build(RAW, 10000.0)
    reviews = {x["symbol"]: x for x in r["stock_reviews"]}
    assert set(reviews) == {"HDFCBANK", "LTM", "PREMIERENE"}          # every holding, reviewed or not
    assert reviews["HDFCBANK"]["assessment"] == "Accumulate" and reviews["HDFCBANK"]["one_year_pct"] == 15.0
    assert reviews["LTM"]["assessment"] is None
    dash = {x["sector"]: x for x in r["sector_dashboard"]}
    assert dash["Banking"]["gap"] == 10000.0 and dash["Banking"]["note"] == "Add to HDFC Bank."
    assert r["summary"]["total_value"] == 100000.0 and r["summary"]["growth_exposure_pct"] == 50.0
    assert r["actions"]["buy"][0]["symbol"] == "HDFCBANK" and r["actions"]["sell"] == []
    assert len(r["sources"]) == 1


def test_deployment_uses_whole_shares_and_the_tracker_price(data):
    d = ReportBuilder(data, TODAY).build(RAW, 10000.0)["deployment_plan"]
    hdfc, new = d["lines"]
    assert hdfc["quantity"] == 11 and hdfc["price"] == 800.0 and hdfc["amount"] == 8800.0   # held: tracker price
    assert new["new_stock"] and new["amount"] == 1000.0
    assert d["cash_available"] == 10000.0 and d["total"] == 9800.0 and d["remaining_cash"] == 200.0


# -- agent with a fake model -------------------------------------------------------------------

class FakeClient:
    supports_tools = True

    def __init__(self, text, fail_with_search=None):
        self.text, self.fail_with_search, self.calls = text, fail_with_search, []

    def complete_with_tools(self, system, messages, tools, **kw):
        self.calls.append({"system": system, "messages": messages, "tools": tools.names(), **kw})
        if self.fail_with_search and kw.get("server_tools"):
            raise LLMCallError(self.fail_with_search)
        return LLMReply(text=self.text, model="claude-test", tools_used=[StockToolName.GET_PORTFOLIO],
                        web_searches=["HDFC Bank Q2 FY27 results"] if kw.get("server_tools") else [])


SEARCH = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]


def test_agent_builds_the_report_with_web_search(data):
    client = FakeClient(json.dumps(RAW))
    agent = StockRebalanceAgent(client, today=lambda: TODAY, data_factory=lambda o, c: data, web_search=SEARCH)
    report = agent.generate_report("Dhara", 10000.0)
    call = client.calls[0]
    assert call["server_tools"] == SEARCH and "Rs 10,000" in call["messages"][0]["content"]
    assert "No target" in call["system"] or "no target" in call["system"].lower()
    assert "40" not in call["system"].split("Today is")[0]            # no targets written into the prompt
    assert report["web_searches"] == ["HDFC Bank Q2 FY27 results"]
    assert not any("Web search" in w for w in report["warnings"])


def test_agent_runs_without_web_search_when_the_provider_rejects_it(data):
    client = FakeClient(json.dumps(RAW), fail_with_search="Anthropic request failed: web_search is not enabled")
    agent = StockRebalanceAgent(client, today=lambda: TODAY, data_factory=lambda o, c: data, web_search=SEARCH)
    report = agent.generate_report("Dhara")
    assert len(client.calls) == 2 and "server_tools" not in client.calls[1] or not client.calls[1].get("server_tools")
    assert any("Web search could not be used" in w for w in report["warnings"])


def test_agent_rejects_a_reply_without_json(data):
    agent = StockRebalanceAgent(FakeClient("I could not finish."), today=lambda: TODAY,
                                data_factory=lambda o, c: data, web_search=[])
    with pytest.raises(StockRebalanceError):
        agent.generate_report("Dhara")


def test_chat_offers_write_tools_only_when_asked(data):
    from finance_tracker.services.advisor_chat_service import ChatTurn
    client = FakeClient("Banking is underfunded by Rs 10,000.")
    chat = StockRebalanceChat(client, today=lambda: TODAY, data_factory=lambda o, c: data, web_search=SEARCH)
    reply = chat.chat("Dhara", [ChatTurn("user", "Which sector is most underfunded?")])
    assert StockToolName.REFRESH_PRICES not in client.calls[0]["tools"]
    assert reply.tools_used == [StockToolName.GET_PORTFOLIO, "web_search"]
    chat.chat("Dhara", [ChatTurn("user", "refresh the prices first")])
    assert StockToolName.REFRESH_PRICES in client.calls[1]["tools"]


# -- web search in the Anthropic tool loop ----------------------------------------------------

class Stream:
    def __init__(self, events, final):
        self.events, self.final = events, final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.final


def test_pause_turn_is_sent_back_and_searches_are_collected(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")
    claude = get_llm_client()
    assert isinstance(claude, AnthropicLLMClient)
    search = NS(type="server_tool_use", name="web_search", input={"query": "Nifty outlook December 2026"})
    result = NS(type="web_search_tool_result",
                content=[NS(url="https://example.com/a", title="Outlook", page_age="2 days ago")])
    paused = NS(stop_reason="pause_turn", content=[search, result])
    done = NS(stop_reason="end_turn", content=[])
    replies = iter([
        Stream([NS(type="content_block_stop", content_block=search),
                NS(type="content_block_stop", content_block=result)], paused),
        Stream([NS(type="content_block_delta", delta=NS(type="text_delta", text="Markets are mixed."))], done),
    ])
    calls, events = [], []

    def stream(**kw):
        calls.append(kw)
        return next(replies)

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    from finance_tracker.services.advisor_tools.base import ToolRegistry
    reply = claude.complete_with_tools("sys", [{"role": "user", "content": "news?"}], ToolRegistry([]),
                                       max_tokens=4000, server_tools=SEARCH, on_event=events.append)
    assert reply.text == "Markets are mixed." and reply.web_searches == ["Nifty outlook December 2026"]
    assert reply.sources[0]["url"] == "https://example.com/a"
    assert calls[0]["tools"] == SEARCH
    assert calls[1]["messages"][-1] == {"role": "assistant", "content": paused.content}
    kinds = [(e.type, e.tool) for e in events if e.type in ("tool_started", "tool_done")]
    assert kinds == [("tool_started", "web_search"), ("tool_done", "web_search")]


# -- API --------------------------------------------------------------------------------------

def test_settings_api_saves_the_baseline(session_factory, monkeypatch):
    from fastapi.testclient import TestClient
    from finance_tracker.api.main import app
    from finance_tracker.api.routers import stock_rebalance as router
    monkeypatch.setattr(router, "get_session", session_factory)
    client = TestClient(app)
    assert client.get("/api/stocks/rebalance/settings", params={"owner": "Dhara"}).json() == {
        "baseline_amount": None, "pending_reinvestment": 1500.0}
    r = client.put("/api/stocks/rebalance/settings", params={"owner": "Dhara"}, json={"baseline_amount": 1600000})
    assert r.status_code == 200 and r.json()["baseline_amount"] == 1600000.0
    assert client.put("/api/stocks/rebalance/settings", params={"owner": "Dhara"},
                      json={"baseline_amount": -5}).status_code == 422


def test_stream_api_sends_progress_then_the_report(monkeypatch):
    from fastapi.testclient import TestClient
    from finance_tracker.api.main import app
    from finance_tracker.api.routers import stock_rebalance as router
    from finance_tracker.constants.agent_events import AgentEventType
    from finance_tracker.services.agent_events import AgentEvent
    seen = {}

    def fake(self, owner, cash, token, on_event, reinvest_sales=True):
        seen.update(owner=owner, cash=cash, reinvest=reinvest_sales)
        on_event(AgentEvent(AgentEventType.TOOL_STARTED, tool="get_stock_portfolio"))
        on_event(AgentEvent(AgentEventType.THINKING, text="Checking "))
        on_event(AgentEvent(AgentEventType.THINKING, text="sectors"))
        return {"owner": owner, "summary": {"overview": "ok"}}

    monkeypatch.setattr(router.StockRebalanceAgent, "generate_report", fake)
    r = TestClient(app).post("/api/stocks/rebalance/stream",
                             params={"owner": "Dhara", "cash": 25000, "reinvest_sales": "false"})
    lines = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert seen == {"owner": "Dhara", "cash": 25000.0, "reinvest": False}
    assert [x["type"] for x in lines] == ["tool_started", "thinking", "report"]
    assert lines[1]["text"] == "Checking sectors" and lines[2]["report"]["summary"]["overview"] == "ok"


def test_stream_api_reports_errors(monkeypatch):
    from fastapi.testclient import TestClient
    from finance_tracker.api.main import app
    from finance_tracker.api.routers import stock_rebalance as router

    def fail(self, owner, cash, token, on_event, reinvest_sales=True):
        raise StockRebalanceError("The agent's reply did not contain a JSON report.")

    monkeypatch.setattr(router.StockRebalanceAgent, "generate_report", fail)
    r = TestClient(app).post("/api/stocks/rebalance/stream", params={"owner": "Dhara"})
    line = json.loads(r.text.strip().splitlines()[-1])
    assert line == {"type": "error", "status": 502, "detail": "The agent's reply did not contain a JSON report."}


SALE_RAW = {
    "actions": {"reduce": [{"symbol": "PREMIERENE", "quantity": "10", "reason": "Overweight"}],
                "sell": [{"symbol": "LTM", "reason": "Thesis broken"}]},
    "deployment_plan": {"lines": [{"symbol": "HDFCBANK", "quantity": 15, "price": 800}]},
}


def test_sale_proceeds_are_added_to_the_money_to_deploy(data):
    r = ReportBuilder(data, TODAY).build(SALE_RAW, 5000.0, reinvest_sales=True)
    reduce, sell = r["actions"]["reduce"][0], r["actions"]["sell"][0]
    assert reduce["quantity"] == 10 and reduce["est_proceeds"] == 8500.0      # 10 x 850 (tracker price)
    assert sell["quantity"] == 5 and sell["est_proceeds"] == 20000.0          # no number: the whole holding
    d = r["deployment_plan"]
    assert r["sale_proceeds"] == 28500.0 and d["sale_proceeds"] == 28500.0
    assert d["cash_available"] == 33500.0 and d["total"] == 12000.0 and d["remaining_cash"] == 21500.0


def test_sale_proceeds_kept_as_cash_when_reinvest_is_off(data):
    d = ReportBuilder(data, TODAY).build(SALE_RAW, 5000.0, reinvest_sales=False)["deployment_plan"]
    assert d["sale_proceeds"] == 0.0 and d["cash_available"] == 5000.0


def test_warns_when_sales_are_not_reinvested(data):
    raw = {"actions": SALE_RAW["actions"], "deployment_plan": {"lines": []}}
    r = ReportBuilder(data, TODAY).build(raw, None, reinvest_sales=True)
    assert any("planned no purchases" in w for w in r["warnings"])


def test_sale_larger_than_the_holding_is_capped(data):
    raw = {"actions": {"reduce": [{"symbol": "LTM", "quantity": 50}]}}
    r = ReportBuilder(data, TODAY).build(raw, None)
    assert r["actions"]["reduce"][0]["quantity"] == 5 and any("limited to the 5" in w for w in r["warnings"])


def test_task_tells_the_agent_to_reinvest_sale_proceeds(data):
    client = FakeClient(json.dumps(RAW))
    agent = StockRebalanceAgent(client, today=lambda: TODAY, data_factory=lambda o, c: data, web_search=[])
    agent.generate_report("Dhara")
    assert "reinvests the proceeds" in client.calls[0]["messages"][0]["content"]
    agent.generate_report("Dhara", reinvest_sales=False)
    assert "keeps the proceeds" in client.calls[1]["messages"][0]["content"]


def test_requests_use_prompt_caching_and_usage_is_added_up(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")
    claude = get_llm_client()
    usage1 = NS(input_tokens=100, output_tokens=50, cache_creation_input_tokens=9000, cache_read_input_tokens=0,
                server_tool_use=NS(web_search_requests=2))
    usage2 = NS(input_tokens=40, output_tokens=900, cache_creation_input_tokens=3000, cache_read_input_tokens=9000,
                server_tool_use=None)
    tool = NS(type="tool_use", id="t1", name=StockToolName.GET_CASH, input={})
    replies = iter([Stream([], NS(stop_reason="tool_use", content=[tool], usage=usage1)),
                    Stream([NS(type="content_block_delta", delta=NS(type="text_delta", text="Done."))],
                           NS(stop_reason="end_turn", content=[], usage=usage2))])
    calls = []

    def stream(**kw):
        calls.append(kw)
        return next(replies)

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolRegistry

    class Cash(AdvisorTool):
        name = StockToolName.GET_CASH
        input_schema = {"type": "object", "properties": {}}

        def run(self, args):
            return {"cash": 1}

    reply = claude.complete_with_tools("sys", [{"role": "user", "content": "go"}], ToolRegistry([Cash()]),
                                       max_tokens=4000)
    assert all(c["extra_body"] == {"cache_control": {"type": "ephemeral"}} for c in calls)
    assert reply.usage == {"input_tokens": 140, "output_tokens": 950, "cache_creation_input_tokens": 12000,
                           "cache_read_input_tokens": 9000, "web_search_requests": 2, "requests": 2}
    assert calls[1]["messages"][-1]["content"][0]["content"] == '{"cash":1}'      # compact JSON


def test_chat_searches_less_than_the_review(monkeypatch):
    from finance_tracker.services.stock_rebalance_agent import web_search_spec
    monkeypatch.setattr(settings, "stock_agent_web_search", True)
    assert web_search_spec()[0]["max_uses"] == settings.stock_agent_web_search_max_uses
    assert StockRebalanceChat(FakeClient("x"))._web_search[0]["max_uses"] == settings.stock_agent_chat_web_search_max_uses
    assert web_search_spec(0) == []
