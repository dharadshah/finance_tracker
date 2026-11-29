"""
Builds the plain-text portfolio context the advisor chat sends to the LLM.

Pure formatting: takes the outputs of PortfolioAnalyzer and TaxLotCalculator
plus the investor profile, and returns one text block. No database or LLM calls.
"""

from collections import defaultdict
from dataclasses import dataclass

from finance_tracker.constants.advisor_chat import (
    CONTEXT_HOLDINGS_LIMIT,
    CONTEXT_OVERLAPS_LIMIT,
    CONTEXT_REALISED_LIMIT,
    SUSPECT_NAV_RATIO,
    AdvisorMessages,
)
from finance_tracker.constants.tax_rules import ASSUMED_SLAB_RATE, TaxClass
from finance_tracker.services.portfolio_analyzer import PortfolioAnalysis
from finance_tracker.services.tax_lot_calculator import (
    GainBuckets,
    HoldingTaxPosition,
    PortfolioTaxSummary,
    TaxEstimate,
)


@dataclass
class InvestorProfile:
    owner:              str
    age:                int | None
    risk_tolerance:     str | None
    investment_horizon: int | None
    notes:              str | None


def rs(value: float) -> str:
    """Indian-style rupee amount without decimals, e.g. Rs 12,34,567."""
    negative = value < 0
    digits = f"{abs(round(value)):d}"
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    return f"{'-' if negative else ''}Rs {digits}"


def suspect_nav_warnings(analysis: PortfolioAnalysis) -> list[str]:
    """Holdings whose NAV looks matched to the wrong scheme."""
    return [
        AdvisorMessages.SUSPECT_NAV.format(
            scheme=h.scheme_name, nav=h.current_nav, ratio=SUSPECT_NAV_RATIO, cost=h.avg_nav,
        )
        for h in analysis.holdings
        if h.avg_nav > 0 and h.current_nav / h.avg_nav > SUSPECT_NAV_RATIO
    ]


