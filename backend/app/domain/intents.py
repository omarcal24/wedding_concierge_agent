"""What a guest is asking: intents, the structured query, and the rule-based reader.

The rule-based reader is the offline fallback for `understanding.QueryUnderstanding`
(which uses the LLM). Both produce the same `GuestQuery`, which is all the orchestrator
reads. Rules match whole words only: "ahora" is not "hora" and "busco" is not "bus".
Place names are entities (`GuestQuery.destination`), never intents: a guest who names
the base town is not asking for tourism.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ValidationError

from backend.app.content import get_content
from backend.app.content.formatting import WEEKDAYS
from backend.app.domain.text import normalize_text
from backend.app.domain.topics import match_topic

COMMANDS: dict[str, str] = {
    "/start": "start",
    "/inicio": "start",
    "/boda": "boda",
    "/wedding": "boda",
    "/preboda": "preboda",
    "/horario": "horario",
    "/ubicacion": "ubicacion",
    "/location": "ubicacion",
    "/rsvp": "rsvp",
    "/menu": "menu",
    "/alojamiento": "alojamiento",
    "/hotel": "alojamiento",
    "/transporte": "transporte",
    "/viaje": "transporte",
    "/travel": "transporte",
    "/otros": "otros",
    "/other": "otros",
    "/ayuda": "ayuda",
    "/help": "ayuda",
    "/explorar": "explorar",
    "/explore": "explorar",
    "/recomendaciones": "explorar",
    "/recommendations": "explorar",
}


class Intent(StrEnum):
    START = "start"
    GREETING = "greeting"
    BODA = "boda"
    PREBODA = "preboda"
    HORARIO = "horario"
    UBICACION = "ubicacion"
    RSVP = "rsvp"
    MENU = "menu"
    WEDDING_INFO = "wedding_info"
    TRAVEL = "travel"
    ACCOMMODATION = "accommodation"
    EXPLORE = "explore"
    TRANSPORT = "transport"
    OTHER = "other"
    HELP = "help"
    FAQ = "faq"
    GENERAL = "general"  # stable general knowledge, answered by the LLM (only via the LLM reader)
    UNKNOWN = "unknown"


COMMAND_TO_INTENT: dict[str, Intent] = {
    "start": Intent.START,
    "boda": Intent.BODA,
    "preboda": Intent.PREBODA,
    "horario": Intent.HORARIO,
    "ubicacion": Intent.UBICACION,
    "rsvp": Intent.RSVP,
    "menu": Intent.MENU,
    "alojamiento": Intent.ACCOMMODATION,
    "transporte": Intent.TRANSPORT,
    "otros": Intent.OTHER,
    "ayuda": Intent.HELP,
    "explorar": Intent.EXPLORE,
}

REGION = "region"  # GuestQuery.destination for the area as a whole (its name, or "la zona")
Aspect = Literal["food", "sights", "all"]
Preference = Literal["cheapest", "fastest"]


class GuestQuery(BaseModel):
    """What the guest asked, in a shape deterministic handlers can answer from."""

    intents: list[Intent]  # most important first, never empty
    topic_id: str | None = None  # a curated topic, when intents[0] is FAQ
    destination: str | None = None  # an active destination slug, REGION, or None
    aspect: Aspect = "all"  # for EXPLORE: food only, sights only, or the whole sheet
    preference: Preference | None = None  # for TRAVEL: "the cheapest/fastest way"
    source: Literal["command", "rules", "llm"] = "rules"


class PreviousTurn(BaseModel):
    """The last question in this conversation, so "¿y en Girona?" can be read."""

    text: str
    intents: list[Intent]
    destination: str | None = None
    aspect: Aspect = "all"

    @classmethod
    def from_query(cls, text: str, query: GuestQuery) -> PreviousTurn:
        return cls(
            text=text[:300],
            intents=query.intents,
            destination=query.destination,
            aspect=query.aspect,
        )

    @classmethod
    def from_json(cls, raw: str | None) -> PreviousTurn | None:
        if not raw:
            return None
        try:
            return cls.model_validate(json.loads(raw))
        except (ValueError, ValidationError):
            return None

    def to_json(self) -> str:
        return self.model_dump_json()


@dataclass(frozen=True, slots=True)
class DestinationRef:
    slug: str
    name: str


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(normalize_text(term))}(?!\w)")


@lru_cache(maxsize=4096)
def _compiled(term: str) -> re.Pattern[str]:
    return _term_pattern(term)


def has_term(text: str, terms: set[str] | frozenset[str]) -> bool:
    """Whether any term appears in the text as whole words (accents and case ignored)."""
    normalized = normalize_text(text)
    return any(_compiled(term).search(normalized) for term in terms)


REGION_TERMS = frozenset(
    {
        "la zona", "esta zona", "la region", "los alrededores",
        "por alli", "por aqui", "the area", "the region", "around there",
    }
)  # fmt: skip

FOOD_TERMS = frozenset(
    {
        "comer", "come", "comemos", "comida", "comidas", "cenar", "cena", "almorzar",
        "almuerzo", "desayunar",
        "restaurante", "restaurantes", "gastronomia", "probar", "plato", "platos", "tapas",
        "tapear", "jamon", "vino", "vinos", "tipico", "tipicos", "tipica", "tipicas",
        "eat", "food", "restaurant", "restaurants", "dinner", "lunch", "dish", "dishes",
    }
)  # fmt: skip
SIGHT_TERMS = frozenset(
    {
        "que ver", "que hacer", "visitar", "visita", "turismo", "monumento", "monumentos",
        "ver", "conocer", "what to see", "things to do", "sightseeing", "visit", "see",
    }
)  # fmt: skip


def region_terms() -> frozenset[str]:
    region = get_content().wedding.region
    return REGION_TERMS | {region.name, *region.aliases}


def find_destination(text: str, destinations: list[DestinationRef]) -> str | None:
    """The destination slug the text names; REGION for the area as a whole; else None."""
    for dest in destinations:
        if has_term(text, {dest.slug, dest.name}):
            return dest.slug
    if has_term(text, region_terms()):
        return REGION
    return None


def detect_aspect(text: str) -> Aspect:
    food, sights = has_term(text, FOOD_TERMS), has_term(text, SIGHT_TERMS)
    if food and not sights:
        return "food"
    if sights and not food:
        return "sights"
    return "all"


class IntentRouter:
    HELP_TERMS = {
        "human", "real person", "talk to a person", "organizer", "organiser",
        "ayuda humana", "una persona real", "con una persona", "urgencia", "urgente",
        "emergencia", "urgent", "emergency", "contacto de los novios",
        "telefono de los novios", "telefono de contacto", "organizador", "organizadora",
        "hablar con alguien",
    }  # fmt: skip
    RSVP_TERMS = {
        "confirmo asistencia", "confirmamos asistencia", "confirmo mi asistencia",
        "confirmar asistencia", "no puedo asistir", "no podre asistir", "no puedo ir",
        "no podremos asistir", "rsvp", "i confirm", "we confirm", "i cannot attend",
        "we cannot attend",
    }  # fmt: skip
    ACCOMMODATION_TERMS = {
        "alojamiento", "alojamientos", "alojarme", "alojarse", "alojarnos", "hospedaje",
        "hospedarse", "hospedarnos", "hospedo", "estadia", "acomodacion", "hotel", "hoteles",
        "hostal", "hostales", "pension", "pensiones", "casa rural", "casas rurales",
        "habitacion", "habitaciones", "quedarme", "quedarse", "quedarnos", "dormir",
        "pernoctar", "quedar", "airbnb", "apartamento", "apartamentos",
        "accommodation", "stay", "sleep", "lodging", "where to stay", "guesthouse", "inn",
        "room", "rooms",
    }  # fmt: skip
    EXPLORE_TERMS = {
        "what can i do", "tourism", "visit", "restaurant", "restaurants", "activity",
        "activities", "things to do", "recommendation", "recommendations", "sightseeing",
        "day trip", "what to eat", "where to eat", "local food", "tapas",
        "que puedo hacer", "que podemos hacer", "turismo", "visitar", "restaurante",
        "restaurantes", "actividad", "actividades", "recomendacion", "recomendaciones",
        "que ver", "que hacer", "excursion", "excursiones", "donde comer", "que comer",
        "comer", "cenar", "comida", "probar", "platos", "gastronomia", "planes",
    }  # fmt: skip
    TRAVEL_TERMS = {
        "how do i get", "how to get", "how can i get", "route", "travel", "flight",
        "flights", "fly", "fly to", "come back", "go back", "from", "airport", "train",
        "trains", "drive", "driving", "how long", "how far",
        "llegar", "llego", "llegamos", "llegaremos", "ruta", "rutas", "viaje", "viajes",
        "vuelo", "vuelos", "volar", "avion", "salir de", "regresar", "volver", "aeropuerto",
        "aeropuertos", "tren", "trenes", "conducir", "venir", "vengo", "venimos",
        "ir desde", "transporte", "viajar", "desde", "tarda", "tardo",
        "tardamos", "se tarda", "cuanto tiempo", "distancia", "lejos", "kilometros",
    }  # fmt: skip
    # Getting around once here: answered by the general info sheet (/otros).
    LOCAL_TRANSPORT_TERMS = {
        "taxi", "taxis", "uber", "cabify", "alquilar coche", "alquilar un coche",
        "coche de alquiler", "rent a car", "car rental", "rental car", "moverse",
        "movernos", "moverme", "necesito coche", "hace falta coche", "do i need a car",
        "autobus", "autobuses", "bus", "buses",
    }  # fmt: skip
    # Words that do ask about the destination itself, even next to directions.
    SIGHTSEEING_TERMS = {
        "que ver", "que hacer", "donde comer", "que comer", "restaurante", "restaurantes",
        "recomendacion", "recomendaciones", "turismo", "things to do", "where to eat",
        "what to eat", "recommendation", "recommendations",
    }  # fmt: skip
    WEDDING_TERMS = {
        "wedding", "ceremony", "venue", "dress code", "friday", "pre-wedding", "pre wedding",
        "schedule", "time", "pickup", "boda", "ceremonia", "direccion", "viernes",
        "preboda", "pre boda", "hora", "recogida",
    }  # fmt: skip
    VENUE_TERMS = {
        "recinto", "finca", "lugar de la boda", "sitio de la boda",
        "where is the wedding", "wedding venue",
    }  # fmt: skip
    GREETING_TERMS = {
        "hola", "hello", "hi", "hey", "buenas", "buenos dias", "buenas tardes",
        "buenas noches", "good morning", "good afternoon", "good evening", "que tal",
        "saludos",
    }  # fmt: skip

    def date_statement_terms(self) -> set[str]:
        """Words that are normal inside a statement of travel dates ("salgo de <town> el
        domingo"), so on their own they do not show the guest is asking something.
        """
        content = get_content()
        places = [d.name for d in content.places.destinations]
        weekdays = [WEEKDAYS[lang][i] for lang in ("es", "en") for i in (4, 6)]  # Fri, Sun
        return {
            *content.base_aliases,
            *places,
            *content.wedding.travel.gateway_cities,
            content.wedding.region.name,
            *weekdays,
        }

    def classify(self, text: str, *, ignore: set[str] | None = None) -> list[Intent]:
        stripped = text.strip().lower()
        command_key = COMMANDS.get(stripped)
        if command_key and (intent := COMMAND_TO_INTENT.get(command_key)):
            return [intent]

        normalized = normalize_text(text)
        for term in ignore or ():
            normalized = _compiled(term).sub(" ", normalized)
        if has_term(normalized, self.HELP_TERMS):
            return [Intent.HELP]
        if has_term(normalized, self.VENUE_TERMS | set(get_content().venue_aliases)):
            return [Intent.UBICACION]

        lodging = has_term(normalized, self.ACCOMMODATION_TERMS)
        # A curated answer wins over loose keywords, unless the guest asks about lodging.
        if match_topic(normalized) and not lodging:
            return [Intent.FAQ]

        intents: list[Intent] = []
        if lodging:
            intents.append(Intent.ACCOMMODATION)
        to_base = {f"ir a {name}" for name in get_content().base_aliases}
        travel = has_term(normalized, self.TRAVEL_TERMS | to_base)
        explore = has_term(normalized, self.EXPLORE_TERMS)
        if explore and travel and not has_term(normalized, self.SIGHTSEEING_TERMS):
            explore = False  # "¿cómo llego a Girona?" asks for directions, not tourism
        if explore:
            intents.append(Intent.EXPLORE)
        if travel:
            intents.append(Intent.TRAVEL)
        if has_term(normalized, self.WEDDING_TERMS):
            intents.append(Intent.WEDDING_INFO)

        if not intents:
            if has_term(normalized, self.RSVP_TERMS):
                return [Intent.RSVP]
            if has_term(normalized, self.LOCAL_TRANSPORT_TERMS):
                return [Intent.OTHER]
            if has_term(normalized, self.GREETING_TERMS):
                return [Intent.GREETING]
            return [Intent.UNKNOWN]
        return intents

    def understand(
        self,
        text: str,
        destinations: list[DestinationRef],
        previous: PreviousTurn | None = None,
    ) -> GuestQuery:
        """The rule-based reading of a message, as a structured query."""
        intents = self.classify(text)
        destination = find_destination(text, destinations)
        aspect = detect_aspect(text)
        source: Literal["command", "rules"] = (
            "command" if text.strip().lower() in COMMANDS else "rules"
        )

        short = len(normalize_text(text).split()) <= 6
        follows_explore = previous is not None and previous.intents[:1] == [Intent.EXPLORE]
        if intents in ([Intent.UNKNOWN], [Intent.GREETING]) and destination is not None:
            intents = [Intent.EXPLORE]  # only a place: "¿Girona?", "¿y en Cadaqués?"
        elif intents == [Intent.UNKNOWN] and follows_explore and short and aspect != "all":
            intents = [Intent.EXPLORE]  # "¿y lo típico?" right after a destination
        if intents == [Intent.EXPLORE] and follows_explore and short and previous is not None:
            # A short follow-up keeps the place, or what was asked about it, when it omits it.
            destination = destination or previous.destination
            if aspect == "all":
                aspect = previous.aspect

        topic = match_topic(text) if intents[0] == Intent.FAQ else None
        return GuestQuery(
            intents=intents,
            topic_id=topic.id if topic else None,
            destination=destination,
            aspect=aspect,
            source=source,
        )
