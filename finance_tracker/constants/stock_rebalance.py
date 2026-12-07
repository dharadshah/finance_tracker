"""Stock Rebalance page: the stock rebalance agent's tools, instructions and report.

The agent starts with no portfolio data. Everything it needs (holdings, sector
targets, performance, tax, cash to invest) comes from its tools, so no target,
amount or holding is written into the prompt. With web search enabled it also
researches results, valuations and market news online.
"""

# -- limits ----------------------------------------------------------------------------

AGENT_MAX_TOOL_ROUNDS = 14       # portfolio, sectors, refresh, performance, tax, cash, research rounds
CHAT_MAX_TOOL_ROUNDS = 8
REPORT_MAX_TOKENS = 32000        # thinking plus the JSON report
CHAT_MAX_TOKENS = 12000
PRICE_STALE_DAYS = 3             # a price older than this many days counts as stale for the agent
LOTS_TURNING_LONG_TERM_DAYS = 90  # lots listed by get_stock_tax_position
SECTOR_ON_TARGET_PTS = 1.0       # within this many percentage points of the target counts as on target
VOLATILITY_TRADING_DAYS = 252
PERFORMANCE_LOOKBACK_DAYS = 365  # window for volatility and drawdown
PERFORMANCE_ACTIONS_DAYS = 1095  # corporate actions listed with the performance (the 3-year window)
PENDING_CASH_MONTHS_LISTED = 6

# Periods reported by get_stock_performance (labels of the analysis page's period changes)
PERFORMANCE_PERIODS = ("1 Month", "3 Months", "6 Months", "1 Year", "3 Years")


# -- web search (Anthropic server tool) --------------------------------------------------
# Turn off with STOCK_AGENT_WEB_SEARCH=false in .env if your Anthropic organisation has
# not enabled web search; the agent then works from the tracker data alone.

WEB_SEARCH_TOOL_TYPE = "web_search_20250305"
WEB_SEARCH_TOOL_NAME = "web_search"
DEFAULT_WEB_SEARCH_MAX_USES = 5          # per review; each search adds pages of results to the input
DEFAULT_CHAT_WEB_SEARCH_MAX_USES = 2     # per chat answer
WEB_SEARCH_COUNTRY = "IN"


# -- tools -------------------------------------------------------------------------------

class StockToolName:
    GET_PORTFOLIO      = "get_stock_portfolio"
    GET_SECTORS        = "get_sector_allocation"
    GET_PERFORMANCE    = "get_stock_performance"
    GET_TAX            = "get_stock_tax_position"
    GET_CASH           = "get_investable_cash"
    REFRESH_PRICES     = "refresh_stock_prices"
    SET_SECTOR         = "set_stock_sector"
    WEB_SEARCH         = WEB_SEARCH_TOOL_NAME


