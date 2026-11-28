"""
Advisor request control.

POST /api/advisor/cancel/{request_id}   stop a running advisor chat (Stop button)
"""

from fastapi import APIRouter, Path
from pydantic import BaseModel

from finance_tracker.services.cancellation import registry

router = APIRouter(prefix="/api/advisor", tags=["advisor_control"])


class CancelResponse(BaseModel):
    request_id: str
    cancelled:  bool     # False when the request had already finished


@router.post("/cancel/{request_id}", response_model=CancelResponse)
def cancel_request(request_id: str = Path(max_length=64, pattern=r"^[A-Za-z0-9-]+$")):
    return CancelResponse(request_id=request_id, cancelled=registry.cancel(request_id))
