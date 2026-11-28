"""Tools the advisor chat can call to look up portfolio data on demand.

Each tool has a name, a description the model reads to decide when to use it,
and a JSON schema for its input. The model calls a tool, the backend runs it
against the local database and sends the result back as JSON.
"""

# How many tool round trips one answer may take before the model must reply
MAX_TOOL_ROUNDS = 6

# Query words ignored when matching a fund name ("Kotak Small Cap Fund" -> kotak, small, cap)
FUND_NAME_STOPWORDS = frozenset({
    "fund", "funds", "the", "of", "plan", "option", "scheme", "mf", "mutual",
})
# Spellings folded together before matching, so "smallcap" finds "Small Cap"
FUND_NAME_SYNONYMS = {
    "smallcap": "small cap",
    "midcap": "mid cap",
    "largecap": "large cap",
    "multicap": "multi cap",
    "flexicap": "flexi cap",
    "gr": "growth",
    "dir": "direct",
}
MAX_FUND_MATCHES = 20


class NavSource:
    """Where a holding's latest NAV came from, best first (same order as the MF Analysis page)."""
    AMFI        = "AMFI daily NAV (same as the MF Analysis page)"
    KUVERA      = "Kuvera NAV from the last import (may be stale)"
    NAV_HISTORY = "Stored NAV history"
    COST        = "Average cost (no NAV stored)"


class ToolName:
    FIND_FUND_HOLDINGS = "find_fund_holdings"


FIND_FUND_HOLDINGS_DESCRIPTION = (
    "Find a mutual fund in every portfolio the investor holds it in. Use it whenever a question "
    "is about one specific fund: which portfolio, platform or folio holds it, how many units, "
    "average cost, invested amount, latest NAV with its date and source, current value or gain. Pass part "
    "of the fund name, for example 'Kotak Small Cap' or 'Parag Parikh Flexi'. Returns one row "
    "per folio. Values come from the tracker's latest stored NAV. If nothing matches, try a "
    "shorter name."
)

FIND_FUND_HOLDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "fund_name": {
            "type": "string",
            "description": "Full or partial fund name, e.g. 'Kotak Small Cap'.",
        },
    },
    "required": ["fund_name"],
}


class ToolMessages:
    UNKNOWN_TOOL = "Unknown tool '{name}'."
    BAD_INPUT = "Invalid input for {name}: {error}"
    FAILED = "Tool {name} failed: {error}"
    NO_FUND_MATCH = "No mutual fund holding matches '{query}'. Try fewer or different words."
    EMPTY_FUND_NAME = "fund_name must not be empty."
    NAV_AT_COST = "No NAV stored for this scheme; value shown at average cost, gain not known."
    TOO_MANY_ROUNDS = (
        "Tool limit reached for this answer. Answer now with the information you already have."
    )
