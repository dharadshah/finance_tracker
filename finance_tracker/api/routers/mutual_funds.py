import asyncio
import json
import logging
import queue

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from datetime import date
from decimal import Decimal
from sqlalchemy import select
import tempfile, os
from pathlib import Path
from finance_tracker.services.nav_fetcher import NAVFetcher, AMFI_URL
import httpx

from finance_tracker.database import get_session
from finance_tracker.models.investment import MFTransaction, MFHolding
from finance_tracker.services.mf_import_service import MFImportService
from finance_tracker.services.nav_fetcher import NAVFetcher
from finance_tracker.services.xirr import xirr as calculate_xirr


from finance_tracker.constants.advisor_tools import NavSource
from finance_tracker.services.fund_categories import FundCategoryResolver
from finance_tracker.services.fund_navs import FundNavResolver
from finance_tracker.services.portfolio_holdings import PortfolioHoldingsReader
from finance_tracker.api.cancellable import run_cancellable
from finance_tracker.constants.advisor_chat import STOPPED_STATUS_CODE
from finance_tracker.constants.agent_events import STREAM_MEDIA_TYPE, STREAM_POLL_SECONDS, AgentEventType
from finance_tracker.services.agent_events import AgentEvent
from finance_tracker.services.cancellation import registry as cancel_registry

logger = logging.getLogger(__name__)
from finance_tracker.services.market_data_service import MarketDataService


router = APIRouter(prefix="/api/mf", tags=["mutual_funds"])


class MFTransactionResponse(BaseModel):
    id:           int
    folio_number: str
    scheme_name:  str
    txn_date:     date
    units:        float
    amount:       float
    order_type:   str | None = None
    nav:          float | None = None
    current_nav:  float | None = None
    txn_type:     str | None = None
    direction:    str | None = None
    

    model_config = {"from_attributes": True}


class MFHoldingResponse(BaseModel):
    id:             int
    scheme_name:    str
    folio_number:   str
    units:          float
    avg_nav:        float
    invested_amount: float
    current_value:  float
    pnl:            float
    pnl_pct:        float
    xirr:           float | None = None
    sub_category:   str | None = None
    last_updated:   date
    current_nav:    float | None = None
    nav_date:       date | None = None      # None: no NAV stored, valued at cost
    nav_source:     str | None = None

    model_config = {"from_attributes": True}


class MFImportSummaryResponse(BaseModel):
    transactions_inserted: int
    transactions_skipped:  int
    holdings_updated:      int
    funds_count:           int
    period_start:          date | None
    period_end:            date | None
    warnings: list[str]
    errors:   list[str]
    success:  bool


class NJIndiaImportSummaryResponse(BaseModel):
    transactions_inserted: int
    transactions_skipped:  int
    statement_period:      str
    warnings: list[str]
    errors:   list[str]
    success:  bool


@router.post("/import", response_model=MFImportSummaryResponse)
async def import_kuvera(
    file: UploadFile = File(...),
    account_id: int = Form(...),
):
    suffix = Path(file.filename).suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        service = MFImportService()
        summary = service.import_csv(tmp_path, account_id=account_id)
    finally:
        os.unlink(tmp_path)

    return MFImportSummaryResponse(
        transactions_inserted=summary.transactions_inserted,
        transactions_skipped=summary.transactions_skipped,
        holdings_updated=summary.holdings_updated,
        funds_count=summary.funds_count,
        period_start=summary.period_start,
        period_end=summary.period_end,
        warnings=summary.warnings,
        errors=summary.errors,
        success=summary.success,
    )


@router.post("/import/nj-india", response_model=NJIndiaImportSummaryResponse)
async def import_nj_india(
    file: UploadFile = File(...),
    account_id: int = Form(None),
):
    suffix = Path(file.filename).suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        from finance_tracker.services.import_service import ImportService
        service = ImportService()
        summary = service.import_mf_transactions(
            file_path=tmp_path,
            parser_key="nj_india",
            account_id=account_id,
        )
    finally:
        os.unlink(tmp_path)

    return NJIndiaImportSummaryResponse(
        transactions_inserted=summary.transactions_inserted,
        transactions_skipped=summary.transactions_skipped,
        statement_period=summary.statement_period,
        warnings=summary.warnings,
        errors=summary.errors,
        success=summary.success,
    )

