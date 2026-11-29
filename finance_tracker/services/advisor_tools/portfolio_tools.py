"""
Portfolio-wide read-only tools: get_holdings, list_fund_categories and
get_allocation_targets. They read through services/portfolio_holdings.py and
services/allocation_targets.py, so the numbers match the Mutual Funds page,
its Target tab and the MF Analysis page.
"""

from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import (
    GET_CATEGORY_TARGETS_DESCRIPTION,
    GET_CATEGORY_TARGETS_SCHEMA,
    GET_HOLDINGS_DESCRIPTION,
    GET_HOLDINGS_SCHEMA,
    GET_TARGETS_DESCRIPTION,
    GET_TARGETS_SCHEMA,
    LIST_CATEGORIES_DESCRIPTION,
    LIST_CATEGORIES_SCHEMA,
    NAV_PUBLISH_WEEKDAYS,
    NAV_STALE_DAYS,
    NavSource,
    ToolMessages,
    ToolName,
    ToolSummaries,
)
from finance_tracker.constants.allocation import CATEGORY_TARGETS_POINTER
from finance_tracker.constants.category_targets import CategoryTargetMessages
from finance_tracker.constants.fund_categories import FUND_CATEGORIES, AssetClass
from finance_tracker.database import get_session
from finance_tracker.models.user_profile import UserProfile
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, rupees
from finance_tracker.services.allocation_targets import target_allocation
from finance_tracker.services.category_targets import compare_with_targets, load_category_targets
from finance_tracker.services.fund_categories import asset_class_for
from finance_tracker.services.portfolio_holdings import HoldingRow, PortfolioHoldingsReader

SessionFactory = Callable[[], AbstractContextManager[Session]]


def _owner(args: dict) -> str | None:
    return str(args.get("owner") or "").strip() or None


def expected_latest_nav_date(today: date) -> date:
    """The newest NAV that should exist this morning: the previous publishing weekday."""
    d = today - timedelta(days=1)
    while d.weekday() not in NAV_PUBLISH_WEEKDAYS:
        d -= timedelta(days=1)
    return d


def _pct(part: float, whole: float) -> float:
    return round(part / whole * 100, 2) if whole else 0.0


class _PortfolioTool(AdvisorTool):

    def __init__(self, session_factory: SessionFactory = get_session, today: Callable[[], date] = date.today):
        self._session_factory = session_factory
        self._today = today

    def _holdings(self, session: Session, owner: str | None, portfolio: str | None = None) -> list[HoldingRow]:
        rows = PortfolioHoldingsReader(session, self._today()).load(owner)
        if portfolio:
            p = portfolio.lower()
            rows = [r for r in rows if p in r.portfolio.lower() or p in r.platform.lower()]
        if not rows:
            scope = "".join(f" for {x}" for x in (owner, portfolio) if x)
            raise ToolError(ToolMessages.NO_HOLDINGS.format(scope=scope))
        return rows


class GetHoldingsTool(_PortfolioTool):
    name = ToolName.GET_HOLDINGS
    description = GET_HOLDINGS_DESCRIPTION
    input_schema = GET_HOLDINGS_SCHEMA

    def run(self, args: dict) -> dict:
        owner, portfolio = _owner(args), str(args.get("portfolio") or "").strip() or None
        with self._session_factory() as session:
            rows = self._holdings(session, owner, portfolio)
            checked = PortfolioHoldingsReader(session, self._today()).portfolios_checked(owner)
        total = sum(r.current_value for r in rows)
        invested = sum(r.invested for r in rows)
        holdings = []
        for r in rows:
            d = r.as_dict()
            d["weight_pct"] = _pct(r.current_value, total)
            holdings.append(d)
        return {
            "as_of": self._today().isoformat(),
            "owner": owner or "all owners",
            "holdings_count": len(rows),
            "total_current_value": round(total, 2),
            "total_invested": round(invested, 2),
            "total_gain": round(total - invested, 2),
            "total_gain_pct": _pct(total - invested, invested),
            "nav_status": self._nav_status(rows),
            "holdings": holdings,
            "portfolios_checked": checked,
        }

    def summarize(self, data: dict) -> str:
        return ToolSummaries.HOLDINGS.format(count=data["holdings_count"], value=rupees(data["total_current_value"]),
                                             nav_date=data["nav_status"]["latest_amfi_nav_date"] or "unknown")

    def _nav_status(self, rows: list[HoldingRow]) -> dict:
        today = self._today()
        dated = [r for r in rows if r.nav_date]
        amfi = [r.nav_date for r in rows if r.nav_source == NavSource.AMFI and r.nav_date]
        expected = expected_latest_nav_date(today)
        return {
            "latest_amfi_nav_date": max(amfi).isoformat() if amfi else None,
            "expected_latest_nav_date": expected.isoformat(),
            "navs_current": bool(amfi) and max(amfi) >= expected,
            "funds_with_nav_older_than_days": NAV_STALE_DAYS,
            "funds_with_old_nav": sorted(r.scheme_name for r in dated
                                         if (today - r.nav_date).days > NAV_STALE_DAYS),
            "funds_valued_at_cost": sorted(r.scheme_name for r in rows if r.at_cost),
            "funds_not_on_amfi_nav": sorted(r.scheme_name for r in rows if r.nav_source != NavSource.AMFI),
        }


