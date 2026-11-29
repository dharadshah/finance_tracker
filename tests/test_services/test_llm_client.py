"""Tests for the LLM provider layer (Anthropic Claude and Groq)."""

from types import SimpleNamespace as NS

import pytest

from finance_tracker.config import settings
from finance_tracker.services import llm_client
from finance_tracker.services.llm_client import (
    AnthropicLLMClient,
    GroqLLMClient,
    LLMCallError,
    LLMConfigError,
    get_llm_client,
)


@pytest.fixture
def cfg(monkeypatch):
    def _set(**kw):
        for k, v in kw.items():
            monkeypatch.setattr(settings, k, v)
    return _set


class FakeStream:
    """Stands in for anthropic's MessageStream context manager."""

    def __init__(self, events, on_event=None):
        self.events = events
        self.on_event = on_event
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False

    def __iter__(self):
        for i, e in enumerate(self.events):
            if self.on_event:
                self.on_event(i)
            yield e


def text_delta(t):
    return NS(type="content_block_delta", delta=NS(type="text_delta", text=t))


def thinking_delta(t):
    return NS(type="content_block_delta", delta=NS(type="thinking_delta", thinking=t))


def test_anthropic_is_selected_and_keeps_only_text(cfg, monkeypatch):
    cfg(llm_provider="anthropic", anthropic_api_key="sk-ant-test", anthropic_model="claude-sonnet-5-5")
    client = get_llm_client()
    assert isinstance(client, AnthropicLLMClient)
    captured = {}
    events = [NS(type="message_start", message=NS(model="claude-sonnet-5-5")),
              thinking_delta("private reasoning"), text_delta("Sell the short-term lots "), text_delta("after 5 Dec.")]

    def stream(**kw):
        captured.update(kw)
        return FakeStream(events)

    monkeypatch.setattr(client._client.messages, "stream", stream)
    reply = client.complete("system prompt", [{"role": "user", "content": "hi"}], max_tokens=4000, temperature=0.3)
    assert reply.text == "Sell the short-term lots after 5 Dec." and reply.model == "claude-sonnet-5-5"
    assert captured["system"] == "system prompt" and captured["max_tokens"] >= 8000
    assert "temperature" not in captured        # adaptive thinking models manage this themselves


def test_anthropic_stop_closes_the_stream(cfg, monkeypatch):
    from finance_tracker.services.cancellation import CancelToken
    from finance_tracker.services.llm_client import LLMCancelled
    cfg(llm_provider="anthropic", anthropic_api_key="sk-ant-test")
    client = get_llm_client()
    token = CancelToken("req-1")
    fake = FakeStream([text_delta(f"part {i} ") for i in range(100)],
                      on_event=lambda i: token.cancel() if i == 3 else None)
    monkeypatch.setattr(client._client.messages, "stream", lambda **kw: fake)
    with pytest.raises(LLMCancelled):
        client.complete("s", [{"role": "user", "content": "hi"}], max_tokens=100, cancel=token)
    assert fake.closed


def test_anthropic_errors_become_call_errors(cfg, monkeypatch):
    cfg(llm_provider="anthropic", anthropic_api_key="sk-ant-test")
    client = get_llm_client()

    def boom(**kw):
        raise RuntimeError("overloaded")

    monkeypatch.setattr(client._client.messages, "stream", boom)
    with pytest.raises(LLMCallError, match="Anthropic request failed: overloaded"):
        client.complete("s", [{"role": "user", "content": "hi"}], max_tokens=100)


def test_empty_anthropic_reply_is_an_error(cfg, monkeypatch):
    cfg(llm_provider="anthropic", anthropic_api_key="sk-ant-test")
    client = get_llm_client()
    monkeypatch.setattr(client._client.messages, "stream", lambda **kw: FakeStream([thinking_delta("...")]))
    with pytest.raises(LLMCallError, match="empty"):
        client.complete("s", [{"role": "user", "content": "hi"}], max_tokens=100)


def test_missing_anthropic_key_is_a_config_error(cfg):
    cfg(llm_provider="anthropic", anthropic_api_key="")
    with pytest.raises(LLMConfigError, match="ANTHROPIC_API_KEY is not set"):
        get_llm_client()


def test_unknown_provider_is_a_config_error(cfg):
    cfg(llm_provider="openai")
    with pytest.raises(LLMConfigError, match="must be one of"):
        get_llm_client()


