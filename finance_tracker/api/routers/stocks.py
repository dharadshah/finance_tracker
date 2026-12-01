from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from pydantic import BaseModel
from datetime import date
from sqlalchemy import select
import tempfile, os
from pathlib import Path
from finance_tracker.services.stock_price_fetcher import StockPriceFetcher

from finance_tracker.database import get_session
from finance_tracker.models.investment import StockTransaction, StockHolding, StockPriceHistory
from finance_tracker.models.account import Account
from finance_tracker.services.stock_import_service import StockImportService, stock_key
from finance_tracker.services.corporate_actions import isin_successors, load_corporate_actions
from finance_tracker.models.corporate_action import StockCorporateAction
from finance_tracker.constants.corporate_actions import CorporateActionMessages, CorporateActionType
from decimal import Decimal
from pydantic import Field
from finance_tracker.constants.stock_import import StockImportMessages
from finance_tracker.services.xirr import xirr as calculate_xirr

router = APIRouter(prefix="/api/stocks", tags=["stocks"])


class StockFileImportResponse(BaseModel):
    filename:           str
    rows_read:          int
    inserted:           int
    already_imported:   int
    duplicates_in_file: int
    conflicts:          int
    skipped_segment:    int
    invalid:            int
    skipped:            int
    period_start:       date | None
    period_end:         date | None
    warnings:           list[str]
    errors:             list[str]


class StockImportSummaryResponse(BaseModel):
    transactions_inserted: int
    transactions_skipped: int
    holdings_updated: int
    symbols_count: int
    period_start: date | None
    period_end: date | None
    warnings: list[str]
    errors: list[str]
    success: bool
    files: list[StockFileImportResponse]


class StockHoldingResponse(BaseModel):
    id: int
    symbol: str
    exchange: str
    company_name: str | None
    quantity: float
    avg_buy_price: float
    invested_value: float
    current_price: float | None
    current_value: float | None
    pnl: float | None
    pnl_pct: float | None
    xirr: float | None
    last_updated: date
    sector: str | None = None          # from the Sector Allocation tab (suggested or set by you)

    model_config = {"from_attributes": True}


class StockTransactionResponse(BaseModel):
    id: int
    symbol: str
    exchange: str
    trade_date: date
    trade_type: str
    quantity: float
    price: float
    amount: float
    trade_id: str

    model_config = {"from_attributes": True}


class PriceUpdateRequest(BaseModel):
    prices: dict[str, float]  # symbol -> price


@router.post("/import", response_model=StockImportSummaryResponse)
async def import_tradebook(
    account_id: int = Form(...),
    files: list[UploadFile] | None = File(None),
    file: UploadFile | None = File(None),
):
    """
    Import one or more Zerodha tradebook CSVs. Overlapping date ranges are fine:
    trades already stored, or repeated across the uploaded files, are skipped.
    """
    uploads = list(files or []) + ([file] if file else [])
    if not uploads:
        raise HTTPException(status_code=400, detail=StockImportMessages.NO_FILES)

    tmp_paths: list[tuple[Path, str]] = []
    try:
        for upload in uploads:
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(upload.filename).suffix) as tmp:
                tmp.write(await upload.read())
            tmp_paths.append((Path(tmp.name), upload.filename))
        summary = StockImportService().import_files(tmp_paths, account_id=account_id)
    finally:
        for path, _ in tmp_paths:
            os.unlink(path)

    return StockImportSummaryResponse(
        transactions_inserted=summary.transactions_inserted,
        transactions_skipped=summary.transactions_skipped,
        holdings_updated=summary.holdings_updated,
        symbols_count=summary.symbols_count,
        period_start=summary.period_start,
        period_end=summary.period_end,
        warnings=summary.warnings,
        errors=summary.errors,
        success=summary.success,
        files=[
            StockFileImportResponse(**{k: v for k, v in vars(f).items()}, skipped=f.skipped)
            for f in summary.files
        ],
    )


