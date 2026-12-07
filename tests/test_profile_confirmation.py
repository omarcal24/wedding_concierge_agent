"""Travel dates written in free text: how they are read, confirmed and saved."""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from backend.app.content.schemas import Rsvp
from backend.app.conversation import ConversationService
from backend.app.core.config import Settings
from backend.app.domain.dates import find_dates
from backend.app.domain.orchestrator import Intent, IntentRouter
from backend.app.domain.profile import ProfileExtractor
from backend.app.domain.profile_confirmation import PendingProfile, classify_reply, format_date
from backend.app.models import Guest

USER = "101"


def service(session: Session) -> ConversationService:
    # No LLM settings, so replies are deterministic and never call a model.
    return ConversationService(session, settings=Settings(_env_file=None))


def say(session: Session, text: str, user: str = USER):
    return service(session).handle_telegram_text(user, f"chat-{user}", text)


def guest_of(session: Session, user: str = USER) -> Guest:
    session.expire_all()
    return session.query(Guest).filter_by(telegram_user_id=user).one()


def june(day: int) -> date:
    return date(2028, 6, day)


# ── natural-language dates ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("el 8 de junio de 2028", june(8)),
        ("miercoles 7 de junio 2028", june(7)),
        ("June 8th, 2028", june(8)),
        ("8 jun", june(8)),  # no year: the wedding year is assumed and shown back
        ("08/06/2028", june(8)),  # day first, as in Spain
        ("2028-06-08", june(8)),
        ("1 de enero de 2029", date(2029, 1, 1)),
    ],
)
def test_dates_are_read_from_natural_language(text: str, expected: date) -> None:
    assert [f.day for f in find_dates(text)] == [expected]


def test_impossible_dates_are_ignored() -> None:
    assert find_dates("el 31 de junio de 2028") == []


def test_dates_are_assigned_by_the_words_around_them() -> None:
    update = ProfileExtractor().extract(
        "My arrival is June 8th 2028, flying from Toronto, and I return on 12 jun", "en"
    )
    assert update.arrival_date == june(8)
    assert update.departure_date == june(12)
    assert update.origin == "Toronto"


def test_leaving_my_city_is_the_travel_date_not_a_date_at_the_wedding() -> None:
    update = ProfileExtractor().extract("Desde Lima, saliendo el 6 de junio de 2028", "es")
    assert update.travel_date == june(6)
    assert update.arrival_date is None and update.departure_date is None
    assert update.ambiguous_date is None


@pytest.mark.parametrize(
    ("text", "origin"),
    [
        ("Volaré desde Buenos Aires el 6 de junio", "Buenos Aires"),
        ("Salgo de Valencia el 8 de junio y vuelvo el 12", "Valencia"),
        ("Desde La Paz, saliendo el 7 de junio", "la Paz"),
        ("I'm travelling from San Francisco on June 7th", "San Francisco"),
    ],
)
def test_origin_is_read_without_the_date_words(text: str, origin: str) -> None:
    found = ProfileExtractor().extract(text, "es").origin
    assert found is not None and found.lower() == origin.lower()


def test_leaving_the_base_town_is_the_return_trip() -> None:
    update = ProfileExtractor().extract("Salgo de Figueres el 11 de junio", "es")
    assert update.departure_date == june(11) and update.travel_date is None
    assert update.origin is None


def test_a_bare_date_is_unclear() -> None:
    assert ProfileExtractor().extract("El 6 de junio", "es").ambiguous_date == june(6)


# ── confirm before save ─────────────────────────────────────────────────────


def test_dates_are_not_saved_until_confirmed(session: Session) -> None:
    reply = say(session, "Llego el 8 de junio de 2028 desde Zaragoza")
    guest = guest_of(session)
    assert guest.arrival_date is None  # still only a proposal
    assert guest.origin == "Zaragoza"  # non-date details save as before
    assert "Llegada a Figueres: jueves 8 de junio de 2028 (2028-06-08)" in reply.text
    assert "¿Es correcto?" in reply.text and reply.intents == []


