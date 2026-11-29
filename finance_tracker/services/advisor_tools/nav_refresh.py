"""
refresh_fund_navs: download the latest mutual fund NAVs.

Data-changing tool: offered only when the user's message asks to refresh or
update NAVs (REFRESH_REQUEST_PATTERNS). Runs the same fund refresh as the MF
Analysis page button, without stocks.
"""

from collections.abc import Callable

from finance_tracker.constants.advisor_tools import (
    REFRESH_FUND_NAVS_DESCRIPTION,
    REFRESH_FUND_NAVS_SCHEMA,
    REFRESH_REQUEST_PATTERNS,
    ToolMessages,
    ToolName,
    ToolSummaries,
)
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError
from finance_tracker.services.market_data_service import MarketDataService, RefreshSummary

MAX_UNMATCHED_LISTED = 15


class RefreshFundNavsTool(AdvisorTool):
    name = ToolName.REFRESH_FUND_NAVS
    description = REFRESH_FUND_NAVS_DESCRIPTION
    input_schema = REFRESH_FUND_NAVS_SCHEMA
    request_patterns = REFRESH_REQUEST_PATTERNS

    def __init__(self, refresh: Callable[[], RefreshSummary] | None = None):
        self._refresh = refresh or (lambda: MarketDataService().refresh(funds_only=True))

    def run(self, args: dict) -> dict:
        try:
            summary = self._refresh()
        except Exception as exc:
            raise ToolError(ToolMessages.REFRESH_FAILED.format(error=exc)) from exc
        return {
            "funds_refreshed": summary.funds_verified,
            "funds_not_matched": summary.funds_unmatched[:MAX_UNMATCHED_LISTED],
            "errors": summary.errors,
            "seconds": summary.seconds,
        }

    def summarize(self, data: dict) -> str:
        return ToolSummaries.REFRESH.format(count=data["funds_refreshed"], seconds=data["seconds"],
                                            unmatched=len(data["funds_not_matched"]))