@router.get("/holdings", response_model=list[MFHoldingResponse])
def list_holdings(owner: str | None = None, account_id: int | None = None):

    with get_session() as session:
        stmt = select(MFHolding)

        if account_id:
            stmt = stmt.where(MFHolding.account_id == account_id)
        elif owner:
            from finance_tracker.models.account import Account
            account_ids = [
                a.id for a in session.execute(
                    select(Account).where(Account.owner == owner)
                ).scalars().all()
            ]
            stmt = stmt.where(MFHolding.account_id.in_(account_ids))

        holdings = session.execute(
            stmt.order_by(MFHolding.scheme_name)
        ).scalars().all()

        # Same NAV and category lookups as the MF Analysis page and the advisor
        navs = FundNavResolver(session).resolve({h.scheme_name for h in holdings})
        categories = FundCategoryResolver(session)

        all_txns = session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date)
        ).scalars().all()

        from collections import defaultdict
        txn_map = defaultdict(list)
        for t in all_txns:
            txn_map[(t.folio_number, t.scheme_name)].append(t)

        result = []
        today = date.today()

        for h in holdings:
            invested = float(h.invested_amount or 0)

            quote = navs.get(h.scheme_name)
            current_nav = quote.nav if quote else float(h.avg_nav)
            current_value = float(h.units) * current_nav

            pnl = current_value - invested
            pnl_pct = (pnl / invested * 100) if invested > 0 else 0

            txns = txn_map.get((h.folio_number, h.scheme_name), [])
            cashflows = []
            for t in txns:
                if t.order_type == "buy":
                    cashflows.append((t.txn_date, -float(t.amount)))
                elif t.order_type == "sell":
                    cashflows.append((t.txn_date, float(t.amount)))
            if cashflows and current_value > 0:
                cashflows.append((today, current_value))

            xirr_value = calculate_xirr(cashflows)

            result.append(MFHoldingResponse(
                id=h.id,
                scheme_name=h.scheme_name,
                folio_number=h.folio_number,
                units=float(h.units),
                avg_nav=float(h.avg_nav),
                invested_amount=invested,
                current_value=current_value,
                pnl=pnl,
                pnl_pct=pnl_pct,
                xirr=xirr_value,
                last_updated=h.last_updated,
                sub_category=categories.resolve(h.scheme_name).sub_category,
                current_nav=current_nav,
                nav_date=quote.date if quote else None,
                nav_source=quote.source if quote else NavSource.COST,
            ))
        return result


@router.get("/transactions", response_model=list[MFTransactionResponse])
def list_mf_transactions(
    scheme_name: str | None = None,
    folio: str | None = None,
):
    with get_session() as session:
        stmt = select(MFTransaction).order_by(MFTransaction.txn_date.desc())
        if scheme_name:
            stmt = stmt.where(MFTransaction.scheme_name.ilike(f"%{scheme_name}%"))
        if folio:
            stmt = stmt.where(MFTransaction.folio_number == folio)
        txns = session.execute(stmt).scalars().all()
        return [MFTransactionResponse.model_validate(t) for t in txns]

class MFMonthlySummaryRow(BaseModel):
    month_key:   str        # "2026-06" for sorting
    month_label: str        # "Jun 2026" for display
    investment:  float      # sum of lumpsum buys > 10000
    redemption:  float      # sum of all outflows
    net:         float      # redemption - investment


