"""
Stock rebalance agent (Stock Rebalance page).

- generate_report(): the full review. The agent starts with no portfolio data,
  calls its tools (portfolio, sector allocation, a price refresh when prices are
  stale, performance, tax, cash) and researches online with web search, then
  writes a JSON report. The app adds the figures (values, weights, sector gaps,
  returns, deployment arithmetic) from the same tools, so numbers on the page never
  depend on the model copying them correctly.
- chat(): the same agent and instructions answering questions on the page.
"""

import json
import logging
import math
import re
from collections.abc import Callable
from datetime import date, datetime

from finance_tracker.config import settings
from finance_tracker.constants.advisor_chat import (
    MAX_HISTORY_MESSAGES,
    AdvisorMessages,
    ChatRole,
)
from finance_tracker.constants.llm import ANTHROPIC_SUMMARIZED_THINKING
from finance_tracker.constants.stock_rebalance import (
    ACTION_GROUPS,
    AGENT_MAX_TOOL_ROUNDS,
    ASSESSMENTS,
    CASH_NOTE,
    KEEP_SALES_NOTE,
    REINVEST_SALES_NOTE,
    SALE_GROUPS,
    CHAT_MAX_TOKENS,
    CHAT_MAX_TOOL_ROUNDS,
    REPORT_MAX_TOKENS,
    STOCK_REBALANCE_BASE_PROMPT,
    STOCK_REBALANCE_CHAT_RULES,
    STOCK_REBALANCE_REPORT_SCHEMA,
    STOCK_REBALANCE_RUN_STEPS,
    STOCK_REBALANCE_RUN_TASK,
    WEB_SEARCH_COUNTRY,
    WEB_SEARCH_TOOL_NAME,
    WEB_SEARCH_TOOL_TYPE,
    StockRebalanceMessages as M,
    StockToolName,
)
from finance_tracker.services.advisor_chat_service import (
    AdvisorCancelled,
    AdvisorError,
    AdvisorReply,
    AdvisorUnavailableError,
    BaseAdvisorChat,
    ChatTurn,
    tax_placeholders,
)
from finance_tracker.services.advisor_tools.base import ToolRegistry
from finance_tracker.services.advisor_tools.stock_tools import stock_rebalance_tools, stock_review_tools
from finance_tracker.services.agent_events import EventSink
from finance_tracker.services.cancellation import CancelToken
from finance_tracker.services.llm_client import (
    LLMCallError,
    LLMCancelled,
    LLMClient,
    LLMConfigError,
    LLMReply,
    get_llm_client,
)
from finance_tracker.services.stock_rebalance_data import StockRebalanceData

logger = logging.getLogger(__name__)

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_WEB_SEARCH_ERROR = re.compile(r"web[_ ]?search", re.IGNORECASE)


class StockRebalanceError(Exception):
    """The report could not be produced; the message says why."""


# -- tolerant readers (the model's JSON is not always exactly as asked) -------------------

def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return "; ".join(str(v) for v in value.values() if v is not None)
    return str(value).strip()


def _opt(value) -> str | None:
    t = _text(value)
    return t if t and t.lower() not in ("null", "none", "n/a") else None


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    m = _NUMBER.search(_text(value).replace(",", ""))
    return float(m.group()) if m else None


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _choice(value, options: tuple[str, ...]) -> str | None:
    t = _text(value).lower()
    return next((o for o in options if o.lower() == t), None)


def parse_report_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise StockRebalanceError(M.NO_JSON)
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise StockRebalanceError(M.BAD_JSON.format(error=exc)) from exc
    if not isinstance(data, dict):
        raise StockRebalanceError(M.NO_JSON)
    return data


def web_search_spec(max_uses: int | None = None) -> list[dict]:
    """The web search server tool, or nothing when turned off in .env (or max_uses is 0)."""
    max_uses = settings.stock_agent_web_search_max_uses if max_uses is None else max_uses
    if not settings.stock_agent_web_search or max_uses <= 0:
        return []
    return [{"type": WEB_SEARCH_TOOL_TYPE, "name": WEB_SEARCH_TOOL_NAME,
             "max_uses": max_uses,
             "user_location": {"type": "approximate", "country": WEB_SEARCH_COUNTRY}}]


def system_prompt(owner: str, today: date, extra: str) -> str:
    return STOCK_REBALANCE_BASE_PROMPT.format(owner=owner, today=today.isoformat(), **tax_placeholders()) + extra


# -- shared LLM call ------------------------------------------------------------------------

