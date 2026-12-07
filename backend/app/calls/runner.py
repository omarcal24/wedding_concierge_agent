"""Glue between the app and the call service: building it, and placing a confirmed call."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.orm import Session

from backend.app.calls.extraction import LLMResultExtractor
from backend.app.calls.provider import VoiceCallProvider, build_voice_provider
from backend.app.calls.service import CallService, GuestNotifier
from backend.app.core.config import Settings
from backend.app.db.session import get_session_factory
from backend.app.integrations.llm import LLMClient
from backend.app.integrations.telegram import TelegramClient

logger = logging.getLogger(__name__)
_running: set[asyncio.Task[None]] = set()  # keeps background calls from being garbage collected


class TelegramNotifier:
    """Sends a call's outcome to the guest who asked for it."""

    def __init__(self, client: TelegramClient) -> None:
        self._client = client

    async def send(self, chat_id: str, text: str) -> bool:
        return await self._client.send_message(chat_id, text)


def build_call_service(
    session: Session,
    settings: Settings,
    *,
    provider: VoiceCallProvider | None = None,
    notifier: GuestNotifier | None = None,
) -> CallService:
    llm = LLMClient(settings)
    return CallService(
        session,
        settings,
        provider=provider or build_voice_provider(settings),
        notifier=notifier or TelegramNotifier(TelegramClient(settings)),
        extractor=LLMResultExtractor(llm) if llm.available else None,
    )


async def run_dispatch(call_id: int, settings: Settings) -> None:
    """Place a confirmed call. Never raises: a failure is recorded on the request."""
    try:
        with get_session_factory()() as session:
            outcome = await build_call_service(session, settings).dispatch(call_id)
        logger.info("call_dispatched", extra={"call_id": call_id, "outcome": outcome})
    except Exception:
        logger.exception("call_dispatch_crashed", extra={"call_id": call_id})


def schedule_dispatch(call_id: int, settings: Settings) -> None:
    task = asyncio.create_task(run_dispatch(call_id, settings))
    _running.add(task)
    task.add_done_callback(_running.discard)
