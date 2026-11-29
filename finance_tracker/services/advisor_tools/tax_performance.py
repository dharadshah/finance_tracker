"""
get_tax_position and get_fund_performance: the tax lots and fund returns the
rebalance agent needs before it suggests sales or switches.

Tax comes from TaxLotCalculator (FIFO lots, the same as the Tax tab), valued
at the shared NAVs. Performance comes from the MF Portfolio Analysis page
(PortfolioAnalysisService), the same numbers that page shows.
"""

from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date

from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_chat import ANALYSIS_CHANGE_PERIODS
from finance_tracker.constants.advisor_tools import (
    GET_FUND_PERFORMANCE_DESCRIPTION,
    GET_FUND_PERFORMANCE_SCHEMA,
    GET_TAX_POSITION_DESCRIPTION,
    GET_TAX_POSITION_SCHEMA,
    TRAILING_GAP_PTS,
    ToolMessages,
    ToolName,
    ToolSummaries,
)
from finance_tracker.constants.portfolio_analysis import Benchmark
from finance_tracker.constants.tax_rules import (
    ASSUMED_SLAB_RATE,
    EQUITY_LTCG_RATE,
    EQUITY_STCG_RATE,
    LTCG_ANNUAL_EXEMPTION,
    NON_EQUITY_LTCG_RATE,
    TaxClass,
)
from finance_tracker.database import get_session
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError, rupees
from finance_tracker.services.portfolio_analytics import AssetType, PortfolioAnalysisService
from finance_tracker.services.portfolio_holdings import PortfolioHoldingsReader
from finance_tracker.services.tax_lot_calculator import GainBuckets, TaxEstimate, TaxLotCalculator

SessionFactory = Callable[[], AbstractContextManager[Session]]
MAX_SALE_LINES = 25


def _owner(args: dict) -> str:
    owner = str(args.get("owner") or "").strip()
    if not owner:
        raise ToolError(ToolMessages.OWNER_REQUIRED)
    return owner


def _r(x, digits: int = 2):
    return round(x, digits) if isinstance(x, (int, float)) else x


def _buckets(b: GainBuckets) -> dict:
    return {"equity_ltcg": _r(b.equity_ltcg), "equity_stcg": _r(b.equity_stcg),
            "non_equity_ltcg": _r(b.non_equity_ltcg), "slab_rate_gains": _r(b.slab)}


def _tax(t: TaxEstimate) -> dict:
    return {"equity_ltcg_tax": _r(t.equity_ltcg_tax), "equity_stcg_tax": _r(t.equity_stcg_tax),
            "non_equity_ltcg_tax": _r(t.non_equity_ltcg_tax), "slab_tax": _r(t.slab_tax),
            "exemption_used": _r(t.exemption_used), "total": _r(t.total)}


class GetTaxPositionTool(AdvisorTool):
    name = ToolName.GET_TAX_POSITION
    description = GET_TAX_POSITION_DESCRIPTION
    input_schema = GET_TAX_POSITION_SCHEMA

    def __init__(self, session_factory: SessionFactory = get_session, today: Callable[[], date] = date.today,
                 calculator: TaxLotCalculator | None = None):
        self._session_factory = session_factory
        self._today = today
        self._calculator = calculator

    def run(self, args: dict) -> dict:
        owner = _owner(args)
        with self._session_factory() as session:
            rows = PortfolioHoldingsReader(session, self._today()).load(owner)
        if not rows:
            raise ToolError(ToolMessages.NO_HOLDINGS.format(scope=f" for {owner}"))
        portfolio_of = {(r.folio, r.scheme_name): r.portfolio for r in rows}
        nav_by_holding = {(r.folio, r.scheme_name): r.latest_nav for r in rows}
        tax = (self._calculator or TaxLotCalculator()).calculate(nav_by_holding, as_of=self._today())

        sales = defaultdict(lambda: {"units": 0.0, "proceeds": 0.0, "gain": 0.0})
        for s in tax.realised_this_fy:
            g = sales[(s.sell_date.isoformat(), s.scheme_name, s.gain_type)]
            g["units"] += s.units
            g["proceeds"] += s.proceeds
            g["gain"] += s.gain
        return {
            "owner": owner,
            "financial_year": tax.financial_year,
            "financial_year_start": tax.financial_year_start.isoformat(),
            "rules": {
                "equity_long_term_after_months": 12,
                "equity_ltcg_rate_pct": EQUITY_LTCG_RATE * 100,
                "equity_stcg_rate_pct": EQUITY_STCG_RATE * 100,
                "equity_ltcg_exemption_per_year": LTCG_ANNUAL_EXEMPTION,
                "non_equity_ltcg_rate_pct": NON_EQUITY_LTCG_RATE * 100,
                "slab_rate_assumed_pct": ASSUMED_SLAB_RATE * 100,
                "note": "Before cess and surcharge. Equity units bought before 1 Feb 2018 use "
                        "grandfathered cost (NAV on 31 Jan 2018 where higher) when that NAV is "
                        "saved; see grandfathering_applied per fund.",
            },
            "realised_this_fy": _buckets(tax.realised),
            "tax_on_realised_this_fy": _tax(tax.realised_tax),
            "equity_ltcg_exemption_remaining": _r(tax.exemption_remaining),
            "unrealised_if_all_sold_today": _buckets(tax.unrealised),
            "tax_if_all_sold_today": _tax(tax.tax_if_all_sold),
            "sales_this_fy": [
                {"date": d, "scheme_name": n, "gain_type": t, **{k: _r(v) for k, v in g.items()}}
                for (d, n, t), g in sorted(sales.items())[:MAX_SALE_LINES]
            ],
            "positions": [
                {
                    "scheme_name": p.scheme_name,
                    "portfolio": portfolio_of.get((p.folio_number, p.scheme_name)),
                    "folio": p.folio_number,
                    "tax_class": TaxClass.LABELS.get(p.tax_class, p.tax_class),
                    "tax_class_inferred": p.tax_class_assumed,
                    "units": _r(p.units, 4),
                    "cost": _r(p.cost),
                    "current_value": _r(p.current_value),
                    "long_term_units": _r(p.lt_units, 4),
                    "long_term_gain": _r(p.lt_gain),
                    "short_term_units": _r(p.st_units, 4),
                    "short_term_gain": _r(p.st_gain),
                    "slab_rate_units": _r(p.slab_units, 4),
                    "slab_rate_gain": _r(p.slab_gain),
                    "next_long_term_date": p.next_long_term_date.isoformat() if p.next_long_term_date else None,
                    "next_long_term_units": _r(p.next_long_term_units, 4),
                    "grandfathered_units": _r(p.grandfathered_units, 4),
                    "grandfathering_applied": p.grandfathering_applied,
                    "grandfathering_missing": p.grandfathering_missing,
                }
                for p in sorted(tax.positions, key=lambda p: p.current_value, reverse=True)
            ],
            "warnings": tax.warnings,
        }

    def summarize(self, data: dict) -> str:
        return ToolSummaries.TAX.format(fy=data["financial_year"],
                                        exemption=rupees(data["equity_ltcg_exemption_remaining"]),
                                        tax=rupees(data["tax_if_all_sold_today"]["total"]))


