"""
Stock advisor chat.

POST /api/stocks/advisor/chat      ask the AI advisor about the Zerodha portfolio
GET  /api/stocks/advisor/context   the exact portfolio text the advisor sees
"""

from fastapi import APIRouter, HTTPException, Request

from finance_tracker.api.routers.mf_advisor import ChatRequest, ChatResponse
from finance_tracker.api.cancellable import run_cancellable
from finance_tracker.constants.advisor_chat import DEFAULT_OWNER, STOPPED_STATUS_CODE
from finance_tracker.services.advisor_chat_service import (
    AdvisorCancelled,
    AdvisorError,
    AdvisorUnavailableError,
    ChatTurn,
    StockAdvisorChatService,
)

router = APIRouter(prefix="/api/stocks/advisor", tags=["stock_advisor"])


@router.get("/context", response_model=str)
def get_context(owner: str = DEFAULT_OWNER):
    return StockAdvisorChatService().build_context(owner) or ""


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, http_request: Request):
    history = [ChatTurn(role=m.role, content=m.content) for m in request.messages]
    try:
        result = await run_cancellable(
            http_request, request.request_id,
            lambda token: StockAdvisorChatService().chat(request.owner, history, request.benchmark, cancel=token),
        )
    except AdvisorCancelled as exc:
        raise HTTPException(status_code=STOPPED_STATUS_CODE, detail=str(exc))
    except AdvisorError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AdvisorUnavailableError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return ChatResponse(reply=result.reply, model=result.model, generated_at=result.generated_at,
                        tools_used=result.tools_used)
