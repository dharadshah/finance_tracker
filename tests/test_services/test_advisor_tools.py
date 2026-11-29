"""Tests for advisor tools: the fund holdings lookup and the Anthropic tool loop."""

import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from finance_tracker.config import settings
from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.investment import MFHolding, MFNavHistory, MFTransaction
from finance_tracker.models.market_data import MarketPriceHistory, MarketSeries
from finance_tracker.services.advisor_tools import FindFundHoldingsTool, ToolRegistry
from finance_tracker.services.cancellation import CancelToken
from finance_tracker.services.llm_client import LLMCancelled, get_llm_client

KOTAK = "Kotak Small Cap Growth Direct Plan"
PARAG = "Parag Parikh Flexi Cap Direct Growth"
TODAY = date(2026, 11, 28)


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        s.add_all([
            Account(id=4, name="Kuvera Portfolio", institution="Kuvera", owner="Dhara", account_type="mf_folio"),
            Account(id=12, name="NJ India Invest", institution="NJ India Invest", owner="Dhara", account_type="mf_folio"),
            Account(id=13, name="Groww MF", institution="Groww", owner="Dhara", account_type="mf_folio"),
        ])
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

@pytest.mark.parametrize("message, offered", [
    ("In which portfolio do I have Kotak Small Cap?", {"find_fund_holdings"}),
    ("Is my NAV updated?", {"find_fund_holdings"}),
    ("Which category is Kotak Small Cap in?", {"find_fund_holdings"}),
    ("Please refresh the NAVs for my mutual funds", {"find_fund_holdings", "refresh_fund_navs"}),
    ("Kotak is classed as Other, change it to Small Cap", {"find_fund_holdings", "set_fund_category"}),
    ("Set the category of Quant ELSS to ELSS", {"find_fund_holdings", "set_fund_category"}),
])
def test_write_tools_need_an_explicit_request(message, offered):
    from finance_tracker.services.advisor_tools import mf_advisor_tools
    assert set(mf_advisor_tools().for_message(message).names()) == offered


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
