"""
Constants for the Stock and Mutual Fund analysis pages (ported from
Dhara_portfolio.py) and the market data they need.
"""

import re

# ------------------------------------------------------------------
# Market data sources
# ------------------------------------------------------------------

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
MFAPI_LIST_URL = "https://api.mfapi.in/mf"
MFAPI_SCHEME_URL = "https://api.mfapi.in/mf/{code}"

HTTP_TIMEOUT_SECONDS = 25
MFAPI_LIST_TIMEOUT_SECONDS = 60
FETCH_WORKERS = 8
HISTORY_YEARS = 6                 # price / NAV history kept for charts and period changes
BENCHMARK_LEAD_DAYS = 30          # benchmark history starts this long before the first cash flow
STALE_PRICE_DAYS = 7              # a price older than this is shown as stale
MFAPI_LIST_CACHE_HOURS = 24


class SeriesKind:
    STOCK = "stock"
    FUND = "fund"
    INDEX = "index"


class SeriesPrefix:
    STOCK = "STOCK:"
    FUND = "MF:"
    INDEX = "INDEX:"


class Benchmark:
    TOTAL = "total"
    PRICE = "price"
    ALL = (TOTAL, PRICE)

    # NIFTYBEES (a Nifty 50 ETF, dividend-adjusted close) stands in for the
    # total-return index, which Yahoo does not carry.
    SOURCES = {
        TOTAL: {"key": "INDEX:NIFTY_TR", "ticker": "NIFTYBEES.NS", "adjusted": True,
                "label": "Nifty 50 total return (NIFTYBEES)"},
        PRICE: {"key": "INDEX:NIFTY_PRICE", "ticker": "^NSEI", "adjusted": False,
                "label": "Nifty 50 price only"},
    }


# Tradebook symbol -> Yahoo ticker, when SYMBOL.NS / SYMBOL.BO doesn't work
TICKER_OVERRIDES: dict[str, str] = {}

# Kuvera scheme name -> AMFI scheme code, when the automatic match is wrong or fails.
# Codes taken from the fund house's scheme page (Direct Plan, Growth option).
SCHEME_CODE_OVERRIDES: dict[str, int] = {
    "Motilal Oswal Nasdaq 100 FoF Growth Direct Plan": 145552,
    "Motilal Oswal Midcap Growth Direct Plan": 127042,
}


class MatchStatus:
    VERIFIED = "verified"
    OVERRIDE = "override"
    UNVERIFIED = "unverified"
    NO_CANDIDATE = "no candidate"
    FAILED = "failed"


# Scheme matching (same rules as the script)
MATCH_MIN_SCORE = 0.45
MATCH_CANDIDATES = 6
MATCH_NAV_TOLERANCE = 0.005       # candidate NAV must be within 0.5% of a NAV you transacted at
# Units are often allotted at a later day's NAV (overseas fund of funds, late-day orders),
# so the transacted NAV is compared with AMFI NAVs this many days either side of the date.
MATCH_NAV_WINDOW_DAYS = 5
# Short forms in Kuvera names, expanded before names are compared
MATCH_NAME_EXPANSIONS = (("fof", "fund of fund"),)
MATCH_STOP_WORDS = {
    "fund", "plan", "option", "the", "scheme", "of", "growth", "direct",
    "regular", "and", "gr", "dir", "reg", "g", "d", "r",
}
MATCH_PAYOUT_PATTERN = re.compile(r"idcw|dividend|bonus|payout|reinvest|segregated", re.I)

# ------------------------------------------------------------------
# Analysis
# ------------------------------------------------------------------

PERIODS = {
    "1 Day": 1, "1 Week": 7, "1 Month": 30, "3 Months": 91, "6 Months": 182,
    "YTD": "ytd", "FY to date": "fytd", "1 Year": 365, "3 Years": 1095,
}
CHANGE_LOOKBACK_MONTHS = 37        # history read for period changes (3 years plus a month)

LONG_TERM_MONTHS_EQUITY = 12

# Exchange-traded funds in the tradebook that are not taxed as equity
NON_EQUITY_ETF = re.compile(
    r"GOLD|SILVER|LIQUID|GILT|BOND|BBETF|NASDAQ|MON100|MAFANG|HNGSNG|N100|SETFGOLD|MOM100", re.I)

# Fund categories taxed as equity; names matching NON_EQUITY_FUND are not
NON_EQUITY_FUND = re.compile(
    r"debt|liquid|bond|gilt|\bmip\b|income|saving|money market|overnight|"
    r"fund of fund|\bfof\b|gold|silver|international|global|nasdaq|\bus\b|"
    r"world|overseas|credit|duration|banking & psu|corporate|arbitrage", re.I)

CATEGORY_ORDER = [
    "Large Cap", "Large & Mid Cap", "Flexi Cap", "Multi Cap", "Focused", "ELSS",
    "Value / Contra", "Mid Cap", "Small Cap", "Sectoral / Thematic", "Index",
    "International", "Gold", "Debt", "Other",
]
HIGH_VOLATILITY_CATEGORIES = ("Mid Cap", "Small Cap", "Sectoral / Thematic")