class AdvisorContextBuilder:

    def build(
        self,
        analysis: PortfolioAnalysis,
        tax: PortfolioTaxSummary,
        profile: InvestorProfile | None,
    ) -> str:
        sections = [
            self._profile_section(analysis, profile),
            self._summary_section(analysis),
            self._allocation_section(analysis),
            self._holdings_section(analysis, tax),
            self._tax_section(tax),
            self._realised_section(tax),
            self._diversification_section(analysis),
            self._caveats_section(analysis, tax),
        ]
        return "\n\n".join(s for s in sections if s)

    # ------------------------------------------------------------------

    @staticmethod
    def _profile_section(a: PortfolioAnalysis, p: InvestorProfile | None) -> str:
        lines = ["INVESTOR PROFILE", f"Owner: {a.owner}", f"Date today: {a.analysis_date:%d %b %Y}"]
        if p:
            lines += [
                f"Age: {p.age if p.age is not None else 'not set'}",
                f"Risk tolerance: {p.risk_tolerance or 'not set'}",
                f"Investment horizon: {f'{p.investment_horizon} years' if p.investment_horizon else 'not set'}",
            ]
            if p.notes:
                lines.append(f"Notes: {p.notes}")
        else:
            lines.append("No risk profile saved.")
        return "\n".join(lines)

    @staticmethod
    def _summary_section(a: PortfolioAnalysis) -> str:
        pct = (a.total_pnl / a.total_invested * 100) if a.total_invested else 0
        return "\n".join([
            "PORTFOLIO SUMMARY",
            f"Current value: {rs(a.total_value)}",
            f"Invested (cost of units still held): {rs(a.total_invested)}",
            f"Unrealised gain: {rs(a.total_pnl)} ({pct:.1f}%)",
            f"Number of holdings: {len(a.holdings)}",
        ])

    @staticmethod
    def _allocation_section(a: PortfolioAnalysis) -> str:
        alloc = a.asset_allocation
        if not alloc:
            return "ASSET ALLOCATION\nNot available."
        lines = ["ASSET ALLOCATION (current vs target, gap positive = overweight)"]
        for ac in sorted(set(alloc.current) | set(alloc.target)):
            cur, tgt = alloc.current.get(ac, 0.0), alloc.target.get(ac, 0.0)
            gap_value = (cur - tgt) / 100 * a.total_value
            lines.append(
                f"- {ac}: current {cur:.1f}% | target {tgt:.1f}% | "
                f"gap {cur - tgt:+.1f}% ({rs(gap_value)})"
            )
        return "\n".join(lines)

    @staticmethod
    def _holdings_section(a: PortfolioAnalysis, tax: PortfolioTaxSummary) -> str:
        pos_by_key = {(p.folio_number, p.scheme_name): p for p in tax.positions}
        lines = [
            "HOLDINGS (largest first). LT = long-term units now, ST = short-term "
            "units now, Slab = gains taxed at slab rate."
        ]
        for h in sorted(a.holdings, key=lambda x: x.current_value, reverse=True)[:CONTEXT_HOLDINGS_LIMIT]:
            p: HoldingTaxPosition | None = pos_by_key.get((h.folio_number, h.scheme_name))
            line = (
                f"- {h.scheme_name} | portfolio {h.portfolio or 'unknown'} | folio {h.folio_number} | "
                f"category {h.sub_category} | {h.asset_class} | "
                f"value {rs(h.current_value)} ({h.weight_pct:.1f}%) | invested {rs(h.invested)} | "
                f"gain {rs(h.pnl)} ({h.pnl_pct:.1f}%) | units {h.units:,.3f} | NAV {h.current_nav:,.4f}"
            )
            if p:
                line += (
                    f" | tax class {TaxClass.LABELS[p.tax_class]}"
                    f"{' (inferred)' if p.tax_class_assumed else ''}"
                    f" | LT {p.lt_units:,.3f} units, gain {rs(p.lt_gain)}"
                    f" | ST {p.st_units:,.3f} units, gain {rs(p.st_gain)}"
                )
                if p.slab_units > 0:
                    line += f" | Slab {p.slab_units:,.3f} units, gain {rs(p.slab_gain)}"
                if p.next_long_term_date:
                    line += (
                        f" | next {p.next_long_term_units:,.3f} units turn long term on "
                        f"{p.next_long_term_date:%d %b %Y}"
                    )
                if p.grandfathered_units > 0:
                    line += (f" | {p.grandfathered_units:,.3f} units bought before Feb 2018, "
                             + ("grandfathered cost applied" if p.grandfathering_applied
                                else "grandfathered cost NOT applied, gain overstated"))
            if abs(h.current_nav - h.avg_nav) < 1e-9:
                line += " | NAV not refreshed, value shown at cost"
            elif h.avg_nav > 0 and h.current_nav / h.avg_nav > SUSPECT_NAV_RATIO:
                line += " | NAV LOOKS WRONG, gain not reliable"
            lines.append(line)
        hidden = len(a.holdings) - CONTEXT_HOLDINGS_LIMIT
        if hidden > 0:
            lines.append(f"- ... {hidden} smaller holdings not listed")
        return "\n".join(lines)

    @staticmethod
    def _buckets(label: str, b: GainBuckets) -> list[str]:
        return [
            label,
            f"- Equity LTCG: {rs(b.equity_ltcg)}",
            f"- Equity STCG: {rs(b.equity_stcg)}",
            f"- Non-equity LTCG: {rs(b.non_equity_ltcg)}",
            f"- Slab-rate gains: {rs(b.slab)}",
        ]

    @staticmethod
    def _tax_lines(label: str, t: TaxEstimate) -> list[str]:
        return [
            label,
            f"- Equity LTCG tax: {rs(t.equity_ltcg_tax)} (exemption used {rs(t.exemption_used)})",
            f"- Equity STCG tax: {rs(t.equity_stcg_tax)}",
            f"- Non-equity LTCG tax: {rs(t.non_equity_ltcg_tax)}",
            f"- Slab tax at assumed {ASSUMED_SLAB_RATE * 100:.0f}%: {rs(t.slab_tax)}",
            f"- Total: {rs(t.total)}",
        ]

    def _tax_section(self, tax: PortfolioTaxSummary) -> str:
        lines = [
            f"TAX POSITION, {tax.financial_year} (from {tax.financial_year_start:%d %b %Y}, "
            "FIFO lots, before cess and surcharge)"
        ]
        lines += self._buckets("Gains already realised this financial year:", tax.realised)
        lines += self._tax_lines("Estimated tax on gains already realised:", tax.realised_tax)
        lines.append(f"Equity LTCG exemption remaining this financial year: {rs(tax.exemption_remaining)}")
        lines += self._buckets("Unrealised gains if everything were sold today:", tax.unrealised)
        lines += self._tax_lines(
            "Estimated extra tax if everything were sold today (after remaining exemption):",
            tax.tax_if_all_sold,
        )
        return "\n".join(lines)

    @staticmethod
    def _realised_section(tax: PortfolioTaxSummary) -> str:
        if not tax.realised_this_fy:
            return f"SALES IN {tax.financial_year}\nNone recorded."
        grouped: dict[tuple, dict] = defaultdict(
            lambda: {"units": 0.0, "proceeds": 0.0, "gain": 0.0, "grandfathered": False}
        )
        for r in tax.realised_this_fy:
            g = grouped[(r.sell_date, r.scheme_name, r.gain_type)]
            g["units"] += r.units
            g["proceeds"] += r.proceeds
            g["gain"] += r.gain
            g["grandfathered"] = g["grandfathered"] or (r.grandfathered and not r.grandfathering_applied)
        lines = [f"SALES IN {tax.financial_year}"]
        for (sell_date, scheme, gain_type), g in sorted(grouped.items())[:CONTEXT_REALISED_LIMIT]:
            lines.append(
                f"- {sell_date:%d %b %Y} | {scheme} | {g['units']:,.3f} units | "
                f"proceeds {rs(g['proceeds'])} | {gain_type} gain {rs(g['gain'])}"
                + (" | includes pre-Feb 2018 units, gain overstated" if g["grandfathered"] else "")
            )
        hidden = len(grouped) - CONTEXT_REALISED_LIMIT
        if hidden > 0:
            lines.append(f"- ... {hidden} more sale lines not listed")
        return "\n".join(lines)

    @staticmethod
    def _diversification_section(a: PortfolioAnalysis) -> str:
        lines = ["DIVERSIFICATION"]
        lines.append("Category weights:")
        for s in a.sector_concentration:
            flag = " (above threshold)" if s.is_excessive else ""
            lines.append(f"- {s.sub_category}: {s.weight_pct:.1f}% across {s.fund_count} funds{flag}")
        if a.overlaps:
            lines.append("Overlapping pairs (same category or same AMC and category):")
            for o in a.overlaps[:CONTEXT_OVERLAPS_LIMIT]:
                lines.append(f"- {o.fund_a} and {o.fund_b}: {o.detail}")
        small = sorted({p.scheme_name for p in a.problem_funds if p.issue == "small_allocation"})
        if small:
            lines.append("Holdings under 2% of the portfolio: " + "; ".join(small))
        return "\n".join(lines)

    @staticmethod
    def _caveats_section(a: PortfolioAnalysis, tax: PortfolioTaxSummary) -> str:
        notes = [
            "Switch transactions in Kuvera are not captured separately, so invested amounts can be slightly off.",
        ]
        if any(p.grandfathering_missing for p in tax.positions):
            notes.append(AdvisorMessages.GRANDFATHERING_MISSING.format(names="; ".join(sorted(
                {p.scheme_name for p in tax.positions if p.grandfathering_missing}))))
        elif any(p.grandfathering_applied for p in tax.positions):
            notes.append(AdvisorMessages.GRANDFATHERING_APPLIED)
        inferred = sorted({p.scheme_name for p in tax.positions if p.tax_class_assumed})
        if inferred:
            notes.append(AdvisorMessages.TAX_CLASS_INFERRED.format(names="; ".join(inferred)))
        notes += suspect_nav_warnings(a) + a.warnings + tax.warnings
        return "DATA CAVEATS\n" + "\n".join(f"- {n}" for n in notes)
