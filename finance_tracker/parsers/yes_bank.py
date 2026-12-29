import logging
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from finance_tracker.parsers.base import BaseStatementParser, ParsedTransaction, ParseResult

logger = logging.getLogger(__name__)

# Older statements print 27/10/2026, newer ones 27 Oct 2026
_DATE_FORMATS = ("%d/%m/%Y", "%d %b %Y")

# Field -> text that identifies its column in the table header.
# Column order differs between statement layouts, so columns are found by name.
_COLUMN_KEYWORDS = {
    "date": "transaction date",
    "description": "description",
    "reference": "reference",
    "withdrawal": "withdrawal",
    "deposit": "deposit",
    "balance": "balance",
}
_REQUIRED_COLUMNS = ("date", "description", "withdrawal", "deposit")

_ACCOUNT_PATTERN = re.compile(r"\d{15,}")
_PERIOD_PATTERN = re.compile(
    r"Period:\s*(\d{1,2} \w{3} \d{4})\s*-\s*(\d{1,2} \w{3} \d{4})"
)
_AMOUNT = r"\s*(-?[\d,]+\.\d{2})"
_CLOSING_BALANCE_PATTERN = re.compile(r"Closing Balance:" + _AMOUNT)
_TOTAL_WITHDRAWALS_PATTERN = re.compile(r"Total Withdrawals:" + _AMOUNT)
_TOTAL_DEPOSITS_PATTERN = re.compile(r"Total Deposits:" + _AMOUNT)


class YesBankParser(BaseStatementParser):
    """
    Parser for Yes Bank PDF statements.
    Reads every table whose header has a Transaction Date column, on any page.
    Handles both the dd/mm/yyyy layout and the newer 'dd Mon yyyy' layout,
    which has a different column order and lists the newest transaction first.
    """

    INSTITUTION = "Yes Bank"

    def parse(self, file_path: Path) -> ParseResult:
        result = ParseResult(institution=self.INSTITUTION)

        try:
            with pdfplumber.open(str(file_path)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
                for page in pdf.pages:
                    for table in page.extract_tables():
                        result.transactions.extend(
                            self._parse_table(table, file_path.name)
                        )
        except Exception as e:
            result.errors.append(f"Could not read PDF: {e}")
            return result

        self._extract_metadata(text, result)
        self._check_totals(text, result)

        logger.info(
            "Yes Bank parser: %d transactions from %s",
            result.transaction_count,
            file_path.name,
        )
        return result

    def _parse_table(self, table: list, filename: str) -> list[ParsedTransaction]:
        for i, row in enumerate(table or []):
            columns = self._find_columns(row)
            if columns:
                parsed = (self._parse_row(r, columns, filename) for r in table[i + 1:])
                return [txn for txn in parsed if txn]
        return []

    @staticmethod
    def _find_columns(row: list) -> dict[str, int] | None:
        """Maps field names to column positions, or None if not a header row."""
        headers = [" ".join((cell or "").split()).lower() for cell in row or []]
        columns = {}
        for field_name, keyword in _COLUMN_KEYWORDS.items():
            for index, header in enumerate(headers):
                if keyword in header:
                    columns[field_name] = index
                    break
        if all(name in columns for name in _REQUIRED_COLUMNS):
            return columns
        return None

    def _extract_metadata(self, text: str, result: ParseResult) -> None:
        account = _ACCOUNT_PATTERN.search(text)
        if account:
            result.account_number_masked = f"XXXXXX{account.group()[-4:]}"

        period = _PERIOD_PATTERN.search(text)
        dates = [t.txn_date for t in result.transactions]
        if period:
            result.statement_period_start = self._parse_date(period.group(1))
            result.statement_period_end = self._parse_date(period.group(2))
        elif dates:
            result.statement_period_start = min(dates)
            result.statement_period_end = max(dates)

        result.closing_balance = self._find_amount(_CLOSING_BALANCE_PATTERN, text)
        if result.closing_balance is None and dates:
            newest_first = dates[0] > dates[-1]
            latest = result.transactions[0 if newest_first else -1]
            result.closing_balance = latest.balance

    def _check_totals(self, text: str, result: ParseResult) -> None:
        """Fails the import when rows were missed, instead of importing part of it."""
        printed = {
            "DR": self._find_amount(_TOTAL_WITHDRAWALS_PATTERN, text),
            "CR": self._find_amount(_TOTAL_DEPOSITS_PATTERN, text),
        }
        for dr_cr, expected in printed.items():
            if expected is None:
                continue
            actual = sum(
                (t.amount for t in result.transactions if t.dr_cr == dr_cr), Decimal("0")
            )
            if actual != expected:
                label = "withdrawals" if dr_cr == "DR" else "deposits"
                result.errors.append(
                    f"Statement shows total {label} of {expected}, but the rows read "
                    f"add up to {actual}. Nothing was imported."
                )

        if not result.transactions and None in printed.values():
            result.errors.append(
                "No transactions found. The statement layout may not be supported."
            )

    def _parse_row(
        self, row: list, columns: dict[str, int], filename: str
    ) -> ParsedTransaction | None:
        def cell(field_name: str) -> str:
            index = columns.get(field_name)
            if index is None or index >= len(row):
                return ""
            return (row[index] or "").strip()

        # Date cells sometimes contain extra lines
        txn_date = self._parse_date(cell("date").split("\n")[0].strip())
        if txn_date is None:
            return None

        particulars = cell("description").replace("\n", " ")
        if not particulars or particulars == "B/F ...":
            return None

        withdrawal = self._to_decimal(cell("withdrawal"))
        deposit = self._to_decimal(cell("deposit"))

        if deposit > 0 and withdrawal == 0:
            amount, dr_cr = deposit, "CR"
        elif withdrawal > 0 and deposit == 0:
            amount, dr_cr = withdrawal, "DR"
        else:
            return None

        # An all-zero reference is a placeholder, not an identifier
        reference = cell("reference")
        if not reference.strip("0"):
            reference = None

        return ParsedTransaction(
            txn_date=txn_date,
            amount=amount,
            dr_cr=dr_cr,
            description="",
            raw_description=particulars,
            reference_number=reference,
            mode=None,
            balance=self._to_balance(cell("balance")),
            source_file=filename,
        )

    @staticmethod
    def _parse_date(value: str) -> date | None:
        for date_format in _DATE_FORMATS:
            try:
                return datetime.strptime(value, date_format).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _to_balance(value: str) -> Decimal | None:
        try:
            return Decimal(value.replace(",", "")) if value else None
        except InvalidOperation:
            return None

    @classmethod
    def _find_amount(cls, pattern: re.Pattern, text: str) -> Decimal | None:
        match = pattern.search(text)
        return cls._to_balance(match.group(1)) if match else None
