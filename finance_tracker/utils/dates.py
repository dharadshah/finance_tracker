"""Date helpers shared by tax and reporting code."""

import calendar
from datetime import date

from finance_tracker.constants.tax_rules import FINANCIAL_YEAR_START_MONTH


def add_months(value: date, months: int) -> date:
    """Return the same day `months` later, clamped to the end of the month."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def financial_year_start(value: date) -> date:
    """Indian financial year start (1 April) for the year containing `value`."""
    year = value.year if value.month >= FINANCIAL_YEAR_START_MONTH else value.year - 1
    return date(year, FINANCIAL_YEAR_START_MONTH, 1)


def financial_year_label(value: date) -> str:
    """Label such as 'FY 2026-27'."""
    start = financial_year_start(value)
    return f"FY {start.year}-{str(start.year + 1)[-2:]}"
