"""
Category targets inside Indian equity: load and save them, and compare them
with the current portfolio. Used by the profile API, the Target tab and the
get_category_targets advisor tool.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.category_targets import (
    CATEGORY_BUCKET_SPLIT,
    SEED_CATEGORY_TARGETS,
    SPLIT_EXPLANATION,
    TARGET_SUM,
    TARGET_SUM_TOLERANCE,
    CategoryTargetMessages,
    EquityBucket,
)
from finance_tracker.models.category_target import CategoryTarget
from finance_tracker.services.portfolio_holdings import HoldingRow


class CategoryTargetError(ValueError):
    """Targets that cannot be saved; the message says why."""


def load_category_targets(session: Session, owner: str) -> dict[str, float]:
    rows = session.execute(select(CategoryTarget).where(CategoryTarget.owner == owner)).scalars()
    return {r.bucket: float(r.target_pct) for r in rows}


def save_category_targets(session: Session, owner: str, targets: dict[str, float]) -> dict[str, float]:
    """Replace the owner's targets. Every bucket must be given; they must add up to 100."""
    clean: dict[str, float] = {}
    for bucket, value in targets.items():
        if bucket not in EquityBucket.ALL:
            raise CategoryTargetError(CategoryTargetMessages.UNKNOWN_BUCKET.format(
                bucket=bucket, options=", ".join(EquityBucket.ALL)))
        pct = float(value)
        if not 0 <= pct <= 100:
            raise CategoryTargetError(CategoryTargetMessages.BAD_PCT.format(bucket=bucket, value=value))
        clean[bucket] = pct
    for bucket in EquityBucket.ALL:
        clean.setdefault(bucket, 0.0)
    total = sum(clean.values())
    if abs(total - TARGET_SUM) > TARGET_SUM_TOLERANCE:
        raise CategoryTargetError(CategoryTargetMessages.BAD_SUM.format(total=total))

    existing = {r.bucket: r for r in session.execute(
        select(CategoryTarget).where(CategoryTarget.owner == owner)).scalars()}
    now = datetime.now()
    for bucket, pct in clean.items():
        row = existing.get(bucket) or CategoryTarget(owner=owner, bucket=bucket)
        row.target_pct, row.updated_at = Decimal(str(round(pct, 2))), now
        session.add(row)
    return clean


def seed_category_targets(session: Session, replace: bool = False) -> dict[str, dict[str, float] | None]:
    """Save SEED_CATEGORY_TARGETS for owners who have none (or for all with replace).
    Returns owner -> saved targets, or None when skipped. Runs at app startup."""
    out: dict[str, dict[str, float] | None] = {}
    for owner, targets in SEED_CATEGORY_TARGETS.items():
        if load_category_targets(session, owner) and not replace:
            out[owner] = None
            continue
        out[owner] = save_category_targets(session, owner, targets)
    return out


@dataclass
class BucketPosition:
    bucket:        str
    target_pct:    float | None
    current_pct:   float
    current_value: float
    gap_pct:       float | None        # positive = overweight
    gap_value:     float | None        # rupees above (+) or below (-) target
    funds:         list[str] = field(default_factory=list)


@dataclass
class CategoryAllocation:
    owner:             str
    targets_set:       bool
    indian_equity_value: float
    portfolio_value:   float
    buckets:           list[BucketPosition]
    outside_buckets:   dict[str, float]      # category -> value (international, gold, debt ...)
    explanation:       str = SPLIT_EXPLANATION

    def as_dict(self) -> dict:
        return {
            "owner": self.owner,
            "targets_set": self.targets_set,
            "indian_equity_value": round(self.indian_equity_value, 2),
            "portfolio_value": round(self.portfolio_value, 2),
            "indian_equity_pct_of_portfolio": round(self.indian_equity_value / self.portfolio_value * 100, 2)
            if self.portfolio_value else 0.0,
            "buckets": [
                {
                    "bucket": b.bucket,
                    "target_pct": b.target_pct,
                    "current_pct": round(b.current_pct, 2),
                    "current_value": round(b.current_value, 2),
                    "gap_pct": None if b.gap_pct is None else round(b.gap_pct, 2),
                    "gap_value": None if b.gap_value is None else round(b.gap_value, 2),
                    "funds": b.funds,
                }
                for b in self.buckets
            ],
            "outside_buckets": {k: round(v, 2) for k, v in self.outside_buckets.items()},
            "explanation": self.explanation,
        }


def compare_with_targets(owner: str, holdings: list[HoldingRow], targets: dict[str, float]) -> CategoryAllocation:
    values: dict[str, float] = defaultdict(float)
    funds: dict[str, list[str]] = defaultdict(list)
    outside: dict[str, float] = defaultdict(float)
    for h in holdings:
        split = CATEGORY_BUCKET_SPLIT.get(h.category)
        if not split:
            outside[h.category] += h.current_value
            continue
        for bucket, share in split.items():
            values[bucket] += h.current_value * share
            label = h.scheme_name if share == 1 else f"{h.scheme_name} ({share:.0%})"
            funds[bucket].append(label)

    equity = sum(values.values())
    buckets = []
    for bucket in EquityBucket.ALL:
        current_pct = values[bucket] / equity * 100 if equity else 0.0
        target = targets.get(bucket) if targets else None
        buckets.append(BucketPosition(
            bucket=bucket,
            target_pct=target,
            current_pct=current_pct,
            current_value=values[bucket],
            gap_pct=None if target is None else current_pct - target,
            gap_value=None if target is None else values[bucket] - target / 100 * equity,
            funds=funds[bucket],
        ))
    return CategoryAllocation(
        owner=owner,
        targets_set=bool(targets),
        indian_equity_value=equity,
        portfolio_value=sum(h.current_value for h in holdings),
        buckets=buckets,
        outside_buckets=dict(outside),
    )
