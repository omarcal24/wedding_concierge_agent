"""Frequent questions, answered from the wedding's own topics.yaml."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.conversation import ConversationService
from backend.app.core.config import Settings
from backend.app.domain.explorer import ExplorerService
from backend.app.domain.orchestrator import Intent, IntentRouter
from backend.app.domain.topics import match_topic
from backend.app.models import Destination, Escalation, Guest


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("¿Podemos llegar con nuestro coche?", "car"),
        ("¿Se puede aparcar allí?", "car"),
        ("¿Podemos venir con la niña?", "children"),
        ("¿Qué ropa me recomendáis?", "dress_code"),
        ("¿Valen zapatos planos?", "dress_code"),
        ("Tengo alergia a las nueces", "diet_menu"),
        ("¿Habrá plato vegano?", "diet_menu"),
        ("¿En qué mesa estaré?", "seating"),
        ("¿Se admiten peticiones de canciones?", "songs"),
        ("¿Admiten perros?", "pets"),
        ("¿Dónde cojo el autobús?", "wedding_bus"),
        ("¿A qué hora es el vermut?", "pre_wedding"),
        ("¿Hasta cuándo confirmo?", "rsvp_how"),
        ("¿Tenéis lista de boda?", "gifts"),
        ("¿Es accesible en silla de ruedas?", "undecided"),
        ("¿Quién eres?", "who_is_assistant"),
        ("Who is Lumo?", "who_is_assistant"),
        ("¿Qué sabes hacer?", "bot_help"),
        ("¿Quiénes son los novios?", "couple"),
        ("¿La ceremonia y el banquete son en el mismo lugar?", "same_place"),
        ("Para ir de Figueres a la masía, ¿qué hago?", "base_to_venue"),
        ("¿Cómo llegamos?", "how_to_arrive"),
        ("Pásame los detalles de la boda", "wedding_overview"),
        ("¡Mil gracias!", "thanks"),
        ("Will it be raining? What's the weather like?", "weather"),
    ],
)
def test_frequent_questions_match_a_curated_topic(text: str, topic: str) -> None:
    matched = match_topic(text)
    assert matched is not None and matched.id == topic


@pytest.mark.parametrize(
    "text",
    [
        "¿Cuántas horas son en coche desde Toulouse?",
        "¿Hay tren desde Zaragoza?",
        "Gracias, ¿cuándo empieza la ceremonia?",
        "¿Dónde ceno en Girona?",
        "Lumo, ¿qué día llega mi paquete?",
        "¿Cómo se llega desde Reus?",
        "¿A qué hora sale el bus desde Valencia?",
    ],
)
def test_other_questions_are_not_captured(text: str) -> None:
    assert match_topic(text) is None


def test_lodging_questions_are_not_captured_by_a_topic() -> None:
    intents = IntentRouter().classify("Busco un hostal con parking")
    assert Intent.ACCOMMODATION in intents


@pytest.mark.parametrize(
    "text",
    ["¿Qué ruta hay hasta Figueres saliendo desde Reus?", "¿Y para llegar desde Reus?"],
)
def test_directions_are_not_answered_with_tourism(text: str) -> None:
    assert IntentRouter().classify(text) == [Intent.TRAVEL]


def test_an_allergy_is_pointed_to_the_form_and_not_recorded(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text("99", "199", "Tengo alergia al huevo")

    assert "formulario" in reply.text and reply.escalated is False
    assert session.scalars(select(Escalation)).all() == []


CONTACT = Settings(
    _env_file=None,
    organizer_contact_name="Persona de contacto",
    organizer_contact_channel="+34 000 000 000",
)


@pytest.mark.parametrize("text", ["urgencia", "Necesito hablar con alguien", "/ayuda"])
def test_urgent_requests_get_the_configured_contact(session: Session, text: str) -> None:
    reply = ConversationService(session, CONTACT).handle_telegram_text("99", "199", text)

    assert "+34 000 000 000" in reply.text


@pytest.mark.parametrize("text", ["Somos 4 en casa", "¿Me pasáis un número de cuenta?"])
def test_ordinary_messages_do_not_share_the_contact(session: Session, text: str) -> None:
    reply = ConversationService(session, CONTACT).handle_telegram_text("99", "199", text)

    assert "+34 000 000 000" not in reply.text


class FakeLLM:
    """Stands in for the model: returns a fixed reading for every message."""

    available = True

    def __init__(self, reading: str) -> None:
        self.reading = reading

    def complete_json(self, system_prompt: str, user_prompt: str, *, timeout: float) -> str:
        return self.reading

    def compose(self, system_prompt: str, user_prompt: str) -> str | None:
        return None  # keep the curated text as it is


@pytest.mark.parametrize(
    ("reading", "expected", "escalated"),
    [
        ('{"intents": ["faq"], "topic_id": "dress_code"}', "cóctel de verano", False),
        ('{"intents": ["unknown"]}', "no tengo información confirmada", True),
        # Not JSON, or a topic we do not have: the rules read it, and they find nothing.
        ("Claro, ven en chanclas", "no tengo información confirmada", True),
        ('{"intents": ["faq"], "topic_id": "flip_flops"}', "no tengo información confirmada", True),
    ],
)
def test_the_model_can_only_pick_a_curated_answer(
    session: Session, reading: str, expected: str, escalated: bool
) -> None:
    service = ConversationService(session, Settings(_env_file=None), llm_client=FakeLLM(reading))

    reply = service.handle_telegram_text("99", "199", "¿Desentono si voy en chanclas?")

    assert expected in reply.text.lower()
    assert reply.escalated is escalated


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        ('{"intents": ["faq"], "topic_id": "children"}', "bienvenidos"),
        ('{"intents": ["unknown"]}', "No tengo información confirmada"),
    ],
)
def test_the_model_reading_decides_over_a_loose_wedding_keyword(
    session: Session, reading: str, expected: str
) -> None:
    service = ConversationService(session, Settings(_env_file=None), llm_client=FakeLLM(reading))

    reply = service.handle_telegram_text("99", "199", "¿En la boda caben los chiquillos?")

    assert expected in reply.text


class OneDestination:
    destination = Destination(
        name="Girona",
        summary_es="RESUMEN",
        distance_note="DISTANCIA",
        duration_note_es="DURACION",
        car_note_es="COCHE",
        highlights_es="MONUMENTOS",
        gastronomy_es="PLATOS",
        restaurants_es="RESTAURANTES",
    )

    def list_active(self) -> list[Destination]:
        return [self.destination]

    def find_by_text(self, text: str) -> Destination:
        return self.destination


@pytest.mark.parametrize(
    ("text", "includes_sights"),
    [
        ("tapas en girona", False),
        ("¿Algún restaurante en Girona?", False),
        ("Visitar y comer en Girona", True),
        ("Girona", True),
    ],
)
def test_food_questions_get_only_the_food_sections(text: str, includes_sights: bool) -> None:
    service = ExplorerService(None, OneDestination())

    reply = service.answer(text, Guest(telegram_user_id="1"), "es").text

    assert "PLATOS" in reply and "RESTAURANTES" in reply
    assert ("MONUMENTOS" in reply) is includes_sights
