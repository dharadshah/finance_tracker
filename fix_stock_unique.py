"""
One-time fix: rebuild stock_transactions with the new unique key
(account_id, exchange, trade_date, trade_id) instead of trade_id alone.

Exchange trade numbers repeat across days and between NSE and BSE, so the old
key could silently drop real trades once several years are imported.
Existing rows are copied across unchanged.

Run from C:\\finance_tracker\\finance_tracker with the backend stopped:
    poetry run python fix_stock_unique.py
"""

import sqlite3

DB = "data/finance_tracker.db"
TABLE = "stock_transactions"
OLD = f"{TABLE}_old"
NEW_KEY = "UNIQUE (account_id, exchange, trade_date, trade_id)"

c = sqlite3.connect(DB)
current_sql = c.execute(
    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
).fetchone()[0]
print("Current table definition:\n", current_sql, "\n")

if NEW_KEY in current_sql:
    print("Table already has the new unique key. Nothing to do.")
    raise SystemExit(0)

before = c.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]

c.execute(f"ALTER TABLE {TABLE} RENAME TO {OLD}")
for (name,) in c.execute(
    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (OLD,)
).fetchall():
    c.execute(f'DROP INDEX "{name}"')
c.commit()
c.close()

# Recreate the table from the updated model
from finance_tracker.database import init_db  # noqa: E402
init_db()

c = sqlite3.connect(DB)
new_sql = c.execute(
    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
).fetchone()[0]
if NEW_KEY not in new_sql:
    c.close()
    raise SystemExit(
        "The new table does not have the new unique key. Check models/investment.py, then restore with:\\n"
        f"  DROP TABLE {TABLE}; ALTER TABLE {OLD} RENAME TO {TABLE};"
    )

old_cols = [r[1] for r in c.execute(f"PRAGMA table_info({OLD})")]
new_cols = {r[1] for r in c.execute(f"PRAGMA table_info({TABLE})")}
cols = ", ".join(col for col in old_cols if col in new_cols)
c.execute(f"INSERT INTO {TABLE} ({cols}) SELECT {cols} FROM {OLD}")
c.execute(f"DROP TABLE {OLD}")
c.commit()

after = c.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
print("New table definition:\n", new_sql, "\n")
print(f"Rows before: {before}, rows after: {after}")
c.close()
