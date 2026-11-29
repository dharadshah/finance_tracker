"""Tests for advisor tools: the fund holdings lookup and the Anthropic tool loop."""

import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from finance_tracker.config import settings
from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.category_target import CategoryTarget  # noqa: F401  (registers the table)
from finance_tracker.models.investment import MFHolding, MFNavHistory, MFTransaction
from finance_tracker.models.market_data import MarketPriceHistory, MarketSeries
from finance_tracker.models.user_profile import UserProfile
from finance_tracker.services.advisor_tools import FindFundHoldingsTool, ToolRegistry
from finance_tracker.services.cancellation import CancelToken
from finance_tracker.services.llm_client import LLMCancelled, get_llm_client

KOTAK = "Kotak Small Cap Growth Direct Plan"
PARAG = "Parag Parikh Flexi Cap Direct Growth"
TODAY = date(2026, 11, 28)


@pytest.fixture
def session_factory():
    # one shared in-memory database, also for API tests that run in another thread
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        s.add_all([
            Account(id=4, name="Kuvera Portfolio", institution="Kuvera", owner="Dhara", account_type="mf_folio"),
            Account(id=12, name="NJ India Invest", institution="NJ India Invest", owner="Dhara", account_type="mf_folio"),
            Account(id=13, name="Groww MF", institution="Groww", owner="Dhara", account_type="mf_folio"),
        ])
        s.add(UserProfile(owner="Dhara", age=38, risk_tolerance="aggressive", investment_horizon=15))
        s.add_all([
            MFHolding(account_id=4, scheme_code="x1", scheme_name=KOTAK, folio_number="9038387/25",
                      units=Decimal("225.082"), avg_nav=Decimal("213.2450"), invested_amount=Decimal("48000"),
                      last_updated=date(2026, 11, 20)),
            MFHolding(account_id=12, scheme_code="x2", scheme_name="Kotak Small Cap Fund Regular Growth",
                      folio_number="NJ-77", units=Decimal("100"), avg_nav=Decimal("200"),
                      invested_amount=None, last_updated=date(2026, 11, 20)),
            MFHolding(account_id=4, scheme_code="x3", scheme_name=PARAG,
                      folio_number="P-1", units=Decimal("50"), avg_nav=Decimal("60"),
                      invested_amount=Decimal("3000"), last_updated=date(2026, 11, 20)),
        ])
        s.add_all([
            MFNavHistory(scheme_code="120164", scheme_name=KOTAK, nav_date=date(2026, 11, 26), nav=Decimal("280")),
            MFNavHistory(scheme_code="120164", scheme_name=KOTAK, nav_date=date(2026, 11, 27), nav=Decimal("300")),
            MFNavHistory(scheme_code="122639", scheme_name=PARAG, nav_date=date(2026, 11, 27), nav=Decimal("90")),
            # Parag Parikh also has a Kuvera NAV and a cached AMFI NAV; AMFI must win
            MFTransaction(folio_number="P-1", scheme_name=PARAG, txn_date=date(2024, 7, 4), amount=Decimal("3000"),
                          units=Decimal("50"), order_type="buy", nav=Decimal("60"), current_nav=Decimal("75")),
            MarketSeries(series_key=f"MF:{PARAG}", kind="fund", name=PARAG, source_id="122639",
                         category="Equity Scheme - Flexi Cap Fund"),
            MarketSeries(series_key=f"MF:{KOTAK}", kind="fund", name=KOTAK, source_id="120164",
                         category="Equity Scheme - Small Cap Fund"),
            MarketPriceHistory(series_key=f"MF:{PARAG}", price_date=date(2026, 11, 26), close=Decimal("88")),
            MarketPriceHistory(series_key=f"MF:{PARAG}", price_date=date(2026, 11, 27), close=Decimal("89.5")),
        ])
        s.commit()

    @contextmanager
    def factory():
        session = Session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return factory


# -- find_fund_holdings ---------------------------------------------------------