class ListFundCategoriesTool(_PortfolioTool):
    name = ToolName.LIST_CATEGORIES
    description = LIST_CATEGORIES_DESCRIPTION
    input_schema = LIST_CATEGORIES_SCHEMA

    def run(self, args: dict) -> dict:
        owner = _owner(args)
        with self._session_factory() as session:
            rows = self._holdings(session, owner)
        total = sum(r.current_value for r in rows)
        groups: dict[str, list[HoldingRow]] = defaultdict(list)
        for r in rows:
            groups[r.category].append(r)
        held = sorted(groups.items(), key=lambda kv: sum(r.current_value for r in kv[1]), reverse=True)
        return {
            "owner": owner or "all owners",
            "total_current_value": round(total, 2),
            "categories_held": [
                {
                    "category": cat,
                    "asset_class": items[0].asset_class,
                    "funds": len(items),
                    "current_value": round(sum(r.current_value for r in items), 2),
                    "weight_pct": _pct(sum(r.current_value for r in items), total),
                    "fund_names": [f"{r.scheme_name} ({r.portfolio}, folio {r.folio})" for r in items],
                }
                for cat, items in held
            ],
            "all_categories": [{"category": c, "asset_class": asset_class_for(c, None)}
                               for c in FUND_CATEGORIES],
            "how_categories_are_set": "Your own choice first, then the AMFI category, then fund "
                                      "metadata, then a guess from the fund name.",
        }

    def summarize(self, data: dict) -> str:
        top = data["categories_held"][0]
        return ToolSummaries.CATEGORIES.format(count=len(data["categories_held"]), top=top["category"],
                                               pct=top["weight_pct"])


class GetAllocationTargetsTool(_PortfolioTool):
    name = ToolName.GET_TARGETS
    description = GET_TARGETS_DESCRIPTION
    input_schema = GET_TARGETS_SCHEMA

    def run(self, args: dict) -> dict:
        owner = _owner(args)
        if not owner:
            raise ToolError(ToolMessages.NO_PROFILE.format(owner="this owner"))
        with self._session_factory() as session:
            profile = session.execute(select(UserProfile).where(UserProfile.owner == owner)).scalar()
            if profile is None:
                raise ToolError(ToolMessages.NO_PROFILE.format(owner=owner))
            target = target_allocation(profile)
            rows = self._holdings(session, owner)
            profile_info = {"age": profile.age, "risk_tolerance": profile.risk_tolerance,
                            "investment_horizon_years": profile.investment_horizon, "notes": profile.notes}
        total = sum(r.current_value for r in rows)
        current: dict[str, float] = defaultdict(float)
        for r in rows:
            current[r.asset_class] += r.current_value
        classes = [c for c in AssetClass.ALL if c in target.targets or c in current]
        return {
            "owner": owner,
            "targets_source": target.source,
            "risk_profile": profile_info,
            "total_current_value": round(total, 2),
            "asset_classes": [
                {
                    "asset_class": c,
                    "target_pct": target.targets.get(c, 0.0),
                    "current_pct": _pct(current.get(c, 0.0), total),
                    "current_value": round(current.get(c, 0.0), 2),
                    "gap_pct": round(_pct(current.get(c, 0.0), total) - target.targets.get(c, 0.0), 2),
                    "gap_value": round(current.get(c, 0.0) - target.targets.get(c, 0.0) / 100 * total, 2),
                }
                for c in classes
            ],
            "note": CATEGORY_TARGETS_POINTER,
        }

    def summarize(self, data: dict) -> str:
        rows = ", ".join(ToolSummaries.TARGET_ROW.format(name=r["asset_class"], target=r["target_pct"],
                                                         current=r["current_pct"])
                         for r in data["asset_classes"] if r["target_pct"] or r["current_pct"])
        return ToolSummaries.TARGETS.format(rows=rows, source=data["targets_source"])


class GetCategoryTargetsTool(_PortfolioTool):
    name = ToolName.GET_CATEGORY_TARGETS
    description = GET_CATEGORY_TARGETS_DESCRIPTION
    input_schema = GET_CATEGORY_TARGETS_SCHEMA

    def run(self, args: dict) -> dict:
        owner = _owner(args)
        if not owner:
            raise ToolError(CategoryTargetMessages.NONE_SET.format(owner="this owner"))
        with self._session_factory() as session:
            targets = load_category_targets(session, owner)
            rows = self._holdings(session, owner)
        result = compare_with_targets(owner, rows, targets).as_dict()
        if not targets:
            result["note"] = CategoryTargetMessages.NONE_SET.format(owner=owner)
        return result

    def summarize(self, data: dict) -> str:
        if not data["targets_set"]:
            return ToolSummaries.NO_CATEGORY_TARGETS
        return ", ".join(ToolSummaries.TARGET_ROW.format(name=b["bucket"], target=b["target_pct"],
                                                         current=b["current_pct"]) for b in data["buckets"])