@router.get("/investment-summary", response_model=list[MFMonthlySummaryRow])
@router.get("/investment-summary", response_model=list[MFMonthlySummaryRow])
def get_investment_summary():
    """
    Monthly summary of:
    - Lumpsum MF investments (amount > 10000, order_type=buy)
    - Alternative investments (SpeedForce etc.)
    vs redemptions (direction=outflow, NJ India) + SpeedForce rental income.
    Net = Redemption - Investment.
    """
    with get_session() as session:
        from collections import defaultdict
        from datetime import datetime as dt
        from finance_tracker.models.transaction import Transaction

        monthly = defaultdict(lambda: {"investment": 0.0, "redemption": 0.0})

        # MF transactions
        txns = session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date)
        ).scalars().all()

        for t in txns:
            key = t.txn_date.strftime("%Y-%m")
            is_lumpsum_buy = (
                t.order_type == "buy"
                and t.amount is not None
                and float(t.amount) > 10000
            )
            is_redemption = t.direction == "outflow"
            if is_lumpsum_buy:
                monthly[key]["investment"] += float(t.amount)
            elif is_redemption:
                monthly[key]["redemption"] += float(t.amount)

        # Alternative investments (SpeedForce Rs. 5L in Jun 2026)
        from finance_tracker.repositories.alternative_investment_repository import (
            AlternativeInvestmentRepository,
        )
        alt_repo = AlternativeInvestmentRepository(session)
        alt_by_month = alt_repo.get_total_invested_by_month()
        for key, amount in alt_by_month.items():
            monthly[key]["investment"] += amount

        # SpeedForce rental income from bank transactions
        # Any CR transaction categorized as "SpeedForce" counts as Redemption
        # (money received that needs to be reinvested)
        speedforce_txns = session.execute(
            select(Transaction).where(
                Transaction.category == "SpeedForce",
                Transaction.dr_cr == "CR",
            )
        ).scalars().all()

        for t in speedforce_txns:
            key = t.txn_date.strftime("%Y-%m")
            monthly[key]["redemption"] += float(t.amount)

        result = []
        for key in sorted(monthly.keys(), reverse=True):
            label = dt.strptime(key, "%Y-%m").strftime("%b %Y")
            inv = monthly[key]["investment"]
            red = monthly[key]["redemption"]
            result.append(MFMonthlySummaryRow(
                month_key=key,
                month_label=label,
                investment=inv,
                redemption=red,
                net=red - inv,
            ))

        return result
    
class NAVFetchSummary(BaseModel):
    fetched:           int
    matched:           int
    already_current:   int
    errors:            list[str]
    # Verified AMFI NAVs (what the Mutual Funds, MF Analysis and advisor pages show)
    funds_refreshed:   int = 0
    funds_not_matched: list[str] = []
    seconds:           float = 0.0


@router.post("/nav/refresh", response_model=NAVFetchSummary)
def refresh_nav():
    """Refresh the verified AMFI NAVs used everywhere (about a minute), then the
    older NAV table kept as a last fallback."""
    funds = MarketDataService().refresh(funds_only=True)
    with get_session() as session:
        summary = NAVFetcher().fetch_and_store(session)
    return NAVFetchSummary(**summary, funds_refreshed=funds.funds_verified,
                           funds_not_matched=funds.funds_unmatched + funds.errors,
                           seconds=funds.seconds)


@router.get("/nav/latest", response_model=dict)
def get_latest_nav():
    with get_session() as session:
        fetcher = NAVFetcher()
        navs = fetcher.get_latest_navs(session)
        return {k: {"nav": float(v[0]), "date": str(v[1])} for k, v in navs.items()}


@router.get("/nav/debug")
def debug_nav():
    with get_session() as session:
        fetcher = NAVFetcher()
        navs = fetcher.get_latest_navs(session)
        holdings = session.execute(select(MFHolding)).scalars().all()
        return {
            "nav_keys": list(navs.keys())[:5],
            "holding_names": [h.scheme_name.lower().strip() for h in holdings][:5],
        }


@router.get("/nav/search")
def search_nav(q: str):
    try:
        response = httpx.get(AMFI_URL, timeout=30, follow_redirects=True)
        lines = response.text.splitlines()
    except Exception as e:
        return {"error": str(e)}

    matches = []
    for line in lines:
        parts = line.strip().split(";")
        if len(parts) < 6:
            continue
        if q.lower() in parts[3].lower():
            matches.append({"code": parts[0], "name": parts[3], "nav": parts[4]})
    return matches[:20]

