"""Stock sector allocation: the planned sectors, their targets and which sector each
holding counts toward.

Targets are shares of the INVESTED amount (quantity x average buy price) of the
stock portfolio and add up to 100. A sector you set for a stock on the Sector
Allocation tab wins over DEFAULT_SYMBOL_SECTORS; a stock in neither is Unassigned.
"""


class StockSector:
    BANKING        = "Banking"
    FINANCE        = "Finance"
    FMCG           = "FMCG"
    PHARMA         = "Pharma / Healthcare"
    ENERGY         = "Energy"
    METALS         = "Metals & Mining"
    INFRA          = "Infrastructure / Capital Goods"
    SOLAR          = "Solar & BESS Manufacturing"
    AUTO           = "Auto"
    CONSUMER       = "Consumer / Other"
    IT             = "IT / Technology"
    SEMICONDUCTORS = "Semiconductors"
    GOLDBEES       = "GoldBEES"
    SILVERBEES     = "SilverBEES"
    JUNIORBEES     = "JuniorBEES"

    ALL = (BANKING, FINANCE, FMCG, PHARMA, ENERGY, METALS, INFRA, SOLAR, AUTO, CONSUMER,
           IT, SEMICONDUCTORS, GOLDBEES, SILVERBEES, JUNIORBEES)


UNASSIGNED = "Unassigned"

TARGET_SUM = 100.0
TARGET_SUM_TOLERANCE = 0.5

# Planned allocation agreed for Dhara; saved at startup when no targets exist
SEED_SECTOR_TARGETS = {
    "Dhara": {
        StockSector.BANKING: 5, StockSector.FINANCE: 5,
        StockSector.FMCG: 10,
        StockSector.PHARMA: 10,
        StockSector.ENERGY: 5, StockSector.METALS: 5, StockSector.INFRA: 5, StockSector.SOLAR: 10,
        StockSector.AUTO: 5, StockSector.CONSUMER: 5,
        StockSector.IT: 5, StockSector.SEMICONDUCTORS: 10,
        StockSector.GOLDBEES: 5, StockSector.SILVERBEES: 5,
        StockSector.JUNIORBEES: 10,
    },
}

# Starting sector for each holding (NSE / BSE symbol). Change any on the page.
DEFAULT_SYMBOL_SECTORS = {
    # Banking
    "HDFCBANK": StockSector.BANKING, "SBIN": StockSector.BANKING, "INDIANB": StockSector.BANKING,
    "BANKBARODA": StockSector.BANKING, "ICICIBANK": StockSector.BANKING, "AXISBANK": StockSector.BANKING,
    "KOTAKBANK": StockSector.BANKING,
    # Finance (NBFCs, insurance, holding companies)
    "BAJFINANCE": StockSector.FINANCE, "BAJAJFINSV": StockSector.FINANCE, "BAJAJHLDNG": StockSector.FINANCE,
    "SBILIFE": StockSector.FINANCE, "MUTHOOTFIN": StockSector.FINANCE, "HDFCLIFE": StockSector.FINANCE,
    # FMCG
    "ITC": StockSector.FMCG, "TATACONSUM": StockSector.FMCG, "BAJAJCON": StockSector.FMCG,
    "MARICO": StockSector.FMCG, "HERITGFOOD": StockSector.FMCG, "HINDUNILVR": StockSector.FMCG,
    "NESTLEIND": StockSector.FMCG,
    # Pharma / Healthcare
    "SUNPHARMA": StockSector.PHARMA, "FORTIS": StockSector.PHARMA, "KIMS": StockSector.PHARMA,
    "DRAGARWQ": StockSector.PHARMA, "AGARWALEYE": StockSector.PHARMA,
    # Energy (oil and gas, coal, power)
    "RELIANCE": StockSector.ENERGY, "COALINDIA": StockSector.ENERGY, "POWERGRID": StockSector.ENERGY,
    "VEDPOWER": StockSector.ENERGY, "VOGL": StockSector.ENERGY,
    "NTPC": StockSector.ENERGY, "ONGC": StockSector.ENERGY,
    # Metals & Mining
    "VEDL": StockSector.METALS, "VAML": StockSector.METALS, "VISL": StockSector.METALS, "NMDC": StockSector.METALS, "HINDZINC": StockSector.METALS,
    "GOODLUCK": StockSector.METALS, "TATASTEEL": StockSector.METALS, "HINDALCO": StockSector.METALS,
    # Infrastructure / Capital Goods (incl. defence, ports, logistics, real estate, cement)
    "LT": StockSector.INFRA, "HGINFRA": StockSector.INFRA, "CONCOR": StockSector.INFRA,
    "ADANIPORTS": StockSector.INFRA, "BEL": StockSector.INFRA, "MAZDOCK": StockSector.INFRA,
    "KIRLPNU": StockSector.INFRA, "SOBHA": StockSector.INFRA, "GRASIM": StockSector.INFRA,
    # Solar & BESS Manufacturing
    "WAAREEENER": StockSector.SOLAR, "PREMIERENE": StockSector.SOLAR,
    # Auto
    "TMPV": StockSector.AUTO, "TMCV": StockSector.AUTO, "M&M": StockSector.AUTO,
    "HEROMOTOCO": StockSector.AUTO, "BAJAJ-AUTO": StockSector.AUTO, "MARUTI": StockSector.AUTO,
    # Consumer / Other (durables, textiles, media, chemicals)
    "HAVELLS": StockSector.CONSUMER, "VTL": StockSector.CONSUMER, "SIYSIL": StockSector.CONSUMER,
    "SUNTV": StockSector.CONSUMER, "SUDARSCHEM": StockSector.CONSUMER, "NIFTYBEES": StockSector.CONSUMER,
    # IT / Technology
    "TCS": StockSector.IT, "PERSISTENT": StockSector.IT, "LTIM": StockSector.IT, "LTM": StockSector.IT, "ECLERX": StockSector.IT,
    "INFY": StockSector.IT, "WIPRO": StockSector.IT, "HCLTECH": StockSector.IT,
    # ETFs
    "GOLDBEES": StockSector.GOLDBEES, "SILVERBEES": StockSector.SILVERBEES, "JUNIORBEES": StockSector.JUNIORBEES,
}


# Thematic growth sectors: reported together as the growth theme exposure (it overlaps the
# sector allocation, it is not an extra allocation) and kept to controlled position sizes
GROWTH_THEME_SECTORS = (StockSector.SOLAR, StockSector.SEMICONDUCTORS)


class SectorSource:
    USER    = "set by you"
    DEFAULT = "suggested"
    NONE    = "not assigned"


class SectorMessages:
    UNKNOWN_SECTOR = "Unknown sector '{sector}'. Use one of: {options}."
    BAD_PCT        = "Target for {sector} must be between 0 and 100 (got {value})."
    BAD_SUM        = "Sector targets must add up to 100% (they add up to {total:.1f}%)."
    NO_HOLDINGS    = "No stock holdings found for {owner}."