@router.get("/holdings", response_model=list[StockHoldingResponse])
def list_holdings(owner: str | None = None):
    with get_session() as session:
        stmt = select(StockHolding)
        if owner:
            account_ids = [
                a.id for a in session.execute(
                    select(Account).where(Account.owner == owner)
                ).scalars().all()
            ]
            stmt = stmt.where(StockHolding.account_id.in_(account_ids))

        holdings = session.execute(
            stmt.order_by(StockHolding.symbol)
        ).scalars().all()

        # Get latest prices
        price_map = {}
        for h in holdings:
            latest = session.execute(
                select(StockPriceHistory).where(
                    StockPriceHistory.symbol == h.symbol,
                    StockPriceHistory.exchange == h.exchange,
                ).order_by(StockPriceHistory.price_date.desc()).limit(1)
            ).scalar()
            if latest:
                price_map[(h.symbol, h.exchange)] = float(latest.close_price)

        # Load transactions for XIRR
        all_txns = session.execute(
            select(StockTransaction).order_by(StockTransaction.trade_date)
        ).scalars().all()

        # Trades for one stock can be on NSE and BSE, so group by ISIN
        from collections import defaultdict
        txn_map = defaultdict(list)
        key_by_symbol: dict[str, str] = {}
        isin_by_symbol = {t.symbol: t.isin for t in all_txns if t.isin}
        successors = isin_successors(load_corporate_actions(session))
        for t in all_txns:
            isin = t.isin or isin_by_symbol.get(t.symbol)
            key = stock_key(successors.get(isin, isin), t.symbol)
            txn_map[key].append(t)
            key_by_symbol[t.symbol] = key

        from finance_tracker.services.stock_sectors import SectorResolver
        sectors = SectorResolver(session)

        result = []
        today = date.today()
        for h in holdings:
            invested = float(h.quantity) * float(h.avg_buy_price)
            current_price = price_map.get((h.symbol, h.exchange))
            current_value = float(h.quantity) * current_price if current_price else None
            pnl = current_value - invested if current_value is not None else None
            pnl_pct = (pnl / invested * 100) if pnl is not None and invested > 0 else None

            # XIRR
            txns = txn_map.get(key_by_symbol.get(h.symbol, ''), [])
            cashflows = []
            for t in txns:
                if t.trade_type == "buy":
                    cashflows.append((t.trade_date, -float(t.quantity * t.price)))
                elif t.trade_type == "sell":
                    cashflows.append((t.trade_date, float(t.quantity * t.price)))
            if cashflows and current_value:
                cashflows.append((today, current_value))
            xirr_value = calculate_xirr(cashflows) if len(cashflows) >= 2 else None

            result.append(StockHoldingResponse(
                id=h.id,
                symbol=h.symbol,
                exchange=h.exchange,
                company_name=h.company_name,
                quantity=float(h.quantity),
                avg_buy_price=float(h.avg_buy_price),
                invested_value=invested,
                current_price=current_price,
                current_value=current_value,
                pnl=pnl,
                pnl_pct=pnl_pct,
                xirr=xirr_value,
                last_updated=h.last_updated,
                sector=sectors.resolve(h.symbol)[0],
            ))
        return result


@router.get("/transactions", response_model=list[StockTransactionResponse])
def list_transactions(symbol: str | None = None, owner: str | None = None):
    with get_session() as session:
        stmt = select(StockTransaction).order_by(StockTransaction.trade_date.desc())
        if symbol:
            stmt = stmt.where(StockTransaction.symbol == symbol)
        if owner:
            account_ids = [
                a.id for a in session.execute(
                    select(Account).where(Account.owner == owner)
                ).scalars().all()
            ]
            stmt = stmt.where(StockTransaction.account_id.in_(account_ids))
        txns = session.execute(stmt).scalars().all()
        return [StockTransactionResponse(
            id=t.id,
            symbol=t.symbol,
            exchange=t.exchange,
            trade_date=t.trade_date,
            trade_type=t.trade_type,
            quantity=float(t.quantity),
            price=float(t.price),
            amount=float(t.quantity * t.price),
            trade_id=t.trade_id,
        ) for t in txns]


@router.post("/prices", response_model=dict)
def update_prices(payload: PriceUpdateRequest):
    """Manually update current prices for stocks."""
    with get_session() as session:
        today = date.today()
        updated = 0
        for symbol, price in payload.prices.items():
            # Find exchange for this symbol
            holding = session.execute(
                select(StockHolding).where(StockHolding.symbol == symbol)
            ).scalar()
            if not holding:
                continue
            existing = session.execute(
                select(StockPriceHistory).where(
                    StockPriceHistory.symbol == symbol,
                    StockPriceHistory.exchange == holding.exchange,
                    StockPriceHistory.price_date == today,
                )
            ).scalar()
            if existing:
                existing.close_price = price
            else:
                session.add(StockPriceHistory(
                    symbol=symbol,
                    exchange=holding.exchange,
                    price_date=today,
                    close_price=price,
                ))
            updated += 1
        session.flush()
    return {"message": f"Updated prices for {updated} stocks"}

class PriceFetchSummary(BaseModel):
    fetched: int
    failed: int
    already_current: int
    errors: list[str]

@router.post("/prices/refresh", response_model=PriceFetchSummary)
def refresh_prices():
    with get_session() as session:
        fetcher = StockPriceFetcher()
        summary = fetcher.fetch_and_store(session)
        return PriceFetchSummary(**summary)

# ------------------------------------------------------------------
# Corporate actions and holdings rebuild
# ------------------------------------------------------------------

class CorporateActionIn(BaseModel):
    symbol:      str
    old_isin:    str
    new_isin:    str | None = None
    ex_date:     date
    action_type: str = Field(pattern=f"^({'|'.join(CorporateActionType.ALL)})$")
    multiplier:  float
    new_symbol:  str | None = None
    cost_share:  float | None = None
    notes:       str | None = None


class CorporateActionOut(CorporateActionIn):
    id: int
    model_config = {"from_attributes": True}


class RebuildHoldingsResponse(BaseModel):
    account_id: int
    holdings:   int
    warnings:   list[str]


