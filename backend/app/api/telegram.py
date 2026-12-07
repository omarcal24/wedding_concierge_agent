import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.app.api.dependencies import get_conversation_service, get_telegram_client
from backend.app.calls.runner import schedule_dispatch
from backend.app.content import get_content
from backend.app.conversation import ConversationReply, ConversationService
from backend.app.core.config import Settings, get_settings
from backend.app.integrations.observability import trace_conversation
from backend.app.integrations.telegram import TelegramClient
from backend.app.integrations.telegram_progress import ReplyProgress
from backend.app.schemas import TelegramUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telegram", tags=["telegram"])

FALLBACK_TEXT = {
    "es": (
        "Esto está tardando más de lo normal y no he podido completarlo. "
        "Inténtalo de nuevo en un momento, por favor."
    ),
    "en": (
        "This is taking longer than usual and I couldn't complete it. Please try again in a moment."
    ),
}


@router.post("/webhook")
async def telegram_webhook(
    update: TelegramUpdate,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    conversation_service: Annotated[ConversationService, Depends(get_conversation_service)],
    telegram_client: Annotated[TelegramClient, Depends(get_telegram_client)],
) -> dict[str, object]:
    if settings.telegram_webhook_secret:
        received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if received_secret != settings.telegram_webhook_secret:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Telegram webhook secret.",
            )

    if update.message is None or not update.message.text:
        return {"ok": True, "handled": False}

    from_user = update.message.from_user
    if from_user is None:
        return {"ok": True, "handled": False}

    chat_id = str(update.message.chat.id)
    user_id = str(from_user.id)
    default_language = get_content().wedding.languages.default
    with trace_conversation(
        settings,
        user_id=user_id,
        session_id=chat_id,
        input_text=update.message.text,
        metadata={"guest_name": from_user.display_name},
    ) as trace:
        try:
            async with ReplyProgress(
                telegram_client,
                chat_id,
                status_delay=settings.reply_status_delay_seconds,
                language=default_language,
            ):
                reply = await asyncio.wait_for(
                    conversation_service.handle_telegram_text_live(
                        telegram_user_id=user_id,
                        telegram_chat_id=chat_id,
                        text=update.message.text,
                        name=from_user.display_name,
                    ),
                    timeout=settings.reply_timeout_seconds,
                )
        except Exception:
            logger.exception("telegram_reply_failed", extra={"chat_id": chat_id})
            reply = ConversationReply(
                text=FALLBACK_TEXT.get(default_language, FALLBACK_TEXT["es"]),
                language=default_language,
                intents=[],
            )
        trace.update(
            output=reply.text,
            metadata={
                "language": reply.language,
                "intents": [i.value for i in reply.intents],
                "escalated": reply.escalated,
            },
        )
    sent = await telegram_client.send_message(chat_id, reply.text)
    if reply.dispatch_call_id is not None:
        schedule_dispatch(reply.dispatch_call_id, settings)

    return {
        "ok": True,
        "handled": True,
        "sent": sent,
        "response": reply.text,
        "language": reply.language,
        "intents": [intent.value for intent in reply.intents],
        "escalated": reply.escalated,
    }
