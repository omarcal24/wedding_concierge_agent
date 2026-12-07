from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from backend.app.calls.confirmation import (
    CallFlow,
    find_party_size,
    find_rooms,
    find_stay_dates,
    match_accommodations,
    wants_call,
)
from backend.app.conversation import ConversationService
from backend.app.models import Accommodation, CallRequest, Guest
from tests.phase3_fakes import (
    CHECK_IN,
    CHECK_OUT,
    INSIDE_HOURS,
    OUTSIDE_HOURS,
    FakeVoiceProvider,
    make_service,
    settings,
)

USER = "108"


def chat(session: Session, **kw):
    """A conversation with the call flow attached, in calling hours unless told otherwise."""
    provider = kw.pop("provider", FakeVoiceProvider())
    service = make_service(session, provider=provider, **kw)
    conversation = ConversationService(
        session, settings=settings(), call_flow=CallFlow(session, service)
    )

    def say(text: str):
        return conversation.handle_telegram_text(USER, "chat-1", text)

    return say, service, provider


def request_of(session: Session) -> CallRequest:
    return session.query(CallRequest).order_by(CallRequest.id.desc()).first()


# ── reading messages ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "¿Puedes llamar al hotel La Brújula?",
        "llama a la Posada y pregunta si hay habitaciones",
        "Can you call the hotel for me?",
        "pregúntale al hotel si tiene sitio",
        "consúltalo por teléfono",
    ],
)
def test_requests_to_phone_are_recognized(text: str) -> None:
    assert wants_call(text)


@pytest.mark.parametrize(
    "text", ["Me llamo Ana", "¿Dónde puedo dormir?", "¿Hay hoteles en Figueres?"]
)
def test_ordinary_accommodation_questions_are_not_call_requests(text: str) -> None:
    assert not wants_call(text)


@pytest.mark.parametrize(
    ("text", "dates"),
    [
        ("del 9 al 11 de junio", (CHECK_IN, CHECK_OUT)),
        ("9-11 de junio de 2028", (CHECK_IN, CHECK_OUT)),
        ("from 9 to 11 June", (CHECK_IN, CHECK_OUT)),
        ("june 9-11", (CHECK_IN, CHECK_OUT)),
        ("el 9 de junio y el 11 de junio", (CHECK_IN, CHECK_OUT)),
        ("entrada el 9 de junio, 2 noches", (CHECK_IN, CHECK_IN + timedelta(days=2))),
        ("el 9 de junio", (CHECK_IN, None)),
        ("quiero una habitación", (None, None)),
    ],
)
def test_stay_dates(text: str, dates) -> None:
    assert find_stay_dates(text) == dates


@pytest.mark.parametrize(
    ("text", "people", "rooms"),
    [
        ("somos 2", 2, None), ("para 3 personas", 3, None), ("dos adultos", 2, None),
        ("2 adultos y 1 habitación", 2, 1), ("somos cuatro, dos habitaciones", 4, 2),
        ("for 2 guests", 2, None), ("una habitación doble", None, 1), ("hola", None, None),
    ],
)  # fmt: skip
def test_party_size_and_rooms(text: str, people, rooms) -> None:
    assert find_party_size(text) == people and find_rooms(text) == rooms


def test_the_message_names_the_property(session: Session) -> None:
    options = session.query(Accommodation).all()
    assert [a.name for a in match_accommodations("llama al Hotel La Brújula", options)] == [
        "Hotel La Brújula"
    ]
    assert [a.name for a in match_accommodations("llama al posada la veleta", options)] == [
        "Posada La Veleta"
    ]
    assert match_accommodations("llama a un hotel", options) == []


# ── missing details come first (AC-P3-CONF-01) ──────────────────────────────


def test_missing_details_are_asked_before_any_offer_to_call(session: Session) -> None:
    say, service, provider = chat(session)
    reply = say("¿Puedes llamar al hotel La Brújula para ver si hay habitación?")
    assert "Para llamar necesito saber" in reply.text
    assert "la fecha de entrada" in reply.text and "la fecha de salida" in reply.text
    assert "cuántas personas" in reply.text
    assert "¿Quieres que llame?" not in reply.text  # no offer yet
    assert request_of(session).status == "pending_confirmation" and provider.orders == []