def test_yes_saves_the_proposed_dates(session: Session) -> None:
    say(session, "Llego el 8 de junio de 2028")
    reply = say(session, "sí")
    guest = guest_of(session)
    assert guest.arrival_date == june(8) and guest.pending_profile is None
    assert reply.text.startswith("✅ Confirmado")


def test_corrections_repeat_the_confirmation_until_the_guest_agrees(session: Session) -> None:
    say(session, "Llego el 8 de junio de 2028")
    fixed = say(session, "no, llego el 9 de junio")
    assert "viernes 9 de junio de 2028" in fixed.text and "¿Es correcto?" in fixed.text
    assert guest_of(session).arrival_date is None
    added = say(session, "y me voy el 11 de junio")
    assert "Llegada a Figueres" in added.text and "Vuelta (desde Figueres)" in added.text
    say(session, "vale")
    guest = guest_of(session)
    assert guest.arrival_date == june(9) and guest.departure_date == june(11)


def test_no_discards_the_proposal(session: Session) -> None:
    say(session, "Llego el 8 de junio de 2028")
    reply = say(session, "no")
    guest = guest_of(session)
    assert guest.arrival_date is None and guest.pending_profile is None
    assert "no he guardado" in reply.text


def test_a_departure_from_my_city_is_a_trip_to_the_base_town(session: Session) -> None:
    reply = say(session, "Volaré desde Lima el 6 de junio 2028")
    assert "Salida (Lima → Figueres): martes 6 de junio" in reply.text
    assert "¿es el día" not in reply.text  # nothing left to ask
    say(session, "sí")
    guest = guest_of(session)
    assert guest.travel_date == june(6) and guest.origin == "Lima"
    assert guest.arrival_date is None and guest.departure_date is None


def test_unclear_date_asks_what_it_means_and_blocks_saving(session: Session) -> None:
    ask = say(session, "El 6 de junio de 2028")
    assert "sales* de tu ciudad hacia Figueres" in ask.text
    again = say(session, "sí")  # cannot confirm a date whose meaning is unknown
    assert guest_of(session).travel_date is None and "salida" in again.text
    resolved = say(session, "es mi salida desde Lima")
    assert "Salida (Lima → Figueres): martes 6 de junio" in resolved.text
    say(session, "sí")
    guest = guest_of(session)
    assert guest.travel_date == june(6) and guest.departure_date is None


def test_a_date_with_no_origin_asks_for_the_city(session: Session) -> None:
    reply = say(session, "Salgo el 6 de junio de 2028")
    assert "dime tu ciudad de origen" in reply.text


def test_the_original_question_is_answered_after_confirmation(session: Session) -> None:
    asked = say(session, "Llego el 8 de junio de 2028 desde Valencia, ¿cómo llego?")
    assert "¿Es correcto?" in asked.text
    answered = say(session, "sí")
    assert answered.text.startswith("✅ Confirmado")
    assert len(answered.text) > 120  # followed by the travel answer
    # Dates-only TRAVEL messages use the default question for a cleaner LLM prompt.
    assert answered.answered_text == "¿Cómo llego a Figueres?"


def test_confirming_a_departure_goes_on_to_search_options(session: Session) -> None:
    """After 'sí' the guest should not be left wondering whether anything happens next."""
    say(session, "salgo de Lima el 6 de junio 2028")
    reply = say(session, "si")
    assert reply.text.startswith("✅ Confirmado")
    assert "Aquí tienes tus opciones de viaje:" in reply.text
    assert reply.answered_text == "¿Cómo llego a Figueres?"  # live lookups run on this
    assert reply.intents  # so the live blocks (flights, trains, driving) are added


def test_confirming_only_a_return_date_does_not_search(session: Session) -> None:
    say(session, "salgo de Figueres el 11 de junio de 2028")
    reply = say(session, "sí")
    assert reply.text.startswith("✅ Confirmado") and reply.answered_text is None
    assert "Aquí tienes" not in reply.text


