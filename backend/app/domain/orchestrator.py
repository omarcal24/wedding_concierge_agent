from __future__ import annotations

from dataclasses import dataclass

from backend.app.content import get_content
from backend.app.domain.accommodation import AccommodationService
from backend.app.domain.explorer import ExplorerService
from backend.app.domain.general import GeneralKnowledgeService
from backend.app.domain.intents import (
    COMMAND_TO_INTENT,
    COMMANDS,
    DestinationRef,
    GuestQuery,
    Intent,
    IntentRouter,
    PreviousTurn,
)
from backend.app.domain.results import (
    CapabilityResult,
    greeting_response,
    help_menu_response,
    human_help_response,
    profile_ack_response,
    unavailable_response,
)
from backend.app.domain.topics import Topic, get_topic, match_topic
from backend.app.domain.travel import TravelService
from backend.app.domain.understanding import WeddingContext
from backend.app.domain.wedding import WeddingInfoService
from backend.app.models import Guest

__all__ = [  # Intent and IntentRouter moved to intents.py; importing them here still works
    "COMMANDS",
    "COMMAND_TO_INTENT",
    "Intent",
    "IntentRouter",
    "Orchestrator",
    "OrchestratorResult",
]

DETERMINISTIC_INTENTS = {
    Intent.START,
    Intent.GREETING,
    Intent.BODA,
    Intent.PREBODA,
    Intent.HORARIO,
    Intent.RSVP,
    Intent.MENU,
    Intent.ACCOMMODATION,
    Intent.TRANSPORT,
    Intent.OTHER,
    Intent.HELP,
}


@dataclass(slots=True)
class OrchestratorResult:
    text: str
    intents: list[Intent]
    needs_escalation: bool = False
    escalation_reason: str | None = None
    deterministic: bool = False


class Orchestrator:
    def __init__(
        self,
        wedding_service: WeddingInfoService,
        travel_service: TravelService,
        accommodation_service: AccommodationService,
        explorer_service: ExplorerService,
        router: IntentRouter | None = None,
        contact: str | None = None,
        general_service: GeneralKnowledgeService | None = None,
    ) -> None:
        self.contact = contact
        self.general_service = general_service
        self.wedding_service = wedding_service
        self.travel_service = travel_service
        self.accommodation_service = accommodation_service
        self.explorer_service = explorer_service
        self.router = router or IntentRouter()

    def handle(
        self,
        text: str,
        guest: Guest,
        language: str,
        profile_was_updated: bool = False,
        query: GuestQuery | None = None,
    ) -> OrchestratorResult:
        """Answer a query from structured data. Without one, the rule-based reader makes it."""
        if query is None:
            query = self.rules_query(text)
        intents = query.intents
        intent = intents[0]

        if intent == Intent.START:
            return self._deterministic(_start_text(language, guest.name), intents)

        if intent == Intent.GREETING:
            result = greeting_response(language, guest.name)
            return self._deterministic(result.text, intents)

        if intent in _FIXED_INTENTS:
            return self._deterministic(_fixed_text(intent, language), intents)

        if intent == Intent.HELP:
            if text.strip().lower() in {"/help", "/ayuda"}:
                menu = help_menu_response(language, self.contact)
                return self._deterministic(menu.text, intents)
            result = human_help_response(language, self.contact)
            return OrchestratorResult(
                text=result.text,
                intents=intents,
                needs_escalation=True,
                escalation_reason="human_requested",
                deterministic=True,
            )

        if intent == Intent.ACCOMMODATION:
            result = self.accommodation_service.answer(language)
            return self._deterministic(result.text, intents)

        if intent == Intent.EXPLORE:
            result = self._explore(text, guest, language, query)
            return self._deterministic(result.text, intents)

        if intent == Intent.FAQ and (topic := self._topic(text, query)):
            return self.topic_result(topic, language)

        if intent == Intent.GENERAL and (general := self._general(text, language)):
            # Written by the model from general knowledge, labelled as such; not composed again.
            return self._deterministic(general, intents)

        if intent in (Intent.UNKNOWN, Intent.GENERAL):  # GENERAL here: the model declined
            if profile_was_updated:
                result = profile_ack_response(language)
                return self._deterministic(result.text, intents)
            result = unavailable_response(language, "unknown_intent")
            return OrchestratorResult(
                text=result.text,
                intents=intents,
                needs_escalation=result.needs_escalation,
                escalation_reason=result.escalation_reason,
                deterministic=True,  # nothing to compose: the model would have to invent
            )

        # Non-deterministic: natural language queries go through LLM composer
        parts: list[str] = []
        needs_escalation = False
        escalation_reason: str | None = None

        for i in intents:
            if i == Intent.GREETING and len(intents) > 1:
                continue  # "hola, ¿cómo llego?": the question is the answer
            result = self._dispatch(i, text, guest, language, query)
            if result.text:
                parts.append(result.text)
            if result.needs_escalation:
                needs_escalation = True
                escalation_reason = escalation_reason or result.escalation_reason

        if not parts:
            result = unavailable_response(language, "unhandled_intent")
            return OrchestratorResult(
                text=result.text,
                intents=intents,
                needs_escalation=result.needs_escalation,
                escalation_reason=result.escalation_reason,
                deterministic=False,
            )

        unanswered = unavailable_response(language, "unknown").text
        return OrchestratorResult(
            text="\n\n".join(dict.fromkeys(parts)),
            intents=intents,
            needs_escalation=needs_escalation,
            escalation_reason=escalation_reason,
            # With nothing to compose, the model would have to invent.
            deterministic=all(part == unanswered for part in parts),
        )

    def topic_result(self, topic: Topic, language: str) -> OrchestratorResult:
        return OrchestratorResult(
            text=topic.answer(language),
            intents=[Intent.FAQ],
            deterministic=True,
        )

    def destinations(self) -> list[DestinationRef]:
        try:
            active = self.explorer_service.destination_repository.list_active()
        except Exception:
            return []
        return [DestinationRef(dest.slug, dest.name) for dest in active]

    def wedding_context(self) -> WeddingContext | None:
        try:
            event = self.wedding_service.repository.get_confirmed_wedding_event()
        except Exception:
            return None
        if event is None or event.venue is None:
            return None
        return WeddingContext(venue_name=event.venue.name, venue_town=event.venue.town)

    def rules_query(self, text: str, previous: PreviousTurn | None = None) -> GuestQuery:
        return self.router.understand(text, self.destinations(), previous)

    def _general(self, text: str, language: str) -> str | None:
        if self.general_service is None:
            return None
        return self.general_service.answer(text, language)

    def _topic(self, text: str, query: GuestQuery) -> Topic | None:
        if query.topic_id:
            return get_topic(query.topic_id)
        return match_topic(text)

    def _explore(
        self, text: str, guest: Guest, language: str, query: GuestQuery
    ) -> CapabilityResult:
        return self.explorer_service.answer(
            text, guest, language, destination=query.destination, aspect=query.aspect
        )

    def _dispatch(
        self, intent: Intent, text: str, guest: Guest, language: str, query: GuestQuery
    ) -> CapabilityResult:
        if intent == Intent.WEDDING_INFO:
            return self.wedding_service.answer(text, language)
        if intent == Intent.TRAVEL:
            return self.travel_service.answer(text, guest, language, preference=query.preference)
        if intent == Intent.ACCOMMODATION:
            return self.accommodation_service.answer(language)
        if intent == Intent.EXPLORE:
            return self._explore(text, guest, language, query)
        if intent == Intent.HELP:
            return human_help_response(language, self.contact)
        if intent == Intent.FAQ and (topic := self._topic(text, query)):
            return CapabilityResult(topic.answer(language))
        if intent == Intent.GENERAL and (general := self._general(text, language)):
            return CapabilityResult(general)
        if intent in _FIXED_INTENTS:
            return CapabilityResult(_fixed_text(intent, language))
        return unavailable_response(language, "unknown_intent")

    def _deterministic(self, text: str, intents: list[Intent]) -> OrchestratorResult:
        return OrchestratorResult(text=text, intents=intents, deterministic=True)


