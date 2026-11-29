"""Asset allocation targets.

Targets live in the risk profile (user_profiles) per asset class. When the
profile has no explicit targets they are worked out from age and risk
tolerance with the rule below. There are no per-category targets.
"""

DEFAULT_AGE = 35
DEFAULT_RISK = "moderate"

EQUITY_MIN, EQUITY_MAX = 30, 90          # 100 - age, kept in this range
EQUITY_FLOOR = 20                        # after the risk adjustment
RISK_EQUITY_ADJUSTMENT = {"conservative": -15, "moderate": 0, "aggressive": 10}
INTERNATIONAL_SHARE_OF_EQUITY = 0.15     # part of the equity target held abroad
GOLD_SHARE_OF_REST = 0.25                # part of the non-equity target in gold
GOLD_MAX = 10


class TargetSource:
    PROFILE = "set in the risk profile"
    DERIVED = "worked out from age {age} and {risk} risk tolerance (no targets set in the profile)"
    NONE    = "no risk profile saved, so there are no targets"


CATEGORY_TARGETS_POINTER = (
    "These targets are per asset class. Targets by category inside Indian equity "
    "(Small, Mid, Large Cap, Flexi/ELSS/Focused, Sectoral) come from get_category_targets."
)
