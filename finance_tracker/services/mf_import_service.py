import csv
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, and_, func, delete

from finance_tracker.database import get_session
from finance_tracker.models.investment import MFTransaction, MFHolding

logger = logging.getLogger(__name__)

_DATE_FORMAT = "%Y-%m-%d"

# NJ India reports use different scheme names than Kuvera, and some folios
# hold more than one scheme. This maps each NJ India redemption folio to the
# Kuvera scheme name it should reduce.
NJ_FOLIO_SCHEME_MAP = {
    "1608908/93":   "DSP Flexi Cap Regular Growth Plan",
    "419112094174": "Nippon India Mid Cap Growth Plan",
    "501761028124": "Sundaram Mid Cap Regular Growth Plan",
    "501762072487": "Sundaram Mid Cap Regular Growth Plan",
    "501762175302": "Sundaram Mid Cap Regular Growth Plan",
    "44012585341":  "Nippon India Mid Cap Growth Plan",
}

_NAME_STOP_WORDS = {
    "fund", "plan", "growth", "direct", "regular", "gr", "reg", "option",
    "the", "of", "and", "-", "india",
}


@dataclass
class MFImportSummary:
    transactions_inserted: int = 0
    transactions_skipped: int = 0
    holdings_updated: int = 0
    funds_count: int = 0
    period_start: date | None = None
    period_end: date | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return len(self.errors) == 0

    @property
    def total_processed(self) -> int:
        return self.transactions_inserted + self.transactions_skipped


