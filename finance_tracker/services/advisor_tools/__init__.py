"""Tools the advisor chat can call. See base.py for the interface."""

from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, ToolRegistry, ToolResult
from finance_tracker.services.advisor_tools.fund_holdings import FindFundHoldingsTool, match_schemes
from finance_tracker.services.advisor_tools.fund_category import SetFundCategoryTool
from finance_tracker.services.advisor_tools.nav_refresh import RefreshFundNavsTool
from finance_tracker.services.advisor_tools.portfolio_tools import (
    GetAllocationTargetsTool,
    GetHoldingsTool,
    ListFundCategoriesTool,
)


def mf_advisor_tools() -> ToolRegistry:
    """Every tool of the mutual fund advisor. Use .for_message() per question."""
    return ToolRegistry([
        GetHoldingsTool(), FindFundHoldingsTool(), ListFundCategoriesTool(), GetAllocationTargetsTool(),
        SetFundCategoryTool(), RefreshFundNavsTool(),
    ])


__all__ = [
    "AdvisorTool", "ToolError", "ToolRegistry", "ToolResult",
    "FindFundHoldingsTool", "SetFundCategoryTool", "RefreshFundNavsTool",
    "GetHoldingsTool", "ListFundCategoriesTool", "GetAllocationTargetsTool",
    "match_schemes", "mf_advisor_tools",
]