class FakeGroqStream:
    def __init__(self, chunks, on_chunk=None):
        self.chunks, self.on_chunk, self.closed = chunks, on_chunk, False

    def __iter__(self):
        for i, c in enumerate(self.chunks):
            if self.on_chunk:
                self.on_chunk(i)
            yield NS(choices=[NS(delta=NS(content=c))])

    def close(self):
        self.closed = True


def test_groq_still_works_as_fallback(cfg, monkeypatch):
    cfg(llm_provider="groq", groq_api_key="gsk-test", groq_model="openai/gpt-oss-120b")
    client = get_llm_client()
    assert isinstance(client, GroqLLMClient)
    captured = {}
    fake = FakeGroqStream(["o", "k"])

    def create(**kw):
        captured.update(kw)
        return fake

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    reply = client.complete("sys", [{"role": "user", "content": "hi"}], max_tokens=4000, temperature=0.3)
    assert reply.text == "ok" and fake.closed and captured["stream"] is True
    assert captured["messages"][0] == {"role": "system", "content": "sys"}


def test_groq_stop_closes_the_stream(cfg, monkeypatch):
    from finance_tracker.services.cancellation import CancelToken
    from finance_tracker.services.llm_client import LLMCancelled
    cfg(llm_provider="groq", groq_api_key="gsk-test")
    client = get_llm_client()
    token = CancelToken("req-2")
    fake = FakeGroqStream(["a"] * 50, on_chunk=lambda i: token.cancel() if i == 2 else None)
    monkeypatch.setattr(client._client.chat.completions, "create", lambda **kw: fake)
    with pytest.raises(LLMCancelled):
        client.complete("s", [{"role": "user", "content": "hi"}], max_tokens=100, cancel=token)
    assert fake.closed


def test_advisor_reports_missing_key_clearly(cfg):
    from finance_tracker.services.advisor_chat_service import AdvisorError, BaseAdvisorChat
    cfg(llm_provider="anthropic", anthropic_api_key="")
    with pytest.raises(AdvisorError, match="ANTHROPIC_API_KEY"):
        BaseAdvisorChat()._get_client()


def test_advisor_drops_leading_assistant_turns(monkeypatch):
    from finance_tracker.services.advisor_chat_service import ChatTurn, StockAdvisorChatService
    from finance_tracker.services.llm_client import LLMReply
    seen = {}

    class Client:
        def complete(self, system, messages, max_tokens, temperature=None, cancel=None):
            seen["messages"] = messages
            return LLMReply("ok", "m")

    svc = StockAdvisorChatService(client=Client())
    monkeypatch.setattr(svc, "build_context", lambda owner, benchmark: "CTX")
    history = [ChatTurn("assistant", "old answer")] + [ChatTurn("user", "q")]
    svc.chat("Dhara", history)
    assert seen["messages"][0]["role"] == "user"


def test_rebalance_agent_gets_its_tools_and_the_step_order():
    from datetime import date
    from finance_tracker.services.advisor_tools import rebalance_agent_tools
    from finance_tracker.services.llm_client import LLMReply
    from finance_tracker.services.rebalancing_agent import RebalancingAgent

    seen = {}

    class Client:
        supports_tools = True

        def complete_with_tools(self, system, messages, tools, max_tokens, cancel=None, max_rounds=6, **kw):
            seen.update(system=system, task=messages[0]["content"], tools=tools.names(),
                        max_tokens=max_tokens, max_rounds=max_rounds)
            return LLMReply('Here it is:\n```json\n{"confidence_score": 80, "executive_summary": "ok"}\n```',
                            "claude-sonnet-5-5",
                            tools_used=["get_allocation_targets", "get_category_targets", "get_holdings",
                                        "refresh_fund_navs", "get_holdings", "get_tax_position",
                                        "get_fund_performance"])

    agent = RebalancingAgent(client=Client(), tools=rebalance_agent_tools(), today=lambda: date(2026, 11, 29))
    report = agent.generate_report("Dhara")
    assert report.confidence_score == 80 and report.executive_summary == "ok"
    assert report.nav_refreshed and report.agent_steps[0] == "get_allocation_targets"
    assert {"get_allocation_targets", "get_category_targets", "get_holdings", "refresh_fund_navs",
            "get_tax_position", "get_fund_performance"} <= set(seen["tools"])
    assert "set_fund_category" not in seen["tools"]
    s = seen["system"]
    assert "Today is 2026-11-29" in s and "more than 1 day(s)" in s
    assert s.index("get_allocation_targets") < s.index("get_holdings") < s.index("refresh_fund_navs") \
        < s.index("get_tax_position") < s.index("get_fund_performance")
    assert "{" in s and "{{" not in s                      # JSON schema rendered with single braces
    assert seen["max_tokens"] >= 32000 and seen["max_rounds"] >= 10


