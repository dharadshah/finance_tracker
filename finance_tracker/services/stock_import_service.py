"""
Imports Zerodha tradebook CSVs into stock_transactions without duplicates,
then rebuilds stock_holdings.

A trade is identified by (account, exchange, trade_date, trade_id). Exchange
trade numbers repeat across days and between NSE and BSE, so trade_id on its
own is not enough.

Several files can be imported in one call, so overlapping Console downloads
(one per financial year, or any date ranges) are safe: a trade already in the
database, or already seen earlier in the same batch, is skipped.
"""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

from sqlalchemy import case, delete, select
from sqlalchemy.orm import Session

from finance_tracker.constants.stock_import import (
    BUYBACK_NETTING_SUFFIX,
    BUYBACK_TRADE_ID,
    DECIMAL_PLACES,
    PREFERRED_HOLDING_EXCHANGE,
    StockImportMessages as M,
    TradeType,
)
from finance_tracker.constants.corporate_actions import CorporateActionMessages
from finance_tracker.database import get_session
from finance_tracker.models.account import Account
from finance_tracker.models.investment import StockHolding, StockTransaction
from finance_tracker.services.corporate_actions import (
    CorporateActionEvent,
    load_corporate_actions,
)
from finance_tracker.services.trade_netting import net_same_day
from finance_tracker.services.zerodha_tradebook_reader import (
    TradeKey,
    ZerodhaTrade,
    ZerodhaTradebookReader,
)

logger = logging.getLogger(__name__)

_QTY_TOLERANCE = Decimal("0.001")


def _scaled(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal(DECIMAL_PLACES))


@dataclass
class FileImportResult:
    filename:           str
    rows_read:          int = 0
    inserted:           int = 0
    already_imported:   int = 0
    duplicates_in_file: int = 0
    conflicts:          int = 0
    skipped_segment:    int = 0
    invalid:            int = 0
    period_start:       date | None = None
    period_end:         date | None = None
    warnings:           list[str] = field(default_factory=list)
    errors:             list[str] = field(default_factory=list)

    @property
    def skipped(self) -> int:
        return (self.already_imported + self.duplicates_in_file + self.conflicts
                + self.skipped_segment + self.invalid)


@dataclass
class StockImportSummary:
    files:                 list[FileImportResult] = field(default_factory=list)
    transactions_inserted: int = 0
    transactions_skipped:  int = 0
    holdings_updated:      int = 0
    symbols_count:         int = 0
    period_start:          date | None = None
    period_end:            date | None = None
    warnings:              list[str] = field(default_factory=list)
    errors:                list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


@dataclass
class _StoredTrade:
    symbol:     str
    trade_type: str
    quantity:   Decimal
    price:      Decimal

    def matches(self, t: ZerodhaTrade) -> bool:
        return (self.symbol == t.symbol and self.trade_type == t.trade_type
                and self.quantity == t.quantity and self.price == t.price)

    def describe(self) -> str:
        return f"{self.trade_type} {self.quantity} {self.symbol} @ {self.price}"


