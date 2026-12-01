"""
Stock sector allocation: targets per sector (share of the invested amount), the
sector of each holding, and current allocation against the targets.

Invested = quantity x average buy price, the same as the Stocks page. Current
value uses the latest cached price (market data refresh, as on the Stock Analysis
page), then the older daily price table, else cost.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.stock_sectors import (
    DEFAULT_SYMBOL_SECTORS,
    SEED_SECTOR_TARGETS,
    TARGET_SUM,
    TARGET_SUM_TOLERANCE,
    UNASSIGNED,
    SectorMessages,
    SectorSource,
    StockSector,
)
from finance_tracker.models.account import Account
from finance_tracker.models.investment import StockHolding, StockPriceHistory
from finance_tracker.models.stock_sector import StockSectorAssignment, StockSectorTarget
from finance_tracker.services.market_data_service import MarketDataRepository, stock_key


class SectorTargetError(ValueError):
    """Targets or a sector that cannot be saved; the message says why."""


# -- targets ----------------------------------------------------------------------

def load_sector_targets(session: Session, owner: str) -> dict[str, float]:
    rows = session.execute(select(StockSectorTarget).where(StockSectorTarget.owner == owner)).scalars()
    return {r.sector: float(r.target_pct) for r in rows}


def save_sector_targets(session: Session, owner: str, targets: dict[str, float]) -> dict[str, float]:
    """Replace the owner's targets; all sectors not given are 0; the total must be 100."""
    clean: dict[str, float] = {}
    for sector, value in targets.items():
        if sector not in StockSector.ALL:
            raise SectorTargetError(SectorMessages.UNKNOWN_SECTOR.format(
                sector=sector, options=", ".join(StockSector.ALL)))
        pct = float(value)
        if not 0 <= pct <= 100:
            raise SectorTargetError(SectorMessages.BAD_PCT.format(sector=sector, value=value))
        clean[sector] = pct
    for sector in StockSector.ALL:
        clean.setdefault(sector, 0.0)
    total = sum(clean.values())
    if abs(total - TARGET_SUM) > TARGET_SUM_TOLERANCE:
        raise SectorTargetError(SectorMessages.BAD_SUM.format(total=total))
    existing = {r.sector: r for r in session.execute(
        select(StockSectorTarget).where(StockSectorTarget.owner == owner)).scalars()}
    now = datetime.now()
    for sector, pct in clean.items():
        row = existing.get(sector) or StockSectorTarget(owner=owner, sector=sector)
        row.target_pct, row.updated_at = Decimal(str(round(pct, 2))), now
        session.add(row)
    return clean


def seed_sector_targets(session: Session) -> dict[str, dict[str, float] | None]:
    """Save SEED_SECTOR_TARGETS for owners with none. Runs at app startup."""
    out: dict[str, dict[str, float] | None] = {}
    for owner, targets in SEED_SECTOR_TARGETS.items():
        out[owner] = None if load_sector_targets(session, owner) else save_sector_targets(session, owner, targets)
    return out


# -- sector of each symbol ----------------------------------------------------------

class SectorResolver:
    def __init__(self, session: Session):
        self._user = {r.symbol.upper(): r.sector for r in session.execute(select(StockSectorAssignment)).scalars()}

    def resolve(self, symbol: str) -> tuple[str, str]:
        """(sector, source)."""
        sym = symbol.upper()
        if sym in self._user:
            return self._user[sym], SectorSource.USER
        if sym in DEFAULT_SYMBOL_SECTORS:
            return DEFAULT_SYMBOL_SECTORS[sym], SectorSource.DEFAULT
        return UNASSIGNED, SectorSource.NONE


def set_stock_sector(session: Session, symbol: str, sector: str | None) -> None:
    """Save the sector for a symbol; None (or the suggested sector) goes back to the suggestion."""
    sym = symbol.upper().strip()
    if sector is not None and sector not in StockSector.ALL:
        raise SectorTargetError(SectorMessages.UNKNOWN_SECTOR.format(
            sector=sector, options=", ".join(StockSector.ALL)))
    row = session.execute(select(StockSectorAssignment).where(StockSectorAssignment.symbol == sym)).scalar()
    if sector is None or sector == DEFAULT_SYMBOL_SECTORS.get(sym):
        if row is not None:
            session.delete(row)
        return
    if row is None:
        row = StockSectorAssignment(symbol=sym)
        session.add(row)
    row.sector, row.updated_at = sector, datetime.now()


