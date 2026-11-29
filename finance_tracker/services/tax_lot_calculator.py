"""
FIFO tax-lot calculator for mutual fund holdings.

Replays every mf_transactions row in date order, per (folio, scheme):
- a buy opens a lot (date, units, cost)
- a sell, or an NJ India outflow, consumes the oldest lots first

From the remaining lots it splits each holding into long-term and short-term
units and gains at today's NAV. From the consumed lots it works out gains
already realised in the current financial year, which decides how much of
the annual LTCG exemption is left.

Like MFImportService._rebuild_holdings, all mf_transactions rows are treated
as belonging to the single Kuvera portfolio.
"""

import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select

from finance_tracker.constants.tax_rules import (
    ASSUMED_SLAB_RATE,
    DEBT_SLAB_ONLY_FROM,
    DEFAULT_TAX_CLASS,
    EQUITY_LTCG_RATE,
    EQUITY_STCG_RATE,
    GRANDFATHERING_CUTOFF,
    LONG_TERM_MONTHS,
    LTCG_ANNUAL_EXEMPTION,
    NON_EQUITY_LTCG_RATE,
    TAX_CLASS_BY_ASSET_CLASS,
    TAX_CLASS_NAME_KEYWORDS,
    GainType,
    TaxClass,
)
from finance_tracker.database import get_session
from finance_tracker.models.fund_metadata import FundMetadata
from finance_tracker.constants.fund_categories import CategorySource
from finance_tracker.services.fund_categories import FundCategoryResolver
from finance_tracker.services.grandfathering import grandfathered_cost, load_grandfathered_navs
from finance_tracker.models.investment import MFTransaction
from finance_tracker.services.mf_import_service import MFImportService
from finance_tracker.utils.dates import add_months, financial_year_label, financial_year_start

logger = logging.getLogger(__name__)

HoldingKey = tuple[str, str]   # (folio_number, scheme_name)

_UNIT_TOLERANCE = 0.001


# ------------------------------------------------------------------
# Output data classes
# ------------------------------------------------------------------

@dataclass
class TaxLot:
    buy_date: date
    units:    float
    cost:     float


@dataclass
class RealisedGain:
    scheme_name:  str
    folio_number: str
    sell_date:    date
    units:        float
    proceeds:     float
    cost:         float
    gain:         float
    gain_type:    str
    tax_class:    str
    grandfathered: bool = False            # units bought before 1 Feb 2018
    grandfathering_applied: bool = False   # cost raised to the 31 Jan 2018 NAV where higher


@dataclass
class HoldingTaxPosition:
    scheme_name:          str
    folio_number:         str
    tax_class:            str
    tax_class_assumed:    bool
    current_nav:          float
    units:                float = 0.0
    cost:                 float = 0.0
    current_value:        float = 0.0
    lt_units:             float = 0.0
    lt_gain:              float = 0.0
    st_units:             float = 0.0
    st_gain:              float = 0.0
    slab_units:           float = 0.0
    slab_gain:            float = 0.0
    grandfathered_units:  float = 0.0
    grandfathering_applied: bool = False   # 31 Jan 2018 NAV known and used for those units
    grandfathering_missing: bool = False   # pre-2018 units but no 31 Jan 2018 NAV saved
    next_long_term_date:  date | None = None
    next_long_term_units: float = 0.0
    lots:                 list[TaxLot] = field(default_factory=list)

    @property
    def total_gain(self) -> float:
        return self.current_value - self.cost


@dataclass
class GainBuckets:
    """Gains grouped the way they are taxed."""
    equity_ltcg:     float = 0.0
    equity_stcg:     float = 0.0
    non_equity_ltcg: float = 0.0
    slab:            float = 0.0


@dataclass
class TaxEstimate:
    equity_ltcg_tax:     float
    equity_stcg_tax:     float
    non_equity_ltcg_tax: float
    slab_tax:            float
    exemption_used:      float

    @property
    def total(self) -> float:
        return (self.equity_ltcg_tax + self.equity_stcg_tax
                + self.non_equity_ltcg_tax + self.slab_tax)


@dataclass
class PortfolioTaxSummary:
    as_of:                 date
    financial_year:        str
    financial_year_start:  date
    positions:             list[HoldingTaxPosition]
    realised_this_fy:      list[RealisedGain]
    realised:              GainBuckets
    realised_tax:          TaxEstimate
    exemption_remaining:   float
    unrealised:            GainBuckets
    tax_if_all_sold:       TaxEstimate
    warnings:              list[str] = field(default_factory=list)


