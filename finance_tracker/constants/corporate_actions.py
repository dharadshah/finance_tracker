"""Corporate actions that change share quantities (splits, bonuses, ISIN changes)."""

from datetime import date


class CorporateActionType:
    SPLIT           = "split"
    BONUS           = "bonus"
    SPLIT_AND_BONUS = "split_and_bonus"
    ISIN_CHANGE     = "isin_change"
    # Shares of a new company are credited; part of the parent's cost moves to them
    DEMERGER        = "demerger"
    # The company is absorbed into another: shares convert at the multiplier,
    # fractions are paid in cash, cost carries over
    MERGER          = "merger"
    # Only the trading symbol changes (same ISIN, quantity and cost)
    SYMBOL_CHANGE   = "symbol_change"

    ALL = (SPLIT, BONUS, SPLIT_AND_BONUS, ISIN_CHANGE, DEMERGER, MERGER, SYMBOL_CHANGE)


# Verified actions for stocks in the Zerodha account. Seeded by
# scripts/seed_corporate_actions.py.
# - split / bonus / isin_change: multiplier = shares held after the ex-date for
#   each share held before it; total cost is unchanged.
# - bonus: only whole bonus shares are credited (fractions are paid in cash). For
#   tax the bonus shares are a new lot with nil cost, acquired on the ex-date; the
#   original shares keep their cost and dates.
# - merger: multiplier = shares of the acquirer per share held; whole shares
#   only (fractions paid in cash); new_isin / new_symbol = the acquirer.
# - demerger: multiplier = new-company shares per parent share (fractions are
#   paid in cash); cost_share = fraction of the parent's cost that moves to the
#   new company, as published by the company. It is a share of the cost held
#   before the ex-date, so a parent that splits into several companies on one
#   date has one row per new company, each with its published percentage.
# - symbol_change: new_symbol replaces symbol; multiplier is 1.
KNOWN_CORPORATE_ACTIONS = (
    {
        "symbol": "LTIM", "old_isin": "INE214T01019", "new_isin": None, "new_symbol": "LTM",
        "ex_date": date(2026, 2, 27), "action_type": CorporateActionType.SYMBOL_CHANGE, "multiplier": "1",
        "notes": "NSE symbol changed from LTIM to LTM on 27 Feb 2026; company renamed LTM Limited.",
    },
    {
        "symbol": "VEDL", "old_isin": "INE205A01025", "new_isin": "INE704J01044", "new_symbol": "VOGL",
        "ex_date": date(2026, 4, 30), "action_type": CorporateActionType.DEMERGER, "multiplier": "1",
        "cost_share": "0.2149",
        "notes": "Vedanta demerger: 1 Vedanta Oil and Gas share per Vedanta share. 21.49% of cost.",
    },
    {
        "symbol": "VEDL", "old_isin": "INE205A01025", "new_isin": "INE694L01019", "new_symbol": "VEDPOWER",
        "ex_date": date(2026, 4, 30), "action_type": CorporateActionType.DEMERGER, "multiplier": "1",
        "cost_share": "0.1223",
        "notes": "Vedanta demerger: 1 Vedanta Power share per Vedanta share. 12.23% of cost.",
    },
    {
        "symbol": "VEDL", "old_isin": "INE205A01025", "new_isin": "INE1CDF01017", "new_symbol": "VAML",
        "ex_date": date(2026, 4, 30), "action_type": CorporateActionType.DEMERGER, "multiplier": "1",
        "cost_share": "0.0715",
        "notes": "Vedanta demerger: 1 Vedanta Aluminium Metal share per Vedanta share. 7.15% of cost.",
    },
    {
        "symbol": "VEDL", "old_isin": "INE205A01025", "new_isin": "INE1CLE01013", "new_symbol": "VISL",
        "ex_date": date(2026, 4, 30), "action_type": CorporateActionType.DEMERGER, "multiplier": "1",
        "cost_share": "0.0679",
        "notes": "Vedanta demerger: 1 Vedanta Iron and Steel share per Vedanta share. 6.79% of cost; "
                 "Vedanta keeps 52.34%. Record date 1 May 2026.",
    },
    {
        "symbol": "HDFC", "old_isin": "INE001A01036", "new_isin": "INE040A01034", "new_symbol": "HDFCBANK",
        "ex_date": date(2023, 7, 13), "action_type": CorporateActionType.MERGER, "multiplier": "1.68",
        "notes": "HDFC Ltd merged into HDFC Bank: 42 HDFCBANK shares per 25 HDFC (fractions paid in cash).",
    },
    {
        "symbol": "DRAGARWQ", "old_isin": "INE934C01018", "new_isin": "INE943P01029", "new_symbol": "AGARWALEYE",
        "ex_date": date(2026, 11, 18), "action_type": CorporateActionType.MERGER, "multiplier": "11.5",
        "notes": "Dr. Agarwal's Eye Hospital amalgamated into Dr. Agarwal's Health Care: 23 AGARWALEYE shares "
                 "per 2 DRAGARWQ (fractions paid in cash). Effective 1 Nov 2026, record date 18 Nov 2026.",
    },
    {
        "symbol": "TATAMTRDVR", "old_isin": "IN9155A01020", "new_isin": "INE155A01022", "new_symbol": "TATAMOTORS",
        # The ratio is 7 per 10, which turns the 131 DVR shares in the tradebooks into 91. The
        # account actually held 112 Tata Motors shares at the Oct 2025 demerger (24 bought plus 88
        # from the conversion): its later sales of 112 TMCV and 122 TMPV emptied both holdings.
        # The multiplier is set so the conversion credits those 88 shares, with all the DVR cost.
        "ex_date": date(2024, 9, 1), "action_type": CorporateActionType.MERGER, "multiplier": "0.671757",
        "notes": ("Tata Motors DVR shares converted, 7 ordinary per 10 DVR (fractions paid in cash). "
                  "Set to credit the 88 shares the account received (from its later TMCV / TMPV sales)."),
    },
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
        "symbol": "CONCOR", "old_isin": "INE111A01025", "new_isin": None,
        "ex_date": date(2025, 7, 4), "action_type": CorporateActionType.BONUS, "multiplier": "1.25",
        "notes": "Bonus 1:4 (1 new share for every 4 held). Record date 4 Jul 2025, allotted 7 Jul 2025. "
                 "Fractions paid in cash.",
    },
    {
        "symbol": "REDINGTON", "old_isin": "INE891D01026", "new_isin": None,
        "ex_date": date(2021, 8, 18), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1 (1 new share for each share held). Ex-date 18 Aug 2021, record date 20 Aug 2021.",
    },
    {
        "symbol": "BPCL", "old_isin": "INE029A01011", "new_isin": None,
        "ex_date": date(2024, 6, 21), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1 (1 new share for each share held). Ex-date 21 Jun 2024, record date 22 Jun 2024.",
    },
    {
        "symbol": "WIPRO", "old_isin": "INE075A01022", "new_isin": None,
        "ex_date": date(2024, 12, 3), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1 (1 new share for each share held). Record date 3 Dec 2024.",
    },
    {
        "symbol": "NMDC", "old_isin": "INE584A01023", "new_isin": None,
        "ex_date": date(2024, 12, 27), "action_type": CorporateActionType.BONUS, "multiplier": "3",
        "notes": "Bonus 2:1 (2 new shares for each share held). Record date 27 Dec 2024.",
    },
    {
        "symbol": "MAZDOCK", "old_isin": "INE249Z01012", "new_isin": "INE249Z01020",
        "ex_date": date(2024, 12, 27), "action_type": CorporateActionType.SPLIT, "multiplier": "2",
        "notes": "Split 1:2, face value Rs 10 to Rs 5. Record date 27 Dec 2024.",
    },
    {
        "symbol": "HDFCBANK", "old_isin": "INE040A01034", "new_isin": None,
        "ex_date": date(2025, 8, 26), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1 (1 new share for each share held). Ex-date 26 Aug 2025, record date 27 Aug 2025.",
    },
    {
        "symbol": "KIRLPNU", "old_isin": "INE811A01020", "new_isin": None,
        "ex_date": date(2026, 8, 18), "action_type": CorporateActionType.SPLIT, "multiplier": "2",
        "notes": "Split 1:2, face value Rs 2 to Re 1. Record date 18 Aug 2026.",
    },
    {
        "symbol": "GOODLUCK", "old_isin": "INE127I01024", "new_isin": None,
        "ex_date": date(2026, 8, 21), "action_type": CorporateActionType.BONUS, "multiplier": "3",
        "notes": "Bonus 2:1 (2 new shares for each share held). Record date 21 Aug 2026.",
    },
    {
        "symbol": "ECLERX", "old_isin": "INE738I01010", "new_isin": None,
        "ex_date": date(2026, 3, 13), "action_type": CorporateActionType.BONUS, "multiplier": "2",
        "notes": "Bonus 1:1 (1 new share for each share held). Record date 13 Mar 2026.",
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
    DUPLICATE       = "A corporate action for ISIN {isin} on {ex_date} (new ISIN {new_isin}) already exists."
    BAD_SYMBOL_CHANGE = "A symbol change needs new_symbol and multiplier 1."
    BAD_MULTIPLIER  = "multiplier must be greater than zero."
    BAD_MERGER      = "A merger needs new_isin and new_symbol (the acquiring company)."
    BAD_DEMERGER    = "A demerger needs new_isin, new_symbol and cost_share between 0 and 1."
    UNLINKED_ISINS  = (
        "{symbol} was traded under more than one ISIN ({isins}). This usually means a split, "
        "bonus or ISIN change that is not recorded. Quantities were added together without "
        "adjustment; add the corporate action (POST /api/stocks/corporate-actions) and re-import."
    )
