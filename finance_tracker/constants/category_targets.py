"""Category targets inside Indian equity (per owner).

Targets are shares of the Indian equity part of the portfolio, in five buckets,
and add up to 100. Current shares look through mixed-size funds: a Multi Cap
fund counts a third each toward large, mid and small caps (SEBI requires at
least 25% in each), a Large & Mid Cap fund half each toward large and mid.
International, gold, debt, hybrid and other funds are outside these buckets.
"""


class EquityBucket:
    LARGE    = "Large Cap"
    MID      = "Mid Cap"
    SMALL    = "Small Cap"
    FLEXI    = "Flexi Cap, ELSS, Focused"
    SECTORAL = "Sectoral / Thematic"

    ALL = (SMALL, MID, LARGE, FLEXI, SECTORAL)


_THIRD = 1 / 3

# Fund category -> share of its value counted in each bucket
CATEGORY_BUCKET_SPLIT = {
    "Large Cap":           {EquityBucket.LARGE: 1.0},
    "Index":               {EquityBucket.LARGE: 1.0},
    "Mid Cap":             {EquityBucket.MID: 1.0},
    "Small Cap":           {EquityBucket.SMALL: 1.0},
    "Multi Cap":           {EquityBucket.LARGE: _THIRD, EquityBucket.MID: _THIRD, EquityBucket.SMALL: _THIRD},
    "Large & Mid Cap":     {EquityBucket.LARGE: 0.5, EquityBucket.MID: 0.5},
    "Flexi Cap":           {EquityBucket.FLEXI: 1.0},
    "Focused":             {EquityBucket.FLEXI: 1.0},
    "ELSS":                {EquityBucket.FLEXI: 1.0},
    "Value / Contra":      {EquityBucket.FLEXI: 1.0},
    "Sectoral / Thematic": {EquityBucket.SECTORAL: 1.0},
}

SPLIT_EXPLANATION = (
    "Shares of the Indian equity part of the portfolio. Multi Cap funds count a third each "
    "toward Large, Mid and Small Cap; Large & Mid Cap funds half each toward Large and Mid Cap; "
    "Index funds count as Large Cap; Value / Contra as Flexi. International, gold, debt and "
    "hybrid funds are outside these buckets."
)

TARGET_SUM = 100.0
TARGET_SUM_TOLERANCE = 0.5

# Targets agreed for Dhara (aggressive, growth focus); loaded by
# scripts/seed_category_targets.py
SEED_CATEGORY_TARGETS = {
    "Dhara": {
        EquityBucket.SMALL:    25.0,
        EquityBucket.MID:      25.0,
        EquityBucket.LARGE:    15.0,
        EquityBucket.FLEXI:    15.0,
        EquityBucket.SECTORAL: 20.0,
    },
}


class CategoryTargetMessages:
    UNKNOWN_BUCKET = "Unknown bucket '{bucket}'. Use: {options}."
    BAD_PCT        = "Target for {bucket} must be between 0 and 100 (got {value})."
    BAD_SUM        = "Category targets must add up to 100% (they add up to {total:.1f}%)."
    NONE_SET       = "No category targets saved for {owner}."
