"""
Tools of the stock rebalance agent (Stock Rebalance page): thin wrappers around
StockRebalanceData, which reads everything from the tracker.

refresh_stock_prices and set_stock_sector change data: in the chat they are offered
only when the user's message asks for them (request_patterns). The full review
includes refresh_stock_prices, because pressing Run is the request and the prompt
allows a refresh only when prices are stale.
"""

from finance_tracker.constants.stock_rebalance import (
    GET_CASH_DESCRIPTION,
    GET_CASH_SCHEMA,
    GET_PERFORMANCE_DESCRIPTION,
    GET_PERFORMANCE_SCHEMA,
    GET_PORTFOLIO_DESCRIPTION,
    GET_PORTFOLIO_SCHEMA,
    GET_SECTORS_DESCRIPTION,
    GET_SECTORS_SCHEMA,
    GET_TAX_DESCRIPTION,
    GET_TAX_SCHEMA,
    LOTS_TURNING_LONG_TERM_DAYS,
    REFRESH_PRICES_DESCRIPTION,
    REFRESH_PRICES_REQUEST_PATTERNS,
    REFRESH_PRICES_SCHEMA,
    SET_SECTOR_DESCRIPTION,
    SET_SECTOR_REQUEST_PATTERNS,
    SET_SECTOR_SCHEMA,
    SectorStatus,
    StockToolMessages,
    StockToolName,
    StockToolSummaries as S,
)
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, ToolRegistry, rupees
from finance_tracker.services.stock_rebalance_data import StockRebalanceData


def _symbols(args: dict) -> list[str] | None:
    value = args.get("symbols")
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ToolError(StockToolMessages.BAD_SYMBOLS)
    return [str(v) for v in value]


class _StockTool(AdvisorTool):
    def __init__(self, data: StockRebalanceData):
        self._data = data


class GetStockPortfolioTool(_StockTool):
    name = StockToolName.GET_PORTFOLIO
    description = GET_PORTFOLIO_DESCRIPTION
    input_schema = GET_PORTFOLIO_SCHEMA

    def run(self, args: dict) -> dict:
        return self._data.portfolio(_symbols(args))

    def summarize(self, data: dict) -> str:
        return S.PORTFOLIO.format(count=len(data["holdings"]), value=rupees(data["totals"]["current_value"]),
                                  stale=data["stale_price_count"])


class GetSectorAllocationTool(_StockTool):
    name = StockToolName.GET_SECTORS
    description = GET_SECTORS_DESCRIPTION
    input_schema = GET_SECTORS_SCHEMA

    def run(self, args: dict) -> dict:
        return self._data.sectors()

    def summarize(self, data: dict) -> str:
        gaps = [r for r in data["sectors"] if r["gap_amount"] is not None]
        under = max(gaps, key=lambda r: r["gap_amount"], default=None)
        over = min(gaps, key=lambda r: r["gap_amount"], default=None)
        return S.SECTORS.format(
            count=len(data["sectors"]),
            under=f"{under['sector']} ({rupees(under['gap_amount'])})" if under and under["status"] == SectorStatus.UNDER else S.NONE,
            over=f"{over['sector']} ({rupees(-over['gap_amount'])})" if over and over["status"] == SectorStatus.OVER else S.NONE)


class GetStockPerformanceTool(_StockTool):
    name = StockToolName.GET_PERFORMANCE
    description = GET_PERFORMANCE_DESCRIPTION
    input_schema = GET_PERFORMANCE_SCHEMA

    def run(self, args: dict) -> dict:
        return self._data.performance(_symbols(args))

    def summarize(self, data: dict) -> str:
        one_year = data["nifty50_change_pct"].get("1 Year")
        return S.PERFORMANCE.format(count=len(data["stocks"]),
                                    nifty="n/a" if one_year is None else f"{one_year:+.1f}%")


class GetStockTaxPositionTool(_StockTool):
    name = StockToolName.GET_TAX
    description = GET_TAX_DESCRIPTION.format(days=LOTS_TURNING_LONG_TERM_DAYS)
    input_schema = GET_TAX_SCHEMA

    def run(self, args: dict) -> dict:
        return self._data.tax(_symbols(args))

    def summarize(self, data: dict) -> str:
        fy = data["realised_this_fy"]
        return S.TAX.format(stcg=rupees(fy["short_term"]), ltcg=rupees(fy["long_term"]),
                            left=rupees(fy["ltcg_exemption_left"]))


class GetInvestableCashTool(_StockTool):
    name = StockToolName.GET_CASH
    description = GET_CASH_DESCRIPTION
    input_schema = GET_CASH_SCHEMA

    def run(self, args: dict) -> dict:
        return self._data.cash()

    def summarize(self, data: dict) -> str:
        entered = data["entered_for_this_review"]
        return S.CASH.format(entered=S.NONE if entered is None else rupees(entered),
                             pending=rupees(data["pending_reinvestment"]))


class RefreshStockPricesTool(_StockTool):
    name = StockToolName.REFRESH_PRICES
    description = REFRESH_PRICES_DESCRIPTION
    input_schema = REFRESH_PRICES_SCHEMA
    request_patterns = REFRESH_PRICES_REQUEST_PATTERNS

    def run(self, args: dict) -> dict:
        try:
            return self._data.refresh_prices()
        except Exception as exc:
            raise ToolError(StockToolMessages.REFRESH_FAILED.format(error=exc)) from exc

    def summarize(self, data: dict) -> str:
        return S.REFRESH.format(count=data["stocks_updated"], seconds=data["seconds"],
                                failed=len(data["stocks_failed"]))


class SetStockSectorTool(_StockTool):
    name = StockToolName.SET_SECTOR
    description = SET_SECTOR_DESCRIPTION
    input_schema = SET_SECTOR_SCHEMA
    request_patterns = SET_SECTOR_REQUEST_PATTERNS

    def run(self, args: dict) -> dict:
        if not args.get("symbol") or not args.get("sector"):
            raise ToolError(StockToolMessages.MISSING_ARGS)
        return self._data.set_sector(args["symbol"], args["sector"])

    def summarize(self, data: dict) -> str:
        return S.SET_SECTOR.format(symbol=data["symbol"], sector=data["sector"])


def stock_rebalance_tools(data: StockRebalanceData) -> ToolRegistry:
    """Every tool of the stock agent. The chat uses .for_message(); the full review
    uses review_tools()."""
    return ToolRegistry([
        GetStockPortfolioTool(data), GetSectorAllocationTool(data), GetStockPerformanceTool(data),
        GetStockTaxPositionTool(data), GetInvestableCashTool(data),
        RefreshStockPricesTool(data), SetStockSectorTool(data),
    ])


def stock_review_tools(data: StockRebalanceData) -> ToolRegistry:
    """Tools of the full review: the read tools plus refresh_stock_prices."""
    return ToolRegistry([
        GetStockPortfolioTool(data), GetSectorAllocationTool(data), RefreshStockPricesTool(data),
        GetStockPerformanceTool(data), GetStockTaxPositionTool(data), GetInvestableCashTool(data),
    ])