def test_without_naming_a_hotel_the_bot_lists_those_it_can_call(session: Session) -> None:
    say, _, _ = chat(session)
    reply = say("¿Puedes llamar a un hotel por mí? Del 9 al 11 de junio, somos 2")
    assert "el alojamiento" in reply.text and "Hotel La Brújula" in reply.text
    assert "Posada La Veleta" not in reply.text  # it has no phone: not offered


def test_details_can_arrive_over_several_messages(session: Session) -> None:
    say, _, _ = chat(session)
    say("llama al hotel La Brújula")
    asks_people = say("del 9 al 11 de junio")
    assert "cuántas personas" in asks_people.text and "fecha" not in asks_people.text
    summary = say("somos 2")
    assert "Esto es lo que voy a preguntar por teléfono" in summary.text


# ── the summary and the explicit yes (AC-P3-CONF-02/03/04) ──────────────────


def ready(session: Session):
    say, service, provider = chat(session)
    summary = say("llama al hotel La Brújula del 9 al 11 de junio, somos 2")
    return say, service, provider, summary


def test_the_summary_has_everything_the_guest_must_approve(session: Session) -> None:
    _, _, _, summary = ready(session)
    for part in (
        "Hotel La Brújula (Figueres)",
        "viernes 9 de junio de 2028",
        "domingo 11 de junio de 2028",
        "Personas: 2",
        "Habitaciones: 1",
        "No reservaré nada ni daré datos de pago",
        "asistente automático",
        "¿Quieres que llame?",
    ):
        assert part in summary.text, part


def test_no_call_is_placed_before_an_explicit_yes(session: Session) -> None:
    _, _, provider, summary = ready(session)
    assert summary.dispatch_call_id is None and provider.orders == []
    assert request_of(session).status == "pending_confirmation"


@pytest.mark.parametrize(
    "vague", ["quizá", "no sé", "déjame pensarlo", "ok pero antes dime el precio"]
)
def test_a_vague_reply_is_not_a_confirmation(session: Session, vague: str) -> None:
    say, _, provider, _ = ready(session)
    reply = say(vague)
    assert reply.dispatch_call_id is None and provider.orders == []
    assert request_of(session).status == "pending_confirmation"


def test_an_unrelated_question_is_answered_and_the_request_stays_open(session: Session) -> None:
    say, _, _, _ = ready(session)
    reply = say("/boda")
    assert "17:30" in reply.text and reply.dispatch_call_id is None
    assert request_of(session).status == "pending_confirmation"


def test_an_explicit_yes_confirms_and_keeps_the_evidence(session: Session) -> None:
    say, _, _, _ = ready(session)
    reply = say("Sí, adelante")
    request = request_of(session)
    assert reply.dispatch_call_id == request.id and "voy a llamar ahora" in reply.text
    assert "no se hará ninguna reserva" in reply.text
    assert request.status == "confirmed" and request.confirmation_text == "Sí, adelante"
    assert "Hotel La Brújula" in request.confirmation_summary
    assert request.confirmed_params["party_size"] == 2


def test_a_second_yes_does_not_start_a_second_call(session: Session) -> None:
    say, _, _, _ = ready(session)
    assert say("sí").dispatch_call_id is not None
    again = say("sí")
    assert again.dispatch_call_id is None and "está en marcha" in again.text
    assert session.query(CallRequest).count() == 1


def test_saying_no_cancels_without_calling(session: Session) -> None:
    say, _, provider, _ = ready(session)
    reply = say("no")
    assert "no llamo" in reply.text.lower() and provider.orders == []
    assert request_of(session).status == "cancelled"


# ── changing something needs a new yes (AC-P3-CONF-05) ──────────────────────


def test_changing_a_detail_before_the_yes_shows_a_new_summary(session: Session) -> None:
    say, _, _, _ = ready(session)
    reply = say("mejor somos 3")
    assert "Personas: 3" in reply.text and reply.dispatch_call_id is None
    assert "Habitaciones" in reply.text  # three people: the room count is asked or shown


def test_a_yes_that_also_changes_something_is_not_a_confirmation(session: Session) -> None:
    say, _, _, _ = ready(session)
    reply = say("sí, pero para 4 personas")
    assert reply.dispatch_call_id is None and "Personas: 4" in reply.text
    assert request_of(session).status == "pending_confirmation"


def test_a_change_after_confirming_asks_again(session: Session) -> None:
    say, _, _, _ = ready(session)
    say("sí")
    assert request_of(session).status == "confirmed"
    reply = say("cambio las fechas: del 10 al 12 de junio")
    assert "¿Quieres que llame?" in reply.text and reply.dispatch_call_id is None
    request = request_of(session)
    assert request.status == "pending_confirmation" and request.confirmed_at is None
    assert say("sí").dispatch_call_id == request.id


