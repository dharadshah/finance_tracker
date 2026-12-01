"""Loading corporate actions and resolving ISINs across ISIN changes."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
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
    return [
        CorporateActionEvent(
            symbol=r.symbol, old_isin=r.old_isin, new_isin=r.new_isin, ex_date=r.ex_date,
            multiplier=Decimal(r.multiplier), action_type=r.action_type, new_symbol=r.new_symbol,
            cost_share=Decimal(r.cost_share) if r.cost_share is not None else None,
        )
        for r in rows
    ]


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
