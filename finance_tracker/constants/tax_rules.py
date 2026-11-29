"""
Indian capital gains rules for mutual fund units, as applied to sales from
23 July 2024 onwards (Finance (No. 2) Act 2024 and Finance Act 2025).

These are estimates for planning only. Slab-rate income depends on the
investor's total income, so ASSUMED_SLAB_RATE is an assumption, not a fact.
"""

from datetime import date


class TaxClass:
    """How a fund is taxed, derived from its asset class."""
    EQUITY     = "equity"       # more than 65% in Indian equity (section 112A / 111A)
    DEBT       = "debt"         # more than 65% in debt and money market
    NON_EQUITY = "non_equity"   # gold, international, fund of funds and similar

    LABELS = {
        EQUITY:     "Equity",
        DEBT:       "Debt",
        NON_EQUITY: "Other (gold / international)",
    }


class GainType:
    LTCG = "LTCG"
    STCG = "STCG"
    SLAB = "Slab"


# Asset class from fund_metadata -> tax class. Unknown classes fall back to
# DEFAULT_TAX_CLASS and are flagged as assumed.
TAX_CLASS_BY_ASSET_CLASS = {
    "Equity":        TaxClass.EQUITY,
    "Debt":          TaxClass.DEBT,
    "Gold":          TaxClass.NON_EQUITY,
    "International": TaxClass.NON_EQUITY,
}
DEFAULT_TAX_CLASS = TaxClass.EQUITY

# Used when fund_metadata has no usable asset class. Checked in order, first
# match wins, lower-case substring match on the fund name.
TAX_CLASS_NAME_KEYWORDS = (
    ("nasdaq",          TaxClass.NON_EQUITY),
    ("us equity",       TaxClass.NON_EQUITY),
    ("us bluechip",     TaxClass.NON_EQUITY),
    ("global",          TaxClass.NON_EQUITY),
    ("overseas",        TaxClass.NON_EQUITY),
    ("international",   TaxClass.NON_EQUITY),
    ("fof",             TaxClass.NON_EQUITY),
    ("fund of fund",    TaxClass.NON_EQUITY),
    ("gold",            TaxClass.NON_EQUITY),
    ("silver",          TaxClass.NON_EQUITY),
    ("banking & psu",   TaxClass.DEBT),
    ("banking and psu", TaxClass.DEBT),
    ("liquid",          TaxClass.DEBT),
    ("overnight",       TaxClass.DEBT),
    ("money market",    TaxClass.DEBT),
    ("gilt",            TaxClass.DEBT),
    ("bond",            TaxClass.DEBT),
    ("debt",            TaxClass.DEBT),
    ("duration",        TaxClass.DEBT),
    ("corporate",       TaxClass.DEBT),
    ("credit risk",     TaxClass.DEBT),
)

# Holding period (in months) after which a gain becomes long term
LONG_TERM_MONTHS = {
    TaxClass.EQUITY:     12,
    TaxClass.DEBT:       24,
    TaxClass.NON_EQUITY: 24,
}

EQUITY_LTCG_RATE      = 0.125
EQUITY_STCG_RATE      = 0.20
NON_EQUITY_LTCG_RATE  = 0.125
LTCG_ANNUAL_EXEMPTION = 125000.0   # per financial year, equity LTCG only

# Debt fund units bought on or after this date are taxed at slab rate
# whatever the holding period.
DEBT_SLAB_ONLY_FROM = date(2023, 4, 1)

# Equity units bought before this date get grandfathered cost (section 112A):
# cost = higher of (actual cost, lower of (NAV on 31 Jan 2018, sale value)).
# The 31 Jan 2018 NAV is saved per fund by the market data refresh.
GRANDFATHERING_CUTOFF = date(2018, 2, 1)
GRANDFATHERING_FMV_DATE = date(2018, 1, 31)

ASSUMED_SLAB_RATE = 0.30

FINANCIAL_YEAR_START_MONTH = 4