@pytest.mark.parametrize(
    "text",
    [
        "Salgo de Zaragoza el 8 de junio de 2028",
        "Llego a Figueres el viernes 9 de junio de 2028",
        "Salgo de Figueres el domingo 11 de junio de 2028",
    ],
)
def test_places_and_weekdays_in_a_date_statement_are_not_a_question(
    session: Session, text: str
) -> None:
    say(session, text)
    assert PendingProfile.from_json(guest_of(session).pending_profile).question is None


def test_a_question_about_a_place_sent_with_a_date_is_kept(session: Session) -> None:
    text = "Llego el 8 de junio de 2028, ¿merece la pena Cadaqués?"
    say(session, text)
    assert PendingProfile.from_json(guest_of(session).pending_profile).question == text


def test_unrelated_questions_still_work_with_a_reminder(session: Session) -> None:
    say(session, "Llego el 8 de junio de 2028")
    reply = say(session, "/boda")
    assert "17:30" in reply.text and "Sigo esperando" in reply.text
    assert guest_of(session).arrival_date is None


def test_repeating_what_is_saved_does_not_ask_again(session: Session) -> None:
    say(session, "Llego el 8 de junio de 2028")
    say(session, "sí")
    reply = say(session, "Llego el 8 de junio de 2028")
    assert "¿Es correcto?" not in reply.text


def test_english_flow(session: Session) -> None:
    ask = say(session, "My arrival is on June 8 2028 for the wedding", user="102")
    assert "Arrival in Figueres: Thursday, June 8, 2028 (2028-06-08)" in ask.text
    assert 'Reply "yes"' in ask.text
    say(session, "yes", user="102")
    assert guest_of(session, "102").arrival_date == june(8)


# ── small units ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("sí", "confirm"), ("Sí, está bien", "confirm"), ("yes", "confirm"), ("ok!", "confirm"),
        ("no", "cancel"), ("descartar", "cancel"), ("nope", "cancel"),
        ("antes de eso cuéntame cómo va lo del autobús", "other"),
    ],
)  # fmt: skip
def test_reply_classification(text: str, kind: str) -> None:
    assert classify_reply(text) == kind


def test_pending_round_trips_through_json() -> None:
    pending = PendingProfile(fields={"arrival_date": june(8)}, unclear_date=june(11), question="q")
    assert PendingProfile.from_json(pending.to_json()) == pending
    assert PendingProfile.from_json("not json") is None and PendingProfile.from_json(None) is None


def test_date_format_is_fixed_and_localized() -> None:
    assert format_date(june(9), "es") == "viernes 9 de junio de 2028 (2028-06-09)"
    assert format_date(june(9), "en") == "Friday, June 9, 2028 (2028-06-09)"


# ── corrections ─────────────────────────────────────────────────────────────


def test_going_to_the_base_town_is_not_leaving_it(session: Session) -> None:
    say(session, "desde Lima el 6 de junio 2028")
    reply = say(session, "salida a Figueres")
    assert "Salida (Lima → Figueres)" in reply.text
    assert "Vuelta" not in reply.text


def test_a_lowercase_departure_from_the_base_town_is_still_the_return() -> None:
    update = ProfileExtractor().extract("salida de figueres el 11 de junio", "es")
    assert update.departure_date == june(11) and update.travel_date is None


def test_a_correction_moves_the_date_instead_of_keeping_both(session: Session) -> None:
    say(session, "desde Lima el 6 de junio 2028")
    say(session, "salida de Figueres")  # wrong on purpose: it becomes the return date
    fixed = say(session, "no, salgo de Lima el 6 de junio")
    assert "Salida (Lima → Figueres)" in fixed.text
    assert "Vuelta" not in fixed.text  # the same day is not also a return


def test_no_with_a_correction_does_not_discard_everything(session: Session) -> None:
    say(session, "salgo de Lima el 6 de junio 2028")
    reply = say(session, "no, sin regreso")
    assert "Solo ida (sin vuelta)" in reply.text and "Salida (Lima" in reply.text
    say(session, "sí")
    guest = guest_of(session)
    assert guest.travel_date == june(6) and guest.departure_date is None


