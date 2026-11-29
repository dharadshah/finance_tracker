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
NAV_STALE_DAYS = 7          # a NAV older than this is reported as old in get_holdings
# AMFI publishes NAVs on weekdays, in the evening; the newest NAV to expect is the
# previous weekday's (market holidays are not known, so they may prompt an extra refresh)
NAV_PUBLISH_WEEKDAYS = (0, 1, 2, 3, 4)


class NavSource:
    """Where a holding's latest NAV came from, best first (same order as the MF Analysis page)."""
    AMFI        = "AMFI daily NAV (same as the MF Analysis page)"
    KUVERA      = "Kuvera NAV from the last import (may be stale)"
    NAV_HISTORY = "Stored NAV history"
    COST        = "Average cost (no NAV stored)"


class ToolName:
    FIND_FUND_HOLDINGS = "find_fund_holdings"
    SET_FUND_CATEGORY  = "set_fund_category"
    REFRESH_FUND_NAVS  = "refresh_fund_navs"
    GET_HOLDINGS       = "get_holdings"
    LIST_CATEGORIES    = "list_fund_categories"
    GET_TARGETS        = "get_allocation_targets"
    GET_CATEGORY_TARGETS = "get_category_targets"
    GET_TAX_POSITION   = "get_tax_position"
    GET_FUND_PERFORMANCE = "get_fund_performance"


# Tools that change data are offered to the model only when the user's latest
# message asks for that change: every pattern of the tool must match it.
# This is enforced in code (ToolRegistry.for_message), not left to the prompt.
SET_CATEGORY_REQUEST_PATTERNS = (
    r"\b(set|change|update|mark|re-?classify|classify|correct|fix|move|make|put)\b",
    r"\b(class|classed|classes|category|categories|categori[sz]\w*|classif\w*|label)\b",
)
REFRESH_REQUEST_PATTERNS = (
    r"\b(refresh|update|reload|re-?fetch|fetch|pull)\b",
    r"\b(navs?|prices?|market data)\b",
)

AUTOMATIC_CATEGORY = "Automatic"     # set_fund_category value that removes the user's category


FIND_FUND_HOLDINGS_DESCRIPTION = (
    "Find a mutual fund in every portfolio the investor holds it in. Use it whenever a question "
    "is about one specific fund: which portfolio, platform or folio holds it, how many units, "
    "average cost, invested amount, latest NAV with its date and source, current value or gain. Pass part "
    "of the fund name, for example 'Kotak Small Cap' or 'Parag Parikh Flexi'. Returns one row "
    "per folio with the portfolio name and platform (for example Kuvera or NJ India), the fund "
    "category and where it came from, and a list of every portfolio checked with how many "
    "holdings it has. If nothing matches, try a shorter name."
)

SET_FUND_CATEGORY_DESCRIPTION = (
    "Change the category (and optionally the asset class) the tracker uses for one mutual fund. "
    "The change applies everywhere: the MF Analysis page, allocation, overlaps and later advisor "
    "answers. Only call this when the user has asked to change a fund's category in their latest "
    "message, and only for the fund and category they asked for. Call find_fund_holdings first "
    "to check the current category. Use category 'Automatic' to remove a category the user set "
    "earlier. If asset_class is left out it follows from the category."
)

REFRESH_FUND_NAVS_DESCRIPTION = (
    "Download the latest daily NAVs for every mutual fund held, from AMFI via mfapi.in, the same "
    "refresh as the MF Analysis page button (stocks are not refreshed). Takes up to a minute and "
    "cannot be stopped once started. Only call this when the user has explicitly asked to "
    "refresh or update NAVs in their latest message. Afterwards call find_fund_holdings again "
    "for any fund the question is about."
)

REFRESH_FUND_NAVS_SCHEMA = {"type": "object", "properties": {}}

_OWNER_PROPERTY = {"type": "string", "description": "Owner name, e.g. 'Dhara'. Leave out for every owner."}

GET_HOLDINGS_DESCRIPTION = (
    "Every current mutual fund holding, largest first: portfolio and platform, folio, fund "
    "name, category and asset class, units, invested amount, latest NAV with its date and "
    "source, current value, gain and weight in the portfolio. Also returns totals and how "
    "current the NAVs are. Use it for portfolio-wide questions and as the first step of a "
    "rebalancing review. Optionally filter by owner and by portfolio or platform name."
)
GET_HOLDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "owner": _OWNER_PROPERTY,
        "portfolio": {"type": "string",
                      "description": "Optional part of a portfolio or platform name, e.g. 'Kuvera'."},
    },
}

LIST_CATEGORIES_DESCRIPTION = (
    "The fund categories in the portfolio (Small Cap, Flexi Cap, Sectoral / Thematic ...) with "
    "their asset class, number of funds, current value, weight and the funds in each, plus the "
    "full list of categories the tracker knows and the asset class each belongs to. Use it to "
    "judge concentration and overlap by category."
)
LIST_CATEGORIES_SCHEMA = {"type": "object", "properties": {"owner": _OWNER_PROPERTY}}