# ── Stop ──────────────────────────────────────────────────────────────────────

def test_registry_cancels_only_running_requests():
    from finance_tracker.services.cancellation import CancellationRegistry
    reg = CancellationRegistry()
    token = reg.register("abc")
    assert reg.cancel("abc") and token.cancelled
    reg.release(token)
    assert not reg.cancel("abc")


def test_stop_before_the_llm_call_skips_it(monkeypatch):
    from finance_tracker.services.advisor_chat_service import AdvisorCancelled, ChatTurn, StockAdvisorChatService
    from finance_tracker.services.cancellation import CancelToken
    calls = []

    class Client:
        def complete(self, *a, **kw):
            calls.append(1)

    token = CancelToken("r")
    svc = StockAdvisorChatService(client=Client())

    def slow_context(owner, benchmark):
        token.cancel()           # Stop pressed while the context is being built
        return "CTX"

    monkeypatch.setattr(svc, "build_context", slow_context)
    with pytest.raises(AdvisorCancelled):
        svc.chat("Dhara", [ChatTurn("user", "q")], cancel=token)
    assert calls == []


def test_stop_endpoint_ends_a_running_chat(monkeypatch):
    import threading
    import time
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import advisor_control, stock_advisor
    from finance_tracker.services.advisor_chat_service import AdvisorCancelled

    seen = {}

    class SlowService:
        def chat(self, owner, history, benchmark, cancel=None):
            seen["started"] = True
            for _ in range(200):                # up to 10 s
                if cancel.cancelled:
                    seen["stopped"] = True
                    raise AdvisorCancelled("Stopped.")
                time.sleep(0.05)
            raise AssertionError("never stopped")

    monkeypatch.setattr(stock_advisor, "StockAdvisorChatService", SlowService)
    app = FastAPI()
    app.include_router(stock_advisor.router)
    app.include_router(advisor_control.router)
    client = TestClient(app)
    result = {}

    def ask():
        result["resp"] = client.post("/api/stocks/advisor/chat", json={
            "messages": [{"role": "user", "content": "q"}], "request_id": "req-123"})

    t = threading.Thread(target=ask)
    t.start()
    for _ in range(100):
        if seen.get("started"):
            break
        time.sleep(0.05)
    started = time.time()
    assert client.post("/api/advisor/cancel/req-123").json()["cancelled"] is True
    t.join(timeout=10)
    assert seen.get("stopped") and result["resp"].status_code == 499
    assert time.time() - started < 2
    assert client.post("/api/advisor/cancel/req-123").json()["cancelled"] is False   # already finished


# ── Rebalance report: tolerant parsing and clear errors ───────────────────────

def _agent(text, truncated=False, tools_used=("get_holdings",), supports_tools=True):
    from datetime import date
    from finance_tracker.services.advisor_tools import ToolRegistry
    from finance_tracker.services.llm_client import LLMReply
    from finance_tracker.services.rebalancing_agent import RebalancingAgent

    class Client:
        def complete_with_tools(self, *a, **kw):
            return LLMReply(text, "m", tools_used=list(tools_used), truncated=truncated)

    Client.supports_tools = supports_tools
    return RebalancingAgent(client=Client(), tools=ToolRegistry([]), today=lambda: date(2026, 11, 29))


def test_rebalance_report_accepts_messy_json():
    import json
    raw = {"confidence_score": "85", "executive_summary": "Too many small funds.",
           "key_issues": ["Overlap", {"issue": "Small caps 25%"}, None],
           "fund_recommendations": [
               {"action": "exit", "fund_name": "Sundaram Mid Cap", "folio": 501761028124, "reason": None,
                "urgency": "HIGH", "tax_note": "null"},
               "not a dict"],
           "allocation_actions": [{"asset_class": "Equity", "current_pct": "90.2%", "target_pct": 80,
                                   "gap_pct": None, "action": "Decrease", "how": "Move to debt"}],
           "advisor_explanation": "Para one.\n\nPara two."}
    report = _agent("Sure, here is the report:\n" + json.dumps(raw))._parse_response(raw, "Dhara")
    assert report.confidence_score == 85 and report.key_issues == ["Overlap", "Small caps 25%"]
    rec = report.fund_recommendations[0]
    assert (rec.action, rec.folio, rec.reason, rec.urgency, rec.tax_note) == ("EXIT", "501761028124", "", "high", None)
    alloc = report.allocation_actions[0]
    assert alloc.current_pct == 90.2 and alloc.gap_pct == pytest.approx(10.2) and alloc.action == "DECREASE"


