"""
Mutual fund analysis and advisor chat endpoints.

GET  /api/mf/advisor/snapshot  portfolio, allocation and FIFO tax position for the page
POST /api/mf/advisor/chat      ask the AI advisor a question about the portfolio
"""

from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from finance_tracker.api.cancellable import run_cancellable
from finance_tracker.constants.advisor_chat import DEFAULT_OWNER, STOPPED_STATUS_CODE, ChatRole
from finance_tracker.constants.portfolio_analysis import Benchmark
from finance_tracker.constants.tax_rules import TaxClass
from finance_tracker.services.advisor_chat_service import (
    AdvisorCancelled,
    AdvisorChatService,
    AdvisorError,
    AdvisorUnavailableError,
    ChatTurn,
)
from finance_tracker.services.advisor_context_builder import suspect_nav_warnings
from finance_tracker.services.tax_lot_calculator import GainBuckets, TaxEstimate

router = APIRouter(prefix="/api/mf/advisor", tags=["mf_advisor"])


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------

class ChatMessageIn(BaseModel):
    role:    str = Field(pattern=f"^({'|'.join(ChatRole.ALLOWED_FROM_CLIENT)})$")
    content: str


class ChatRequest(BaseModel):
    owner:     str = DEFAULT_OWNER
    messages:  list[ChatMessageIn]
    benchmark: str = Field(Benchmark.TOTAL, pattern=f"^({'|'.join(Benchmark.ALL)})$")
    # Lets the page stop this request: POST /api/advisor/cancel/{request_id}
    request_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class ChatResponse(BaseModel):
    reply:        str
    model:        str
    generated_at: datetime
    tools_used:   list[str] = []      # advisor tools the model called for this answer


class AllocationRow(BaseModel):
    asset_class: str
    current_pct: float
    target_pct:  float
    gap_pct:     float
    gap_value:   float


class GainBucketsOut(BaseModel):
    equity_ltcg:     float
    equity_stcg:     float
    non_equity_ltcg: float
    slab:            float


class TaxEstimateOut(BaseModel):
    equity_ltcg_tax:     float
    equity_stcg_tax:     float
    non_equity_ltcg_tax: float
    slab_tax:            float
    exemption_used:      float
    total:               float


class TaxPositionRow(BaseModel):
    scheme_name:          str
    folio_number:         str
    tax_class:            str
    tax_class_assumed:    bool
    current_value:        float
    cost:                 float
    lt_units:             float
    lt_gain:              float
    st_units:             float
    st_gain:              float
    slab_units:           float
    slab_gain:            float
    next_long_term_date:  date | None
    next_long_term_units: float


class SnapshotResponse(BaseModel):
    owner:               str
    as_of:               date
    financial_year:      str
    total_value:         float
    total_invested:      float
    total_pnl:           float
    holdings_count:      int
    allocation:          list[AllocationRow]
    realised:            GainBucketsOut
    realised_tax:        TaxEstimateOut
    exemption_remaining: float
    unrealised:          GainBucketsOut
    tax_if_all_sold:     TaxEstimateOut
    positions:           list[TaxPositionRow]
    warnings:            list[str]


def _buckets(b: GainBuckets) -> GainBucketsOut:
    return GainBucketsOut(**{k: round(v, 2) for k, v in vars(b).items()})


def _estimate(t: TaxEstimate) -> TaxEstimateOut:
    return TaxEstimateOut(**vars(t), total=round(t.total, 2))


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------

@router.get("/snapshot", response_model=SnapshotResponse)
def get_snapshot(owner: str = DEFAULT_OWNER):
    snap = AdvisorChatService().snapshot(owner)
    a, tax = snap.analysis, snap.tax

    allocation = []
    if a.asset_allocation:
        alloc = a.asset_allocation
        for ac in sorted(set(alloc.current) | set(alloc.target)):
            cur, tgt = alloc.current.get(ac, 0.0), alloc.target.get(ac, 0.0)
            allocation.append(AllocationRow(
                asset_class=ac,
                current_pct=cur,
                target_pct=tgt,
                gap_pct=round(cur - tgt, 1),
                gap_value=round((cur - tgt) / 100 * a.total_value, 2),
            ))

    positions = [
        TaxPositionRow(
            scheme_name=p.scheme_name,
            folio_number=p.folio_number,
            tax_class=TaxClass.LABELS[p.tax_class],
            tax_class_assumed=p.tax_class_assumed,
            current_value=round(p.current_value, 2),
            cost=round(p.cost, 2),
            lt_units=round(p.lt_units, 3),
            lt_gain=round(p.lt_gain, 2),
            st_units=round(p.st_units, 3),
            st_gain=round(p.st_gain, 2),
            slab_units=round(p.slab_units, 3),
            slab_gain=round(p.slab_gain, 2),
            next_long_term_date=p.next_long_term_date,
            next_long_term_units=round(p.next_long_term_units, 3),
        )
        for p in sorted(tax.positions, key=lambda x: x.current_value, reverse=True)
    ]

    return SnapshotResponse(
        owner=a.owner,
        as_of=tax.as_of,
        financial_year=tax.financial_year,
        total_value=round(a.total_value, 2),
        total_invested=round(a.total_invested, 2),
        total_pnl=round(a.total_pnl, 2),
        holdings_count=len(a.holdings),
        allocation=allocation,
        realised=_buckets(tax.realised),
        realised_tax=_estimate(tax.realised_tax),
        exemption_remaining=round(tax.exemption_remaining, 2),
        unrealised=_buckets(tax.unrealised),
        tax_if_all_sold=_estimate(tax.tax_if_all_sold),
        positions=positions,
        warnings=suspect_nav_warnings(a) + a.warnings + tax.warnings,
    )


@router.get("/context", response_model=str)
def get_context(owner: str = DEFAULT_OWNER):
    """The exact portfolio text the advisor sees. Useful for checking the numbers."""
    return AdvisorChatService().build_context(owner) or ""


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, http_request: Request):
    history = [ChatTurn(role=m.role, content=m.content) for m in request.messages]
    try:
        result = await run_cancellable(
            http_request, request.request_id,
            lambda token: AdvisorChatService().chat(request.owner, history, request.benchmark, cancel=token),
        )
    except AdvisorCancelled as exc:
        raise HTTPException(status_code=STOPPED_STATUS_CODE, detail=str(exc))
    except AdvisorError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AdvisorUnavailableError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return ChatResponse(reply=result.reply, model=result.model, generated_at=result.generated_at,
                        tools_used=result.tools_used)