class StockImportService:

    def __init__(
        self,
        reader: ZerodhaTradebookReader | None = None,
        session_factory: Callable[[], AbstractContextManager[Session]] = get_session,
    ):
        self._reader = reader or ZerodhaTradebookReader()
        self._session_factory = session_factory

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def import_files(
        self, files: list[tuple[Path, str]], account_id: int
    ) -> StockImportSummary:
        """files: (path on disk, original filename) pairs."""
        summary = StockImportSummary()
        if not files:
            summary.errors.append(M.NO_FILES)
            return summary

        with self._session_factory() as session:
            if session.get(Account, account_id) is None:
                summary.errors.append(M.ACCOUNT_NOT_FOUND.format(account_id=account_id))
                return summary

            stored = self._load_stored(session, account_id)
            symbols: set[str] = set()

            for path, filename in files:
                result = self._import_one(session, path, filename, account_id, stored, symbols)
                summary.files.append(result)
                summary.warnings += result.warnings
                summary.errors += result.errors

            summary.holdings_updated, oversold = self._rebuild_holdings(session, account_id)
            summary.warnings += oversold

        summary.transactions_inserted = sum(f.inserted for f in summary.files)
        summary.transactions_skipped = sum(f.skipped for f in summary.files)
        summary.symbols_count = len(symbols)
        starts = [f.period_start for f in summary.files if f.period_start]
        ends = [f.period_end for f in summary.files if f.period_end]
        summary.period_start = min(starts) if starts else None
        summary.period_end = max(ends) if ends else None
        logger.info(
            "Stock import: %d files, %d inserted, %d skipped",
            len(files), summary.transactions_inserted, summary.transactions_skipped,
        )
        return summary

    def rebuild_holdings(self, account_id: int) -> tuple[int, list[str]]:
        """Rebuild holdings without importing, e.g. after adding a corporate action."""
        with self._session_factory() as session:
            return self._rebuild_holdings(session, account_id)

    def import_csv(self, file_path: str | Path, account_id: int, filename: str | None = None) -> StockImportSummary:
        path = Path(file_path)
        return self.import_files([(path, filename or path.name)], account_id)

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def _import_one(
        self,
        session: Session,
        path: Path,
        filename: str,
        account_id: int,
        stored: dict[TradeKey, _StoredTrade],
        symbols: set[str],
    ) -> FileImportResult:
        read = self._reader.read(path, filename)
        result = FileImportResult(
            filename=filename,
            rows_read=read.rows_read,
            skipped_segment=sum(read.skipped_segments.values()),
            invalid=read.invalid_rows,
            warnings=list(read.warnings),
            errors=list(read.errors),
        )
        if read.errors:
            return result

        seen_in_file: set[TradeKey] = set()
        for trade in read.trades:
            symbols.add(trade.symbol)
            if trade.key in seen_in_file:
                result.duplicates_in_file += 1
                continue
            seen_in_file.add(trade.key)

            existing = stored.get(trade.key)
            if existing is not None:
                if existing.matches(trade):
                    result.already_imported += 1
                else:
                    result.conflicts += 1
                    result.warnings.append(M.CONFLICTING_TRADE.format(
                        filename=filename, row=trade.row_number, trade_id=trade.trade_id,
                        exchange=trade.exchange, trade_date=trade.trade_date,
                        stored=existing.describe(),
                    ))
                continue

            self._insert(session, trade, account_id, filename)
            stored[trade.key] = _StoredTrade(trade.symbol, trade.trade_type, trade.quantity, trade.price)
            result.inserted += 1

        dates = [t.trade_date for t in read.trades]
        result.period_start = min(dates) if dates else None
        result.period_end = max(dates) if dates else None
        return result

    @staticmethod
    def _load_stored(session: Session, account_id: int) -> dict[TradeKey, _StoredTrade]:
        rows = session.execute(
            select(StockTransaction).where(StockTransaction.account_id == account_id)
        ).scalars().all()
        return {
            (r.exchange, r.trade_date, r.trade_id): _StoredTrade(
                r.symbol, r.trade_type, _scaled(r.quantity), _scaled(r.price)
            )
            for r in rows
        }

    @staticmethod
    def _insert(session: Session, t: ZerodhaTrade, account_id: int, filename: str) -> None:
        # Savepoint per row: a database error on one row cannot spoil the batch
        with session.begin_nested():
            session.add(StockTransaction(
                account_id=account_id,
                symbol=t.symbol,
                isin=t.isin,
                exchange=t.exchange,
                trade_date=t.trade_date,
                trade_type=t.trade_type,
                quantity=t.quantity,
                price=t.price,
                trade_id=t.trade_id,
                order_id=t.order_id,
                source_file=filename,
            ))

    # ------------------------------------------------------------------
    # Holdings
    # ------------------------------------------------------------------

    def _rebuild_holdings(self, session: Session, account_id: int) -> tuple[int, list[str]]:
        """
        FIFO holdings from all trades, one per stock (ISIN, or symbol when the ISIN
        is missing) across NSE and BSE, matching how Zerodha reports them:
        - Buys and sales of a stock on the same day are netted first. The matched
          quantity is intraday and never touches older shares; only the net is a
          delivery buy or sale (trade_netting).
        - A delivery sale uses up the oldest shares first (FIFO), so the invested
          amount is the cost of the shares still held.
        - Corporate actions are applied on their ex-date, before that day's trades.
        """
        txns = session.execute(
            select(StockTransaction)
            .where(StockTransaction.account_id == account_id)
            .order_by(
                StockTransaction.trade_date,
                case((StockTransaction.trade_type == TradeType.BUY, 0), else_=1),
                StockTransaction.id,
            )
        ).scalars().all()
        actions = load_corporate_actions(session)

        # Some rows (older exports) may lack the ISIN: borrow it from the same symbol
        isin_by_symbol = {t.symbol: t.isin for t in txns if t.isin}
        rows, exchanges = [], {}
        for t in txns:
            key = stock_key(t.isin or isin_by_symbol.get(t.symbol), t.symbol)
            exchanges.setdefault(key, set()).add(t.exchange)
            qty = Decimal(t.quantity)
            buyback = str(t.trade_id).upper().startswith(BUYBACK_TRADE_ID)
            rows.append(_NettingRow(
                # Buyback tenders are never netted against same-day trades
                key=f"{key}{BUYBACK_NETTING_SUFFIX}" if buyback else key, day=t.trade_date,
                side=t.trade_type, qty=qty, amount=qty * Decimal(t.price),
                stock=key, symbol=t.symbol,
            ))

        holdings: dict[str, dict] = {}
        warnings: list[str] = []
        next_action = 0

        def apply_actions_up_to(day: date) -> None:
            nonlocal next_action
            while next_action < len(actions) and actions[next_action].ex_date <= day:
                self._apply_action(holdings, actions[next_action])
                next_action += 1

        for n in net_same_day(rows):
            apply_actions_up_to(n.day)
            key = n.last.stock
            h = holdings.setdefault(key, _new_holding(n.last.symbol))
            h["symbol"] = n.last.symbol          # latest symbol wins (handles renames)
            h["exchanges"] |= exchanges[key]
            h["isins"].add(key)
            if n.side == TradeType.BUY:
                h["lots"].append([n.qty, n.amount / n.qty, n.day])
            elif n.side is not None:
                held = _quantity(h)
                short = _take_fifo(h["lots"], n.qty)
                if short > _QTY_TOLERANCE:
                    warnings.append(M.OVERSOLD.format(
                        symbol=n.last.symbol, sell_date=n.day,
                        sold=_plain(n.qty), held=_plain(held), quantity=_plain(short),
                    ))
        apply_actions_up_to(date.today())

        open_positions = [h for h in holdings.values() if _quantity(h) > _QTY_TOLERANCE]
        open_positions, merge_warnings = self._merge_unlinked_isins(open_positions)
        warnings += merge_warnings

        session.execute(delete(StockHolding).where(StockHolding.account_id == account_id))
        today = date.today()
        for h in open_positions:
            exchange = (PREFERRED_HOLDING_EXCHANGE if PREFERRED_HOLDING_EXCHANGE in h["exchanges"]
                        else sorted(h["exchanges"])[0])
            quantity = _quantity(h)
            session.add(StockHolding(
                account_id=account_id,
                symbol=h["symbol"],
                exchange=exchange,
                company_name=None,
                quantity=quantity,
                avg_buy_price=_cost(h) / quantity,
                last_updated=today,
            ))
        session.flush()
        return len(open_positions), warnings

    @staticmethod
    def _apply_action(holdings: dict[str, dict], action: CorporateActionEvent) -> None:
        h = holdings.get(action.old_isin)
        if h is None or _quantity(h) <= _QTY_TOLERANCE:
            return
        if action.is_symbol_change:
            if action.new_symbol:
                h["symbol"] = action.new_symbol
            return
        if action.is_demerger:
            StockImportService._apply_demerger(holdings, h, action)
            return
        if action.is_bonus:
            # Whole bonus shares only (fractions are paid in cash). For tax they are
            # a new lot with nil cost, acquired on the ex-date.
            bonus = (_quantity(h) * (action.multiplier - 1)).to_integral_value(rounding=ROUND_FLOOR)
            if bonus > 0:
                h["lots"].append([bonus, Decimal("0"), action.ex_date])
        else:
            for lot in h["lots"]:
                lot[0] *= action.multiplier
                lot[1] /= action.multiplier
        if action.is_merger:
            # Only whole shares convert; the cost of the fraction goes with the cash
            h["lots"] = _trim_fraction(h["lots"])
        if not action.new_isin or action.new_isin == action.old_isin:
            return
        del holdings[action.old_isin]
        target = holdings.get(action.new_isin)
        if target is None:
            h["isins"].add(action.new_isin)
            if action.new_symbol:
                h["symbol"] = action.new_symbol
            holdings[action.new_isin] = h
        else:
            _add_lots(target, h["lots"])
            target["exchanges"] |= h["exchanges"]
            target["isins"] |= h["isins"]

    @staticmethod
    def _apply_demerger(holdings: dict[str, dict], parent: dict, action: CorporateActionEvent) -> None:
        """
        Credit whole shares of the new company (fractions are paid in cash) and move
        the published share of the parent's cost to them, lot by lot, keeping the
        buy dates. The parent keeps its quantity.
        """
        share = action.remaining_cost_share if action.remaining_cost_share is not None else action.cost_share
        new_lots = [[lot[0] * action.multiplier, lot[1] * share / action.multiplier, lot[2]]
                    for lot in parent["lots"]]
        for lot in parent["lots"]:
            lot[1] *= 1 - share
        # Cost of the fractional entitlement goes with the cash paid for it
        new_lots = _trim_fraction(new_lots)
        if not new_lots:
            return
        child = holdings.setdefault(action.new_isin, _new_holding(action.new_symbol))
        _add_lots(child, new_lots)
        child["exchanges"] |= parent["exchanges"]
        child["isins"].add(action.new_isin)

    @staticmethod
    def _merge_unlinked_isins(positions: list[dict]) -> tuple[list[dict], list[str]]:
        """
        Two open positions with the same symbol mean an ISIN change with no recorded
        corporate action. Merge them (one holding row per symbol) and warn.
        """
        by_symbol: dict[str, dict] = {}
        warnings = []
        for h in positions:
            existing = by_symbol.get(h["symbol"])
            if existing is None:
                by_symbol[h["symbol"]] = h
                continue
            _add_lots(existing, h["lots"])
            existing["exchanges"] |= h["exchanges"]
            existing["isins"] |= h["isins"]
            warnings.append(CorporateActionMessages.UNLINKED_ISINS.format(
                symbol=h["symbol"], isins=", ".join(sorted(existing["isins"])),
            ))
        return list(by_symbol.values()), warnings


