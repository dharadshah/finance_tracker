"""
Seed script: saves the agreed category targets inside Indian equity
(SEED_CATEGORY_TARGETS in constants/category_targets.py). The backend also does
this at startup for owners with no targets; use --replace to overwrite saved ones.

    poetry run python scripts/seed_category_targets.py [--replace]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from finance_tracker.database import engine, get_session, init_db  # noqa: E402
from finance_tracker.services.category_targets import seed_category_targets  # noqa: E402


def seed(replace: bool = False) -> None:
    engine.echo = False
    init_db()
    with get_session() as session:
        for owner, saved in seed_category_targets(session, replace).items():
            if saved is None:
                print(f"{owner}: targets already saved, skipped (use --replace to overwrite)")
            else:
                print(f"{owner}: " + ", ".join(f"{b} {p:.0f}%" for b, p in saved.items()))


if __name__ == "__main__":
    seed(replace="--replace" in sys.argv)