class GetFundPerformanceTool(AdvisorTool):
    name = ToolName.GET_FUND_PERFORMANCE
    description = GET_FUND_PERFORMANCE_DESCRIPTION
    input_schema = GET_FUND_PERFORMANCE_SCHEMA

    def __init__(self, analysis: PortfolioAnalysisService | None = None):
        self._analysis = analysis

    def run(self, args: dict) -> dict:
        owner = _owner(args)
        try:
            page = (self._analysis or PortfolioAnalysisService()).analyze(AssetType.FUNDS, owner, Benchmark.TOTAL)
        except Exception as exc:
            raise ToolError(ToolMessages.NO_PERFORMANCE.format(owner=owner, error=exc)) from exc
        if not page.get("holdings"):
            raise ToolError(ToolMessages.NO_HOLDINGS.format(scope=f" for {owner}"))
        s = page["summary"]
        return {
            "owner": owner,
            "as_of": page["as_of"],
            "benchmark": page["benchmark"]["label"],
            "benchmark_data_to": page["benchmark"]["last_date"],
            "portfolio": {
                "xirr_pct": _r(s.get("xirr")),
                "nifty50_same_cash_flows_pct": _r(s.get("bench_xirr")),
                "current_value": _r(s.get("value")),
                "invested": _r(s.get("invested")),
            },
            "how_to_read": "annualized_return_pct is on the units still held; nifty50_same_dates_pct "
                           "is what the Nifty 50 returned on the same purchase dates and amounts; "
                           "gap_pts = fund minus Nifty, per year. Returns exclude exit loads.",
            "funds": [
                {
                    "scheme_name": h["name"],
                    "category": h["category"],
                    "fund_house": h["house"],
                    "current_value": _r(h["value"]),
                    "weight_pct": _r(h["weight_pct"]),
                    "years_held": _r(h["years_held"]),
                    "annualized_return_pct": _r(h["annualized"]),
                    "nifty50_same_dates_pct": _r(h["bench"]),
                    "gap_pts": _r(h["annualized"] - h["bench"])
                    if h["annualized"] is not None and h["bench"] is not None else None,
                    "moves_pct": {p: _r(h["changes"].get(p)) for p in ANALYSIS_CHANGE_PERIODS
                                  if h["changes"].get(p) is not None},
                    "nav_stale": h["stale"],
                }
                for h in page["holdings"]
            ],
            "categories_vs_nifty": [
                {"category": c["category"], "funds": c["funds"], "funds_behind_nifty": c["behind"],
                 "weight_pct": _r(c["value_pct"]), "weighted_gap_pts": _r(c["weighted_gap"])}
                for c in page.get("category_gaps", [])
            ],
            "observations": page.get("observations", []),
        }

    def summarize(self, data: dict) -> str:
        behind = [f for f in data["funds"] if f["gap_pts"] is not None and f["gap_pts"] < -TRAILING_GAP_PTS]
        return ToolSummaries.PERFORMANCE.format(count=len(data["funds"]), behind=len(behind), gap=TRAILING_GAP_PTS)