def test_finds_the_fund_in_every_portfolio_with_latest_nav(session_factory):
    data = FindFundHoldingsTool(session_factory, today=lambda: TODAY).run({"fund_name": "Kotak Small Cap Fund"})
    assert data["matches"] == 2
    top = data["holdings"][0]
    assert top["portfolio"] == "Kuvera Portfolio" and top["folio"] == "9038387/25"
    assert top["units"] == 225.082 and top["latest_nav"] == 300 and top["nav_date"] == "2026-11-27"
    assert top["nav_source"] == "Stored NAV history"
    assert top["current_value"] == pytest.approx(225.082 * 300, abs=0.01)
    nj = data["holdings"][1]
    assert nj["portfolio"] == "NJ India Invest"
    assert nj["invested"] == 20000 and "note" in nj          # no NAV stored: valued at cost
    assert nj["gain"] is None and nj["nav_source"].startswith("Average cost")
    assert data["total_units"] == pytest.approx(325.082)


def test_smallcap_spelling_and_partial_names_match(session_factory):
    tool = FindFundHoldingsTool(session_factory, today=lambda: TODAY)
    assert tool.run({"fund_name": "kotak smallcap"})["matches"] == 2
    assert tool.run({"fund_name": "parag parikh"})["holdings"][0]["folio"] == "P-1"


def test_amfi_nav_is_used_first_like_the_analysis_page(session_factory):
    row = FindFundHoldingsTool(session_factory, today=lambda: TODAY).run({"fund_name": "Parag Parikh"})["holdings"][0]
    assert row["latest_nav"] == 89.5 and row["nav_date"] == "2026-11-27"
    assert row["nav_source"].startswith("AMFI") and row["gain"] == pytest.approx(50 * 89.5 - 3000)


def test_old_amfi_cache_falls_back_to_kuvera_nav(session_factory):
    later = date(2027, 6, 1)                     # AMFI points are now too old to trust
    row = FindFundHoldingsTool(session_factory, today=lambda: later).run({"fund_name": "Parag Parikh"})["holdings"][0]
    assert row["latest_nav"] == 75 and row["nav_source"].startswith("Kuvera")


def test_registry_returns_errors_to_the_model(session_factory):
    registry = ToolRegistry([FindFundHoldingsTool(session_factory)])
    missing = registry.execute("find_fund_holdings", {"fund_name": "Axis Bluechip"})
    assert missing.is_error and "No mutual fund holding" in missing.content
    assert registry.execute("find_fund_holdings", {"fund_name": "  "}).is_error
    assert registry.execute("no_such_tool", {}).is_error
    ok = registry.execute("find_fund_holdings", {"fund_name": "Kotak Small Cap"})
    assert not ok.is_error and json.loads(ok.content)["matches"] == 2


# -- Anthropic tool loop ----------------------------------------------------------

class ToolStream:
    """MessageStream stand-in that also returns a final message."""

    def __init__(self, events, final, on_event=None):
        self.events, self.final, self.on_event = events, final, on_event

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for i, e in enumerate(self.events):
            if self.on_event:
                self.on_event(i)
            yield e

    def get_final_message(self):
        return self.final


def text_delta(t):
    return NS(type="content_block_delta", delta=NS(type="text_delta", text=t))


def tool_use_message(fund):
    block = NS(type="tool_use", id="toolu_1", name="find_fund_holdings", input={"fund_name": fund})
    return NS(stop_reason="tool_use", content=[NS(type="thinking", thinking="..."), block])


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(settings, "anthropic_model", "claude-sonnet-5-5")
    return get_llm_client()


