"""Loading corporate actions and resolving ISINs across ISIN changes."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.orm import Session

from finance_tracker.constants.corporate_actions import CorporateActionType
from finance_tracker.models.corporate_action import StockCorporateAction


@dataclass(frozen=True)
class CorporateActionEvent:
    symbol:      str
    old_isin:    str
    new_isin:    str | None
    ex_date:     date
    multiplier:  Decimal
    action_type: str = CorporateActionType.SPLIT
    new_symbol:  str | None = None
    cost_share:  Decimal | None = None
    # Demerger: fraction of the parent's cost *still held* when this row is applied.
    # Equals cost_share unless several demergers share one ex-date.
    remaining_cost_share: Decimal | None = None

    @property
    def is_symbol_change(self) -> bool:
        return self.action_type == CorporateActionType.SYMBOL_CHANGE

    @property
    def is_demerger(self) -> bool:
        return self.action_type == CorporateActionType.DEMERGER

    @property
    def is_merger(self) -> bool:
        return self.action_type == CorporateActionType.MERGER

    @property
    def is_bonus(self) -> bool:
        return self.action_type == CorporateActionType.BONUS


def load_corporate_actions(session: Session) -> list[CorporateActionEvent]:
    rows = session.execute(
        select(StockCorporateAction).order_by(StockCorporateAction.ex_date, StockCorporateAction.id)
    ).scalars().all()
    remaining = remaining_cost_shares(rows)
    return [
        CorporateActionEvent(
            symbol=r.symbol, old_isin=r.old_isin, new_isin=r.new_isin, ex_date=r.ex_date,
            multiplier=Decimal(r.multiplier), action_type=r.action_type, new_symbol=r.new_symbol,
            cost_share=Decimal(r.cost_share) if r.cost_share is not None else None,
            remaining_cost_share=share,
        )
        for r, share in zip(rows, remaining)
    ]


def remaining_cost_shares(rows) -> list[Decimal | None]:
    """
    Published demerger cost shares are fractions of the cost held before the
    ex-date. Demergers are applied one row at a time, each taking cost from what
    is left, so convert each share to a fraction of the remaining cost.
    rows must be in the order they are applied; non-demerger rows give None.
    """
    taken: dict[tuple[str, date], Decimal] = {}
    out: list[Decimal | None] = []
    for r in rows:
        if r.action_type != CorporateActionType.DEMERGER or r.cost_share is None:
            out.append(None)
            continue
        key = (r.old_isin, r.ex_date)
        share = Decimal(r.cost_share)
        left = Decimal("1") - taken.get(key, Decimal("0"))
        out.append(share / left if left > 0 else Decimal("0"))
        taken[key] = taken.get(key, Decimal("0")) + share
    return out


def upgrade_action_key(engine: Engine) -> bool:
    """
    Older databases allow one action per (old ISIN, ex-date), which blocks a
    company demerging into several. Rebuild the table with the new key, keeping
    every row. Returns True when the table was rebuilt.
    """
    table = StockCorporateAction.__tablename__
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return False
    keys = [tuple(u["column_names"]) for u in insp.get_unique_constraints(table)]
    if ("old_isin", "ex_date") not in keys:
        return False
    columns = ", ".join(c.name for c in StockCorporateAction.__table__.columns)
    old = f"{table}_old"
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {table} RENAME TO {old}"))
        StockCorporateAction.__table__.create(conn)
        conn.execute(text(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {old}"))
        conn.execute(text(f"DROP TABLE {old}"))
    return True


def isin_successors(actions: list[CorporateActionEvent]) -> dict[str, str]:
    """old ISIN -> latest ISIN, following chains of ISIN changes. Demergers are
    excluded: the parent keeps its ISIN and the new company is a separate stock."""
    direct = {
        a.old_isin: a.new_isin for a in actions
        if a.new_isin and a.new_isin != a.old_isin and not a.is_demerger
    }
    resolved = {}
    for isin in direct:
        current, seen = isin, set()
        while current in direct and current not in seen:
            seen.add(current)
            current = direct[current]
        resolved[isin] = current
    return resolved