class _StockAgentBase:

    def __init__(self, client: LLMClient | None = None, today: Callable[[], date] = date.today,
                 data_factory: Callable[[str, float | None], StockRebalanceData] | None = None,
                 web_search: list[dict] | None = None):
        self._client = client
        self._today = today
        self._data_factory = data_factory or (lambda owner, cash: StockRebalanceData(owner, cash))
        self._web_search = web_search if web_search is not None else web_search_spec()

    def _get_client(self) -> LLMClient:
        if self._client is None:
            try:
                self._client = get_llm_client()
            except LLMConfigError as exc:
                raise AdvisorError(str(exc)) from exc
        if not self._client.supports_tools:
            raise AdvisorError(M.NO_TOOLS)
        return self._client

    def _call(self, system: str, messages: list[dict], tools: ToolRegistry, max_tokens: int,
              max_rounds: int, cancel: CancelToken | None, on_event: EventSink | None,
              thinking: dict | None, warnings: list[str]) -> LLMReply:
        """Runs the tool loop with web search; if the provider rejects web search, runs again
        without it and adds a warning."""
        client = self._get_client()
        server_tools = self._web_search
        if not server_tools:
            warnings.append(M.WEB_SEARCH_OFF)
        try:
            try:
                return client.complete_with_tools(system, messages, tools, max_tokens=max_tokens, cancel=cancel,
                                                  max_rounds=max_rounds, on_event=on_event, thinking=thinking,
                                                  server_tools=server_tools)
            except LLMCallError as exc:
                if not server_tools or not _WEB_SEARCH_ERROR.search(str(exc)):
                    raise
                logger.warning("Web search rejected, running without it: %s", exc)
                warnings.append(M.WEB_SEARCH_FAILED.format(error=exc))
                return client.complete_with_tools(system, messages, tools, max_tokens=max_tokens, cancel=cancel,
                                                  max_rounds=max_rounds, on_event=on_event, thinking=thinking)
        except LLMCancelled as exc:
            raise AdvisorCancelled(AdvisorMessages.STOPPED) from exc
        except LLMCallError as exc:
            raise AdvisorUnavailableError(AdvisorMessages.LLM_FAILED.format(error=exc)) from exc


# -- full review --------------------------------------------------------------------------

class StockRebalanceAgent(_StockAgentBase):

    def generate_report(self, owner: str, cash: float | None = None, cancel: CancelToken | None = None,
                        on_event: EventSink | None = None, reinvest_sales: bool = True) -> dict:
        """reinvest_sales: the proceeds of recommended reductions and sales are invested again in
        the same deployment plan (otherwise kept as cash)."""
        """Raises AdvisorError (setup), AdvisorCancelled, AdvisorUnavailableError (LLM call failed)
        or StockRebalanceError (reply unusable)."""
        data = self._data_factory(owner, cash)
        data.holdings()                                   # no holdings: stop before calling the model
        system = system_prompt(owner, self._today(), STOCK_REBALANCE_RUN_STEPS) + STOCK_REBALANCE_REPORT_SCHEMA
        task = STOCK_REBALANCE_RUN_TASK.format(
            owner=owner, cash_note=CASH_NOTE.format(cash=f"{cash:,.0f}") if cash else "",
            sales_note=REINVEST_SALES_NOTE if reinvest_sales else KEEP_SALES_NOTE)
        warnings: list[str] = []
        logger.info("Stock rebalance agent started (owner=%s, cash=%s)", owner, cash)
        reply = self._call(system, [{"role": ChatRole.USER, "content": task}], stock_review_tools(data),
                           REPORT_MAX_TOKENS, AGENT_MAX_TOOL_ROUNDS, cancel, on_event,
                           ANTHROPIC_SUMMARIZED_THINKING, warnings)
        if reply.truncated:
            raise StockRebalanceError(M.CUT_OFF.format(limit=REPORT_MAX_TOKENS))
        if not reply.tools_used:
            raise StockRebalanceError(M.NO_TOOL_CALLS)
        report = ReportBuilder(data, self._today()).build(parse_report_json(reply.text), cash, reinvest_sales)
        report.update({
            "owner": owner,
            "model": reply.model,
            "agent_steps": list(reply.tools_used),
            "prices_refreshed": StockToolName.REFRESH_PRICES in reply.tools_used,
            "web_searches": list(reply.web_searches),
            "search_results": list(reply.sources),
            "usage": dict(reply.usage),
            "warnings": warnings + report.get("warnings", []),
        })
        logger.info("Stock rebalance agent done: steps %s, %d searches", reply.tools_used, len(reply.web_searches))
        return report