def test_model_calls_the_tool_then_answers(claude, session_factory, monkeypatch):
    calls = []
    replies = iter([
        ToolStream([text_delta("Let me check.")], tool_use_message("Kotak Small Cap")),
        ToolStream([text_delta("It is in your Kuvera Portfolio, folio 9038387/25.")],
                   NS(stop_reason="end_turn", content=[])),
    ])

    def stream(**kw):
        calls.append(kw)
        return next(replies)

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    tools = ToolRegistry([FindFundHoldingsTool(session_factory)])
    reply = claude.complete_with_tools("sys", [{"role": "user", "content": "Where is Kotak Small Cap?"}],
                                       tools, max_tokens=4000)
    assert reply.text == "It is in your Kuvera Portfolio, folio 9038387/25."
    assert reply.tools_used == ["find_fund_holdings"]
    assert calls[0]["tools"][0]["name"] == "find_fund_holdings"
    second = calls[1]["messages"]
    assert second[1]["role"] == "assistant" and second[1]["content"][0].type == "thinking"
    result = second[2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1"
    assert json.loads(result["content"])["holdings"][0]["portfolio"] == "Kuvera Portfolio"


def test_tool_rounds_are_capped(claude, session_factory, monkeypatch):
    from finance_tracker.constants.advisor_tools import MAX_TOOL_ROUNDS
    calls = []

    def stream(**kw):
        calls.append(kw)
        if kw.get("tool_choice") == {"type": "none"}:
            return ToolStream([text_delta("Here is what I found.")], NS(stop_reason="end_turn", content=[]))
        return ToolStream([], tool_use_message("Kotak"))

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    reply = claude.complete_with_tools("sys", [{"role": "user", "content": "q"}],
                                       ToolRegistry([FindFundHoldingsTool(session_factory)]), max_tokens=4000)
    assert reply.text == "Here is what I found."
    assert len(calls) == MAX_TOOL_ROUNDS + 1 and len(reply.tools_used) == MAX_TOOL_ROUNDS


def test_stop_during_the_tool_loop(claude, session_factory, monkeypatch):
    token = CancelToken("abc")
    calls = []

    def stream(**kw):
        calls.append(kw)
        if len(calls) == 1:
            return ToolStream([], tool_use_message("Kotak"))
        return ToolStream([text_delta("x"), text_delta("y")], NS(stop_reason="end_turn", content=[]),
                          on_event=lambda i: token.cancel())

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    with pytest.raises(LLMCancelled):
        claude.complete_with_tools("sys", [{"role": "user", "content": "q"}],
                                   ToolRegistry([FindFundHoldingsTool(session_factory)]), max_tokens=4000,
                                   cancel=token)


def test_groq_answers_without_tools(monkeypatch):
    from finance_tracker.services.llm_client import GroqLLMClient, LLMReply
    client = GroqLLMClient.__new__(GroqLLMClient)
    monkeypatch.setattr(client, "complete", lambda *a, **k: LLMReply("plain answer", "gpt-oss"))
    reply = client.complete_with_tools("sys", [{"role": "user", "content": "q"}],
                                       ToolRegistry([]), max_tokens=100)
    assert reply.text == "plain answer" and reply.tools_used == []


# -- categories -------------------------------------------------------------------

def test_holdings_carry_the_amfi_category_and_every_portfolio_checked(session_factory):
    data = FindFundHoldingsTool(session_factory, today=lambda: TODAY).run({"fund_name": "Kotak Small Cap Direct"})
    row = data["holdings"][0]
    assert row["category"] == "Small Cap" and row["asset_class"] == "Equity"
    assert row["category_source"] == "AMFI category"
    checked = {p["portfolio"]: p for p in data["portfolios_checked"]}
    assert checked["Kuvera Portfolio"]["holdings_recorded"] == 2
    assert checked["Groww MF"]["holdings_recorded"] == 0 and "note" in checked["Groww MF"]


def test_category_order_user_then_amfi_then_name(session_factory):
    from finance_tracker.services.fund_categories import FundCategoryResolver, set_fund_category
    with session_factory() as s:
        r = FundCategoryResolver(s)
        assert r.resolve(KOTAK).source == "AMFI category"
        guessed = r.resolve("Kotak Small Cap Fund Regular Growth")          # no AMFI match stored
        assert guessed.sub_category == "Small Cap" and guessed.source == "guessed from the fund name"
        assert r.resolve("Some Unknown Scheme").sub_category == "Other"
        set_fund_category(s, KOTAK, "Mid Cap", "Equity")
    with session_factory() as s:
        mine = FundCategoryResolver(s).resolve(KOTAK)
        assert (mine.sub_category, mine.source) == ("Mid Cap", "set by you")


def test_set_fund_category_saves_and_clears(session_factory):
    from finance_tracker.services.advisor_tools import SetFundCategoryTool
    tool = SetFundCategoryTool(session_factory)
    out = tool.run({"fund_name": "Kotak Small Cap Growth Direct Plan", "category": "small cap"})
    assert out["before"]["category"] == "Small Cap" and out["after"]["source"] == "set by you"
    assert out["after"]["asset_class"] == "Equity"
    out = tool.run({"fund_name": KOTAK, "category": "Gold"})
    assert out["after"]["asset_class"] == "Gold"
    found = FindFundHoldingsTool(session_factory, today=lambda: TODAY).run({"fund_name": KOTAK})
    assert found["holdings"][0]["category"] == "Gold"
    out = tool.run({"fund_name": KOTAK, "category": "Automatic"})
    assert out["after"]["source"] == "AMFI category" and out["after"]["category"] == "Small Cap"


def test_set_fund_category_rejects_unclear_requests(session_factory):
    from finance_tracker.services.advisor_tools import SetFundCategoryTool
    registry = ToolRegistry([SetFundCategoryTool(session_factory)])
    ambiguous = registry.execute("set_fund_category", {"fund_name": "Kotak Small Cap", "category": "Small Cap"})
    assert ambiguous.is_error and "several funds" in ambiguous.content
    assert registry.execute("set_fund_category", {"fund_name": PARAG, "category": "Tiny Cap"}).is_error
    assert registry.execute("set_fund_category",
                            {"fund_name": PARAG, "category": "Flexi Cap", "asset_class": "Crypto"}).is_error


# -- data-changing tools are offered only when asked --------------------------------

READ_TOOLS = {"get_holdings", "find_fund_holdings", "list_fund_categories", "get_allocation_targets",
              "get_category_targets", "get_tax_position", "get_fund_performance"}


@pytest.mark.parametrize("message, extra", [
    ("In which portfolio do I have Kotak Small Cap?", set()),
    ("Is my NAV updated?", set()),
    ("Which category is Kotak Small Cap in?", set()),
    ("Please refresh the NAVs for my mutual funds", {"refresh_fund_navs"}),
    ("Kotak is classed as Other, change it to Small Cap", {"set_fund_category"}),
    ("Set the category of Quant ELSS to ELSS", {"set_fund_category"}),
])
def test_write_tools_need_an_explicit_request(message, extra):
    from finance_tracker.services.advisor_tools import mf_advisor_tools
    assert set(mf_advisor_tools().for_message(message).names()) == READ_TOOLS | extra
    assert set(mf_advisor_tools().read_only().names()) == READ_TOOLS


def test_refresh_tool_reports_the_summary():
    from finance_tracker.services.advisor_tools import RefreshFundNavsTool
    from finance_tracker.services.market_data_service import RefreshSummary
    tool = RefreshFundNavsTool(refresh=lambda: RefreshSummary(funds_verified=36, funds_unmatched=["X: no match"],
                                                              seconds=12.5))
    assert tool.run({}) == {"funds_refreshed": 36, "funds_not_matched": ["X: no match"], "errors": [],
                            "seconds": 12.5}

    def boom():
        raise RuntimeError("mfapi.in down")
    assert ToolRegistry([RefreshFundNavsTool(refresh=boom)]).execute("refresh_fund_navs", {}).is_error


def test_chat_offers_refresh_only_when_asked():
    from finance_tracker.services.advisor_chat_service import BaseAdvisorChat, ChatTurn
    from finance_tracker.services.advisor_tools import RefreshFundNavsTool
    from finance_tracker.services.llm_client import LLMReply
    from finance_tracker.services.market_data_service import RefreshSummary

    offered = []

    class Client:
        def complete_with_tools(self, system, messages, tools, **kw):
            offered.append(tools.names())
            return LLMReply("ok", "m")

        def complete(self, system, messages, **kw):
            offered.append([])
            return LLMReply("ok", "m")

    class Chat(BaseAdvisorChat):
        PROMPT = "{context}"

        def build_context(self, owner, benchmark):
            return "ctx"

    chat = Chat(client=Client(), tools=ToolRegistry([RefreshFundNavsTool(refresh=lambda: RefreshSummary())]))
    chat.chat("Dhara", [ChatTurn("user", "How are my funds doing?")])
    chat.chat("Dhara", [ChatTurn("user", "Refresh the NAVs please")])
    assert offered == [[], ["refresh_fund_navs"]]


# -- portfolio-wide tools -----------------------------------------------------------

def test_get_holdings_returns_every_holding_with_weights(session_factory):
    from finance_tracker.services.advisor_tools import GetHoldingsTool
    data = GetHoldingsTool(session_factory, today=lambda: TODAY).run({"owner": "Dhara"})
    assert data["holdings_count"] == 3
    assert sum(h["weight_pct"] for h in data["holdings"]) == pytest.approx(100, abs=0.05)
    top = data["holdings"][0]
    assert top["scheme_name"] == KOTAK and top["portfolio"] == "Kuvera Portfolio" and top["category"] == "Small Cap"
    status = data["nav_status"]
    assert status["latest_amfi_nav_date"] == "2026-11-27"
    assert status["funds_valued_at_cost"] == ["Kotak Small Cap Fund Regular Growth"]
    only_nj = GetHoldingsTool(session_factory, today=lambda: TODAY).run({"portfolio": "nj india"})
    assert only_nj["holdings_count"] == 1 and only_nj["holdings"][0]["platform"] == "NJ India Invest"
    from finance_tracker.services.advisor_tools import ToolRegistry
    missing = ToolRegistry([GetHoldingsTool(session_factory)]).execute("get_holdings", {"owner": "Nobody"})
    assert missing.is_error and "No mutual fund holdings" in missing.content


def test_list_fund_categories_groups_by_category(session_factory):
    from finance_tracker.services.advisor_tools import ListFundCategoriesTool
    data = ListFundCategoriesTool(session_factory, today=lambda: TODAY).run({})
    held = {c["category"]: c for c in data["categories_held"]}
    assert held["Small Cap"]["funds"] == 2 and held["Flexi Cap"]["funds"] == 1
    assert held["Small Cap"]["asset_class"] == "Equity"
    assert sum(c["weight_pct"] for c in data["categories_held"]) == pytest.approx(100, abs=0.05)
    known = {c["category"]: c["asset_class"] for c in data["all_categories"]}
    assert known["Gold"] == "Gold" and known["Large Cap"] == "Equity" and known["Debt"] == "Debt"


def test_get_allocation_targets_explains_where_targets_come_from(session_factory):
    from finance_tracker.services.advisor_tools import GetAllocationTargetsTool, ToolRegistry
    data = GetAllocationTargetsTool(session_factory, today=lambda: TODAY).run({"owner": "Dhara"})
    assert "age 38" in data["targets_source"] and "aggressive" in data["targets_source"]
    rows = {r["asset_class"]: r for r in data["asset_classes"]}
    # 100 - 38 = 62, +10 for aggressive = 72 equity, 15% of it abroad = 11; rest 28: gold 7, debt 21
    assert (rows["Equity"]["target_pct"], rows["International"]["target_pct"],
            rows["Debt"]["target_pct"], rows["Gold"]["target_pct"]) == (61, 11, 21, 7)
    assert rows["Equity"]["current_pct"] == 100 and rows["Equity"]["gap_pct"] == 39
    assert "get_category_targets" in data["note"]
    assert ToolRegistry([GetAllocationTargetsTool(session_factory)]).execute(
        "get_allocation_targets", {"owner": "Yashvi"}).is_error


# -- category targets inside Indian equity -------------------------------------------

def _row(name, category, value, asset_class="Equity"):
    from finance_tracker.services.portfolio_holdings import HoldingRow
    return HoldingRow(owner="Dhara", portfolio="Kuvera Portfolio", platform="Kuvera", folio="F", scheme_name=name,
                      category=category, asset_class=asset_class, category_source="AMFI category", units=1,
                      average_nav=1, invested=value, latest_nav=value, nav_date=None, nav_source="AMFI",
                      current_value=value, gain=0, gain_pct=0, last_updated=None)


def test_category_shares_look_through_mixed_funds():
    from finance_tracker.services.category_targets import compare_with_targets
    rows = [_row("Quant Small", "Small Cap", 300), _row("Quant Multi", "Multi Cap", 300),
            _row("Sundaram L&M", "Large & Mid Cap", 200), _row("HDFC Defence", "Sectoral / Thematic", 100),
            _row("Parag Flexi", "Flexi Cap", 100), _row("PGIM Global", "International", 50, "International")]
    out = compare_with_targets("Dhara", rows, {"Small Cap": 25, "Mid Cap": 25, "Large Cap": 15,
                                               "Flexi Cap, ELSS, Focused": 15, "Sectoral / Thematic": 20}).as_dict()
    b = {x["bucket"]: x for x in out["buckets"]}
    assert out["indian_equity_value"] == 1000 and out["outside_buckets"] == {"International": 50}
    assert b["Small Cap"]["current_pct"] == 40          # 300 + a third of 300
    assert b["Mid Cap"]["current_pct"] == 20            # 100 + 100
    assert b["Large Cap"]["current_pct"] == 20
    assert b["Small Cap"]["gap_pct"] == 15 and b["Small Cap"]["gap_value"] == 150
    assert "Quant Multi (33%)" in b["Small Cap"]["funds"]


def test_category_targets_must_cover_buckets_and_add_up(session_factory):
    from finance_tracker.services.category_targets import (
        CategoryTargetError, load_category_targets, save_category_targets)
    with session_factory() as s:
        with pytest.raises(CategoryTargetError, match="add up to 100"):
            save_category_targets(s, "Dhara", {"Small Cap": 50, "Mid Cap": 20})
        with pytest.raises(CategoryTargetError, match="Unknown bucket"):
            save_category_targets(s, "Dhara", {"Micro Cap": 100})
        save_category_targets(s, "Dhara", {"Small Cap": 25, "Mid Cap": 25, "Large Cap": 15,
                                           "Flexi Cap, ELSS, Focused": 15, "Sectoral / Thematic": 20})
    with session_factory() as s:
        assert load_category_targets(s, "Dhara")["Sectoral / Thematic"] == 20
        save_category_targets(s, "Dhara", {"Small Cap": 20, "Mid Cap": 20, "Large Cap": 25,
                                           "Flexi Cap, ELSS, Focused": 25, "Sectoral / Thematic": 10})
    with session_factory() as s:
        assert load_category_targets(s, "Dhara")["Large Cap"] == 25


def test_get_category_targets_tool(session_factory):
    from finance_tracker.services.advisor_tools import GetCategoryTargetsTool
    from finance_tracker.services.category_targets import save_category_targets
    tool = GetCategoryTargetsTool(session_factory, today=lambda: TODAY)
    empty = tool.run({"owner": "Dhara"})
    assert empty["targets_set"] is False and "No category targets" in empty["note"]
    with session_factory() as s:
        save_category_targets(s, "Dhara", {"Small Cap": 25, "Mid Cap": 25, "Large Cap": 15,
                                           "Flexi Cap, ELSS, Focused": 15, "Sectoral / Thematic": 20})
    data = tool.run({"owner": "Dhara"})
    b = {x["bucket"]: x for x in data["buckets"]}
    assert data["targets_set"] and b["Small Cap"]["target_pct"] == 25
    assert sum(x["current_pct"] for x in data["buckets"]) == pytest.approx(100)


def test_category_targets_api(session_factory, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import user_profile
    monkeypatch.setattr(user_profile, "get_session", session_factory)
    app = FastAPI()
    app.include_router(user_profile.router)
    c = TestClient(app)
    bad = c.put("/api/profile/Dhara/category-targets", json={"targets": {"Small Cap": 90}})
    assert bad.status_code == 400 and "add up to 100" in bad.json()["detail"]
    ok = c.put("/api/profile/Dhara/category-targets", json={"targets": {
        "Small Cap": 25, "Mid Cap": 25, "Large Cap": 15, "Flexi Cap, ELSS, Focused": 15, "Sectoral / Thematic": 20}})
    assert ok.status_code == 200 and ok.json()["targets_set"]
    got = c.get("/api/profile/Dhara/category-targets").json()
    assert [b["bucket"] for b in got["buckets"]][:2] == ["Small Cap", "Mid Cap"]


def test_agreed_category_targets_are_seeded_once(session_factory):
    from finance_tracker.services.category_targets import (
        load_category_targets, save_category_targets, seed_category_targets)
    with session_factory() as s:
        assert seed_category_targets(s)["Dhara"]["Small Cap"] == 25
    with session_factory() as s:
        save_category_targets(s, "Dhara", {"Small Cap": 20, "Mid Cap": 20, "Large Cap": 20,
                                           "Flexi Cap, ELSS, Focused": 20, "Sectoral / Thematic": 20})
    with session_factory() as s:
        assert seed_category_targets(s)["Dhara"] is None            # user's own targets kept
        assert load_category_targets(s, "Dhara")["Small Cap"] == 20


# -- tax position and fund performance ------------------------------------------------

def test_tax_position_uses_the_shared_navs_and_reports_lots(session_factory):
    from finance_tracker.services.advisor_tools import GetTaxPositionTool
    from finance_tracker.services.tax_lot_calculator import (
        GainBuckets, HoldingTaxPosition, PortfolioTaxSummary, TaxEstimate)
    seen = {}

    class Calc:
        def calculate(self, nav_by_holding, as_of=None):
            seen["navs"] = nav_by_holding
            zero = TaxEstimate(0, 0, 0, 0, 0)
            pos = HoldingTaxPosition(scheme_name=KOTAK, folio_number="9038387/25", tax_class="equity",
                                     tax_class_assumed=False, current_nav=300, units=225.082, cost=48000,
                                     current_value=67524.6, lt_units=200, lt_gain=17000, st_units=25.082,
                                     st_gain=2500, next_long_term_date=date(2027, 1, 5), next_long_term_units=25.082)
            return PortfolioTaxSummary(as_of=as_of, financial_year="FY 2026-27", financial_year_start=date(2026, 4, 1),
                                       positions=[pos], realised_this_fy=[], realised=GainBuckets(equity_ltcg=40000),
                                       realised_tax=zero, exemption_remaining=85000, unrealised=GainBuckets(),
                                       tax_if_all_sold=zero)

    data = GetTaxPositionTool(session_factory, today=lambda: TODAY, calculator=Calc()).run({"owner": "Dhara"})
    assert seen["navs"][("9038387/25", KOTAK)] == 300                  # NAV from the shared lookup
    assert data["equity_ltcg_exemption_remaining"] == 85000 and data["financial_year"] == "FY 2026-27"
    p = data["positions"][0]
    assert p["portfolio"] == "Kuvera Portfolio" and p["long_term_units"] == 200
    assert p["next_long_term_date"] == "2027-01-05" and p["tax_class"] == "Equity"
    assert data["rules"]["equity_ltcg_rate_pct"] == 12.5


def test_fund_performance_compares_each_fund_with_the_nifty():
    from finance_tracker.services.advisor_tools import GetFundPerformanceTool, ToolRegistry

    class Analysis:
        def analyze(self, asset, owner, benchmark):
            return {"as_of": "2026-11-29", "benchmark": {"label": "Nifty 50 TRI", "last_date": "2026-11-27"},
                    "summary": {"xirr": 12.4, "bench_xirr": 13.1, "value": 100, "invested": 80},
                    "holdings": [{"name": KOTAK, "category": "Small Cap", "house": "Kotak", "value": 72000,
                                  "weight_pct": 0.9, "years_held": 3.2, "annualized": 18.5, "bench": 14.0,
                                  "changes": {"1 Month": -2.1, "1 Year": 9.0}, "stale": False}],
                    "category_gaps": [{"category": "Small Cap", "funds": 6, "behind": 1, "value_pct": 17.2,
                                       "weighted_gap": 2.3}],
                    "observations": ["Six small cap funds overlap."]}

    data = GetFundPerformanceTool(Analysis()).run({"owner": "Dhara"})
    f = data["funds"][0]
    assert f["gap_pts"] == 4.5 and f["moves_pct"] == {"1 Month": -2.1, "1 Year": 9.0}
    assert data["portfolio"]["nifty50_same_cash_flows_pct"] == 13.1
    assert data["categories_vs_nifty"][0]["funds_behind_nifty"] == 1
    assert ToolRegistry([GetFundPerformanceTool(Analysis())]).execute("get_fund_performance", {}).is_error


def test_rebalance_agent_may_refresh_navs_but_cannot_change_categories():
    from finance_tracker.services.advisor_tools import rebalance_agent_tools
    names = set(rebalance_agent_tools().names())
    assert "refresh_fund_navs" in names and "set_fund_category" not in names


# -- progress events -----------------------------------------------------------------

def thinking_delta(t):
    return NS(type="content_block_delta", delta=NS(type="thinking_delta", thinking=t))


def test_tool_loop_reports_progress_and_asks_for_thinking(claude, session_factory, monkeypatch):
    calls, events = [], []
    replies = iter([
        ToolStream([thinking_delta("Need the holdings first. ")], tool_use_message("Kotak Small Cap")),
        ToolStream([thinking_delta("Kuvera holds it. "), text_delta("Done.")], NS(stop_reason="end_turn", content=[])),
    ])

    def stream(**kw):
        calls.append(kw)
        return next(replies)

    monkeypatch.setattr(claude._client.messages, "stream", stream)
    tools = ToolRegistry([FindFundHoldingsTool(session_factory, today=lambda: TODAY)])
    thinking = {"type": "adaptive", "display": "summarized"}
    claude.complete_with_tools("sys", [{"role": "user", "content": "q"}], tools, max_tokens=4000,
                               on_event=events.append, thinking=thinking)
    assert calls[0]["thinking"] == thinking
    kinds = [e.type for e in events]
    assert kinds == ["round", "thinking", "tool_started", "tool_done", "round", "thinking", "text"]
    done = events[3]
    assert done.tool == "find_fund_holdings" and done.ok and "2 holding(s)" in done.summary
    assert events[2].input == {"fund_name": "Kotak Small Cap"}


def test_a_failing_progress_listener_does_not_stop_the_run(claude, session_factory, monkeypatch):
    monkeypatch.setattr(claude._client.messages, "stream",
                        lambda **kw: ToolStream([text_delta("ok")], NS(stop_reason="end_turn", content=[])))

    def broken(event):
        raise RuntimeError("display crashed")
    reply = claude.complete_with_tools("sys", [{"role": "user", "content": "q"}],
                                       ToolRegistry([FindFundHoldingsTool(session_factory)]), max_tokens=100,
                                       on_event=broken)
    assert reply.text == "ok"


def test_tool_summaries_are_one_readable_line(session_factory):
    from finance_tracker.services.advisor_tools import (
        GetAllocationTargetsTool, GetCategoryTargetsTool, GetHoldingsTool, RefreshFundNavsTool)
    from finance_tracker.services.market_data_service import RefreshSummary
    reg = ToolRegistry([GetHoldingsTool(session_factory, today=lambda: TODAY),
                        GetAllocationTargetsTool(session_factory, today=lambda: TODAY),
                        GetCategoryTargetsTool(session_factory, today=lambda: TODAY),
                        RefreshFundNavsTool(refresh=lambda: RefreshSummary(funds_verified=36, seconds=51.6))])
    assert reg.execute("get_holdings", {"owner": "Dhara"}).summary.startswith("3 funds worth Rs ")
    assert "Equity 61% (now 100.0%)" in reg.execute("get_allocation_targets", {"owner": "Dhara"}).summary
    assert reg.execute("get_category_targets", {"owner": "Dhara"}).summary == "no category targets saved"
    assert reg.execute("refresh_fund_navs", {}).summary == "36 funds refreshed in 52s, 0 not matched"
