from datetime import date

from backend.app.domain.composer import ResponseComposer, system_prompt
from backend.app.domain.grounding import find_ungrounded
from backend.app.domain.orchestrator import Intent
from backend.app.models import Guest

RAW = "No tengo rutas preparadas desde Toronto. Los organizadores pueden ayudarte."
USER = "mírame vuelos"


def guest() -> Guest:
    return Guest(telegram_user_id="1", origin="Toronto", name="Alex")


class FakeLLM:
    def __init__(self, reply: str | None) -> None:
        self.reply = reply
        self.available = True

    def compose(self, system_prompt: str, user_prompt: str) -> str | None:
        return self.reply


def compose(reply: str | None, raw: str = RAW) -> str:
    composer = ResponseComposer(FakeLLM(reply))  # type: ignore[arg-type]
    return composer.compose(raw, USER, guest(), "es", [Intent.TRAVEL])


# A made-up reply full of facts nobody supplied: flight, duration, distance and layover.
INVENTED = (
    "Hay un vuelo directo de Toronto (YYZ) a Barcelona (BCN) de unas 8 horas y después "
    "139 km en coche. También puedes volar a Girona con una escala en Londres."
)


def test_an_invented_travel_reply_is_rejected_and_the_verified_text_is_used() -> None:
    assert compose(INVENTED) == RAW


def test_each_kind_of_invention_is_caught() -> None:
    problems = find_ungrounded(INVENTED, RAW, USER, "Origen: Toronto")
    assert {"number:8", "number:139"} <= set(problems)
    flagged = {"claim:vuelo directo", "claim:escala en", "airport:YYZ", "airport:BCN"}
    assert flagged <= set(problems)


def test_a_faithful_rewording_is_kept() -> None:
    reply = (
        "¡Hola Alex! Todavía no tengo rutas preparadas desde Toronto, "
        "pero los organizadores pueden ayudarte. 😊"
    )
    assert compose(reply) == reply


def test_numbers_from_the_data_are_allowed_in_any_format() -> None:
    raw = "Barcelona → Figueres: unas 1,5 horas por carretera, 140 km. Boda 17:30."
    reply = "Desde Barcelona son unas 1.5 horas (140 km) y la boda empieza a las 17:30."
    assert compose(reply, raw) == reply


def test_dates_from_the_guest_message_and_profile_are_allowed() -> None:
    g = Guest(telegram_user_id="1", travel_date=date(2028, 6, 6))
    llm = FakeLLM("Saliendo el 6 de junio de 2028.")
    composer = ResponseComposer(llm)  # type: ignore[arg-type]
    reply = composer.compose("Datos.", "salgo el 6", g, "es", [Intent.TRAVEL])
    assert reply.startswith("Saliendo")


def test_an_airline_not_in_the_data_is_rejected_but_one_in_the_data_is_fine() -> None:
    assert compose("Puedes volar con Iberia desde Barcelona.") == RAW
    raw = "Opción curada: vuelo con Iberia a Girona."
    reply = "Hay un vuelo con Iberia a Girona."
    assert compose(reply, raw) == reply


def test_no_reply_from_the_model_falls_back_to_the_verified_text() -> None:
    assert compose(None) == RAW


def test_the_prompt_carries_the_wedding_facts_and_forbids_invented_travel_facts() -> None:
    prompt = system_prompt()
    assert "Masía La Cometa Azul" in prompt and "Lumo" in prompt
    assert "PROHIBIDO mencionar aerolíneas" in prompt
    assert "se añaden por separado" in prompt
