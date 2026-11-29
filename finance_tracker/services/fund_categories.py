"""
One place that decides a fund's category (Small Cap, Flexi Cap ...) and asset
class (Equity, Debt ...). The MF Analysis page, the advisor summary and the
advisor tools all use it, so they always agree.

Order, strongest first:
1. A category the user set (fund_category_overrides).
2. International, when the fund name shows it invests abroad (US Equity,
   Nasdaq, Global ...), even if AMFI files it as Sectoral/Thematic.
3. The AMFI category of the matched scheme (market_series, filled by the
   market data refresh).
4. The category in fund_metadata (older MFAPI enrichment, filled for some funds).
5. A guess from the fund name.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.fund_categories import (
    ASSET_CLASS_BY_CATEGORY,
    ASSET_CLASS_KEYWORDS,
    INTERNATIONAL_NAME_MARKERS,
    UNKNOWN_CATEGORY,
    AssetClass,
    CategorySource,
)
from finance_tracker.constants.portfolio_analysis import SeriesKind
from finance_tracker.models.fund_category_override import FundCategoryOverride
from finance_tracker.models.fund_metadata import FundMetadata
from finance_tracker.models.market_data import MarketSeries
from finance_tracker.utils.fund_classification import classify_fund


@dataclass
class FundCategory:
    sub_category: str
    asset_class:  str
    source:       str
    amfi_category: str | None = None     # raw AMFI text, when known


def asset_class_for(sub_category: str, amfi_category: str | None) -> str:
    if sub_category in ASSET_CLASS_BY_CATEGORY and sub_category != UNKNOWN_CATEGORY:
        return ASSET_CLASS_BY_CATEGORY[sub_category]
    if amfi_category:
        text = amfi_category.lower()
        for keyword, asset_class in ASSET_CLASS_KEYWORDS:
            if keyword in text:
                return asset_class
    return AssetClass.OTHER if sub_category == UNKNOWN_CATEGORY else AssetClass.EQUITY


class FundCategoryResolver:
    """Loads the three sources once; resolve() is then a dictionary lookup."""

    def __init__(self, session: Session):
        self._overrides = {o.scheme_name.lower().strip(): o
                           for o in session.execute(select(FundCategoryOverride)).scalars()}
        self._amfi = {s.name.lower().strip(): s.category
                      for s in session.execute(
                          select(MarketSeries).where(MarketSeries.kind == SeriesKind.FUND)).scalars()
                      if s.category}
        self._meta = {m.kuvera_scheme_name.lower().strip(): m
                      for m in session.execute(select(FundMetadata)).scalars()}

    def resolve(self, scheme_name: str) -> FundCategory:
        key = scheme_name.lower().strip()
        override = self._overrides.get(key)
        if override:
            return FundCategory(override.sub_category, override.asset_class, CategorySource.USER,
                                self._amfi.get(key))
        amfi = self._amfi.get(key)
        if any(marker in key for marker in INTERNATIONAL_NAME_MARKERS):
            return FundCategory(AssetClass.INTERNATIONAL, AssetClass.INTERNATIONAL, CategorySource.ABROAD, amfi)
        if amfi:
            label = classify_fund(amfi, scheme_name)
            return FundCategory(label, asset_class_for(label, amfi), CategorySource.AMFI, amfi)
        meta = self._meta.get(key)
        if meta and meta.scheme_category:
            label = classify_fund(meta.scheme_category, scheme_name)
            return FundCategory(label, asset_class_for(label, meta.scheme_category),
                                CategorySource.METADATA, meta.scheme_category)
        label = classify_fund(None, scheme_name)
        return FundCategory(label, asset_class_for(label, None), CategorySource.NAME)


def set_fund_category(session: Session, scheme_name: str, sub_category: str, asset_class: str) -> None:
    """Save the user's category for a fund (insert or update)."""
    row = session.execute(
        select(FundCategoryOverride).where(FundCategoryOverride.scheme_name == scheme_name)
    ).scalar()
    if row is None:
        row = FundCategoryOverride(scheme_name=scheme_name)
        session.add(row)
    row.sub_category, row.asset_class, row.updated_at = sub_category, asset_class, datetime.now()


def clear_fund_category(session: Session, scheme_name: str) -> bool:
    """Remove the user's category so the automatic one applies again."""
    row = session.execute(
        select(FundCategoryOverride).where(FundCategoryOverride.scheme_name == scheme_name)
    ).scalar()
    if row is None:
        return False
    session.delete(row)
    return True