class FundMetadataResponse(BaseModel):
    id:                 int
    scheme_code:        str
    amfi_scheme_name:   str
    kuvera_scheme_name: str
    fund_house:         str | None
    scheme_type:        str | None
    scheme_category:    str | None
    asset_class:        str | None
    sub_category:       str | None
    last_refreshed:     str

    model_config = {"from_attributes": True}


class FundMetadataRefreshSummary(BaseModel):
    total:   int
    updated: int
    skipped: int
    errors:  list[str]

class FundRecommendationResponse(BaseModel):
    action:    str
    fund_name: str
    folio:     str | None
    reason:    str
    urgency:   str
    tax_note:  str | None
    switch_to: str | None


class AllocationActionResponse(BaseModel):
    asset_class: str
    current_pct: float
    target_pct:  float
    gap_pct:     float
    action:      str
    how:         str


class RebalancingReportResponse(BaseModel):
    owner:                str
    report_date:          date
    confidence_score:     int
    executive_summary:    str
    key_issues:           list[str]
    fund_recommendations: list[FundRecommendationResponse]
    allocation_actions:   list[AllocationActionResponse]
    advisor_explanation:  str
    warnings:             list[str]
    total_value:          float
    total_invested:       float
    total_pnl:            float
    agent_steps:          list[str] = []     # tools the agent called, in order
    nav_refreshed:        bool = False
    model:                str = ""

@router.post("/metadata/refresh", response_model=FundMetadataRefreshSummary)
def refresh_fund_metadata():
    """
    Fetches fund metadata from MFAPI for all schemes in mf_holdings.
    Triggered manually via the Rebalance page refresh button.
    """
    from finance_tracker.services.fund_metadata_fetcher import FundMetadataFetcher
    with get_session() as session:
        fetcher = FundMetadataFetcher()
        summary = fetcher.fetch_and_store(session)
        return FundMetadataRefreshSummary(**summary)


@router.get("/metadata", response_model=list[FundMetadataResponse])
def list_fund_metadata():
    """Returns all fund metadata records."""
    from finance_tracker.models.fund_metadata import FundMetadata
    with get_session() as session:
        records = session.execute(
            select(FundMetadata).order_by(FundMetadata.sub_category)
        ).scalars().all()
        return [
            FundMetadataResponse(
                id=r.id,
                scheme_code=r.scheme_code,
                amfi_scheme_name=r.amfi_scheme_name,
                kuvera_scheme_name=r.kuvera_scheme_name,
                fund_house=r.fund_house,
                scheme_type=r.scheme_type,
                scheme_category=r.scheme_category,
                asset_class=r.asset_class,
                sub_category=r.sub_category,
                last_refreshed=r.last_refreshed.strftime("%d %b %Y %H:%M"),
            )
            for r in records
        ]

def _report_response(report, owner: str) -> RebalancingReportResponse:
    with get_session() as session:                    # totals after any NAV refresh
        rows = PortfolioHoldingsReader(session).load(owner)
    total_value = sum(r.current_value for r in rows)
    total_invested = sum(r.invested for r in rows)
    return RebalancingReportResponse(
        owner=report.owner,
        report_date=report.report_date,
        confidence_score=report.confidence_score,
        executive_summary=report.executive_summary,
        key_issues=report.key_issues,
        fund_recommendations=[
            FundRecommendationResponse(action=r.action, fund_name=r.fund_name, folio=r.folio, reason=r.reason,
                                       urgency=r.urgency, tax_note=r.tax_note, switch_to=r.switch_to)
            for r in report.fund_recommendations
        ],
        allocation_actions=[
            AllocationActionResponse(asset_class=a.asset_class, current_pct=a.current_pct, target_pct=a.target_pct,
                                     gap_pct=a.gap_pct, action=a.action, how=a.how)
            for a in report.allocation_actions
        ],
        advisor_explanation=report.advisor_explanation,
        warnings=report.warnings,
        total_value=total_value,
        total_invested=total_invested,
        total_pnl=total_value - total_invested,
        agent_steps=report.agent_steps,
        nav_refreshed=report.nav_refreshed,
        model=report.model,
    )