@dataclass(frozen=True)
class _NettingRow:
    key:    str        # netting key (the stock, or the stock plus a buyback marker)
    day:    date
    side:   str
    qty:    Decimal
    amount: Decimal
    stock:  str        # holding key
    symbol: str



def _new_holding(symbol: str) -> dict:
    # lots: [[quantity, unit cost, buy date], ...], oldest first
    return {"lots": [], "exchanges": set(), "isins": set(), "symbol": symbol}


def _quantity(h: dict) -> Decimal:
    return sum((lot[0] for lot in h["lots"]), Decimal("0"))


def _cost(h: dict) -> Decimal:
    return sum((lot[0] * lot[1] for lot in h["lots"]), Decimal("0"))


def _add_lots(h: dict, lots: list[list]) -> None:
    h["lots"] = sorted(h["lots"] + lots, key=lambda lot: lot[2])


def _take_fifo(lots: list[list], qty: Decimal) -> Decimal:
    """Remove qty from the oldest lots; return the quantity that could not be covered."""
    remaining = qty
    while remaining > 0 and lots:
        take = min(lots[0][0], remaining)
        lots[0][0] -= take
        remaining -= take
        if lots[0][0] <= 0:
            lots.pop(0)
    return remaining


def _trim_fraction(lots: list[list]) -> list[list]:
    """Keep whole shares only (the fraction is paid in cash); every lot gives up its share."""
    total = sum((lot[0] for lot in lots), Decimal("0"))
    whole = total.to_integral_value(rounding=ROUND_FLOOR)
    if whole == total or total <= 0:
        return lots
    return [[lot[0] * whole / total, lot[1], lot[2]] for lot in lots if whole > 0]


def stock_key(isin: str | None, symbol: str) -> str:
    """One key per stock across exchanges: the ISIN, or the symbol when there is none."""
    return isin or f"SYMBOL:{symbol}"


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")
