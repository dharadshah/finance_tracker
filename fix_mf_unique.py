"""
One-time fix: rebuild mf_transactions without the uq_mf_txn unique constraint.

The constraint (folio_number, txn_date, order_type, units) rejects genuine
repeated transactions, such as several identical SWP sells on one day.
Existing rows (the NJ India redemptions) are copied across unchanged.

Run from C:\\finance_tracker\\finance_tracker with the backend stopped,
after removing the UniqueConstraint line from MFTransaction in models/investment.py:
    poetry run python fix_mf_unique.py
"""

import sqlite3

DB = "data/finance_tracker.db"

c = sqlite3.connect(DB)
current_sql = c.execute(
    "SELECT sql FROM sqlite_master WHERE type='table' AND name='mf_transactions'"
).fetchone()[0]
print("Current table definition:\n", current_sql, "\n")

if "UNIQUE" not in current_sql.upper():
    print("No unique constraint found. Nothing to do.")
    raise SystemExit(0)

before = c.execute("SELECT COUNT(*) FROM mf_transactions").fetchone()[0]

# Move the old table aside and drop its named indexes (index names are global in SQLite)
c.execute("ALTER TABLE mf_transactions RENAME TO mf_transactions_old")
named_indexes = c.execute(
    "SELECT name FROM sqlite_master WHERE type='index' "
    "AND tbl_name='mf_transactions_old' AND sql IS NOT NULL"
).fetchall()
for (name,) in named_indexes:
    c.execute(f'DROP INDEX "{name}"')
c.commit()
c.close()

# Recreate mf_transactions from the updated model (no unique constraint)
from finance_tracker.database import init_db  # noqa: E402
init_db()

c = sqlite3.connect(DB)
new_sql = c.execute(
    "SELECT sql FROM sqlite_master WHERE type='table' AND name='mf_transactions'"
).fetchone()[0]
if "UNIQUE" in new_sql.upper():
    c.close()
    raise SystemExit(
        "The new table still has a UNIQUE constraint. Remove the UniqueConstraint "
        "line from MFTransaction in models/investment.py, then restore by running:\n"
        "  DROP TABLE mf_transactions; ALTER TABLE mf_transactions_old RENAME TO mf_transactions;"
    )

old_cols = [r[1] for r in c.execute("PRAGMA table_info(mf_transactions_old)")]
new_cols = {r[1] for r in c.execute("PRAGMA table_info(mf_transactions)")}
cols = [col for col in old_cols if col in new_cols]
col_list = ", ".join(cols)
c.execute(
    f"INSERT INTO mf_transactions ({col_list}) SELECT {col_list} FROM mf_transactions_old"
)
c.execute("DROP TABLE mf_transactions_old")
c.commit()

after = c.execute("SELECT COUNT(*) FROM mf_transactions").fetchone()[0]
print("New table definition:\n", new_sql, "\n")
print(f"Rows before: {before}, rows after: {after}")
c.close()