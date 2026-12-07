"""Callbacks from the voice provider: a call ringing, ending, failing."""

import hmac
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.app.calls.runner import build_call_service
from backend.app.core.config import Settings, get_settings
from backend.app.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/webhook")
async def voice_webhook(
    payload: dict[str, Any],
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    """Only accepts callbacks that carry the shared secret; with none set, the route is off.

    A forged callback could mark a call as completed with made-up availability, so an
    unauthenticated request is never processed.
    """
    secret = settings.voice_webhook_secret
    if not secret:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    received = request.headers.get("X-Voice-Webhook-Secret", "")
    if not hmac.compare_digest(received, secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid secret.")

    service = build_call_service(session, settings)
    event = service.provider.parse_event(payload)
    if event is None:
        return {"ok": True, "handled": False}
    outcome = await service.handle_event(event)
    logger.info("voice_event", extra={"outcome": outcome})
    return {"ok": True, "handled": True, "outcome": outcome}