def test_rebalance_report_errors_say_why():
    from finance_tracker.services.rebalancing_agent import RebalanceError
    with pytest.raises(RebalanceError, match="cut off"):
        _agent('{"confidence_score": 80', truncated=True).generate_report("Dhara")
    with pytest.raises(RebalanceError, match="did not contain a JSON"):
        _agent("I cannot do that.").generate_report("Dhara")
    with pytest.raises(RebalanceError, match="could not be read"):
        _agent('{"confidence_score": 80, "key_issues": [}').generate_report("Dhara")
    with pytest.raises(RebalanceError, match="without reading the portfolio"):
        _agent('{"confidence_score": 80}', tools_used=()).generate_report("Dhara")
    with pytest.raises(RebalanceError, match="call tools"):
        _agent('{"confidence_score": 80}', supports_tools=False).generate_report("Dhara")


def test_rebalance_endpoint_returns_the_error_to_the_page(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import mutual_funds
    from finance_tracker.services import rebalancing_agent
    from finance_tracker.services.advisor_chat_service import AdvisorUnavailableError

    def fail(self, owner, cancel=None):
        raise AdvisorUnavailableError("The advisor could not answer right now: credit balance is too low")
    monkeypatch.setattr(rebalancing_agent.RebalancingAgent, "generate_report", fail)

    app = FastAPI()
    app.include_router(mutual_funds.router)
    r = TestClient(app).post("/api/mf/rebalance?owner=Dhara")
    assert r.status_code == 502 and "credit balance" in r.json()["detail"]


def test_rebalance_stream_sends_progress_then_the_report(monkeypatch):
    import json as _json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import mutual_funds
    from finance_tracker.services import rebalancing_agent
    from finance_tracker.services.agent_events import AgentEvent

    def fake_run(self, owner, cancel=None, on_event=None):
        on_event(AgentEvent("round", round=1))
        on_event(AgentEvent("thinking", text="Reading "))
        on_event(AgentEvent("thinking", text="targets."))
        on_event(AgentEvent("tool_started", tool="get_allocation_targets", input={"owner": owner}))
        on_event(AgentEvent("tool_done", tool="get_allocation_targets", ok=True, summary="Equity 61%"))
        return "the report"

    monkeypatch.setattr(rebalancing_agent.RebalancingAgent, "generate_report", fake_run)
    monkeypatch.setattr(mutual_funds, "_report_response",
                        lambda report, owner: mutual_funds.RebalancingReportResponse(
                            owner=owner, report_date="2026-11-29", confidence_score=80, executive_summary=report,
                            key_issues=[], fund_recommendations=[], allocation_actions=[],
                            advisor_explanation="", warnings=[], total_value=1, total_invested=1, total_pnl=0))
    app = FastAPI()
    app.include_router(mutual_funds.router)
    with TestClient(app).stream("POST", "/api/mf/rebalance/stream?owner=Dhara") as r:
        assert r.headers["content-type"].startswith("application/x-ndjson")
        lines = [_json.loads(x) for x in r.iter_lines() if x]
    kinds = [x["type"] for x in lines]
    assert kinds[-1] == "report" and lines[-1]["report"]["executive_summary"] == "the report"
    thinking = "".join(x["text"] for x in lines if x["type"] == "thinking")
    assert thinking == "Reading targets."
    assert any(x["type"] == "tool_done" and x["summary"] == "Equity 61%" for x in lines)


def test_rebalance_stream_reports_errors_as_a_line(monkeypatch):
    import json as _json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import mutual_funds
    from finance_tracker.services import rebalancing_agent
    from finance_tracker.services.advisor_chat_service import AdvisorUnavailableError

    def fail(self, owner, cancel=None, on_event=None):
        raise AdvisorUnavailableError("credit balance is too low")
    monkeypatch.setattr(rebalancing_agent.RebalancingAgent, "generate_report", fail)
    app = FastAPI()
    app.include_router(mutual_funds.router)
    with TestClient(app).stream("POST", "/api/mf/rebalance/stream?owner=Dhara") as r:
        lines = [_json.loads(x) for x in r.iter_lines() if x]
    assert lines == [{"type": "error", "status": 502, "detail": "credit balance is too low"}]