def _rebuild_all_stock_accounts() -> None:
    with get_session() as session:
        account_ids = session.execute(select(StockTransaction.account_id).distinct()).scalars().all()
    service = StockImportService()
    for account_id in account_ids:
        service.rebuild_holdings(account_id)


@router.get("/corporate-actions", response_model=list[CorporateActionOut])
def list_corporate_actions():
    with get_session() as session:
        rows = session.execute(
            select(StockCorporateAction).order_by(StockCorporateAction.ex_date)
        ).scalars().all()
        return [CorporateActionOut.model_validate(r) for r in rows]


@router.post("/corporate-actions", response_model=CorporateActionOut, status_code=201)
def create_corporate_action(payload: CorporateActionIn):
    """Record a split, bonus or ISIN change, then rebuild stock holdings."""
    if payload.multiplier <= 0:
        raise HTTPException(status_code=400, detail=CorporateActionMessages.BAD_MULTIPLIER)
    if payload.action_type == CorporateActionType.MERGER and not (payload.new_isin and payload.new_symbol):
        raise HTTPException(status_code=400, detail=CorporateActionMessages.BAD_MERGER)
    if payload.action_type == CorporateActionType.DEMERGER and not (
        payload.new_isin and payload.new_symbol
        and payload.cost_share is not None and 0 < payload.cost_share < 1
    ):
        raise HTTPException(status_code=400, detail=CorporateActionMessages.BAD_DEMERGER)
    if payload.action_type == CorporateActionType.SYMBOL_CHANGE and not (
        payload.new_symbol and payload.multiplier == 1
    ):
        raise HTTPException(status_code=400, detail=CorporateActionMessages.BAD_SYMBOL_CHANGE)
    with get_session() as session:
        exists = session.execute(
            select(StockCorporateAction).where(
                StockCorporateAction.old_isin == payload.old_isin,
                StockCorporateAction.ex_date == payload.ex_date,
                StockCorporateAction.new_isin.is_(payload.new_isin) if payload.new_isin is None
                else StockCorporateAction.new_isin == payload.new_isin,
            )
        ).scalar()
        if exists:
            raise HTTPException(status_code=409, detail=CorporateActionMessages.DUPLICATE.format(
                isin=payload.old_isin, ex_date=payload.ex_date, new_isin=payload.new_isin))
        row = StockCorporateAction(
            **payload.model_dump(exclude={"multiplier", "cost_share"}),
            multiplier=Decimal(str(payload.multiplier)),
            cost_share=Decimal(str(payload.cost_share)) if payload.cost_share is not None else None,
        )
        session.add(row)
        session.flush()
        out = CorporateActionOut.model_validate(row)
    _rebuild_all_stock_accounts()
    return out


@router.delete("/corporate-actions/{action_id}", status_code=204)
def delete_corporate_action(action_id: int):
    with get_session() as session:
        row = session.get(StockCorporateAction, action_id)
        if row is None:
            raise HTTPException(status_code=404, detail=CorporateActionMessages.NOT_FOUND.format(action_id=action_id))
        session.delete(row)
    _rebuild_all_stock_accounts()


@router.post("/holdings/rebuild", response_model=RebuildHoldingsResponse)
def rebuild_holdings(account_id: int):
    """Rebuild holdings from stored trades and corporate actions, and list any warnings."""
    count, warnings = StockImportService().rebuild_holdings(account_id)
    return RebuildHoldingsResponse(account_id=account_id, holdings=count, warnings=warnings)


# ------------------------------------------------------------------
# Sector allocation (targets on the invested amount)
# ------------------------------------------------------------------

class SectorTargetsRequest(BaseModel):
    targets: dict[str, float]          # sector -> % of invested amount; must add up to 100


class StockSectorRequest(BaseModel):
    sector: str | None = None          # None goes back to the suggested sector


@router.get("/sector-allocation")
def get_sector_allocation(owner: str = "Dhara"):
    """Target, invested share, gap and current value per sector, plus each stock's sector."""
    from finance_tracker.services.stock_sectors import (
        load_sector_targets, load_stock_positions, sector_allocation)
    with get_session() as session:
        targets = load_sector_targets(session, owner)
        positions = load_stock_positions(session, owner)
    return sector_allocation(owner, positions, targets)


@router.put("/sector-targets")
def put_sector_targets(req: SectorTargetsRequest, owner: str = "Dhara"):
    """Save the planned sector allocation (all sectors, adding up to 100)."""
    from finance_tracker.services.stock_sectors import SectorTargetError, save_sector_targets
    try:
        with get_session() as session:
            save_sector_targets(session, owner, req.targets)
    except SectorTargetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_sector_allocation(owner)


@router.put("/sector-assignments/{symbol}")
def put_stock_sector(symbol: str, req: StockSectorRequest, owner: str = "Dhara"):
    """Set the sector a stock counts toward (sector null = back to the suggestion)."""
    from finance_tracker.services.stock_sectors import SectorTargetError, set_stock_sector
    try:
        with get_session() as session:
            set_stock_sector(session, symbol, req.sector)
    except SectorTargetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_sector_allocation(owner)

