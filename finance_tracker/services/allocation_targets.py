"""
Target allocation per asset class for an owner: explicit targets from the risk
profile, otherwise worked out from age and risk tolerance. Used by the
portfolio analyzer (Target tab, advisor summary) and the get_allocation_targets
advisor tool, so both always agree.
"""

from dataclasses import dataclass

from finance_tracker.constants.allocation import (
    DEFAULT_AGE,
    DEFAULT_RISK,
    EQUITY_FLOOR,
    EQUITY_MAX,
    EQUITY_MIN,
    GOLD_MAX,
    GOLD_SHARE_OF_REST,
    INTERNATIONAL_SHARE_OF_EQUITY,
    RISK_EQUITY_ADJUSTMENT,
    TargetSource,
)
from finance_tracker.constants.fund_categories import AssetClass
from finance_tracker.models.user_profile import UserProfile


@dataclass
class TargetAllocation:
    targets: dict[str, float]      # asset class -> target %
    source:  str                   # TargetSource text


def target_allocation(profile: UserProfile | None) -> TargetAllocation:
    if profile is None:
        return TargetAllocation({}, TargetSource.NONE)
    if profile.target_equity_pct:
        return TargetAllocation({
            AssetClass.EQUITY:        float(profile.target_equity_pct),
            AssetClass.DEBT:          float(profile.target_debt_pct or 0),
            AssetClass.GOLD:          float(profile.target_gold_pct or 0),
            AssetClass.INTERNATIONAL: float(profile.target_international_pct or 0),
            AssetClass.OTHER:         float(profile.target_other_pct or 0),
        }, TargetSource.PROFILE)

    age = profile.age or DEFAULT_AGE
    risk = profile.risk_tolerance or DEFAULT_RISK
    base_equity = max(EQUITY_MIN, min(EQUITY_MAX, 100 - age))
    equity = max(EQUITY_FLOOR, min(EQUITY_MAX, base_equity + RISK_EQUITY_ADJUSTMENT.get(risk, 0)))
    international = round(equity * INTERNATIONAL_SHARE_OF_EQUITY)
    remaining = 100 - equity
    gold = min(GOLD_MAX, round(remaining * GOLD_SHARE_OF_REST))
    return TargetAllocation({
        AssetClass.EQUITY:        equity - international,
        AssetClass.INTERNATIONAL: international,
        AssetClass.DEBT:          remaining - gold,
        AssetClass.GOLD:          gold,
        AssetClass.OTHER:         0,
    }, TargetSource.DERIVED.format(age=age, risk=risk))
