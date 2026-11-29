"""Fund category and asset class labels, and where a fund's category came from.

The category label (Small Cap, Flexi Cap ...) is what the MF Analysis page,
the advisor summary and the advisor tools show. The asset class (Equity, Debt
...) drives allocation against the risk profile targets.
"""


class AssetClass:
    EQUITY        = "Equity"
    DEBT          = "Debt"
    HYBRID        = "Hybrid"
    GOLD          = "Gold"
    INTERNATIONAL = "International"
    OTHER         = "Other"

    ALL = (EQUITY, DEBT, HYBRID, GOLD, INTERNATIONAL, OTHER)


# Every label utils.fund_classification.classify_fund can return, plus Hybrid
FUND_CATEGORIES = (
    "Large Cap", "Mid Cap", "Small Cap", "Large & Mid Cap", "Flexi Cap", "Multi Cap",
    "ELSS", "Focused", "Value / Contra", "Index", "Sectoral / Thematic",
    "International", "Gold", "Debt", "Hybrid", "Other",
)

UNKNOWN_CATEGORY = "Other"

# Categories that are their own asset class; every other category is equity
ASSET_CLASS_BY_CATEGORY = {
    "International": AssetClass.INTERNATIONAL,
    "Gold":          AssetClass.GOLD,
    "Debt":          AssetClass.DEBT,
    "Hybrid":        AssetClass.HYBRID,
    "Other":         AssetClass.OTHER,
}

# Asset class from the AMFI category text, first match wins
ASSET_CLASS_KEYWORDS = (
    ("equity scheme",     AssetClass.EQUITY),
    ("debt scheme",       AssetClass.DEBT),
    ("hybrid scheme",     AssetClass.HYBRID),
    ("gold etf",          AssetClass.GOLD),
    ("gold fund",         AssetClass.GOLD),
    ("fof overseas",      AssetClass.INTERNATIONAL),
    ("overseas fund",     AssetClass.INTERNATIONAL),
)


class CategorySource:
    """Where a fund's category came from, strongest first."""
    USER     = "set by you"
    AMFI     = "AMFI category"
    METADATA = "fund metadata"
    NAME     = "guessed from the fund name"