def test_one_way_removes_a_return_that_was_proposed(session: Session) -> None:
    say(session, "salgo de Valencia el 6 de junio 2028 y vuelvo el 13 de junio 2028")
    reply = say(session, "al final solo de ida")
    assert "Solo ida" in reply.text and "Vuelta" not in reply.text


def test_the_return_can_start_from_another_city(session: Session) -> None:
    ask = say(session, "Salgo de Lima el 6 de junio 2028 y vuelvo desde Barcelona el 13 de junio")
    assert "Salida (Lima → Figueres)" in ask.text
    assert "Vuelta (Barcelona → Lima): martes 13 de junio de 2028" in ask.text
    say(session, "sí")
    guest = guest_of(session)
    assert guest.origin == "Lima"  # Barcelona is where the flight home leaves from
    assert guest.return_origin == "Barcelona" and guest.departure_date == june(13)


def test_a_return_city_without_a_date_asks_for_the_day(session: Session) -> None:
    say(session, "salgo de Valencia el 6 de junio 2028")
    say(session, "sí")
    ask = say(session, "vuelvo desde Barcelona")
    assert "Vuelta desde Barcelona: ¿qué día?" in ask.text
    done = say(session, "el 13 de junio 2028")
    assert "Vuelta (Barcelona → Valencia): martes 13 de junio de 2028" in done.text
    say(session, "sí")
    assert guest_of(session).return_origin == "Barcelona"


def test_returning_from_the_base_town_clears_an_earlier_return_city(session: Session) -> None:
    say(session, "salgo de Valencia el 6 de junio 2028, vuelvo desde Barcelona el 13 de jun")
    say(session, "sí")
    say(session, "al final salgo de Figueres el 12 de junio")
    say(session, "sí")
    guest = guest_of(session)
    assert guest.return_origin is None and guest.departure_date == june(12)


def test_only_a_bare_no_discards() -> None:
    assert classify_reply("no") == "cancel" and classify_reply("no gracias") == "cancel"
    assert classify_reply("no, sin vuelta") == "other"
    assert classify_reply("no, salgo el 7") == "other"


# ── both legs in one sentence ───────────────────────────────────────────────

LIMA_MESSAGE = (
    "necesito salir de Lima el 6 de junio a la boda y regresar desde Barcelona "
    "el 20 de junio, ¿qué hay?"
)


@pytest.mark.parametrize(
    ("text", "origin", "travel", "back_from", "back_day"),
    [
        (LIMA_MESSAGE, "Lima", june(6), "Barcelona", june(20)),
        (
            "Pienso viajar de Valencia el 7 de junio y volver desde Girona el 12 de junio",
            "Valencia", june(7), "Girona", june(12),
        ),
        (
            "I'm flying from Toronto on June 6 and going back from Madrid on June 18",
            "Toronto", june(6), "Madrid", june(18),
        ),
    ],
)  # fmt: skip
def test_leaving_and_returning_are_read_from_one_sentence(
    text: str, origin: str, travel: date, back_from: str, back_day: date
) -> None:
    update = ProfileExtractor().extract(text, "es")
    assert update.origin == origin and update.travel_date == travel
    assert update.return_origin == back_from and update.departure_date == back_day
    assert update.arrival_date is None and update.ambiguous_date is None


def test_a_two_leg_question_is_confirmed_then_answered(session: Session) -> None:
    ask = say(session, LIMA_MESSAGE)
    assert "Salida (Lima → Figueres): martes 6 de junio" in ask.text
    assert "Vuelta (Barcelona → Lima): martes 20 de junio de 2028" in ask.text
    assert "¿es el día" not in ask.text
    answered = say(session, "sí")
    guest = guest_of(session)
    assert guest.travel_date == june(6) and guest.departure_date == june(20)
    assert guest.return_origin == "Barcelona" and guest.origin == "Lima"
    assert answered.answered_text == LIMA_MESSAGE  # their own question is the one answered
    assert Intent.TRAVEL in answered.intents