GET_TARGETS_DESCRIPTION = (
    "The owner's target allocation per asset class (Equity, Debt, Gold, International, Other), "
    "where the targets come from (set in the risk profile, or worked out from age and risk "
    "tolerance), the risk profile itself, and current allocation against each target with the "
    "gap in percent and rupees (gap positive = overweight). For targets by category inside "
    "Indian equity (Large, Mid, Small Cap ...) call get_category_targets."
)
GET_CATEGORY_TARGETS_DESCRIPTION = (
    "The owner's targets inside Indian equity for five buckets: Small Cap, Mid Cap, Large Cap, "
    "Flexi Cap/ELSS/Focused, and Sectoral/Thematic, each as a share of the Indian equity part "
    "of the portfolio. Returns target, current share, gap in percent and rupees (gap positive = "
    "overweight) and the funds in each bucket. Multi Cap funds count a third each toward large, "
    "mid and small; Large & Mid Cap half each toward large and mid. Use with "
    "get_allocation_targets, which covers the split between equity, debt, gold and international."
)
GET_CATEGORY_TARGETS_SCHEMA = {
    "type": "object",
    "properties": {"owner": {"type": "string", "description": "Owner name, e.g. 'Dhara'."}},
    "required": ["owner"],
}

GET_TAX_POSITION_DESCRIPTION = (
    "Capital gains tax position from FIFO tax lots, before cess and surcharge: the financial "
    "year, gains already realised this year by tax bucket and the tax on them, the equity LTCG "
    "exemption still unused, the tax if everything were sold today, and per fund: tax class, "
    "long-term and short-term units and gains, slab-rate units, the next date more units turn "
    "long term, and units bought before Feb 2018 (grandfathered). Use it before suggesting any sale."
)
GET_TAX_POSITION_SCHEMA = {
    "type": "object",
    "properties": {"owner": {"type": "string", "description": "Owner name, e.g. 'Dhara'."}},
    "required": ["owner"],
}

GET_FUND_PERFORMANCE_DESCRIPTION = (
    "How each fund has performed, from the MF Portfolio Analysis page: annualized return on the "
    "units still held, what the Nifty 50 would have returned on the same purchase dates, the gap, "
    "years held, recent moves (1 month, 3 months, 1 year ...), plus portfolio XIRR against the "
    "Nifty 50 and categories that trail it. Use it to judge which funds to keep, trim or exit."
)
GET_FUND_PERFORMANCE_SCHEMA = GET_TAX_POSITION_SCHEMA

GET_TARGETS_SCHEMA = {
    "type": "object",
    "properties": {"owner": {"type": "string", "description": "Owner name, e.g. 'Dhara'."}},
    "required": ["owner"],
}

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


def set_fund_category_schema(categories: tuple[str, ...], asset_classes: tuple[str, ...]) -> dict:
    return {
        "type": "object",
        "properties": {
            "fund_name": {"type": "string",
                          "description": "Full or partial fund name; must match one fund."},
            "category": {"type": "string", "enum": [*categories, AUTOMATIC_CATEGORY]},
            "asset_class": {"type": "string", "enum": list(asset_classes),
                            "description": "Optional. Defaults from the category."},
        },
        "required": ["fund_name", "category"],
    }


TRAILING_GAP_PTS = 3.0     # a fund this far behind the Nifty 50 per year is counted as trailing


class ToolSummaries:
    """One-line results shown in the agent's progress list."""
    HOLDINGS         = "{count} funds worth {value}, newest AMFI NAV {nav_date}"
    FIND             = "'{query}': {count} holding(s), {value}"
    CATEGORIES       = "{count} categories; largest {top} at {pct:.1f}%"
    TARGET_ROW       = "{name} {target:g}% (now {current:.1f}%)"
    TARGETS          = "{rows} ({source})"
    NO_CATEGORY_TARGETS = "no category targets saved"
    REFRESH          = "{count} funds refreshed in {seconds:.0f}s, {unmatched} not matched"
    TAX              = "{fy}: LTCG exemption left {exemption}; tax if everything were sold today {tax}"
    PERFORMANCE      = "{count} funds; {behind} trail the Nifty 50 by more than {gap:g} points a year"
    CATEGORY_SET     = "{scheme}: {before} -> {after}"


class ToolMessages:
    UNKNOWN_TOOL = "Unknown tool '{name}'."
    BAD_INPUT = "Invalid input for {name}: {error}"
    FAILED = "Tool {name} failed: {error}"
    NO_FUND_MATCH = "No mutual fund holding matches '{query}'. Try fewer or different words."
    EMPTY_FUND_NAME = "fund_name must not be empty."
    NAV_AT_COST = "No NAV stored for this scheme; value shown at average cost, gain not known."
    AMBIGUOUS_FUND = "'{query}' matches several funds: {names}. Ask the user which one."
    BAD_CATEGORY = "Unknown category '{value}'. Use one of: {options}."
    BAD_ASSET_CLASS = "Unknown asset class '{value}'. Use one of: {options}."
    CATEGORY_SET = "Category saved. It applies from the next page load and the next question."
    CATEGORY_CLEARED = "User category removed; the automatic category applies again."
    NOTHING_TO_CLEAR = "This fund has no user-set category; nothing changed."
    NO_HOLDINGS_IN_PORTFOLIO = "No holdings recorded in this portfolio."
    REFRESH_FAILED = "NAV refresh failed: {error}"
    NO_HOLDINGS = "No mutual fund holdings found{scope}."
    NO_PROFILE = "No risk profile saved for {owner}; save one with POST /api/profile."
    OWNER_REQUIRED = "owner is required."
    NO_PERFORMANCE = "No performance data for {owner}: {error}"
    TOO_MANY_ROUNDS = (
        "Tool limit reached for this answer. Answer now with the information you already have."
    )
