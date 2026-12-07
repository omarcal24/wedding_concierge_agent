from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Depends
from sqlalchemy.orm import Session

from backend.app.calls.confirmation import CallFlow
from backend.app.calls.runner import build_call_service
from backend.app.conversation import ConversationService
from backend.app.core.config import Settings, get_settings
from backend.app.db.session import get_db
from backend.app.domain.live import LiveInfoService
from backend.app.integrations.llm import LLMClient
from backend.app.integrations.telegram import TelegramClient
from backend.app.providers import build_registry
from backend.app.repositories import AccommodationRepository, ExplorerRepository


@lru_cache
def get_http_client() -> httpx.AsyncClient:
    """Shared client for read-only provider calls; per-call timeouts live in call_provider."""
    return httpx.AsyncClient(timeout=30.0)


def get_llm_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LLMClient:
    return LLMClient(settings=settings)


def get_conversation_service(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
) -> ConversationService:
    live_info = None
    if settings.live_tools_enabled:
        registry = build_registry(settings, get_http_client())
        accommodations = AccommodationRepository(session)
        explorer = ExplorerRepository(session)
        live_info = LiveInfoService(
            registry,
            timeout=settings.provider_timeout_seconds,
            properties=lambda: [(a.name, a.town) for a in accommodations.list_active()],
            attractions=lambda: [(a.name, a.town) for a in explorer.list_active()],
        )
    return ConversationService(
        session=session,
        settings=settings,
        llm_client=llm_client,
        live_info=live_info,
        call_flow=CallFlow(session, build_call_service(session, settings)),
    )


def get_telegram_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> TelegramClient:
    return TelegramClient(settings=settings)
