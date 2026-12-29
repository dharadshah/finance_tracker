"""
Seed script: records known stock splits and bonuses (KNOWN_CORPORATE_ACTIONS in
constants/corporate_actions.py) and rebuilds stock holdings.
Safe to run multiple times: adds missing actions and updates the multiplier, cost
share and notes of existing ones when the constants changed.

Run with the backend stopped:
    poetry run python scripts/seed_corporate_actions.py
"""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select  # noqa: E402

from finance_tracker.constants.corporate_actions import KNOWN_CORPORATE_ACTIONS  # noqa: E402
from finance_tracker.database import engine, get_session, init_db  # noqa: E402
from finance_tracker.models.corporate_action import StockCorporateAction  # noqa: E402
from finance_tracker.models.investment import StockTransaction  # noqa: E402
from finance_tracker.services.corporate_actions import upgrade_action_key  # noqa: E402
from finance_tracker.services.stock_import_service import StockImportService  # noqa: E402


def seed() -> None:
    engine.echo = False
    init_db()
    if upgrade_action_key(engine):
        print("Corporate actions table upgraded: one row per new company in a demerger")
    added = updated = skipped = 0
    with get_session() as session:
        existing = {(r.old_isin, r.ex_date, r.new_isin): r
                    for r in session.execute(select(StockCorporateAction)).scalars()}
        for action in KNOWN_CORPORATE_ACTIONS:
            row = existing.get((action["old_isin"], action["ex_date"], action.get("new_isin")))
            if row is not None:
                multiplier = Decimal(action["multiplier"])
                cost_share = Decimal(action["cost_share"]) if action.get("cost_share") else None
                if (Decimal(row.multiplier) != multiplier or row.notes != action.get("notes")
                        or (row.cost_share is None) != (cost_share is None)
                        or (cost_share is not None and Decimal(row.cost_share) != cost_share)):
                    row.multiplier, row.cost_share, row.notes = multiplier, cost_share, action.get("notes")
                    updated += 1
                else:
                    skipped += 1
                continue
            session.add(StockCorporateAction(**{
                **action,
                "multiplier": Decimal(action["multiplier"]),
                "cost_share": Decimal(action["cost_share"]) if action.get("cost_share") else None,
            }))
            added += 1
        account_ids = session.execute(select(StockTransaction.account_id).distinct()).scalars().all()
    print(f"Corporate actions added: {added}, updated: {updated}, already present: {skipped}")

    service = StockImportService()
    for account_id in account_ids:
        count, warnings = service.rebuild_holdings(account_id)
        print(f"Account {account_id}: {count} holdings, {len(warnings)} warnings")
        for w in warnings:
            print(f"  - {w}")


if __name__ == "__main__":
    seed()
