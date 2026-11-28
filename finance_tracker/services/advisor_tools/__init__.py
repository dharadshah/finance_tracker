"""Tools the advisor chat can call. See base.py for the interface."""

from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, ToolRegistry, ToolResult
from finance_tracker.services.advisor_tools.fund_holdings import FindFundHoldingsTool


def mf_advisor_tools() -> ToolRegistry:
    """Tools available to the mutual fund advisor."""
    return ToolRegistry([FindFundHoldingsTool()])


__all__ = ["AdvisorTool", "ToolError", "ToolRegistry", "ToolResult", "FindFundHoldingsTool", "mf_advisor_tools"]