class ReportBuilder:
    """Turns the model's JSON into the page's report, taking every figure from the tools."""

    def __init__(self, data: StockRebalanceData, today: date):
        self._data = data
        self._today = today

    def build(self, raw: dict, cash: float | None, reinvest_sales: bool = True) -> dict:
        portfolio = self._data.portfolio()
        sectors = self._data.sectors()
        try:
            perf = {p["symbol"]: p for p in self._data.performance()["stocks"]}
        except Exception as exc:          # noqa: BLE001 - performance is optional on the page
            logger.warning("Performance for the report failed: %s", exc)
            perf = {}
        try:
            cash_info = self._data.cash()
        except Exception as exc:          # noqa: BLE001
            logger.warning("Cash for the report failed: %s", exc)
            cash_info = {"pending_reinvestment": None}
        held = {h["symbol"]: h for h in portfolio["holdings"]}
        warnings: list[str] = []

        summary = _dict(raw.get("summary"))
        totals = portfolio["totals"]
        notes = {_text(n.get("sector")): _text(n.get("note"))
                 for n in _list(raw.get("sector_notes")) if isinstance(n, dict)}
        reviews = {_text(r.get("symbol")).upper(): r for r in _list(raw.get("stock_reviews")) if isinstance(r, dict)}

        stock_reviews = []
        for symbol, h in held.items():
            r = reviews.get(symbol.upper(), {})
            one_year = _dict(perf.get(symbol, {}).get("change_pct")).get("1 Year")
            stock_reviews.append({
                "symbol": symbol, "sector": h["sector"], "current_value": h["current_value"],
                "weight_pct": h["weight_pct"], "unrealised_gain_pct": h["unrealised_gain_pct"],
                "one_year_pct": one_year,
                "fundamentals": _opt(r.get("fundamentals")), "valuation": _opt(r.get("valuation")),
                "assessment": _choice(r.get("assessment"), ASSESSMENTS), "reason": _opt(r.get("reason")),
                "verified_online": bool(r.get("verified_online")),
            })

        actions = {}
        raw_actions = _dict(raw.get("actions"))
        for group in ACTION_GROUPS:
            actions[group] = [self._action(a, group, held, warnings)
                              for a in _list(raw_actions.get(group)) if isinstance(a, dict) and _text(a.get("symbol"))]
        sale_proceeds = round(sum(a.get("est_proceeds") or 0 for g in SALE_GROUPS for a in actions[g]), 2)

        return {
            "report_date": self._today.isoformat(),
            "as_of": portfolio["as_of"],
            "summary": {
                "total_value": totals["current_value"], "invested": totals["invested"],
                "unrealised_gain": totals["unrealised_gain"], "unrealised_gain_pct": totals["unrealised_gain_pct"],
                "xirr_pct": totals["xirr_pct"], "nifty50_xirr_pct": totals["nifty50_xirr_same_cash_flows_pct"],
                "holdings": totals["holdings"], "stale_prices": portfolio["stale_price_count"],
                "cash_entered": cash, "pending_reinvestment": cash_info.get("pending_reinvestment"),
                "growth_exposure_pct": sectors["growth_theme"]["pct_of_portfolio"],
                "growth_sectors": sectors["growth_theme"]["sectors"],
                "growth_exposure_note": _opt(summary.get("growth_exposure_note")),
                "overview": _text(summary.get("overview")),
                "major_risks": [t for t in (_text(x) for x in _list(summary.get("major_risks"))) if t],
            },
            "baseline": {"amount": sectors["baseline_amount"], "source": sectors["baseline_source"]},
            "sector_dashboard": [{
                "sector": s["sector"], "target_pct": s["target_pct"], "current_pct": s["current_pct"],
                "target_amount": s["target_amount"], "current_amount": s["current_value"],
                "gap": s["gap_amount"], "status": s["status"], "growth_theme": s["growth_theme"],
                "stocks": [x["symbol"] for x in s["stocks"]], "note": notes.get(s["sector"]) or None,
            } for s in sectors["sectors"]],
            "stock_reviews": stock_reviews,
            "market_trends": [{
                "point": _text(t.get("point")), "source": _opt(t.get("source")), "url": _opt(t.get("url")),
                "date": _opt(t.get("date")),
            } for t in _list(raw.get("market_trends")) if isinstance(t, dict) and _text(t.get("point"))],
            "actions": actions,
            "deployment_plan": self._deployment(_dict(raw.get("deployment_plan")), cash, held, warnings,
                                                sale_proceeds if reinvest_sales else 0.0),
            "reinvest_sales": reinvest_sales,
            "sale_proceeds": sale_proceeds,
            "risks_and_questions": [t for t in (_text(x) for x in _list(raw.get("risks_and_questions"))) if t],
            "sources": [{"title": _opt(s.get("title")), "url": _opt(s.get("url")), "date": _opt(s.get("date"))}
                        for s in _list(raw.get("sources")) if isinstance(s, dict) and _opt(s.get("url"))],
            "warnings": warnings,
        }

    @staticmethod
    def _action(a: dict, group: str, held: dict, warnings: list[str]) -> dict:
        """One recommended action; reductions and sales get their shares and estimated proceeds
        at the tracker's latest price."""
        out = {"symbol": _text(a.get("symbol")).upper(), "reason": _text(a.get("reason"))}
        if group not in SALE_GROUPS:
            return out
        h = held.get(out["symbol"])
        quantity = _num(a.get("quantity"))
        if h is None:
            return out
        if group == "sell" and not quantity:
            quantity = h["quantity"]                     # a full exit when no number is given
        if not quantity or quantity <= 0:
            return out
        quantity = int(quantity)
        if quantity > h["quantity"]:
            warnings.append(M.SELL_CAPPED.format(symbol=out["symbol"], held=f"{h['quantity']:g}"))
            quantity = int(h["quantity"])
        out.update(quantity=quantity, price=h["price"], price_date=h["price_date"],
                   est_proceeds=round(quantity * (h["price"] or 0), 2))
        return out

    @staticmethod
    def _deployment(raw: dict, cash: float | None, held: dict, warnings: list[str],
                    sale_proceeds: float = 0.0) -> dict:
        lines = []
        for line in _list(raw.get("lines")):
            if not isinstance(line, dict):
                continue
            symbol = _text(line.get("symbol")).upper()
            quantity = _num(line.get("quantity"))
            if not symbol or not quantity or quantity <= 0:
                continue
            quantity = int(quantity)
            price, price_date = _num(line.get("price")), _opt(line.get("price_date"))
            h = held.get(symbol)
            if h and h["price"] and (price is None or abs(price - h["price"]) / h["price"] > 0.001):
                if price is not None:
                    warnings.append(M.PRICE_CHANGED.format(symbol=symbol))
                price, price_date = h["price"], h["price_date"]
            amount = None if price is None else round(quantity * price, 2)
            lines.append({"sector": _opt(line.get("sector")) or (h["sector"] if h else None), "symbol": symbol,
                          "quantity": quantity, "price": price, "price_date": price_date,
                          "limit_price": _num(line.get("limit_price")), "amount": amount,
                          "reason": _text(line.get("reason")), "new_stock": h is None})
        if cash or sale_proceeds:
            available = round((cash or 0) + sale_proceeds, 2)
        else:
            available = _num(raw.get("cash_available"))
        total = round(sum(line["amount"] or 0 for line in lines), 2)
        if sale_proceeds and not lines:
            warnings.append(M.NOT_REINVESTED.format(amount=f"{sale_proceeds:,.0f}"))
        return {
            "cash_entered": cash,
            "sale_proceeds": sale_proceeds,
            "cash_available": available,
            "lines": lines,
            "total": total,
            "remaining_cash": None if available is None else round(available - total, 2),
            "note": _opt(raw.get("note")),
        }