# -- current allocation against targets ------------------------------------------------

@dataclass
class StockPosition:
    symbol:        str
    sector:        str
    sector_source: str
    quantity:      float
    avg_price:     float
    invested:      float
    price:         float | None
    price_date:    str | None
    current_value: float

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "sector": self.sector, "sector_source": self.sector_source,
                "quantity": round(self.quantity, 4), "avg_price": round(self.avg_price, 2),
                "invested": round(self.invested, 2), "price": None if self.price is None else round(self.price, 2),
                "price_date": self.price_date, "current_value": round(self.current_value, 2)}


@dataclass
class SectorRow:
    sector:        str
    target_pct:    float | None
    invested:      float = 0.0
    current_value: float = 0.0
    symbols:       list[str] = field(default_factory=list)


def load_stock_positions(session: Session, owner: str) -> list[StockPosition]:
    """One row per symbol (NSE and BSE holdings of the owner added together), largest invested first."""
    rows = session.execute(
        select(StockHolding).join(Account, Account.id == StockHolding.account_id).where(Account.owner == owner)
    ).scalars().all()
    by_symbol: dict[str, list[StockHolding]] = defaultdict(list)
    for h in rows:
        if float(h.quantity) > 0:
            by_symbol[h.symbol].append(h)
    prices = _latest_prices(session, list(by_symbol))
    sectors = SectorResolver(session)
    out = []
    for symbol, hs in by_symbol.items():
        qty = sum(float(h.quantity) for h in hs)
        invested = sum(float(h.quantity) * float(h.avg_buy_price) for h in hs)
        price, price_date = prices.get(symbol, (None, None))
        sector, source = sectors.resolve(symbol)
        out.append(StockPosition(symbol, sector, source, qty, invested / qty if qty else 0.0, invested,
                                 price, price_date, qty * price if price else invested))
    return sorted(out, key=lambda p: p.invested, reverse=True)


def _latest_prices(session: Session, symbols: list[str]) -> dict[str, tuple[float, str]]:
    out: dict[str, tuple[float, str]] = {}
    for r in session.execute(select(StockPriceHistory).where(StockPriceHistory.symbol.in_(symbols))
                             .order_by(StockPriceHistory.price_date)).scalars():
        out[r.symbol] = (float(r.close_price), r.price_date.isoformat())
    cached = MarketDataRepository(session).load_history([stock_key(s) for s in symbols])
    for s in symbols:
        pts = cached.get(stock_key(s)) or []
        if pts and (s not in out or pts[-1][0].isoformat() >= out[s][1]):
            out[s] = (pts[-1][1], pts[-1][0].isoformat())
    return out


def sector_allocation(owner: str, positions: list[StockPosition], targets: dict[str, float]) -> dict:
    total_invested = sum(p.invested for p in positions)
    total_value = sum(p.current_value for p in positions)
    rows = {s: SectorRow(s, targets.get(s) if targets else None) for s in StockSector.ALL}
    for p in positions:
        row = rows.setdefault(p.sector, SectorRow(p.sector, None))
        row.invested += p.invested
        row.current_value += p.current_value
        row.symbols.append(p.symbol)

    def pct(x, whole):
        return round(x / whole * 100, 2) if whole else 0.0

    sectors = []
    for r in rows.values():
        if r.sector == UNASSIGNED and not r.symbols:
            continue
        invested_pct = pct(r.invested, total_invested)
        sectors.append({
            "sector": r.sector,
            "target_pct": r.target_pct,
            "invested": round(r.invested, 2),
            "invested_pct": invested_pct,
            "gap_pct": None if r.target_pct is None else round(invested_pct - r.target_pct, 2),
            "gap_value": None if r.target_pct is None else round(r.invested - r.target_pct / 100 * total_invested, 2),
            "current_value": round(r.current_value, 2),
            "current_pct": pct(r.current_value, total_value),
            "stocks": len(r.symbols),
            "symbols": r.symbols,
        })
    return {
        "owner": owner,
        "basis": "Targets and gaps are on the invested amount (quantity x average buy price).",
        "targets_set": bool(targets),
        "total_invested": round(total_invested, 2),
        "total_current_value": round(total_value, 2),
        "sectors": sectors,
        "stocks": [p.as_dict() for p in positions],
        "sector_options": list(StockSector.ALL),
    }