def _rebalance_error(exc: Exception) -> tuple[int, str] | None:
    """HTTP status and message for an agent failure the page should show."""
    from finance_tracker.services.advisor_chat_service import (
        AdvisorCancelled, AdvisorError, AdvisorUnavailableError)
    from finance_tracker.services.rebalancing_agent import RebalanceError
    if isinstance(exc, AdvisorError):                 # setup: no key, no holdings
        return 400, str(exc)
    if isinstance(exc, AdvisorCancelled):
        return STOPPED_STATUS_CODE, str(exc)
    if isinstance(exc, (AdvisorUnavailableError, RebalanceError)):   # LLM failed or reply unusable
        return 502, str(exc)
    return None


@router.post("/rebalance", response_model=RebalancingReportResponse)
async def run_rebalancing_analysis(http_request: Request, owner: str = "Dhara"):
    """
    Runs the rebalance agent and returns its report in one response. The page uses
    /rebalance/stream instead, which also reports progress. Leaving stops the agent.
    """
    from finance_tracker.services.rebalancing_agent import RebalancingAgent
    try:
        report = await run_cancellable(http_request, None,
                                       lambda token: RebalancingAgent().generate_report(owner, token))
    except Exception as exc:
        mapped = _rebalance_error(exc)
        if mapped is None:
            raise
        raise HTTPException(status_code=mapped[0], detail=mapped[1]) from exc
    return _report_response(report, owner)


@router.post("/rebalance/stream")
async def stream_rebalancing_analysis(http_request: Request, owner: str = "Dhara"):
    """
    Runs the rebalance agent and streams its progress as JSON lines: round, thinking,
    text, tool_started, tool_done, then one report or error line. Closing the
    connection (the page's Stop button) stops the agent.
    """
    from finance_tracker.services.rebalancing_agent import RebalancingAgent

    events: queue.Queue = queue.Queue()
    token = cancel_registry.register(None)
    done = object()

    def job() -> None:
        try:
            report = RebalancingAgent().generate_report(owner, token, on_event=events.put)
            events.put(AgentEvent(AgentEventType.REPORT, text=_report_response(report, owner).model_dump_json()))
        except Exception as exc:                      # noqa: BLE001 - reported to the page below
            mapped = _rebalance_error(exc)
            if mapped is None:
                logger.exception("Rebalance agent failed")
                mapped = (500, str(exc))
            events.put(AgentEvent(AgentEventType.ERROR, ok=False, summary=mapped[1], round=mapped[0]))
        finally:
            events.put(done)

    async def lines():
        asyncio.get_running_loop().run_in_executor(None, job)
        try:
            finished = False
            while not finished:
                batch = []
                while True:
                    try:
                        item = events.get_nowait()
                    except queue.Empty:
                        break
                    if item is done:
                        finished = True
                        break
                    batch.append(item)
                for line in _coalesce(batch):
                    yield line
                if not finished:
                    if await http_request.is_disconnected():
                        break
                    await asyncio.sleep(STREAM_POLL_SECONDS)
        finally:
            token.cancel()          # stops the agent if the page went away; no-op when it finished
            cancel_registry.release(token)

    return StreamingResponse(lines(), media_type=STREAM_MEDIA_TYPE)


def _coalesce(batch: list) -> list[str]:
    """JSON lines for a batch of events, merging runs of thinking or text chunks."""
    out: list[dict] = []
    for e in batch:
        if e.type == AgentEventType.REPORT:
            out.append({"type": e.type, "report": json.loads(e.text)})
            continue
        if e.type == AgentEventType.ERROR:
            out.append({"type": e.type, "status": e.round, "detail": e.summary})
            continue
        d = e.as_dict()
        if out and e.type in (AgentEventType.THINKING, AgentEventType.TEXT) and out[-1]["type"] == e.type:
            out[-1]["text"] += d.get("text", "")
        else:
            out.append(d)
    return [json.dumps(d, default=str) + "\n" for d in out]
