from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.conversation import ConversationService
from backend.app.models import Escalation, Guest


def test_start_command_returns_menu(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="99",
        telegram_chat_id="199",
        text="/start",
        name="Noa",
    )

    assert reply.escalated is False
    assert "Noa" in reply.text
    assert "/boda" in reply.text
    assert "/alojamiento" in reply.text
    assert "/transporte" in reply.text


def test_boda_command_returns_details(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="99b",
        telegram_chat_id="199b",
        text="/boda",
    )

    assert reply.escalated is False
    assert "17:30" in reply.text
    assert "Masía La Cometa Azul" in reply.text
    assert "Cóctel de verano" in reply.text


def test_preboda_command(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="99c",
        telegram_chat_id="199c",
        text="/preboda",
    )

    assert reply.escalated is False
    assert "Vermut" in reply.text and "20:00" in reply.text


def test_otros_command(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="99d",
        telegram_chat_id="199d",
        text="/otros",
    )

    assert reply.escalated is False
    assert "bienvenidos" in reply.text


def test_greeting_returns_welcome_message(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="100",
        telegram_chat_id="200",
        text="Buenas!",
        name="Iker",
    )

    assert reply.escalated is False
    assert "ayudarte" in reply.text


def test_greeting_defaults_to_spanish(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="100b",
        telegram_chat_id="200b",
        text="Good evening",
    )

    assert reply.escalated is False
    assert "help" in reply.text.lower() or "ayudarte" in reply.text.lower()


def test_greeting_does_not_override_real_intent(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="100c",
        telegram_chat_id="200c",
        text="Buenas, ¿a qué hora empieza la boda?",
    )

    assert "17:30" in reply.text


def test_wedding_time_comes_from_database(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="101",
        telegram_chat_id="201",
        text="¿A qué hora empieza la ceremonia?",
        name="Noa",
    )

    assert "17:30" in reply.text


def test_valencia_route_returns_curated_guidance(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="102",
        telegram_chat_id="202",
        text="Salgo desde Valencia, ¿qué ruta me recomiendas?",
    )

    assert "Valencia" in reply.text
    assert "Barcelona" in reply.text


def test_accommodation_returns_stored_options(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="103",
        telegram_chat_id="203",
        text="Any hotel you recommend?",
    )

    assert "Hotel La Brújula" in reply.text


def test_explorer_lists_the_curated_destinations(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="104",
        telegram_chat_id="204",
        text="Any activities for a free day?",
    )

    assert "Figueres" in reply.text
    assert "Cadaqués" in reply.text


def test_car_memory_is_used_in_later_travel_recommendations(session: Session) -> None:
    service = ConversationService(session)

    first = service.handle_telegram_text(
        telegram_user_id="105",
        telegram_chat_id="205",
        text="I have a car, by the way.",
    )
    second = service.handle_telegram_text(
        telegram_user_id="105",
        telegram_chat_id="205",
        text="Which route from Valencia?",
    )
    guest = session.scalar(select(Guest).where(Guest.telegram_user_id == "105"))

    assert first.escalated is False
    assert guest is not None
    assert guest.has_car is True
    assert "car" in second.text.lower() or "coche" in second.text.lower()


def test_unknown_wedding_information_escalates_without_fabricating(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="106",
        telegram_chat_id="206",
        text="Will there be a photo booth at the wedding?",
    )
    escalations = session.scalars(select(Escalation)).all()

    assert reply.escalated is True
    assert len(escalations) == 1


def test_human_assistance_request_creates_escalation(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="107",
        telegram_chat_id="207",
        text="I need a real person",
    )
    escalations = session.scalars(select(Escalation)).all()

    assert reply.escalated is True
    assert len(escalations) == 1
    assert escalations[0].reason == "human_requested"


def test_transporte_command_asks_origin(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="108",
        telegram_chat_id="208",
        text="/transporte",
    )

    assert reply.escalated is False
    assert "dónde" in reply.text.lower() or "desde" in reply.text.lower()


def test_unauthorized_user_gets_rejection(session: Session) -> None:
    """A user NOT in allowed_users should get a rejection message."""
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="999999_not_allowed",
        telegram_chat_id="chat_999",
        text="/start",
        name="Unknown",
    )

    assert "exclusivo" in reply.text or "exclusive" in reply.text
    assert reply.escalated is False
    assert reply.intents == []


def test_unauthorized_user_does_not_create_guest(session: Session) -> None:
    """An unauthorized message must not create a Guest record."""
    from backend.app.models import Guest as GuestModel

    service = ConversationService(session)
    service.handle_telegram_text(
        telegram_user_id="888888_not_allowed",
        telegram_chat_id="chat_888",
        text="Hola!",
        name="NoGuest",
    )

    guest = session.scalar(
        select(GuestModel).where(GuestModel.telegram_user_id == "888888_not_allowed")
    )
    assert guest is None


def test_id_command_works_for_a_user_who_is_not_allowed(session: Session) -> None:
    """Guests must be able to read their ID before they are on the whitelist."""
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="777777_not_allowed", telegram_chat_id="chat_777", text="/id"
    )

    assert "777777_not_allowed" in reply.text
    assert "novios" in reply.text
    assert reply.escalated is False and reply.intents == []
    assert (
        session.scalar(select(Guest).where(Guest.telegram_user_id == "777777_not_allowed")) is None
    )


def test_id_command_variants_and_english(session: Session, monkeypatch) -> None:
    service = ConversationService(session)
    for text in ("/ID", "  /id@example_bot ", "/myid"):
        reply = service.handle_telegram_text("666666_not_allowed", "chat_666", text)
        assert "666666_not_allowed" in reply.text
    monkeypatch.setattr(ConversationService, "_language", staticmethod(lambda *_: "en"))
    english = service.handle_telegram_text("666666_not_allowed", "chat_666", "/id")
    assert english.text.startswith("Your Telegram ID is: 666666_not_allowed")


def test_rejection_tells_the_guest_how_to_get_their_id(session: Session) -> None:
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="555555_not_allowed", telegram_chat_id="chat_555", text="Hola"
    )
    assert "/id" in reply.text


def test_rejection_follows_the_language_of_the_message(session: Session) -> None:
    service = ConversationService(session)
    english = service.handle_telegram_text(
        "444444_not_allowed", "chat_444", "Hello, is this the wedding assistant?"
    )
    assert english.language == "en" and "exclusive to wedding guests" in english.text
    assert "/id" in english.text
    spanish = service.handle_telegram_text(
        "444444_not_allowed", "chat_444", "Buenas, ¿esto es lo de la boda?"
    )
    assert spanish.language == "es" and "exclusivo" in spanish.text


def test_authorized_user_passes_whitelist(session: Session) -> None:
    """A user in allowed_users should get a normal response."""
    reply = ConversationService(session).handle_telegram_text(
        telegram_user_id="99",
        telegram_chat_id="199_wl",
        text="/start",
        name="Noa",
    )

    assert "Noa" in reply.text
    assert "/boda" in reply.text