# ── when it cannot or should not call ───────────────────────────────────────


def test_with_calls_switched_off_the_guest_gets_the_contact_details(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider, calls_enabled=False)
    conversation = ConversationService(
        session, settings=settings(), call_flow=CallFlow(session, service)
    )
    reply = conversation.handle_telegram_text(USER, "c", "llama al hotel La Brújula")
    assert "Todavía no puedo hacer llamadas" in reply.text and "000 000 001" in reply.text
    assert session.query(CallRequest).count() == 0 and provider.orders == []


def test_a_property_without_a_phone_is_not_called(session: Session) -> None:
    say, _, provider = chat(session)
    reply = say("llama al posada la veleta del 9 al 11 de junio, somos 2")
    assert "example.com/posada-la-veleta" in reply.text and session.query(CallRequest).count() == 0
    assert provider.orders == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("llama al hotel La Brújula del 9 al 11 de diciembre, somos 2", "fechas de la boda"),
        ("llama al hotel La Brújula del 11 al 9 de junio, somos 2", "posterior"),
        ("llama al hotel La Brújula del 1 al 25 de junio, somos 2", "14 noches"),
    ],
)
def test_stays_outside_the_wedding_or_too_long_are_not_called(
    session: Session, text: str, expected: str
) -> None:
    say, _, provider = chat(session)
    reply = say(text)
    assert expected in reply.text and provider.orders == []
    assert request_of(session).status == "cancelled"


def test_outside_calling_hours_the_bot_says_when_to_ask_again(session: Session) -> None:
    say, _, provider = chat(session, now=OUTSIDE_HOURS)
    reply = say("llama al hotel La Brújula del 9 al 11 de junio, somos 2")
    assert "horario de llamadas (9:00–20:00" in reply.text and provider.orders == []
    assert request_of(session).status == "cancelled"


def test_an_old_unanswered_question_expires(session: Session) -> None:
    say, service, _, _ = ready(session)
    stale = make_service(session, now=INSIDE_HOURS + timedelta(hours=25))
    conversation = ConversationService(
        session, settings=settings(), call_flow=CallFlow(session, stale)
    )
    reply = conversation.handle_telegram_text(USER, "chat-1", "sí")
    assert reply.dispatch_call_id is None  # the old request no longer waits for a yes
    assert request_of(session).status == "cancelled"


def test_hotel_dates_do_not_become_the_guests_travel_dates(session: Session) -> None:
    say, _, _, _ = ready(session)
    guest = session.query(Guest).filter_by(telegram_user_id=USER).one()
    assert guest.pending_profile is None and guest.travel_date is None
    assert guest.arrival_date is None


def test_the_profile_fills_in_what_it_already_knows(session: Session) -> None:
    guest = session.query(Guest).filter_by(telegram_user_id=USER).first()
    if guest is None:
        guest = Guest(telegram_user_id=USER)
        session.add(guest)
    guest.arrival_date, guest.departure_date, guest.party_size = CHECK_IN, CHECK_OUT, 2
    session.commit()
    say, _, _ = chat(session)
    summary = say("llama al hotel La Brújula")
    assert "¿Quieres que llame?" in summary.text and "Personas: 2" in summary.text


def test_english_conversation(session: Session) -> None:
    say, _, _ = chat(session)
    summary = say("Can you call the hotel La Brújula from 9 to 11 June for 2 guests?")
    assert "This is what I will ask by phone" in summary.text
    assert "Shall I call?" in summary.text


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("sí", "confirm"), ("Sí, adelante", "confirm"), ("vale, llámalos", "confirm"),
        ("ok", "confirm"), ("yes please", "confirm"), ("de acuerdo", "confirm"),
        ("no", "cancel"), ("no, gracias", "cancel"), ("mejor no", "cancel"), ("cancelar", "cancel"),
        ("no sé", "other"), ("quizá", "other"), ("ok pero antes dime el precio", "other"),
        ("sí, pero para 4 personas", "other"), ("no estoy seguro de las fechas", "other"),
        ("", "other"),
    ],
)  # fmt: skip
def test_only_a_plain_yes_or_no_counts(text: str, kind: str) -> None:
    from backend.app.calls.confirmation import classify_call_reply

    assert classify_call_reply(text) == kind