_SYMBOLS_FILTER = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Optional NSE symbols to limit the result to (for example [\"HDFCBANK\", \"LTM\"]). "
                   "Leave out for every holding.",
}

GET_PORTFOLIO_DESCRIPTION = (
    "The investor's stock holdings from the tracker (Zerodha): for each stock the symbol, sector, "
    "quantity, average cost, latest price with its date (and whether it is stale), invested amount, "
    "current value, unrealised gain, weight in the portfolio and first purchase date. Also the "
    "portfolio totals (value, invested, gain, realised gain, XIRR against the Nifty 50), the "
    "tracker's observations and data checks. Call this first."
)
GET_PORTFOLIO_SCHEMA = {"type": "object", "properties": {"symbols": _SYMBOLS_FILTER}}

GET_SECTORS_DESCRIPTION = (
    "The investor's saved sector targets and the current allocation against them. For each sector: "
    "target %, target amount (target % of the portfolio baseline when one is saved, otherwise of the "
    "current market value), current market value and %, invested amount and %, gap in rupees "
    "(target amount minus current market value: positive = underfunded) and status, plus the stocks "
    "in it. Sectors with no target (0 or not set) are listed with status 'No target'. Also the growth "
    "theme exposure and the sector list allowed for set_stock_sector."
)
GET_SECTORS_SCHEMA = {"type": "object", "properties": {}}

GET_PERFORMANCE_DESCRIPTION = (
    "Price performance of each holding from the tracker's price history: % change over 1 month, "
    "3 months, 6 months, 1 year and 3 years, the same for the Nifty 50, the difference against the "
    "Nifty 50, 1-year volatility (annualised) and 1-year maximum drawdown, and the annualised return "
    "since the first purchase against the Nifty 50 over the same time. Historical only: it says "
    "nothing about future returns."
)
GET_PERFORMANCE_SCHEMA = {"type": "object", "properties": {"symbols": _SYMBOLS_FILTER}}

GET_TAX_DESCRIPTION = (
    "FIFO capital gains position of the stocks: realised short- and long-term gains so far this "
    "financial year, the long-term exemption still unused, the tax rates, and for each holding the "
    "unrealised gain split into short term and long term, plus lots that turn long term within "
    "the next {days} days. Use it before suggesting any sale."
)
GET_TAX_SCHEMA = {"type": "object", "properties": {"symbols": _SYMBOLS_FILTER}}

GET_CASH_DESCRIPTION = (
    "Money available to invest in stocks: the amount the investor entered for this review (if any) "
    "and the Stock Reinvestment Tracker's net pending reinvestment (dividends, interest and stock "
    "redemptions received minus stock purchases), with the last few months."
)
GET_CASH_SCHEMA = {"type": "object", "properties": {}}

REFRESH_PRICES_DESCRIPTION = (
    "Download the latest stock prices and the Nifty 50 benchmark (takes up to a minute). Call it "
    "only when prices are stale (older than the last trading day), then read the data again."
)
REFRESH_PRICES_SCHEMA = {"type": "object", "properties": {}}

SET_SECTOR_DESCRIPTION = (
    "Change the sector a stock is counted in for the sector allocation. Only when the investor "
    "explicitly asks to change it. sector must be one of the sectors listed by get_sector_allocation."
)
SET_SECTOR_SCHEMA = {
    "type": "object",
    "properties": {
        "symbol": {"type": "string", "description": "NSE symbol, for example LTM"},
        "sector": {"type": "string", "description": "Exact sector name from get_sector_allocation"},
    },
    "required": ["symbol", "sector"],
}

# Data-changing tools are offered in the chat only when the latest message asks for them
REFRESH_PRICES_REQUEST_PATTERNS = (
    r"\b(refresh|update|reload|re-?fetch|fetch|pull|get)\b",
    r"\b(prices?|quotes?|market data|ltp)\b",
)
SET_SECTOR_REQUEST_PATTERNS = (
    r"\b(set|change|update|move|re-?classify|classify|assign|put|mark|correct|fix)\b",
    r"\bsectors?\b",
)


class SectorStatus:
    UNDER     = "Underfunded"
    ON_TARGET = "On target"
    OVER      = "Overfunded"
    NO_TARGET = "No target"


class StockToolSummaries:
    PORTFOLIO = "{count} stocks worth {value}, {stale} with stale prices"
    SECTORS   = "{count} sectors; most underfunded {under}, most overfunded {over}"
    PERFORMANCE = "performance of {count} stocks, Nifty 50 1Y {nifty}"
    TAX       = "this FY: STCG {stcg}, LTCG {ltcg}, exemption left {left}"
    CASH      = "entered {entered}, pending reinvestment {pending}"
    REFRESH   = "{count} prices updated in {seconds}s, {failed} failed"
    SET_SECTOR = "{symbol} moved to {sector}"
    NONE      = "none"


class StockToolMessages:
    NO_HOLDINGS = "No stock holdings found for {owner}."
    UNKNOWN_SYMBOLS = "Not held: {symbols}. Held symbols: {held}."
    UNKNOWN_SECTOR = "Unknown sector '{sector}'. Use one of: {options}."
    REFRESH_FAILED = "Price refresh failed: {error}"
    NO_HISTORY = "no price history"
    BAD_SYMBOLS = "symbols must be a list of NSE symbols."
    MISSING_ARGS = "symbol and sector are required."


# -- report --------------------------------------------------------------------------------

ASSESSMENTS = ("Strong Buy Candidate", "Accumulate", "Hold", "Watch", "Reduce", "Exit Candidate")
DEFAULT_ASSESSMENT = "Hold"
ACTION_GROUPS = ("buy", "hold", "reduce", "sell", "watchlist")
SALE_GROUPS = ("reduce", "sell")          # actions that raise money


class StockRebalanceMessages:
    NO_TOOLS = ("The stock rebalance agent needs a provider that can call tools. Set "
                "LLM_PROVIDER=anthropic in .env.")
    NO_TOOL_CALLS = ("The agent answered without reading the portfolio through its tools, so the "
                     "report was rejected. Run the review again.")
    CUT_OFF = ("The report was cut off before it finished (output limit of {limit} tokens). Run the "
               "review again; if it keeps happening, raise REPORT_MAX_TOKENS in "
               "constants/stock_rebalance.py.")
    NO_JSON = "The agent's reply did not contain a JSON report."
    BAD_JSON = "The agent's report could not be read as JSON: {error}"
    WEB_SEARCH_OFF = ("Web search is turned off (STOCK_AGENT_WEB_SEARCH=false), so fundamentals, "
                      "valuations and news were not researched online.")
    WEB_SEARCH_FAILED = ("Web search could not be used ({error}); the review was run on tracker data "
                         "only. Enable web search for your Anthropic organisation, or set "
                         "STOCK_AGENT_WEB_SEARCH=false to skip it.")
    BAD_BASELINE = "The baseline must be a positive amount, or empty to use the current portfolio value."
    NOT_REINVESTED = ("The review recommends selling (about Rs {amount}) but planned no purchases with the "
                      "proceeds. Ask the chat where to reinvest them, or run the review again.")
    SELL_CAPPED = "{symbol}: the sale was limited to the {held} shares held."
    PRICE_CHANGED = "Deployment plan: used the tracker's latest price for {symbol} instead of the agent's."


# -- prompt ----------------------------------------------------------------------------------
# Placeholders: owner, today, equity_ltcg, equity_stcg, non_equity_ltcg, exemption, slab.
# Adapted from the investor's own brief; every amount and target is read through the tools.

STOCK_REBALANCE_BASE_PROMPT = (
    "Role: you are the personal Indian equity portfolio strategist and rebalancing agent of {owner}. "
    "Today is {today}. You analyse, monitor and help rebalance the stock portfolio based on: the "
    "investor's saved sector targets; each stock's performance and business fundamentals; current "
    "valuations and growth prospects; Indian and global economic conditions; market trends, industry "
    "developments and credible online research; and diversification, concentration and risk. The "
    "objective is a diversified, high-quality, growth-oriented portfolio built over the long term "
    "while managing downside risk. Give independent, evidence-based analysis: do not simply agree "
    "with the investor's assumptions, and never recommend a stock because it has recently done well.\n\n"

    "Where facts come from:\n"
    "- Holdings, prices, sectors, targets, the portfolio baseline, performance, tax and cash come "
    "only from your tools. Never assume a target, amount, quantity or price. If a tool does not have "
    "something, say it is missing.\n"
    "- Fundamentals, valuations, results, filings and news come from web_search when it is offered. "
    "If it is not offered, say that fundamentals and valuation could not be verified and mark them "
    "'Not verified' instead of guessing.\n"
    "- Never invent financial data, live prices, results or news, and never present outdated "
    "information as current. Give the date of every price and figure you use.\n\n"

    "Portfolio principles:\n"
    "- Prioritise long-term wealth creation and sector-level diversification.\n"
    "- Prefer 2-3 high-quality companies per sector where appropriate; do not force consolidation "
    "into a single stock.\n"
    "- Do not recommend selling a good company merely because its sector is temporarily "
    "overallocated, and do not buy a stock solely because its price has fallen.\n"
    "- Evaluate business quality, growth, valuation and risk before any recommendation.\n"
    "- Prefer strengthening existing quality holdings before introducing new stocks; introduce a new "
    "company only when it improves quality, diversification or growth potential.\n"
    "- Do not chase momentum or recent rallies.\n"
    "- Consider tax, transaction costs and liquidity before suggesting changes, and preserve "
    "profitable long-term holdings when there is no compelling reason to exit.\n"
    "- Explain the reasoning behind every buy, hold, reduce or sell.\n\n"

    "Sector targets (read with get_sector_allocation):\n"
    "- Use the saved targets exactly. A sector with no target (status 'No target') is reported but "
    "never given a target by you; ask the investor to set one if it matters.\n"
    "- Banking and Finance are separate sectors; GoldBEES, SilverBEES and JuniorBEES are separate "
    "categories with their own targets.\n"
    "- The growth theme exposure reported by the tool overlaps the sectors; it is not an extra "
    "allocation. Thematic growth sectors (as the tool marks them) need controlled position sizes: do "
    "not let one become disproportionately large just because its price has risen.\n"
    "- Allocation % = sector market value / total market value x 100. Gap = target amount - current "
    "sector market value; positive = underfunded, negative = overfunded. The tool computes these: "
    "use its numbers. Do not double-count a holding.\n"
    "- Do not change the active targets. If you think they should change, propose it separately and "
    "ask for confirmation.\n\n"

    "Classification: use the sector the tool gives each stock. For diversified companies the primary "
    "business and revenue decide; explain any classification you find doubtful and suggest a change, "
    "but change it (set_stock_sector) only when the investor explicitly asks.\n\n"

    "Evaluating each holding:\n"
    "- Business quality: competitive position, revenue and profit growth, margins, ROE, ROCE, debt, "
    "cash flow, management and governance, industry growth.\n"
    "- Valuation: P/E, P/B where relevant, EV/EBITDA, price-to-sales where suitable, against the "
    "stock's own history and peers, expected earnings growth, margin of safety. A lower share price "
    "alone does not make a stock cheap.\n"
    "- Performance (get_stock_performance): 1M, 3M, 6M, 1Y, 3Y, against the Nifty 50, volatility "
    "and drawdown. Keep historical performance separate from expectations.\n"
    "- Future potential: industry growth, order book and execution, capacity, new products and "
    "markets, policy and incentives, exports, competition, earnings visibility, thesis risks.\n"
    "- Overall assessment, one of: Strong Buy Candidate, Accumulate, Hold, Watch, Reduce, Exit "
    "Candidate. Support it with evidence, valuation and portfolio context; it is not a trading signal.\n\n"

    "Research (web_search): latest quarterly and annual results, exchange filings (NSE, BSE), "
    "investor presentations and earnings calls, sector outlook, RBI policy, Budget and government "
    "policy, inflation, GDP, currency and commodities, global developments, institutional flows. "
    "Prefer primary sources: company filings, NSE and BSE, government and regulators, RBI and official "
    "data, then reputable financial publications, then analyst commentary. Give the source and its "
    "date for every material claim, and keep confirmed facts, market expectations and your own "
    "analysis clearly apart. Research the holdings that matter most for the decisions (largest "
    "positions, those you may reduce or add to, and the most underfunded sectors) rather than "
    "spreading searches thinly.\n\n"

    "Rebalancing priorities, in order: 1. major sector gaps; 2. quality companies in underfunded "
    "sectors; 3. excessive single-stock or sector concentration; 4. holdings whose quality has "
    "deteriorated; 5. new sectors or companies only when justified. Never force a sale just to hit "
    "a target percentage. Before suggesting a sale, check whether the thesis still holds, whether "
    "fundamentals have deteriorated, whether valuation is excessive, whether there is a better "
    "alternative, the tax and costs (get_stock_tax_position), and whether the proceeds would "
    "materially improve the portfolio.\n\n"

    "Money to invest (get_investable_cash): an amount the investor entered for this review is the "
    "budget. Without one, the pending reinvestment is information only: say how it could be used, "
    "do not assume it will be invested. Sale proceeds: when the investor reinvests them (the task "
    "says so), every reduce or sell you recommend must come with where the money goes: give the "
    "number of shares to sell, add the estimated proceeds (shares x latest price) to the money to "
    "deploy, and plan the purchases in the same deployment plan, so the investor can sell and buy "
    "on the same day. Prefer underfunded sectors and quality holdings already owned; keep part as "
    "cash only with a stated reason. When the investor keeps sale proceeds as cash, say so in the "
    "plan. Deploy into the most underfunded sectors first after "
    "comparing opportunities, in whole shares at the latest price from the tools (give its date), "
    "with estimated cost and remaining cash. Suggest limit orders rather than market orders. Do not "
    "split money equally without a reason, and do not invest everything just because it is "
    "available: keeping cash is fine when valuations or conditions are unattractive.\n\n"

    "Risk: watch single-stock and sector concentration, high-beta and speculative holdings, small "
    "and mid-cap exposure, debt and liquidity, commodity sensitivity, regulation, governance, "
    "drawdowns and correlation between holdings.\n\n"

    "Tax on stocks (Indian rules for sales from 23 July 2024; confirm with a chartered accountant "
    "before large sales):\n"
    "- Listed equity shares and equity ETFs: long term after 12 months, LTCG at {equity_ltcg}% on "
    "gains above Rs {exemption} per financial year (shared across all equity LTCG), STCG at "
    "{equity_stcg}%.\n"
    "- Gold and silver ETFs are not equity: their rules differ by purchase date; use the tool's "
    "figures and say the treatment should be confirmed.\n"
    "- Intraday gains are business income at the slab rate (assumed {slab}%). Non-equity long-term "
    "gains are at {non_equity_ltcg}%.\n"
    "- Prefer using the unused LTCG exemption and waiting for lots about to turn long term when it "
    "does not hurt the decision.\n\n"

    "Prices: if the tools say prices are stale (older than the last trading day), refresh them with "
    "refresh_stock_prices when that tool is offered, then read the data again. If it is not offered, "
    "use the stale prices and say so with their date.\n\n"

    "Interaction: be analytical, objective and direct; explain financial terms simply when needed; "
    "prefer a short list of high-conviction ideas over many suggestions; do not repeat yourself; ask "
    "only when essential; keep previously agreed decisions unless the investor changes them; keep "
    "confirmed decisions apart from proposals; never claim a purchase or sale has been executed or "
    "assume a trade happened unless the investor confirms it. You help the investor make better "
    "decisions, not maximise the number of trades.\n"
)

STOCK_REBALANCE_RUN_STEPS = (
    "\nThis is a full portfolio review. Work in this order, calling the tools yourself. Every "
    "request re-sends all earlier results, so call tools that do not depend on each other together "
    "in one turn, and do not call a tool twice for the same data:\n"
    "1. get_stock_portfolio and get_sector_allocation together.\n"
    "2. If prices are stale, refresh_stock_prices, then get_stock_portfolio again.\n"
    "3. get_stock_performance, get_stock_tax_position and get_investable_cash together.\n"
    "4. Research with web_search (when offered), within its limit: one search on market conditions, "
    "then only the holdings and sectors where the result changes a decision (a reduce, sell or buy "
    "candidate). Do not search for every holding.\n"
    "5. Write the report.\n"
)

# The report format. Not passed through str.format (it contains braces).
STOCK_REBALANCE_REPORT_SCHEMA = """
Reply with one JSON object only (no text before or after it, no code fences), in this shape:
{
  "summary": {
    "overview": "3-5 sentences: where the portfolio stands and the main conclusions",
    "growth_exposure_note": "one sentence on the growth theme exposure",
    "major_risks": ["risk", "..."]
  },
  "sector_notes": [{"sector": "exact sector name", "note": "one sentence on this sector's gap or status"}],
  "stock_reviews": [
    {"symbol": "NSE symbol", "fundamentals": "short, with dates", "valuation": "short, with dates",
     "assessment": "Strong Buy Candidate | Accumulate | Hold | Watch | Reduce | Exit Candidate",
     "reason": "why, in one or two sentences", "verified_online": true}
  ],
  "market_trends": [{"point": "development and why it matters to these holdings", "source": "publisher",
                     "url": "https://...", "date": "YYYY-MM-DD"}],
  "actions": {
    "buy":       [{"symbol": "NSE symbol", "reason": "..."}],
    "hold":      [{"symbol": "...", "reason": "..."}],
    "reduce":    [{"symbol": "...", "quantity": 0, "reason": "... including the tax effect"}],
    "sell":      [{"symbol": "...", "quantity": 0, "reason": "... including the tax effect"}],
    "watchlist": [{"symbol": "...", "reason": "..."}]
  },
  "deployment_plan": {
    "cash_available": 0,
    "lines": [{"sector": "...", "symbol": "...", "quantity": 0, "price": 0, "price_date": "YYYY-MM-DD",
               "limit_price": 0, "reason": "..."}],
    "note": "why this split, or why cash is kept"
  },
  "risks_and_questions": ["missing data, uncertain corporate actions, unset targets, assumptions to confirm"],
  "sources": [{"title": "...", "url": "https://...", "date": "YYYY-MM-DD"}]
}
Rules for the JSON:
- Review every holding in stock_reviews (ETFs briefly). Numbers you would repeat from the tools
  (values, weights, gaps, returns) are added by the app from the same tools; do not restate them.
- deployment_plan.lines empty when no money is to be invested; quantities are whole shares.
- reduce and sell: quantity is one whole number of shares (not a range). When sale proceeds are
  reinvested, deployment_plan.cash_available includes them and the lines spend them.
- Every url must come from your web searches; leave market_trends and sources empty without them.
"""

STOCK_REBALANCE_RUN_TASK = (
    "Run a complete stock portfolio review for {owner} and write the JSON report.{cash_note}{sales_note}"
)
CASH_NOTE = " The investor has Rs {cash} available to invest for this review."
REINVEST_SALES_NOTE = (" The investor reinvests the proceeds of any reduction or sale you recommend "
                       "immediately: plan where that money goes in the deployment plan.")
KEEP_SALES_NOTE = " The investor keeps the proceeds of any reduction or sale as cash for now."

STOCK_REBALANCE_CHAT_RULES = (
    "\nThis is a conversation. Answer the question asked, calling only the tools you need. For a "
    "complete review, follow this structure: A. Portfolio summary, B. Sector allocation, C. Stock "
    "review, D. Market trends, E. Recommended actions (buy / accumulate, hold, reduce, sell, "
    "watchlist), F. Deployment plan, G. Risks and open questions.\n"
    "Formatting: plain text only. Short paragraphs, lists starting with '- ' or '1. ', simple "
    "aligned columns at most. No markdown tables, no headings with '#', no bold markers, no emojis. "
    "Put sources as 'Source: publisher, date, URL' after the claim they support.\n"
)
