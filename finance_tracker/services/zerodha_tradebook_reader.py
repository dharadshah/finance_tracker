"""
Reads a Zerodha Console tradebook CSV into validated trade records.

No database access. Header names are normalised (lower case, spaces to
underscores) so both 'trade_date' and 'Trade Date' work. Non-equity segments
are counted and left out.
"""

import csv
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from finance_tracker.constants.stock_import import (
    DECIMAL_PLACES,
    DEFAULT_EXCHANGE,
    EQUITY_SEGMENTS,
    EXTERNAL_TRADE_ID_HASH_CHARS,
    TRADE_ID_MAX_LENGTH,
    SUPPORTED_SUFFIXES,
    ZERODHA_DATE_FORMATS,
    StockImportMessages as M,
    TradebookColumn as C,
    TradeType,
)

TradeKey = tuple[str, date, str]   # (exchange, trade_date, trade_id)


@dataclass
class ZerodhaTrade:
    row_number: int
    symbol:     str
    isin:       str | None
    exchange:   str
    trade_date: date
    trade_type: str
    quantity:   Decimal
    price:      Decimal
    trade_id:   str
    order_id:   str | None

    @property
    def key(self) -> TradeKey:
        return (self.exchange, self.trade_date, self.trade_id)


def external_trade_id(trade_id: str, symbol: str, quantity: Decimal, price: Decimal, executed: str) -> str:
    """Unique id for an external-trades row (trade_id BUYBACK, IPO ...): the word plus the
    trade's symbol, quantity, price and time, hashed if that is longer than the column."""
    def plain(d: Decimal) -> str:
        return format(d.normalize(), "f")
    stamp = re.sub(r"\D", "", executed)[:12]
    full = "-".join(x for x in (trade_id.upper(), symbol, plain(quantity), plain(price), stamp) if x)
    if len(full) <= TRADE_ID_MAX_LENGTH:
        return full
    digest = hashlib.sha1(full.encode()).hexdigest()[:EXTERNAL_TRADE_ID_HASH_CHARS]
    return f"{trade_id.upper()[:TRADE_ID_MAX_LENGTH - EXTERNAL_TRADE_ID_HASH_CHARS - 1]}-{digest}"


@dataclass
class TradebookReadResult:
    filename:         str
    trades:           list[ZerodhaTrade] = field(default_factory=list)
    rows_read:        int = 0
    invalid_rows:     int = 0
    skipped_segments: Counter = field(default_factory=Counter)
    warnings:         list[str] = field(default_factory=list)
    errors:           list[str] = field(default_factory=list)


class ZerodhaTradebookReader:

    def read(self, path: Path, filename: str | None = None) -> TradebookReadResult:
        filename = filename or path.name
        result = TradebookReadResult(filename=filename)

        if Path(filename).suffix.lower() not in SUPPORTED_SUFFIXES:
            result.errors.append(M.UNSUPPORTED_FILE.format(filename=filename))
            return result

        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError as exc:
            result.errors.append(M.UNREADABLE_FILE.format(filename=filename, error=exc))
            return result

        lines = [line for line in lines if line.strip()]
        if not lines:
            result.errors.append(M.EMPTY_FILE.format(filename=filename))
            return result

        reader = csv.DictReader(lines)
        reader.fieldnames = [self._normalise_header(h) for h in reader.fieldnames or []]
        missing = [col for col in C.REQUIRED if col not in reader.fieldnames]
        if missing:
            result.errors.append(M.MISSING_COLUMNS.format(filename=filename, columns=", ".join(missing)))
            return result

        # Row 1 is the header, so data rows start at 2 (matches a spreadsheet view)
        for row_number, row in enumerate(reader, start=2):
            result.rows_read += 1
            segment = (row.get(C.SEGMENT) or "").strip().upper()
            if segment not in EQUITY_SEGMENTS:
                result.skipped_segments[segment] += 1
                continue
            try:
                result.trades.append(self._parse_row(row, row_number))
            except ValueError as exc:
                result.invalid_rows += 1
                result.warnings.append(M.BAD_ROW.format(filename=filename, row=row_number, error=exc))

        if result.skipped_segments:
            result.warnings.append(M.SKIPPED_SEGMENTS.format(
                filename=filename,
                count=sum(result.skipped_segments.values()),
                segments=", ".join(sorted(result.skipped_segments)),
            ))
        return result

    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_header(header: str | None) -> str:
        return (header or "").strip().lower().replace(" ", "_")

    def _parse_row(self, row: dict, row_number: int) -> ZerodhaTrade:
        def text(col: str) -> str:
            return (row.get(col) or "").strip()

        symbol = text(C.SYMBOL)
        trade_id = text(C.TRADE_ID)
        trade_type = text(C.TRADE_TYPE).lower()
        if not symbol:
            raise ValueError("symbol is blank")
        if not trade_id:
            raise ValueError("trade_id is blank")
        if trade_type not in TradeType.ALL:
            raise ValueError(f"unknown trade_type '{trade_type}'")

        quantity = self._decimal(text(C.QUANTITY), C.QUANTITY)
        price = self._decimal(text(C.PRICE), C.PRICE)
        if quantity <= 0:
            raise ValueError(f"quantity must be positive, got {quantity}")
        if not trade_id.isdigit():          # external trade: BUYBACK, IPO ...
            trade_id = external_trade_id(trade_id, symbol, quantity, price, text(C.EXECUTION_TIME))

        return ZerodhaTrade(
            row_number=row_number,
            symbol=symbol,
            isin=text(C.ISIN) or None,
            exchange=text(C.EXCHANGE).upper() or DEFAULT_EXCHANGE,
            trade_date=self._date(text(C.TRADE_DATE)),
            trade_type=trade_type,
            quantity=quantity,
            price=price,
            trade_id=trade_id,
            order_id=text(C.ORDER_ID) or None,
        )

    @staticmethod
    def _decimal(value: str, column: str) -> Decimal:
        try:
            return Decimal(value.replace(",", "")).quantize(Decimal(DECIMAL_PLACES), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            raise ValueError(f"{column} '{value}' is not a number")

    @staticmethod
    def _date(value: str) -> date:
        for fmt in ZERODHA_DATE_FORMATS:
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
        raise ValueError(f"trade_date '{value}' is not a recognised date")