def test_leaving_and_returning_questions_are_travel_questions() -> None:
    router = IntentRouter()
    for text in (
        "qué hay para salir de Lima el 6 de junio",
        "quiero regresar a casa desde Barcelona",
        "Can I go back from Girona?",
    ):
        assert Intent.TRAVEL in router.classify(text), text


def test_a_day_sent_after_a_return_city_is_that_return_day() -> None:
    pending = PendingProfile(return_origin="Barcelona")
    pending.merge(ProfileExtractor().extract("el 20 de junio", "es"))
    assert pending.fields == {"departure_date": june(20)}
    # but not when the return city and an unclear date arrive in the same sentence
    same = PendingProfile()
    same.merge(ProfileExtractor().extract("regreso desde Barcelona, el 6 de junio", "es"))
    assert "departure_date" in same.fields or same.unclear_date is not None


# ── days that borrow the month of another date ──────────────────────────────

SAME_MONTH_MESSAGE = (
    "quiero salir de Lima a la boda el 6 de junio y tener la vuelta a Lima desde "
    "Barcelona el 20 de ese mismo mes"
)


def test_a_day_of_the_same_month_is_read_from_the_previous_date() -> None:
    assert [f.day for f in find_dates("el 6 de junio y el 20 de ese mismo mes")] == [
        june(6),
        june(20),
    ]
    assert [f.day for f in find_dates("on July 3 and the 9th of the same month")] == [
        date(2028, 7, 3),
        date(2028, 7, 9),
    ]
    assert [f.day for f in find_dates("el 3 de julio y el 9 del mismo mes")][-1] == date(2028, 7, 9)


def test_the_destination_is_not_part_of_the_city() -> None:
    update = ProfileExtractor().extract(SAME_MONTH_MESSAGE, "es")
    assert update.origin == "Lima"
    assert update.travel_date == june(6) and update.departure_date == june(20)
    assert update.return_origin == "Barcelona"


def test_the_outbound_trip_is_shown_even_when_it_was_already_saved(session: Session) -> None:
    say(session, "salgo de Lima el 6 de junio 2028")
    say(session, "sí")  # the outbound day is now on the profile
    ask = say(session, SAME_MONTH_MESSAGE)
    assert "Salida (Lima → Figueres): martes 6 de junio" in ask.text
    assert "(ya guardado)" in ask.text  # shown, but marked as nothing new to confirm
    assert "Vuelta (Barcelona → Lima): martes 20 de junio de 2028" in ask.text


def test_confirming_shows_the_whole_trip_and_searches_both_ways(session: Session) -> None:
    say(session, "salgo de Lima el 6 de junio 2028")
    say(session, "sí")
    say(session, SAME_MONTH_MESSAGE)
    done = say(session, "sí")
    assert done.text.startswith("✅ Confirmado")
    assert "Salida (Lima → Figueres)" in done.text
    assert "Vuelta (Barcelona → Lima)" in done.text
    assert done.answered_text == SAME_MONTH_MESSAGE and Intent.TRAVEL in done.intents


def test_a_return_date_alone_searches_once_the_city_is_known(session: Session) -> None:
    say(session, "vengo de Valencia")  # the city is saved straight away
    say(session, "vuelvo el 20 de junio 2028")
    done = say(session, "sí")
    assert done.answered_text == "¿Cómo llego a Figueres?" and Intent.TRAVEL in done.intents


# ── a different trip after an earlier one ───────────────────────────────────

ROUND_TRIP_MESSAGE = (
    "mirad ida y vuelta para la boda desde Zaragoza, saliendo el 7 de junio y regresando el 11"
)