# ── Deterministic command responses ──────────────────────────────────────────

# Intents answered by a fixed reply from topics.yaml.
_FIXED_INTENTS: dict[Intent, str] = {
    Intent.BODA: "boda",
    Intent.PREBODA: "preboda",
    Intent.HORARIO: "horario",
    Intent.RSVP: "rsvp",
    Intent.MENU: "menu",
    Intent.TRANSPORT: "transporte",
    Intent.UBICACION: "ubicacion",
    Intent.OTHER: "otros",
}


def _fixed_text(intent: Intent, language: str) -> str:
    content = get_content()
    name = _FIXED_INTENTS[intent]
    if name == "rsvp":
        name = "rsvp_open" if content.wedding.rsvp_is_open() else "rsvp_closed"
    return getattr(content.topics_file.replies, name).get(language)


_START_ES = """{greeting} 👋 Soy {assistant}, el asistente de la boda de {couple}.

Usa estos comandos:

📋 /boda — Fecha, hora, lugar y vestimenta
🎉 /preboda — El encuentro previo
🕐 /horario — Horarios de los eventos
📍 /ubicacion — Ubicación y cómo llegar
✅ /rsvp — Confirmar asistencia
🍽️ /menu — Consultar el menú
🏨 /alojamiento — Opciones de alojamiento
🚗 /transporte — Cómo llegar desde tu ciudad
🗺️ /recomendaciones — Qué ver, hacer y comer en la zona
ℹ️ /otros — Información general
❓ /ayuda — Ver qué puedo hacer por ti

¡O simplemente escríbeme lo que necesites!"""

_START_EN = """{greeting} 👋 I'm {assistant}, the assistant for {couple}'s wedding.

Use these commands:

📋 /boda — Date, time, venue and dress code
🎉 /preboda — The pre-wedding gathering
🕐 /horario — Event times
📍 /ubicacion — Location and directions
✅ /rsvp — Confirm attendance
🍽️ /menu — The menu
🏨 /alojamiento — Accommodation options
🚗 /transporte — Getting here from your city
🗺️ /recomendaciones — What to see, do and eat nearby
ℹ️ /otros — General information
❓ /ayuda — What I can do for you

Or just write what you need!"""


def _start_text(language: str, name: str | None = None) -> str:
    content = get_content()
    english = language == "en"
    hello = "Hi" if english else "¡Hola"
    greeting = f"{hello}, {name}!" if name else f"{hello}!"
    return (_START_EN if english else _START_ES).format(
        greeting=greeting,
        assistant=content.wedding.assistant.name,
        couple=content.couple_en if english else content.couple_es,
    )
