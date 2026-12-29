"""
Tests for the Yes Bank PDF parser.
pdfplumber is stubbed with made-up data so no real statement is needed.
"""

from datetime import date
from decimal import Decimal

import pytest

from finance_tracker.parsers import yes_bank
from finance_tracker.parsers.yes_bank import YesBankParser

NEW_HEADER = [
    "Transaction\nDate", "Value Date", "Cheque No/Reference No",
    "Description", "Withdrawals", "Deposits", "Running Balance",
]
NEW_ROWS = [
    ["27 Oct 2026", "27 Oct 2026", "YESI001", "IMPS/NA/\nSelf", "200.00", "", "1,100.00"],
    ["21 Oct 2026", "21 Oct 2026", "000000000000", "INREMIT", "", "1,200.00", "1,300.00"],
]
NEW_TEXT = (
    "Statement of account: 000000000001234\n"
    "Period: 01 Oct 2026 - 31 Oct 2026\n"
    "Opening Balance: 100.00 Total Withdrawals: {dr} "
    "Total Deposits: {cr} Closing Balance: 1,100.00"
)
OLD_HEADER = [
    "Transaction Date", "Value Date", "Description",
    "Cheque/Reference No.", "Withdrawals", "Deposits", "Running Balance",
]
OLD_ROWS = [
    ["01/05/2026", "01/05/2026", "B/F ...", "", "", "", "100.00"],
    ["02/05/2026", "02/05/2026", "First", "REF1", "", "50.00", "150.00"],
    ["03/05/2026", "03/05/2026", "Second", "REF2", "30.00", "", "120.00"],
]


class FakePage:
    def __init__(self, text, tables):
        self._text, self._tables = text, tables

    def extract_text(self):
        return self._text

    def extract_tables(self):
        return self._tables


class FakePdf:
    def __init__(self, pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def parse(monkeypatch, tmp_path):
    statement = tmp_path / "statement.pdf"
    statement.touch()

    def _parse(text, *tables):
        pdf = FakePdf([FakePage(text, list(tables))])
        monkeypatch.setattr(yes_bank.pdfplumber, "open", lambda _: pdf)
        return YesBankParser().process(statement)

    return _parse


def test_new_layout(parse):
    text = NEW_TEXT.format(dr="200.00", cr="1,200.00")
    result = parse(text, [NEW_HEADER, *NEW_ROWS])

    assert not result.errors
    debit, credit = result.transactions
    assert (debit.txn_date, debit.dr_cr, debit.amount) == (
        date(2026, 10, 27), "DR", Decimal("200.00"),
    )
    assert debit.raw_description == "IMPS/NA/ Self"
    assert debit.reference_number == "YESI001"
    assert (credit.dr_cr, credit.amount) == ("CR", Decimal("1200.00"))
    assert credit.reference_number is None
    assert result.account_number_masked == "XXXXXX1234"
    assert result.statement_period_start == date(2026, 10, 1)
    assert result.statement_period_end == date(2026, 10, 31)
    assert result.closing_balance == Decimal("1100.00")


def test_closing_balance_without_summary_uses_newest_row(parse):
    result = parse("", [NEW_HEADER, *NEW_ROWS])
    assert result.closing_balance == Decimal("1100.00")


def test_old_layout(parse):
    result = parse("", [OLD_HEADER, *OLD_ROWS])

    assert not result.errors
    assert [t.raw_description for t in result.transactions] == ["First", "Second"]
    assert [t.reference_number for t in result.transactions] == ["REF1", "REF2"]
    assert result.closing_balance == Decimal("120.00")
    assert result.statement_period_start == date(2026, 5, 2)


def test_missed_rows_fail_the_import(parse):
    text = NEW_TEXT.format(dr="999.00", cr="1,200.00")
    result = parse(text, [NEW_HEADER, *NEW_ROWS])
    assert result.has_errors


def test_unknown_layout_fails_the_import(parse):
    assert parse("Something else", [["A", "B"]]).has_errors


def test_month_without_transactions_is_not_an_error(parse):
    result = parse(NEW_TEXT.format(dr="0.00", cr="0.00"), [NEW_HEADER])
    assert not result.has_errors
    assert result.transactions == []
