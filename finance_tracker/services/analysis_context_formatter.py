"""
Formats the output of PortfolioAnalysisService.analyze() (what the Stock
Analysis and MF Portfolio Analysis pages show) as plain text for the advisor
chats. Pure formatting, no database or LLM calls.
"""

from collections import defaultdict
from datetime import date, timedelta

from finance_tracker.constants.advisor_chat import (
    ANALYSIS_CHANGE_PERIODS,
    ANALYSIS_FY_ROWS,
    ANALYSIS_HOLDINGS_LIMIT,
    ANALYSIS_LOTS_SOON_DAYS,
    ANALYSIS_RECENT_SALES,
)
from finance_tracker.services.advisor_context_builder import InvestorProfile, rs
from finance_tracker.services.portfolio_analytics import AssetType


def _pct(v, sign: bool = True) -> str:
    if v is None:
        return "n/a"
    return f"{v:+.1f}%" if sign else f"{v:.1f}%"


def _money(v) -> str:
    return "n/a" if v is None else rs(v)


class AnalysisContextFormatter:

    def format(self, analysis: dict, profile: InvestorProfile | None = None, compact: bool = False) -> str:
        """compact: for use next to another context that already lists units, cost and
        sales (the MF advisor): holdings show only returns vs the Nifty and moves."""
        is_stocks = analysis["asset"] == AssetType.STOCKS
        page = "STOCK ANALYSIS PAGE" if is_stocks else "MF PORTFOLIO ANALYSIS PAGE"
        sections = [
            self._profile(profile) if profile else "",
            self._summary(page, analysis),
            self._returns_only(analysis) if compact else self._holdings(analysis, is_stocks),
            "" if is_stocks else self._category_gaps(analysis),
            self._gains(analysis),
            "" if compact else self._recent_sales(analysis),
            self._turning_long_term(analysis),
            self._list("OBSERVATIONS (from the page)", analysis["observations"]),
            self._actions(analysis) if is_stocks else "",
            self._list("DATA CHECKS", analysis["data_checks"] or ["None"]),
        ]
        return "\n\n".join(s for s in sections if s)

    # ------------------------------------------------------------------

    @staticmethod
    def _profile(p: InvestorProfile) -> str:
        lines = ["INVESTOR PROFILE", f"Owner: {p.owner}",
                 f"Age: {p.age if p.age is not None else 'not set'}",
                 f"Risk tolerance: {p.risk_tolerance or 'not set'}",
                 f"Investment horizon: {f'{p.investment_horizon} years' if p.investment_horizon else 'not set'}"]
        if p.notes:
            lines.append(f"Notes: {p.notes}")
        return "\n".join(lines)

    @staticmethod
    def _summary(page: str, a: dict) -> str:
        s = a["summary"]
        gap = (s["xirr"] - s["bench_xirr"]) if s["xirr"] is not None and s["bench_xirr"] is not None else None
        return "\n".join([
            f"{page} (as of {a['as_of']}, benchmark: {a['benchmark']['label']}, "
            f"Nifty data to {a['benchmark']['last_date'] or 'n/a'})",
            f"Current value: {_money(s['value'])}",
            f"Invested in open holdings (FIFO cost): {_money(s['invested'])}",
            f"Unrealized gain: {_money(s['gain'])} ({_pct(s['gain_pct'])})",
            f"Realized gain to date: {_money(s['realized'])}",
            f"XIRR on all cash flows: {_pct(s['xirr'], False)}; Nifty 50 for the same cash flows: "
            f"{_pct(s['bench_xirr'], False)}" + (f" (gap {gap:+.1f} pts)" if gap is not None else ""),
        ])

    @staticmethod
    def _holdings(a: dict, is_stocks: bool) -> str:
        unit = "shares" if is_stocks else "units"
        price_word = "price" if is_stocks else "NAV"
        lines = [
            "HOLDINGS (largest first). Annualized = your return on the units still held (XIRR, or simple % "
            "if held under 1 year); Nifty = the same rupees in the Nifty 50 on the same dates."
        ]
        holdings = a["holdings"]
        for h in holdings[:ANALYSIS_HOLDINGS_LIMIT]:
            changes = ", ".join(f"{p} {_pct(h['changes'].get(p))}" for p in ANALYSIS_CHANGE_PERIODS
                                if h["changes"].get(p) is not None)
            gap = (h["annualized"] - h["bench"]) if h["annualized"] is not None and h["bench"] is not None else None
            line = (
                f"- {h['name']} | {h['category']}{'' if h['equity'] else ' (not taxed as equity)'} | "
                f"{h['units']:,.3f} {unit} | avg cost {h['avg_cost']:,.2f} | {price_word} "
                f"{h['price']:,.2f} ({h['price_source']}{', STALE' if h['stale'] else ''}) | "
                f"value {_money(h['value'])} ({_pct(h['weight_pct'], False)}) | "
                f"gain {_money(h['gain'])} ({_pct(h['gain_pct'])}) | held {h['years_held'] or 0:.1f} yrs | "
                f"annualized {_pct(h['annualized'])} vs Nifty {_pct(h['bench'])}"
                + (f" (gap {gap:+.1f} pts)" if gap is not None else "")
                + f" | unrealized ST {_money(h['unreal_st'])}, LT {_money(h['unreal_lt'])}"
            )
            if changes:
                line += f" | moves: {changes}"
            lines.append(line)
        if len(holdings) > ANALYSIS_HOLDINGS_LIMIT:
            rest = holdings[ANALYSIS_HOLDINGS_LIMIT:]
            lines.append(f"- ... {len(rest)} smaller holdings worth {_money(sum(h['value'] or 0 for h in rest))} not listed")
        by_cat = defaultdict(float)
        for h in holdings:
            by_cat[h["category"]] += h["value"] or 0
        total = sum(by_cat.values())
        if total:
            lines.append("Allocation by " + ("type" if is_stocks else "category") + ": " + "; ".join(
                f"{c} {v / total * 100:.1f}%" for c, v in sorted(by_cat.items(), key=lambda x: -x[1])))
        return "\n".join(lines)

    @staticmethod
    def _returns_only(a: dict) -> str:
        lines = ["RETURNS vs NIFTY 50 AND RECENT MOVES per holding (annualized on units still held; "
                 "units, cost and tax lots are in the HOLDINGS section above)"]
        for h in a["holdings"][:ANALYSIS_HOLDINGS_LIMIT]:
            gap = (h["annualized"] - h["bench"]) if h["annualized"] is not None and h["bench"] is not None else None
            moves = ", ".join(f"{p} {_pct(h['changes'].get(p))}" for p in ANALYSIS_CHANGE_PERIODS
                              if h["changes"].get(p) is not None)
            lines.append(f"- {h['name']}: {_pct(h['annualized'])}/yr vs Nifty {_pct(h['bench'])}"
                         + (f" (gap {gap:+.1f})" if gap is not None else "")
                         + f", held {h['years_held'] or 0:.1f} yrs" + (f"; {moves}" if moves else ""))
        return "\n".join(lines)

    @staticmethod
    def _category_gaps(a: dict) -> str:
        rows = [g for g in a["category_gaps"] if g["weighted_gap"] is not None]
        if not rows:
            return ""
        lines = ["FUND CATEGORIES vs NIFTY 50 (rupee-weighted annualized gap, pts/yr)"]
        for g in rows:
            behind = ", ".join(f"{f['label']} ({f['gap']:+.1f})" for f in g["funds_behind"]) or "none"
            lines.append(f"- {g['category']}: {g['funds']} funds, {g['value_pct']:.1f}% of fund value, "
                         f"gap {g['weighted_gap']:+.1f}; behind: {behind}")
        return "\n".join(lines)

    @staticmethod
    def _gains(a: dict) -> str:
        cur = a["current_fy"]
        lines = [
            "CAPITAL GAINS (FIFO; equity only in the tax estimate; before cess and surcharge)",
            f"{cur['fy']} so far: STCG {_money(cur['stcg'])}, LTCG {_money(cur['ltcg'])}, "
            f"tax-free LTCG still available {_money(cur['exemption_left'])} (from this asset type alone; "
            "equity mutual fund and stock LTCG share the same Rs 1.25 L exemption)",
        ]
        for r in a["gains_by_fy"][:ANALYSIS_FY_ROWS]:
            lines.append(f"- {r['fy']}: STCG {_money(r['stcg'])}, LTCG {_money(r['ltcg'])}, "
                         f"non-equity {_money(r['non_equity'])}, taxable LTCG {_money(r['taxable_ltcg'])}, "
                         f"est. tax {_money(r['est_tax'])}")
        return "\n".join(lines)

    @staticmethod
    def _recent_sales(a: dict) -> str:
        fy = a["current_fy"]["fy"]
        sales = [s for s in a["sales"] if s["fy"] == fy][:ANALYSIS_RECENT_SALES]
        if not sales:
            return f"SALES IN {fy}\nNone."
        lines = [f"SALES IN {fy} (latest first)"]
        for s in sales:
            lines.append(f"- {s['sell_date']} {s['name']}: {s['qty']:,.3f} sold, bought {s['buy_date'] or 'unknown'}, "
                         f"gain {_money(s['gain'])} ({s['term']})")
        return "\n".join(lines)

    @staticmethod
    def _turning_long_term(a: dict) -> str:
        limit = date.today() + timedelta(days=ANALYSIS_LOTS_SOON_DAYS)
        grouped: dict[str, dict] = {}
        for lot in a["lots_turning_long_term"]:
            if date.fromisoformat(lot["long_term_from"]) > limit:
                continue
            g = grouped.setdefault(lot["name"], {"units": 0.0, "gain": 0.0, "from": lot["long_term_from"]})
            g["units"] += lot["units"]
            g["gain"] += lot["gain"]
            g["from"] = min(g["from"], lot["long_term_from"])
        if not grouped:
            return f"PROFITABLE LOTS TURNING LONG TERM IN THE NEXT {ANALYSIS_LOTS_SOON_DAYS} DAYS\nNone."
        lines = [f"PROFITABLE LOTS TURNING LONG TERM IN THE NEXT {ANALYSIS_LOTS_SOON_DAYS} DAYS (selling after the "
                 "date moves the gain from 20% STCG to 12.5% LTCG)"]
        for name, g in sorted(grouped.items(), key=lambda x: x[1]["from"]):
            lines.append(f"- {name}: {g['units']:,.3f} units, gain {_money(g['gain'])}, long term from {g['from']}")
        return "\n".join(lines)

    @staticmethod
    def _actions(a: dict) -> str:
        if not a["applied_actions"]:
            return ""
        return "CORPORATE ACTIONS APPLIED\n" + "\n".join(
            f"- {x['date']}: {x['action']} {x['from']} -> {x['to']} ({x['note']})" for x in a["applied_actions"])

    @staticmethod
    def _list(title: str, items: list[str]) -> str:
        return title + "\n" + "\n".join(f"- {i}" for i in items)