@pytest.mark.parametrize(
    ("text", "origin", "travel", "back_from", "back_day"),
    [
        (ROUND_TRIP_MESSAGE, "Zaragoza", june(7), None, june(11)),
        ("salgo el 7 de junio y vuelvo el 11", None, june(7), None, june(11)),
        (
            "ida y vuelta desde Valencia, voy el 6 de junio y regreso el 12 de junio",
            "Valencia", june(6), None, june(12),
        ),
    ],
)  # fmt: skip
def test_a_round_trip_names_no_return_city(
    text: str, origin: str | None, travel: date, back_from: str | None, back_day: date
) -> None:
    update = ProfileExtractor().extract(text, "es")
    assert update.origin == origin and update.travel_date == travel
    assert update.return_origin == back_from and update.departure_date == back_day


def test_a_day_without_a_month_follows_the_previous_date() -> None:
    assert [f.day for f in find_dates("saliendo el 7 de junio y regresando el 11")] == [
        june(7),
        june(11),
    ]
    assert find_dates("regreso el 11") == []  # nothing to take the month from


def test_a_day_after_a_return_city_is_not_confused_with_the_month() -> None:
    update = ProfileExtractor().extract("vuelvo desde Barcelona el 20 de junio", "es")
    assert update.return_origin == "Barcelona" and update.departure_date == june(20)
    again = ProfileExtractor().extract("regreso el 12 de junio", "es")
    assert again.return_origin is None and again.departure_date == june(12)


def test_a_new_trip_from_another_city_does_not_inherit_the_old_return(session: Session) -> None:
    say(session, SAME_MONTH_MESSAGE)
    say(session, "sí")
    old = guest_of(session)
    assert old.return_origin == "Barcelona" and old.departure_date == june(20)

    ask = say(session, ROUND_TRIP_MESSAGE)
    assert "Salida (Zaragoza → Figueres): miércoles 7 de junio" in ask.text
    assert "Vuelta (Figueres → Zaragoza): domingo 11 de junio" in ask.text
    assert "Lima" not in ask.text and "Barcelona" not in ask.text

    say(session, "sí")
    guest = guest_of(session)
    assert guest.origin == "Zaragoza" and guest.travel_date == june(7)
    assert guest.departure_date == june(11) and guest.return_origin is None


def test_a_new_origin_without_a_return_forgets_the_old_one(session: Session) -> None:
    say(session, SAME_MONTH_MESSAGE)
    say(session, "sí")
    ask = say(session, "alternativas desde Valencia saliendo el 7 de junio 2028")
    assert "Vuelta" not in ask.text  # the old return belonged to the other trip
    say(session, "sí")
    guest = guest_of(session)
    assert guest.origin == "Valencia" and guest.departure_date is None
    assert guest.return_origin is None


def test_the_same_origin_keeps_the_saved_return(session: Session) -> None:
    say(session, SAME_MONTH_MESSAGE)
    say(session, "sí")
    ask = say(session, "salgo de Lima el 8 de junio 2028")
    assert "Vuelta (Barcelona → Lima): martes 20 de junio de 2028" in ask.text
    assert "(2028-06-20) (ya guardado)" in ask.text


# ── RSVP opens on the date in wedding.yaml ──────────────────────────────────


def test_rsvp_command_says_when_confirmations_open(session: Session) -> None:
    reply = say(session, "/rsvp")
    assert "febrero de 2028" in reply.text and "no se guardará" in reply.text


def test_free_text_rsvp_is_not_recorded_while_closed() -> None:
    assert ProfileExtractor().extract("Confirmo asistencia", "es").rsvp_status is None


def test_free_text_rsvp_is_recorded_once_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Rsvp, "is_open", lambda self, today=None: True)
    assert ProfileExtractor().extract("Confirmo asistencia", "es").rsvp_status == "confirmed"
    assert ProfileExtractor().extract("No puedo ir", "es").rsvp_status == "declined"


def test_free_text_rsvp_gets_the_rsvp_reply() -> None:
    router = IntentRouter()
    for text in ("Confirmo asistencia", "no puedo asistir", "We confirm"):
        assert router.classify(text) == [Intent.RSVP]
