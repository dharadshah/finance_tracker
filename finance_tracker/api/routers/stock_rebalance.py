"""
Stock Rebalance page.

GET  /api/stocks/rebalance/settings     portfolio baseline and pending reinvestment
PUT  /api/stocks/rebalance/settings     save the baseline (empty = current market value)
POST /api/stocks/rebalance/stream       run the full review; progress as JSON lines, then the report
POST /api/stocks/rebalance/chat         ask the same agent a question
"""

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from finance_tracker.api.agent_stream import stream_agent
from finance_tracker.api.cancellable import run_cancellable
from finance_tracker.api.routers.mf_advisor import ChatMessageIn, ChatResponse
from finance_tracker.constants.advisor_chat import DEFAULT_OWNER, STOPPED_STATUS_CODE
from finance_tracker.database import get_session
from finance_tracker.services.advisor_chat_service import (
    AdvisorCancelled,
    AdvisorError,
    AdvisorUnavailableError,
    ChatTurn,
)
from finance_tracker.services.stock_rebalance_agent import (
    StockRebalanceAgent,
    StockRebalanceChat,
    StockRebalanceError,
)
from finance_tracker.services.stock_rebalance_data import (
    BaselineError,
    load_baseline,
    pending_reinvestment,
    save_baseline,
)

router = APIRouter(prefix="/api/stocks/rebalance", tags=["stock_rebalance"])


class PlanSettings(BaseModel):
    baseline_amount:      float | None = None
    pending_reinvestment: float | None = None


class PlanSettingsIn(BaseModel):
    baseline_amount: float | None = Field(None, gt=0)


class StockChatRequest(BaseModel):
    owner:      str = DEFAULT_OWNER
    messages:   list[ChatMessageIn]
    request_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def _map_error(exc: Exception) -> tuple[int, str] | None:
    if isinstance(exc, AdvisorError):
        return 400, str(exc)
    if isinstance(exc, AdvisorCancelled):
        return STOPPED_STATUS_CODE, str(exc)
    if isinstance(exc, (AdvisorUnavailableError, StockRebalanceError)):
        return 502, str(exc)
    from finance_tracker.services.advisor_tools.base import ToolError
    if isinstance(exc, ToolError):          # e.g. no holdings
        return 400, str(exc)
    return None


@router.get("/settings", response_model=PlanSettings)
def get_settings(owner: str = DEFAULT_OWNER):
    with get_session() as session:
        pending, _ = pending_reinvestment(session, owner)
        return PlanSettings(baseline_amount=load_baseline(session, owner), pending_reinvestment=pending)


@router.put("/settings", response_model=PlanSettings)
def put_settings(payload: PlanSettingsIn, owner: str = DEFAULT_OWNER):
    try:
        with get_session() as session:
            save_baseline(session, owner, payload.baseline_amount)
    except BaselineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_settings(owner)


@router.post("/stream")
async def stream_review(http_request: Request, owner: str = DEFAULT_OWNER,
                        cash: float | None = Query(None, gt=0), reinvest_sales: bool = True):
    """Full review by the stock rebalance agent. cash: money to invest for this review;
    reinvest_sales: plan purchases with the proceeds of recommended sales (else keep them as cash)."""
    return stream_agent(
        http_request,
        lambda token, on_event: StockRebalanceAgent().generate_report(owner, cash, token, on_event,
                                                                       reinvest_sales=reinvest_sales),
        _map_error,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(request: StockChatRequest, http_request: Request):
    history = [ChatTurn(role=m.role, content=m.content) for m in request.messages]
    try:
        result = await run_cancellable(
            http_request, request.request_id,
            lambda token: StockRebalanceChat().chat(request.owner, history, cancel=token),
        )
    except Exception as exc:
        mapped = _map_error(exc)
        if mapped is None:
            raise
        raise HTTPException(status_code=mapped[0], detail=mapped[1]) from exc
    return ChatResponse(reply=result.reply, model=result.model, generated_at=result.generated_at,
                        tools_used=result.tools_used)
