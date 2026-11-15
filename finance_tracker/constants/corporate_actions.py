"""Corporate actions that change share quantities (splits, bonuses, ISIN changes)."""

from datetime import date


class CorporateActionType:
    SPLIT           = "split"
    BONUS           = "bonus"
    SPLIT_AND_BONUS = "split_and_bonus"
    ISIN_CHANGE     = "isin_change"
    # Shares of a new company are credited; part of the parent's cost moves to them
    DEMERGER        = "demerger"

    ALL = (SPLIT, BONUS, SPLIT_AND_BONUS, ISIN_CHANGE, DEMERGER)


# Verified actions for stocks in the Zerodha account. Seeded by
# scripts/seed_corporate_actions.py.
# - split / bonus / isin_change: multiplier = shares held after the ex-date for
#   each share held before it; total cost is unchanged.
# - demerger: multiplier = new-company shares per parent share (fractions are
#   paid in cash); cost_share = fraction of the parent's cost that moves to the
#   new company, as published by the company.
KNOWN_CORPORATE_ACTIONS = (
    {
        "symbol": "TATASTEEL", "old_isin": "INE081A01012", "new_isin": "INE081A01020",
        "ex_date": date(2022, 7, 28), "action_type": CorporateActionType.SPLIT, "multiplier": "10",
        "notes": "Split 1:10, face value Rs 10 to Re 1. Record date 29 Jul 2022.",
    },
    {
        "symbol": "BAJFINANCE", "old_isin": "INE296A01024", "new_isin": "INE296A01032",
        "ex_date": date(2025, 6, 16), "action_type": CorporateActionType.SPLIT_AND_BONUS, "multiplier": "10",
        "notes": "Split 1:2 (face value Rs 2 to Re 1) then bonus 4:1. Record date 16 Jun 2025.",
    },
    {
        "symbol": "ADANIPOWER", "old_isin": "INE814H01011", "new_isin": "INE814H01029",
        "ex_date": date(2025, 9, 22), "action_type": CorporateActionType.SPLIT, "multiplier": "5",
        "notes": "Split 1:5, face value Rs 10 to Rs 2. Record date 22 Sep 2025.",
    },
    {
        "symbol": "RITES", "old_isin": "INE320J01015", "new_isin": None,
        "ex_date": date(2024, 9, 20), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1. Record date 20 Sep 2024.",
    },
    {
        "symbol": "VSTIND", "old_isin": "INE710A01016", "new_isin": None,
        "ex_date": date(2024, 9, 6), "action_type": CorporateActionType.BONUS, "multiplier": "11",
        "notes": "Bonus 10:1 (10 new shares for each share held). Record date 6 Sep 2024.",
    },
    {
        "symbol": "ITC", "old_isin": "INE154A01025", "new_isin": "INE379A01028", "new_symbol": "ITCHOTELS",
        "ex_date": date(2025, 1, 6), "action_type": CorporateActionType.DEMERGER, "multiplier": "0.1",
        "cost_share": "0.1351",
        "notes": "ITC Hotels demerger: 1 ITC Hotels share per 10 ITC. Cost split 86.49% ITC / 13.51% ITC Hotels.",
    },
    {
        "symbol": "TATAMOTORS", "old_isin": "INE155A01022", "new_isin": "INE1TAE01010", "new_symbol": "TMCV",
        "ex_date": date(2025, 10, 14), "action_type": CorporateActionType.DEMERGER, "multiplier": "1",
        "cost_share": "0.3115",
        "notes": "CV demerger: 1 TMCV share per Tata Motors share (parent renamed TMPV). Cost split 68.85% TMPV / 31.15% TMCV.",
    },
)


class CorporateActionMessages:
    NOT_FOUND       = "Corporate action {action_id} was not found."
    DUPLICATE       = "A corporate action for ISIN {isin} on {ex_date} already exists."
    BAD_MULTIPLIER  = "multiplier must be greater than zero."
    BAD_DEMERGER    = "A demerger needs new_isin, new_symbol and cost_share between 0 and 1."
    UNLINKED_ISINS  = (
        "{symbol} was traded under more than one ISIN ({isins}). This usually means a split, "
        "bonus or ISIN change that is not recorded. Quantities were added together without "
        "adjustment; add the corporate action (POST /api/stocks/corporate-actions) and re-import."
    )
