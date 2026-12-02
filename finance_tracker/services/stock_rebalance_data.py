"""
Data behind the stock rebalance agent's tools, and the figures the app adds to its
report. Everything is read from the tracker: the Stock Analysis numbers (FIFO
holdings, prices, period changes, capital gains), the saved sector targets and
baseline, and the Stock Reinvestment Tracker.

One StockRebalanceData object serves one agent run or chat answer. The analysis is
computed once and reused by every tool; refresh_prices() clears it so the next tool
reads the new prices.
"""

import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.portfolio_analysis import Benchmark
from finance_tracker.constants.stock_rebalance import (
    LOTS_TURNING_LONG_TERM_DAYS,
    PENDING_CASH_MONTHS_LISTED,
    PERFORMANCE_ACTIONS_DAYS,
    PERFORMANCE_LOOKBACK_DAYS,
    PERFORMANCE_PERIODS,
    SECTOR_ON_TARGET_PTS,
    VOLATILITY_TRADING_DAYS,
    SectorStatus,
    StockRebalanceMessages,
    StockToolMessages,
)
from finance_tracker.constants.stock_sectors import GROWTH_THEME_SECTORS, UNASSIGNED, StockSector
from finance_tracker.database import get_session
from finance_tracker.models.stock_plan_setting import StockPlanSetting
from finance_tracker.services.advisor_tools.base import ToolError
from finance_tracker.services.advisor_tools.portfolio_tools import expected_latest_nav_date
from finance_tracker.services.market_data_service import MarketDataRepository, MarketDataService, stock_key
from finance_tracker.services.portfolio_analytics import AssetType, PortfolioAnalysisService
from finance_tracker.services.return_math import PriceSeries, period_changes
from finance_tracker.services.stock_reinvestment import stock_reinvestment_summary
from finance_tracker.services.stock_sectors import SectorResolver, load_sector_targets, set_stock_sector

SessionFactory = Callable[[], AbstractContextManager[Session]]


class BaselineError(ValueError):
    """A baseline that cannot be saved."""


# -- baseline setting ---------------------------------------------------------------------

def load_baseline(session: Session, owner: str) -> float | None:
    row = session.execute(select(StockPlanSetting).where(StockPlanSetting.owner == owner)).scalar()
    return float(row.baseline_amount) if row and row.baseline_amount is not None else None


def save_baseline(session: Session, owner: str, amount: float | None) -> float | None:
    if amount is not None and (not math.isfinite(amount) or amount <= 0):
        raise BaselineError(StockRebalanceMessages.BAD_BASELINE)
    row = session.execute(select(StockPlanSetting).where(StockPlanSetting.owner == owner)).scalar()
    if row is None:
        row = StockPlanSetting(owner=owner)
        session.add(row)
    row.baseline_amount = None if amount is None else Decimal(str(round(amount, 2)))
    row.updated_at = datetime.now()
    return amount


def pending_reinvestment(session: Session, owner: str) -> tuple[float, list[dict]]:
    """Net amount received but not reinvested (the tracker's total), and the monthly rows."""
    rows = stock_reinvestment_summary(session, owner)
    return round(sum(r["net"] for r in rows), 2), rows


# -- the data -------------------------------------------------------------------------------

def _r(value, digits: int = 2):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return round(float(value), digits)