FUND_HOUSES = [
    "Aditya Birla Sun Life", "Axis", "Bandhan", "Bank of India", "Baroda BNP Paribas",
    "Canara Robeco", "DSP", "Edelweiss", "Franklin India", "Franklin", "HDFC", "HSBC",
    "ICICI Prudential", "Invesco India", "ITI", "JM", "Kotak", "LIC", "Mahindra Manulife",
    "Mirae Asset", "Motilal Oswal", "Navi", "Nippon India", "Parag Parikh", "PGIM India",
    "Quant", "Quantum", "SBI", "Sundaram", "Tata", "Taurus", "Union", "UTI", "WhiteOak Capital",
    "360 ONE", "Groww", "Zerodha", "Samco", "Shriram", "Helios", "Old Bridge", "NJ",
]
DIRECT_STOCKS_HOUSE = "Direct stocks"

# Capital gains (listed equity shares and equity funds, sections 111A / 112A)
RATE_CHANGE_DATE = (2024, 7, 23)

# Buybacks: up to 30 Sep 2024 the company paid the buyback tax and the shareholder's
# gain is exempt; from 1 Oct 2024 the proceeds are a deemed dividend (slab rate)
# and the cost of the shares is a capital loss (short or long term by holding period).
BUYBACK_DIVIDEND_FROM = (2024, 10, 1)


class SaleTerm:
    LONG = "Long term"
    SHORT = "Short term"
    UNKNOWN = "cost unknown"
    BUYBACK_EXEMPT = "Buyback (tax paid by the company, gain exempt)"
    BUYBACK_DIVIDEND = "Buyback (proceeds taxed as dividend, cost is a capital loss)"

# Observations
OBS_CONCENTRATION_PCT = 8.0
OBS_CONCENTRATION_TOP = 5
OBS_DOWN_1Y_PCT = -10.0
OBS_DOWN_LIST_MAX = 8
OBS_OVERLAP_MIN_FUNDS = 3
OBS_HIGH_VOL_SHARE = 0.5
OBS_TINY_POSITION = 5000.0
OBS_TINY_MIN_COUNT = 5
OBS_TRAIL_MIN_YEARS = 2.0
OBS_TRAIL_GAP_PTS = -5.0
OBS_TRAIL_LIST_MAX = 8
CATEGORY_BEHIND_GAP = -0.05
LOTS_TURNING_LT_LIMIT = 3000
SPLIT_MATCH_DAYS = 7


class AnalysisMessages:
    NO_HOLDINGS          = "No open {asset} holdings found."
    NO_MARKET_DATA       = ("No market data cached yet. Click Refresh market data to fetch prices, "
                            "NAV history and the Nifty 50 (takes a minute).")
    STALE_PRICES         = "{count} holding(s) use a price older than {days} days: {names}."
    NO_BENCHMARK         = "Nifty 50 history is missing, so Nifty comparisons are blank. Refresh market data."
    UNMATCHED_SALES      = ("{count} sale(s) worth {proceeds} have no matching buy in the data "
                            "(cost unknown); they are left out of realized gains.")
    YAHOO_SPLIT          = ("Yahoo reports a split or bonus for {symbol} on {ex_date} (x{ratio:g}) that is "
                            "not recorded as a corporate action, while you held it. Quantities for {symbol} "
                            "may be understated: add it with POST /api/stocks/corporate-actions.")
    FUND_UNVERIFIED      = ("{scheme}: no AMFI scheme matched by NAV ({status}), valued at the last "
                            "Kuvera NAV instead.")
    ACTION_APPLIED       = "{date}: {action} {source} -> {target} (holding {qty:g} shares before)"
    BAD_ASSET            = "asset must be 'stocks' or 'mutual-funds'."
    NAME_NOT_HELD        = "{name} is not an open holding."

    OBS_CONCENTRATION    = "{label} is {pct:.1f}% of {scope}, a sizable single position."
    OBS_DOWN_1Y          = "{label} is down {pct:.1f}% over 1 year (position {value})."
    OBS_DOWN_MORE        = "{count} more holding(s) are down over 10% over 1 year (see Biggest movers, 1 Year)."
    OBS_REGULAR          = ("{count} fund holding(s) worth {value} are in Regular plans. Direct plans of the "
                            "same funds usually cost about 0.5 to 1.5% a year less; weigh exit loads and "
                            "capital gains tax before switching.")
    OBS_OVERLAP          = ("{count} {category} schemes ({value}, {pct:.0f}% of funds), likely overlapping "
                            "portfolios; fewer funds may give the same exposure.")
    OBS_HIGH_VOL         = ("Mid cap, small cap and sectoral funds are {pct:.0f}% of fund value, a "
                            "higher-volatility mix than a large / flexi cap core.")
    OBS_TINY             = ("{count} stock positions are under \u20b95,000 each ({value} in total), small "
                            "enough to be noise; consolidating may make the portfolio easier to track.")
    OBS_TRAIL            = ("{count} holding(s) held 2+ years trail the Nifty 50 by more than 5 pts a year "
                            "({value}): {names}.")
    OBS_XIRR             = ("{scope}: XIRR {xirr:.1f}% vs {bench:.1f}% for the same cash flows in the "
                            "Nifty 50, {gap:.1f} pts {word}.")
    OBS_NOTHING          = "Nothing stands out."