# ------------------------------------------------------------------
# Calculator
# ------------------------------------------------------------------

class TaxLotCalculator:

    def calculate(
        self,
        nav_by_holding: dict[HoldingKey, float],
        as_of: date | None = None,
    ) -> PortfolioTaxSummary:
        """
        nav_by_holding maps (folio, scheme) of each current holding to its
        latest NAV. Only these holdings are reported as positions.
        """
        as_of = as_of or date.today()
        fy_start = financial_year_start(as_of)
        warnings: list[str] = []

        txns, tax_class_by_name, fmv = self._load(warnings)
        lots_by_key, realised = self._replay(txns, tax_class_by_name, fy_start, warnings, fmv)

        positions = [
            self._build_position(key, lots_by_key.get(key, deque()), nav,
                                 tax_class_by_name, as_of, fmv)
            for key, nav in nav_by_holding.items()
        ]

        realised_buckets = self._bucket_realised(realised)
        realised_tax = self._estimate_tax(realised_buckets, LTCG_ANNUAL_EXEMPTION)
        exemption_remaining = max(0.0, LTCG_ANNUAL_EXEMPTION - max(0.0, realised_buckets.equity_ltcg))

        unrealised_buckets = self._bucket_positions(positions)
        tax_if_all_sold = self._estimate_tax(unrealised_buckets, exemption_remaining)

        return PortfolioTaxSummary(
            as_of=as_of,
            financial_year=financial_year_label(as_of),
            financial_year_start=fy_start,
            positions=positions,
            realised_this_fy=realised,
            realised=realised_buckets,
            realised_tax=realised_tax,
            exemption_remaining=exemption_remaining,
            unrealised=unrealised_buckets,
            tax_if_all_sold=tax_if_all_sold,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _load(self, warnings: list[str]) -> tuple[list[dict], dict[str, str], dict[str, float]]:
        """Transactions, tax class by scheme name, and the 31 Jan 2018 NAV by scheme name."""
        with get_session() as session:
            rows = session.execute(
                select(MFTransaction).order_by(MFTransaction.txn_date, MFTransaction.id)
            ).scalars().all()
            txns = [
                {
                    "folio":     r.folio_number,
                    "scheme":    r.scheme_name,
                    "date":      r.txn_date,
                    "units":     abs(float(r.units or 0)),
                    "amount":    abs(float(r.amount or 0)),
                    "nav":       float(r.nav) if r.nav is not None else None,
                    "order":     r.order_type,
                    "direction": r.direction,
                    "nj_stub":   _NJStub(r.folio_number, r.scheme_name),
                }
                for r in rows
            ]
            metas = session.execute(select(FundMetadata)).scalars().all()
            tax_class_by_name = {
                m.kuvera_scheme_name.lower().strip(): TAX_CLASS_BY_ASSET_CLASS[m.asset_class]
                for m in metas
                if m.asset_class in TAX_CLASS_BY_ASSET_CLASS
            }
            # The shared category lookup (your choice, fund name abroad, AMFI category) is
            # more complete than fund_metadata; a name guess there is left to the keywords below.
            categories = FundCategoryResolver(session)
            for name in {t["scheme"] for t in txns}:
                cat = categories.resolve(name)
                tax_class = TAX_CLASS_BY_ASSET_CLASS.get(cat.asset_class)
                if tax_class and cat.source != CategorySource.NAME:
                    tax_class_by_name[name.lower().strip()] = tax_class
            fmv = load_grandfathered_navs(session)
        return txns, tax_class_by_name, fmv

    @staticmethod
    def _lookup_tax_class(scheme: str, table: dict[str, str]) -> tuple[str, bool]:
        """
        Returns (tax_class, inferred). Fund metadata wins; otherwise the class is
        inferred from the fund name, falling back to equity.
        """
        name = scheme.lower().strip()
        if name in table:
            return table[name], False
        for keyword, tax_class in TAX_CLASS_NAME_KEYWORDS:
            if keyword in name:
                return tax_class, True
        return DEFAULT_TAX_CLASS, True

    # ------------------------------------------------------------------
    # FIFO replay
    # ------------------------------------------------------------------

    def _replay(
        self,
        txns: list[dict],
        tax_class_by_name: dict,
        fy_start: date,
        warnings: list[str],
        fmv: dict[str, float] | None = None,
    ) -> tuple[dict[HoldingKey, deque], list[RealisedGain]]:
        lots_by_key: dict[HoldingKey, deque] = {}
        # Keys known from buys, so NJ outflows can be matched like the rebuild does
        known_keys = {
            (t["folio"], t["scheme"]): True for t in txns if t["order"] == "buy"
        }
        realised: list[RealisedGain] = []

        for t in txns:
            if t["order"] == "buy":
                key = (t["folio"], t["scheme"])
                lots_by_key.setdefault(key, deque()).append(
                    TaxLot(buy_date=t["date"], units=t["units"], cost=t["amount"])
                )
                continue

            if t["order"] == "sell":
                key = (t["folio"], t["scheme"])
            elif t["direction"] == "outflow" and t["order"] is None:
                key = MFImportService._match_nj_outflow(t["nj_stub"], known_keys)
                if key is None:
                    warnings.append(
                        f"NJ India outflow on {t['date']} in folio {t['folio']} "
                        "was not matched to a Kuvera scheme and was ignored"
                    )
                    continue
            else:
                continue

            proceeds = t["amount"] or (t["units"] * (t["nav"] or 0))
            consumed = self._consume(lots_by_key.get(key, deque()), t["units"], key, t["date"], warnings)

            if t["date"] < fy_start or not consumed:
                continue

            tax_class, _ = self._lookup_tax_class(key[1], tax_class_by_name)
            fmv_nav = (fmv or {}).get(key[1].lower().strip())
            sold_units = sum(units for _, units, _ in consumed)
            for buy_date, units, cost in consumed:
                share = proceeds * (units / sold_units) if sold_units else 0.0
                pre_2018 = tax_class == TaxClass.EQUITY and buy_date < GRANDFATHERING_CUTOFF
                tax_cost = grandfathered_cost(units, cost, fmv_nav, share) if pre_2018 and fmv_nav else cost
                realised.append(RealisedGain(
                    scheme_name=key[1],
                    folio_number=key[0],
                    sell_date=t["date"],
                    units=units,
                    proceeds=share,
                    cost=tax_cost,
                    gain=share - tax_cost,
                    gain_type=self._gain_type(tax_class, buy_date, t["date"]),
                    tax_class=tax_class,
                    grandfathered=pre_2018,
                    grandfathering_applied=bool(pre_2018 and fmv_nav),
                ))

        return lots_by_key, realised

    @staticmethod
    def _consume(
        lots: deque, units: float, key: HoldingKey, on: date, warnings: list[str]
    ) -> list[tuple[date, float, float]]:
        """Remove `units` from the oldest lots. Returns (buy_date, units, cost) taken."""
        taken = []
        remaining = units
        while remaining > _UNIT_TOLERANCE and lots:
            lot = lots[0]
            use = min(lot.units, remaining)
            cost = lot.cost * (use / lot.units) if lot.units else 0.0
            taken.append((lot.buy_date, use, cost))
            lot.units -= use
            lot.cost -= cost
            remaining -= use
            if lot.units <= _UNIT_TOLERANCE:
                lots.popleft()
        if remaining > _UNIT_TOLERANCE:
            warnings.append(
                f"Sale on {on} of {key[1]} (folio {key[0]}) is {remaining:.3f} units "
                "more than the recorded buys"
            )
        return taken

    # ------------------------------------------------------------------
    # Classification
    # ------------------------------------------------------------------

    @staticmethod
    def _gain_type(tax_class: str, buy_date: date, sell_date: date) -> str:
        if tax_class == TaxClass.DEBT and buy_date >= DEBT_SLAB_ONLY_FROM:
            return GainType.SLAB
        if sell_date > add_months(buy_date, LONG_TERM_MONTHS[tax_class]):
            return GainType.LTCG
        return GainType.STCG if tax_class == TaxClass.EQUITY else GainType.SLAB

    def _build_position(
        self,
        key: HoldingKey,
        lots: deque,
        current_nav: float,
        tax_class_by_name: dict,
        as_of: date,
        fmv: dict[str, float] | None = None,
    ) -> HoldingTaxPosition:
        tax_class, assumed = self._lookup_tax_class(key[1], tax_class_by_name)
        pos = HoldingTaxPosition(
            scheme_name=key[1],
            folio_number=key[0],
            tax_class=tax_class,
            tax_class_assumed=assumed,
            current_nav=current_nav,
            lots=list(lots),
        )
        months = LONG_TERM_MONTHS[tax_class]
        fmv_nav = (fmv or {}).get(key[1].lower().strip())

        for lot in lots:
            value = lot.units * current_nav
            tax_cost = lot.cost
            if tax_class == TaxClass.EQUITY and lot.buy_date < GRANDFATHERING_CUTOFF:
                if fmv_nav:
                    tax_cost = grandfathered_cost(lot.units, lot.cost, fmv_nav, value)
                    pos.grandfathering_applied = True
                else:
                    pos.grandfathering_missing = True
            gain = value - tax_cost
            pos.units += lot.units
            pos.cost += lot.cost
            pos.current_value += value

            gain_type = self._gain_type(tax_class, lot.buy_date, as_of)
            if gain_type == GainType.LTCG:
                pos.lt_units += lot.units
                pos.lt_gain += gain
            elif gain_type == GainType.STCG:
                pos.st_units += lot.units
                pos.st_gain += gain
            else:
                pos.slab_units += lot.units
                pos.slab_gain += gain

            if tax_class == TaxClass.EQUITY and lot.buy_date < GRANDFATHERING_CUTOFF:
                pos.grandfathered_units += lot.units

            # When does the next short-term lot turn long term?
            slab_only = tax_class == TaxClass.DEBT and lot.buy_date >= DEBT_SLAB_ONLY_FROM
            if gain_type != GainType.LTCG and not slab_only:
                turns_lt = add_months(lot.buy_date, months)
                if pos.next_long_term_date is None or turns_lt < pos.next_long_term_date:
                    pos.next_long_term_date = turns_lt
                    pos.next_long_term_units = lot.units
                elif turns_lt == pos.next_long_term_date:
                    pos.next_long_term_units += lot.units

        if pos.next_long_term_date is not None:
            # Long term starts the day after the threshold date
            pos.next_long_term_date = pos.next_long_term_date + timedelta(days=1)
        return pos

    # ------------------------------------------------------------------
    # Aggregation and tax
    # ------------------------------------------------------------------

    @staticmethod
    def _bucket_realised(realised: list[RealisedGain]) -> GainBuckets:
        b = GainBuckets()
        for r in realised:
            TaxLotCalculator._add_to_bucket(b, r.tax_class, r.gain_type, r.gain)
        return b

    @staticmethod
    def _bucket_positions(positions: list[HoldingTaxPosition]) -> GainBuckets:
        b = GainBuckets()
        for p in positions:
            TaxLotCalculator._add_to_bucket(b, p.tax_class, GainType.LTCG, p.lt_gain)
            TaxLotCalculator._add_to_bucket(b, p.tax_class, GainType.STCG, p.st_gain)
            b.slab += p.slab_gain
        return b

    @staticmethod
    def _add_to_bucket(b: GainBuckets, tax_class: str, gain_type: str, gain: float) -> None:
        if gain_type == GainType.SLAB:
            b.slab += gain
        elif tax_class == TaxClass.EQUITY:
            if gain_type == GainType.LTCG:
                b.equity_ltcg += gain
            else:
                b.equity_stcg += gain
        else:
            # Non-equity short term is slab income; long term is 12.5%
            if gain_type == GainType.LTCG:
                b.non_equity_ltcg += gain
            else:
                b.slab += gain

    @staticmethod
    def _estimate_tax(b: GainBuckets, exemption: float) -> TaxEstimate:
        """Simple estimate: losses net within their bucket, no cross set-off, no cess."""
        eq_ltcg = max(0.0, b.equity_ltcg)
        exemption_used = min(eq_ltcg, exemption)
        return TaxEstimate(
            equity_ltcg_tax=round((eq_ltcg - exemption_used) * EQUITY_LTCG_RATE, 2),
            equity_stcg_tax=round(max(0.0, b.equity_stcg) * EQUITY_STCG_RATE, 2),
            non_equity_ltcg_tax=round(max(0.0, b.non_equity_ltcg) * NON_EQUITY_LTCG_RATE, 2),
            slab_tax=round(max(0.0, b.slab) * ASSUMED_SLAB_RATE, 2),
            exemption_used=round(exemption_used, 2),
        )


@dataclass
class _NJStub:
    """Minimal stand-in for MFTransaction used by MFImportService._match_nj_outflow."""
    folio_number: str
    scheme_name:  str