class StockRebalanceData:

    def __init__(self, owner: str, entered_cash: float | None = None,
                 analysis_service: PortfolioAnalysisService | None = None,
                 session_factory: SessionFactory = get_session,
                 refresher: Callable[[], object] | None = None,
                 today: Callable[[], date] = date.today):
        self.owner = owner
        self.entered_cash = entered_cash
        self._analysis_service = analysis_service or PortfolioAnalysisService()
        self._sessions = session_factory
        self._refresher = refresher or (lambda: MarketDataService().refresh(stocks_only=True))
        self._today = today
        self._analysis: dict | None = None

    # -- shared ------------------------------------------------------------------

    def analysis(self) -> dict:
        if self._analysis is None:
            self._analysis = self._analysis_service.analyze(AssetType.STOCKS, self.owner, Benchmark.TOTAL)
        return self._analysis

    def holdings(self) -> list[dict]:
        holdings = self.analysis()["holdings"]
        if not holdings:
            raise ToolError(StockToolMessages.NO_HOLDINGS.format(owner=self.owner))
        return holdings

    def _pick(self, symbols: list[str] | None) -> list[dict]:
        holdings = self.holdings()
        if not symbols:
            return holdings
        wanted = {str(s).strip().upper() for s in symbols if str(s).strip()}
        found = [h for h in holdings if h["name"].upper() in wanted]
        missing = wanted - {h["name"].upper() for h in found}
        if missing:
            raise ToolError(StockToolMessages.UNKNOWN_SYMBOLS.format(
                symbols=", ".join(sorted(missing)), held=", ".join(h["name"] for h in holdings)))
        return found

    def _sectors_of(self, names: list[str]) -> dict[str, tuple[str, str]]:
        with self._sessions() as session:
            resolver = SectorResolver(session)
            return {n: resolver.resolve(n) for n in names}

    def _stale(self, price_date) -> bool:
        if not price_date:
            return True
        day = price_date if isinstance(price_date, date) else date.fromisoformat(str(price_date)[:10])
        return day < expected_latest_nav_date(self._today())

    # -- tools ---------------------------------------------------------------------

    def portfolio(self, symbols: list[str] | None = None) -> dict:
        data = self.analysis()
        holdings = self.holdings()
        total_value = sum(h["value"] for h in holdings)
        picked = self._pick(symbols)
        sectors = self._sectors_of([h["name"] for h in picked])
        rows = []
        for h in picked:
            sector, source = sectors[h["name"]]
            rows.append({
                "symbol": h["name"], "sector": sector, "sector_source": source,
                "is_equity": h.get("equity"),
                "quantity": _r(h["units"], 4), "avg_cost": _r(h["avg_cost"]),
                "price": _r(h["price"]), "price_date": h.get("price_date"),
                "price_source": h.get("price_source"), "price_stale": self._stale(h.get("price_date")),
                "invested": _r(h["invested"]), "current_value": _r(h["value"]),
                "unrealised_gain": _r(h["gain"]), "unrealised_gain_pct": _r(h["gain_pct"]),
                "weight_pct": _r(h["value"] / total_value * 100 if total_value else 0),
                "first_buy": h.get("first_buy"), "years_held": _r(h.get("years_held")),
            })
        summary = data["summary"]
        return {
            "owner": self.owner,
            "as_of": data["as_of"],
            "latest_expected_price_date": expected_latest_nav_date(self._today()).isoformat(),
            "totals": {
                "current_value": _r(summary.get("value")), "invested": _r(summary.get("invested")),
                "unrealised_gain": _r(summary.get("gain")), "unrealised_gain_pct": _r(summary.get("gain_pct")),
                "realised_gain_all_time": _r(summary.get("realized")),
                "xirr_pct": _r(summary.get("xirr")), "nifty50_xirr_same_cash_flows_pct": _r(summary.get("bench_xirr")),
                "holdings": len(holdings),
            },
            "holdings": sorted(rows, key=lambda r: r["current_value"] or 0, reverse=True),
            "stale_price_count": sum(1 for r in rows if r["price_stale"]),
            "observations": data.get("observations", []),
            "data_checks": data.get("data_checks", []),
        }

    def sectors(self) -> dict:
        holdings = self.holdings()
        total_value = sum(h["value"] for h in holdings)
        total_invested = sum(h["invested"] for h in holdings)
        sector_of = self._sectors_of([h["name"] for h in holdings])
        with self._sessions() as session:
            targets = load_sector_targets(session, self.owner)
            baseline = load_baseline(session, self.owner)
        base = baseline or total_value

        groups: dict[str, list[dict]] = {}
        for h in holdings:
            groups.setdefault(sector_of[h["name"]][0], []).append(h)
        order = list(StockSector.ALL) + sorted(s for s in groups if s not in StockSector.ALL)

        def pct(x, whole):
            return round(x / whole * 100, 2) if whole else 0.0

        rows = []
        for sector in order:
            hs = groups.get(sector, [])
            target = targets.get(sector) or None
            if target is None and not hs and sector != UNASSIGNED:
                rows.append(self._sector_row(sector, None, 0.0, 0.0, 0.0, total_value, total_invested, [],
                                             SectorStatus.NO_TARGET))
                continue
            if sector == UNASSIGNED and not hs:
                continue
            value = sum(h["value"] for h in hs)
            invested = sum(h["invested"] for h in hs)
            target_amount = None if target is None else target / 100 * base
            if target is None:
                status = SectorStatus.NO_TARGET
            elif abs(pct(value, total_value) - target) <= SECTOR_ON_TARGET_PTS:
                status = SectorStatus.ON_TARGET
            elif target_amount > value:
                status = SectorStatus.UNDER
            else:
                status = SectorStatus.OVER
            rows.append(self._sector_row(sector, target, target_amount, value, invested, total_value,
                                         total_invested, hs, status))

        growth_value = sum(r["current_value"] for r in rows if r["sector"] in GROWTH_THEME_SECTORS)
        return {
            "owner": self.owner,
            "basis": "Current % and gaps use market value; invested % is shown for reference.",
            "targets_set": bool(targets),
            "targets_total_pct": round(sum(targets.values()), 2),
            "baseline_amount": baseline,
            "baseline_source": "saved baseline" if baseline else "current market value (no baseline saved)",
            "total_current_value": round(total_value, 2),
            "total_invested": round(total_invested, 2),
            "baseline_minus_current_value": None if baseline is None else round(baseline - total_value, 2),
            "on_target_band_pts": SECTOR_ON_TARGET_PTS,
            "sectors": rows,
            "growth_theme": {"sectors": list(GROWTH_THEME_SECTORS), "current_value": round(growth_value, 2),
                             "pct_of_portfolio": pct(growth_value, total_value),
                             "note": "Overlaps the sectors above; not an extra allocation."},
            "sector_options": list(StockSector.ALL),
        }

    @staticmethod
    def _sector_row(sector, target, target_amount, value, invested, total_value, total_invested, hs, status):
        def pct(x, whole):
            return round(x / whole * 100, 2) if whole else 0.0
        current_pct = pct(value, total_value)
        return {
            "sector": sector,
            "target_pct": target,
            "target_amount": None if target is None else round(target_amount, 2),
            "current_value": round(value, 2),
            "current_pct": current_pct,
            "invested": round(invested, 2),
            "invested_pct": pct(invested, total_invested),
            "gap_amount": None if target is None else round(target_amount - value, 2),
            "gap_pct_points": None if target is None else round(target - current_pct, 2),
            "status": status,
            "growth_theme": sector in GROWTH_THEME_SECTORS,
            "stocks": [{"symbol": h["name"], "current_value": round(h["value"], 2)}
                       for h in sorted(hs, key=lambda h: h["value"], reverse=True)],
        }

    def performance(self, symbols: list[str] | None = None) -> dict:
        picked = self._pick(symbols)
        today = self._today()
        bench_key = Benchmark.SOURCES[Benchmark.TOTAL]["key"]
        with self._sessions() as session:
            repo = MarketDataRepository(session)
            bench = PriceSeries(repo.load_history([bench_key]).get(bench_key, []))
            recent = repo.load_history([stock_key(h["name"]) for h in picked],
                                       since=today - timedelta(days=PERFORMANCE_LOOKBACK_DAYS))
        nifty = {k: _r(v) for k, v in period_changes(bench).items() if k in PERFORMANCE_PERIODS} if len(bench) else {}
        since = (today - timedelta(days=PERFORMANCE_ACTIONS_DAYS)).isoformat()
        actions: dict[str, list[dict]] = {}
        for a in self.analysis().get("applied_actions", []):
            if str(a.get("date")) >= since:
                for name in {a.get("from"), a.get("to")}:
                    actions.setdefault(name, []).append({"date": str(a["date"]), "action": a.get("action"),
                                                         "note": a.get("note")})
        rows = []
        for h in picked:
            changes = {k: _r(v) for k, v in (h.get("changes") or {}).items() if k in PERFORMANCE_PERIODS}
            vol, drawdown = _risk(recent.get(stock_key(h["name"])) or [])
            rows.append({
                "symbol": h["name"],
                "change_pct": changes or StockToolMessages.NO_HISTORY,
                "vs_nifty50_pts": {k: _r(v - nifty[k]) for k, v in changes.items()
                                   if v is not None and nifty.get(k) is not None},
                "volatility_1y_pct": vol,
                "max_drawdown_1y_pct": drawdown,
                "annualised_return_since_first_buy_pct": _r(h.get("annualized")),
                "nifty50_same_period_pct": _r(h.get("bench")),
                "years_held": _r(h.get("years_held")),
                "price_date": h.get("price_date"),
                # a split, bonus, merger or demerger in the period distorts the price changes
                "corporate_actions_in_period": actions.get(h["name"], []),
            })
        return {
            "benchmark": Benchmark.SOURCES[Benchmark.TOTAL]["label"],
            "benchmark_last_date": bench.last[0].isoformat() if bench.last else None,
            "nifty50_change_pct": nifty,
            "stocks": rows,
            "note": ("Historical price changes only; dividends are not included. Where a corporate action "
                     "(especially a demerger) falls in a period, that period's price change is not comparable."),
        }

    def tax(self, symbols: list[str] | None = None) -> dict:
        from finance_tracker.services.advisor_chat_service import tax_placeholders
        data = self.analysis()
        picked = self._pick(symbols)
        names = {h["name"] for h in picked}
        horizon = self._today() + timedelta(days=LOTS_TURNING_LONG_TERM_DAYS)
        fy = data.get("current_fy") or {}
        fy_row = next((g for g in data.get("gains_by_fy", []) if g.get("fy") == fy.get("fy")), {})
        return {
            "financial_year": fy.get("fy"),
            "realised_this_fy": {
                "short_term": _r(fy.get("stcg")), "long_term": _r(fy.get("ltcg")),
                "ltcg_exemption": _r(fy_row.get("exemption")),
                "ltcg_exemption_left": _r(fy.get("exemption_left")),
                "taxable_ltcg": _r(fy_row.get("taxable_ltcg")), "estimated_tax": _r(fy_row.get("est_tax")),
            },
            "rates": tax_placeholders(),
            "holdings": [{
                "symbol": h["name"], "is_equity": h.get("equity"),
                "unrealised_short_term": _r(h.get("unreal_st")), "unrealised_long_term": _r(h.get("unreal_lt")),
                "all_lots_long_term": not h.get("under_1yr"),
            } for h in picked],
            "lots_turning_long_term_soon": [
                {"symbol": lot["name"], "quantity": _r(lot["units"], 4), "unrealised_gain": _r(lot["gain"]),
                 "long_term_from": lot["long_term_from"]}
                for lot in data.get("lots_turning_long_term", [])
                if lot["name"] in names and str(lot["long_term_from"]) <= horizon.isoformat()
            ],
            "within_days": LOTS_TURNING_LONG_TERM_DAYS,
        }

    def cash(self) -> dict:
        with self._sessions() as session:
            pending, rows = pending_reinvestment(session, self.owner)
        return {
            "entered_for_this_review": self.entered_cash,
            "pending_reinvestment": pending,
            "pending_cash_to_invest": max(0.0, pending),
            "pending_reinvestment_meaning": ("Dividends, bank interest and stock redemptions received minus "
                                             "stock purchases, all time (Stock Reinvestment Tracker). Positive = "
                                             "received but not yet reinvested; negative = more was invested than "
                                             "received, so nothing is pending."),
            "recent_months": [{"month": r["month_label"], "received": _r(r["redemption"]),
                               "invested": _r(r["investment"]), "net": _r(r["net"])}
                              for r in rows[:PENDING_CASH_MONTHS_LISTED]],
        }

    def refresh_prices(self) -> dict:
        summary = self._refresher()
        self._analysis = None
        return {
            "stocks_updated": getattr(summary, "stocks_updated", 0),
            "stocks_failed": list(getattr(summary, "stocks_failed", []))[:15],
            "errors": list(getattr(summary, "errors", [])),
            "seconds": getattr(summary, "seconds", 0),
        }

    def set_sector(self, symbol: str, sector: str) -> dict:
        sym = str(symbol).strip().upper()
        if sector not in StockSector.ALL:
            raise ToolError(StockToolMessages.UNKNOWN_SECTOR.format(
                sector=sector, options=", ".join(StockSector.ALL)))
        self._pick([sym])
        with self._sessions() as session:
            set_stock_sector(session, sym, sector)
        return {"symbol": sym, "sector": sector, "saved": True}


def _risk(points: list[tuple[date, float]]) -> tuple[float | None, float | None]:
    """Annualised volatility and maximum drawdown in %, from daily closes."""
    closes = [v for _, v in sorted(points) if v and v > 0]
    if len(closes) < 20:
        return None, None
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    vol = math.sqrt(var) * math.sqrt(VOLATILITY_TRADING_DAYS) * 100
    peak, worst = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        worst = min(worst, c / peak - 1)
    return round(vol, 2), round(worst * 100, 2)
