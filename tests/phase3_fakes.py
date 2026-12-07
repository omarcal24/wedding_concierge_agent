"""Scripted stand-ins for everything Phase 3 talks to. No test ever reaches a real phone."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from backend.app.calls.confirmation import CallFlow
from backend.app.calls.schemas import (
    CallOrder,
    ProviderCall,
    ProviderCallEvent,
    ProviderEventKind,
    TranscriptTurn,
)
from backend.app.calls.service import CallService
from backend.app.core.config import Settings
from backend.app.models import Accommodation, CallRequest, Guest
from backend.app.tools.base import ProviderUnavailableError

INSIDE_HOURS = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)  # 11:00 in Madrid
OUTSIDE_HOURS = datetime(2026, 11, 23, 21, 30, tzinfo=UTC)  # 22:30 in Madrid
CHECK_IN, CHECK_OUT = date(2028, 6, 9), date(2028, 6, 11)


class FakeVoiceProvider:
    name = "fake-voice"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.orders: list[CallOrder] = []

    async def start_call(self, order: CallOrder) -> ProviderCall:
        self.orders.append(order)
        if self.fail:
            raise ProviderUnavailableError("vendor down")
        return ProviderCall(provider_call_id=f"fake-{len(self.orders)}")

    def parse_event(self, payload: dict[str, Any]) -> ProviderCallEvent | None:
        return None


class RecordingNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    async def send(self, chat_id: str, text: str) -> bool:
        self.messages.append((chat_id, text))
        return True


class FakeExtractor:
    name = "fake-extractor"

    def __init__(self, raw: dict[str, Any] | None = None, *, crash: bool = False) -> None:
        self.raw = raw or {}
        self.crash = crash

    async def extract(self, transcript: list[TranscriptTurn], language: str) -> dict[str, Any]:
        if self.crash:
            raise RuntimeError("extractor exploded")
        return self.raw


def turns(*pairs: tuple[str, str]) -> list[TranscriptTurn]:
    return [TranscriptTurn(role=role, text=text) for role, text in pairs]  # type: ignore[arg-type]


CLEAR_CALL = turns(
    ("agent", "Hola, soy un asistente automático. ¿Tienen habitación del 9 al 11 de junio?"),
    ("property", "Sí, nos queda una habitación doble disponible para esas fechas."),
    ("agent", "¿Y el precio?"),
    ("property", "Son 85 euros la noche con desayuno."),
    ("agent", "¿Cómo puede reservar la persona interesada?"),
    ("property", "Que llame a recepción o reserve en nuestra web."),
)
CLEAR_RAW = {
    "availability": {
        "value": "available",
        "certainty": "stated",
        "evidence": "nos queda una habitación doble disponible",
    },
    "room_types": {
        "value": "doble",
        "certainty": "stated",
        "evidence": "una habitación doble",
    },
    "price": {
        "value": "85 euros la noche con desayuno",
        "certainty": "stated",
        "evidence": "85 euros la noche con desayuno",
    },
    "how_to_book": {
        "value": "llamar a recepción o reservar en la web",
        "certainty": "stated",
        "evidence": "llame a recepción o reserve en nuestra web",
    },
}


def settings(**overrides: Any) -> Settings:
    values = {"calls_enabled": True, "voice_provider": "fake", **overrides}
    return Settings(_env_file=None, **values)


def make_service(
    session: Session,
    *,
    provider: FakeVoiceProvider | None = None,
    notifier: RecordingNotifier | None = None,
    extractor: FakeExtractor | None = None,
    now: datetime = INSIDE_HOURS,
    **overrides: Any,
) -> CallService:
    return CallService(
        session,
        settings(**overrides),
        provider=provider or FakeVoiceProvider(),
        notifier=notifier,
        extractor=extractor,
        clock=lambda: now,
    )


def accommodation(session: Session, name: str = "Hotel La Brújula") -> Accommodation:
    return session.query(Accommodation).filter_by(name=name).one()


def new_guest(session: Session, telegram_id: str = "108", **kw: Any) -> Guest:
    guest = session.query(Guest).filter_by(telegram_user_id=telegram_id).first()
    if guest is None:
        guest = Guest(telegram_user_id=telegram_id, name="Ana", **kw)
        session.add(guest)
        session.flush()
    return guest


def confirmed_request(
    session: Session, service: CallService, guest: Guest, **details: Any
) -> CallRequest:
    request = service.start_draft(
        guest,
        "es",
        accommodation_id=accommodation(session).id,
        check_in=CHECK_IN,
        check_out=CHECK_OUT,
        party_size=2,
        rooms=1,
        **details,
    )
    service.confirm(request, "sí", "resumen mostrado")
    session.commit()
    return request


def flow(session: Session, **kw: Any) -> tuple[CallFlow, CallService]:
    service = make_service(session, **kw)
    return CallFlow(session, service), service


def ended(call_id: str, transcript: list[TranscriptTurn]) -> ProviderCallEvent:
    return ProviderCallEvent(
        provider_call_id=call_id,
        kind=ProviderEventKind.ENDED,
        duration_seconds=95,
        transcript=transcript,
    )