class MFImportService:
    """
    Imports Kuvera CSV transactions into mf_transactions.
    Rebuilds mf_holdings (units, avg_nav, invested_amount) from all transactions.

    Duplicate handling: Kuvera can list the same transaction (same folio, date,
    order type and units) more than once, for example repeated SWP sells on
    one day. Those are real transactions. A row is only skipped when the
    database already holds at least as many copies of it as the file does,
    so re-importing the same file is still safe.
    """

    def import_csv(self, file_path: str | Path, account_id: int) -> MFImportSummary:
        path = Path(file_path)
        summary = MFImportSummary()

        try:
            raw_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except Exception as e:
            summary.errors.append(f"Could not read file: {e}")
            return summary

        if not raw_lines:
            summary.errors.append("File is empty")
            return summary

        reader = csv.DictReader(raw_lines)
        reader.fieldnames = [f.strip() for f in reader.fieldnames]
        rows = list(reader)

        with get_session() as session:
            seen_in_file: Counter = Counter()
            existing_cache: dict[tuple, int] = {}

            for row in rows:
                try:
                    inserted = self._process_row(
                        session, row, path.name, seen_in_file, existing_cache
                    )
                    if inserted:
                        summary.transactions_inserted += 1
                    else:
                        summary.transactions_skipped += 1
                except Exception as e:
                    summary.warnings.append(f"Skipped row: {e}")

            summary.holdings_updated = self._rebuild_holdings(session, account_id)

        dates = []
        for row in rows:
            try:
                dates.append(datetime.strptime(row.get("Date", "").strip(), _DATE_FORMAT).date())
            except ValueError:
                pass
        if dates:
            summary.period_start = min(dates)
            summary.period_end = max(dates)

        summary.funds_count = len({r.get("Name of the Fund", "").strip() for r in rows})
        return summary

    def _process_row(
        self,
        session,
        row: dict,
        filename: str,
        seen_in_file: Counter,
        existing_cache: dict[tuple, int],
    ) -> bool:
        raw_date = row.get("Date", "").strip()
        folio = row.get("Folio Number", "").strip()
        scheme = row.get("Name of the Fund", "").strip()
        order = row.get("Order", "").strip().lower()
        units = self._to_decimal(row.get("Units", ""))
        nav = self._to_decimal(row.get("NAV", ""))
        current_nav = self._to_decimal(row.get("Current Nav", ""))
        amount = self._to_decimal(row.get("Amount (INR)", ""))

        if not raw_date or not scheme or not folio:
            return False

        try:
            txn_date = datetime.strptime(raw_date, _DATE_FORMAT).date()
        except ValueError:
            return False

        key = (folio, txn_date, order, units)

        # Which copy of this transaction is this within the file (0 = first)
        occurrence = seen_in_file[key]
        seen_in_file[key] += 1

        # How many copies the database held before this import started
        if key not in existing_cache:
            existing_cache[key] = session.execute(
                select(func.count(MFTransaction.id)).where(
                    and_(
                        MFTransaction.folio_number == folio,
                        MFTransaction.txn_date == txn_date,
                        MFTransaction.order_type == order,
                        MFTransaction.units == units,
                    )
                )
            ).scalar() or 0

        if occurrence < existing_cache[key]:
            return False  # this copy is already stored

        session.add(MFTransaction(
            folio_number=folio,
            scheme_name=scheme,
            txn_date=txn_date,
            order_type=order,
            units=units,
            nav=nav,
            current_nav=current_nav,
            amount=amount,
            source_file=filename,
        ))
        session.flush()
        return True

    def _rebuild_holdings(self, session, account_id: int) -> int:
        """
        Rebuilds mf_holdings from all mf_transactions.
        - Kuvera buys and sells are matched by (folio, scheme name).
        - NJ India outflows (order_type None, direction outflow) are matched to
          the right Kuvera scheme through NJ_FOLIO_SCHEME_MAP, falling back to
          the closest scheme name within the same folio.
        - Invested amount is the proportional cost basis of the remaining units.
        """
        from finance_tracker.models.account import Account
        kuvera_account = session.execute(
            select(Account).where(Account.institution == "Kuvera")
        ).scalar()
        if not kuvera_account:
            logger.warning("No Kuvera account found - holdings will not be saved")
            return 0
        account_id = kuvera_account.id

        txns = session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date)
        ).scalars().all()

        holdings_map: dict[tuple, dict] = {}

        def entry(key, t):
            if key not in holdings_map:
                holdings_map[key] = {
                    "units_bought": Decimal("0"),
                    "units_sold":   Decimal("0"),
                    "cost_basis":   Decimal("0"),
                }
            return holdings_map[key]

        nj_outflows = []
        for t in txns:
            key = (t.folio_number, t.scheme_name)
            if t.order_type == "buy":
                h = entry(key, t)
                h["units_bought"] += t.units
                h["cost_basis"] += t.amount
            elif t.order_type == "sell":
                entry(key, t)["units_sold"] += abs(t.units)
            elif t.direction == "outflow" and t.order_type is None:
                nj_outflows.append(t)

        # Apply NJ India redemptions after all Kuvera rows are grouped
        for t in nj_outflows:
            target = self._match_nj_outflow(t, holdings_map)
            if target:
                holdings_map[target]["units_sold"] += abs(t.units)
            else:
                logger.warning(
                    "NJ India outflow folio %s (%s) not matched to a Kuvera scheme",
                    t.folio_number, t.scheme_name,
                )

        session.execute(delete(MFHolding).where(MFHolding.account_id == account_id))

        today = date.today()
        count = 0
        for (folio, scheme), h in holdings_map.items():
            net_units = h["units_bought"] - h["units_sold"]
            if net_units <= Decimal("0.001"):
                continue  # fully redeemed

            if h["units_bought"] > 0:
                invested_amount = h["cost_basis"] * (net_units / h["units_bought"])
            else:
                invested_amount = Decimal("0")
            avg_nav = invested_amount / net_units

            session.add(MFHolding(
                account_id=account_id,
                scheme_code=f"{folio}_{scheme[:20]}",
                scheme_name=scheme,
                folio_number=folio,
                units=net_units,
                avg_nav=avg_nav,
                invested_amount=invested_amount,
                last_updated=today,
            ))
            count += 1

        session.flush()
        return count

    @staticmethod
    def _match_nj_outflow(t, holdings_map: dict) -> tuple | None:
        candidates = [k for k in holdings_map if k[0] == t.folio_number]
        if not candidates:
            return None

        mapped = NJ_FOLIO_SCHEME_MAP.get(t.folio_number)
        if mapped and (t.folio_number, mapped) in holdings_map:
            return (t.folio_number, mapped)

        if len(candidates) == 1:
            return candidates[0]

        # Several schemes in the folio: pick the closest name
        def words(name: str) -> set[str]:
            return set(name.lower().replace(".", " ").split()) - _NAME_STOP_WORDS

        nj_words = words(t.scheme_name)
        return max(candidates, key=lambda k: len(words(k[1]) & nj_words))

    @staticmethod
    def _to_decimal(value: str) -> Decimal:
        cleaned = value.replace(",", "").strip()
        if not cleaned:
            return Decimal("0")
        try:
            return Decimal(cleaned)
        except Exception:
            return Decimal("0")