# -- chat ----------------------------------------------------------------------------------

class StockRebalanceChat(_StockAgentBase):

    def __init__(self, client: LLMClient | None = None, today: Callable[[], date] = date.today,
                 data_factory: Callable[[str, float | None], StockRebalanceData] | None = None,
                 web_search: list[dict] | None = None):
        super().__init__(client, today, data_factory, web_search if web_search is not None
                         else web_search_spec(settings.stock_agent_chat_web_search_max_uses))

    def chat(self, owner: str, history: list[ChatTurn], cancel: CancelToken | None = None) -> AdvisorReply:
        BaseAdvisorChat._validate(history)
        turns = history[-MAX_HISTORY_MESSAGES:]
        while turns and turns[0].role != ChatRole.USER:
            turns = turns[1:]
        messages = [{"role": t.role, "content": t.content.strip()} for t in turns]
        data = self._data_factory(owner, None)
        tools = stock_rebalance_tools(data).for_message(history[-1].content)
        warnings: list[str] = []
        reply = self._call(system_prompt(owner, self._today(), STOCK_REBALANCE_CHAT_RULES), messages, tools,
                           CHAT_MAX_TOKENS, CHAT_MAX_TOOL_ROUNDS, cancel, None, None, warnings)
        used = list(reply.tools_used) + [WEB_SEARCH_TOOL_NAME] * len(reply.web_searches)
        return AdvisorReply(reply=reply.text, model=reply.model, generated_at=datetime.now(),
                            tools_used=used, truncated=reply.truncated)
