"""Query understanding: the evaluation set, model-output validation and follow-ups."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from backend.app.conversation import ConversationService
from backend.app.core.config import Settings
from backend.app.domain.intents import REGION, DestinationRef, Intent, IntentRouter, PreviousTurn
from backend.app.domain.nlu_eval import check, eval_destinations, load_cases
from backend.app.domain.understanding import QueryUnderstanding, parse_reading

CASES = load_cases()
EVAL_DESTINATIONS = eval_destinations()
RULE_CASES = [case for case in CASES if not case.llm_only]


@pytest.mark.parametrize("case", RULE_CASES, ids=[case.text for case in RULE_CASES])
def test_rule_reader_passes_the_evaluation_set(case) -> None:  # type: ignore[no-untyped-def]
    query = IntentRouter().understand(case.text, EVAL_DESTINATIONS, case.previous)
    assert check(case, query) == []


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("Ahora vivo en Reus", Intent.WEDDING_INFO),  # "ahora" is not "hora"
        ("Busco cama para dos", Intent.TRAVEL),  # "busco" is not "bus"
        ("¿Qué tren me deja en Figueres?", Intent.EXPLORE),  # a place is not tourism
    ],
)
def test_rules_match_whole_words_and_places_are_not_intents(text: str, wrong: Intent) -> None:
    assert wrong not in IntentRouter().classify(text)


# ── the model's reading is validated against closed lists ───────────────────

DESTS = [DestinationRef("girona", "Girona")]


def test_a_valid_reading_is_kept() -> None:
    raw = '{"intents": ["explore"], "destination": "girona", "aspect": "food"}'
    query = parse_reading(raw, DESTS)
    assert query is not None
    assert query.intents == [Intent.EXPLORE] and query.destination == "girona"
    assert query.aspect == "food" and query.source == "llm"


def test_unknown_values_are_dropped_not_trusted() -> None:
    raw = (
        '{"intents": ["explore", "book_hotel"], "destination": "atlantis", '
        '"aspect": "nightlife", "preference": "luxury"}'
    )
    query = parse_reading(raw, DESTS)
    assert query is not None
    assert query.intents == [Intent.EXPLORE]
    assert query.destination is None and query.aspect == "all" and query.preference is None


def test_a_topic_that_does_not_exist_is_not_an_answer() -> None:
    assert parse_reading('{"intents": ["faq"], "topic_id": "fireworks"}', DESTS) is None
    query = parse_reading('{"intents": ["faq", "travel"], "topic_id": "fireworks"}', DESTS)
    assert query is not None and query.intents == [Intent.TRAVEL] and query.topic_id is None


@pytest.mark.parametrize("raw", [None, "", "not json", "[]", '{"intents": []}', '{"x": 1}'])
def test_unusable_output_is_rejected(raw: str | None) -> None:
    assert parse_reading(raw, DESTS) is None


def test_region_is_a_valid_destination() -> None:
    query = parse_reading('{"intents": ["explore"], "destination": "region"}', DESTS)
    assert query is not None and query.destination == REGION


class ScriptedLLM:
    available = True

    def __init__(self, reading: str | None) -> None:
        self.reading = reading
        self.calls = 0

    def complete_json(self, system_prompt: str, user_prompt: str, *, timeout: float) -> str | None:
        self.calls += 1
        return self.reading


def test_commands_and_requests_for_a_human_skip_the_model() -> None:
    llm = ScriptedLLM('{"intents": ["explore"]}')
    understanding = QueryUnderstanding(llm)  # type: ignore[arg-type]
    assert understanding.understand("/boda", DESTS).intents == [Intent.BODA]
    assert understanding.understand("Necesito una persona real", DESTS).intents == [Intent.HELP]
    assert llm.calls == 0


def test_a_failing_model_falls_back_to_the_rules() -> None:
    understanding = QueryUnderstanding(ScriptedLLM(None))  # type: ignore[arg-type]
    query = understanding.understand("¿Cómo llego desde Reus?", DESTS)
    assert query.intents == [Intent.TRAVEL] and query.source == "rules"


def test_the_previous_question_is_sent_to_the_model() -> None:
    prompts: list[str] = []

    class Recording(ScriptedLLM):
        def complete_json(self, system_prompt: str, user_prompt: str, *, timeout: float) -> str:
            prompts.append(user_prompt)
            return '{"intents": ["explore"], "destination": "girona", "aspect": "food"}'

    previous = PreviousTurn(text="tapas en Figueres", intents=[Intent.EXPLORE], aspect="food")
    QueryUnderstanding(Recording(None)).understand("¿y en Girona?", DESTS, previous)  # type: ignore[arg-type]
    assert "tapas en Figueres" in prompts[0] and "¿y en Girona?" in prompts[0]


# ── end to end ──────────────────────────────────────────────────────────────


def _service(session: Session) -> ConversationService:
    return ConversationService(session, Settings(_env_file=None))


def test_directions_to_the_base_town_are_not_a_tourism_sheet(session: Session) -> None:
    reply = _service(session).handle_telegram_text("99", "199", "¿Qué tren me deja en Figueres?")
    assert reply.intents == [Intent.TRAVEL]
    assert "desde dónde" in reply.text.lower()


def test_food_in_the_region_answers_with_food(session: Session) -> None:
    reply = _service(session).handle_telegram_text("99", "199", "¿Qué comer en el Empordà?")
    assert reply.intents == [Intent.EXPLORE]
    assert "Qué comer en la zona" in reply.text and "Anchoas" in reply.text
    assert "Sitios que explorar" not in reply.text


def test_a_follow_up_keeps_what_was_asked(session: Session) -> None:
    service = _service(session)
    service.handle_telegram_text("99", "199", "tapas en Figueres")
    reply = service.handle_telegram_text("99", "199", "¿y en Girona?")
    assert "Girona" in reply.text and "Qué probar" in reply.text
    assert "Qué ver" not in reply.text  # still a food question


def test_the_model_is_told_the_venue_name_from_the_database(session: Session) -> None:
    prompts: list[str] = []

    class Recording(ScriptedLLM):
        def complete_json(self, system_prompt: str, user_prompt: str, *, timeout: float) -> str:
            prompts.append(system_prompt)
            return '{"intents": ["venue"]}'

    service = ConversationService(session, Settings(_env_file=None), llm_client=Recording(None))  # type: ignore[arg-type]
    reply = service.handle_telegram_text("99", "199", "por dónde queda la cometa azul")

    assert '"Masía La Cometa Azul", in Vilabertran' in prompts[0]
    assert reply.intents == [Intent.UBICACION] and "Masía La Cometa Azul" in reply.text
