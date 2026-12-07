"""General-knowledge answers: only when the model answers, always labelled, else escalated."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.conversation import ConversationService
from backend.app.core.config import Settings
from backend.app.domain.general import DECLINE, GeneralKnowledgeService, system_prompt
from backend.app.domain.intents import Intent
from backend.app.models import Escalation


class FakeLLM:
    available = True

    def __init__(self, reading: str, answer: str | None) -> None:
        self.reading, self.answer = reading, answer

    def complete_json(self, system_prompt: str, user_prompt: str, *, timeout: float) -> str:
        return self.reading

    def compose(
        self, system_prompt: str, user_prompt: str, *, timeout: float | None = None
    ) -> str | None:
        return self.answer


GENERAL = '{"intents": ["general"]}'


def test_an_answer_is_labelled_as_general_information() -> None:
    service = GeneralKnowledgeService(FakeLLM(GENERAL, "Se usa el euro."))  # type: ignore[arg-type]
    answer = service.answer("que moneda se usa", "es")
    assert answer == "ℹ️ Información general (no de los novios):\nSe usa el euro."


@pytest.mark.parametrize("reply", [DECLINE, f"{DECLINE}.", "", None, "x" * 2000])
def test_a_declined_empty_or_runaway_answer_is_no_answer(reply: str | None) -> None:
    service = GeneralKnowledgeService(FakeLLM(GENERAL, reply))  # type: ignore[arg-type]
    assert service.answer("¿Cuánto ha costado la tarta?", "es") is None


def test_without_a_model_there_is_no_general_answer() -> None:
    assert GeneralKnowledgeService(None).answer("que moneda se usa", "es") is None


def test_the_prompt_is_built_for_the_configured_wedding() -> None:
    prompt = system_prompt()
    assert "Figueres" in prompt and "Empordà" in prompt and "in June" in prompt
    assert DECLINE in prompt and "112" in prompt


def test_a_general_question_is_answered_without_escalating(session: Session) -> None:
    llm = FakeLLM(GENERAL, "En Figueres se habla catalán y español.")
    service = ConversationService(session, Settings(_env_file=None), llm_client=llm)  # type: ignore[arg-type]

    reply = service.handle_telegram_text("99", "199", "que idiomas se hablan en figueres")

    assert reply.intents == [Intent.GENERAL]
    assert "Información general" in reply.text and "catalán" in reply.text
    assert "Qué ver" not in reply.text  # not the tourism sheet
    assert session.scalars(select(Escalation)).all() == []


def test_a_declined_general_question_goes_to_the_couple(session: Session) -> None:
    llm = FakeLLM(GENERAL, DECLINE)
    service = ConversationService(session, Settings(_env_file=None), llm_client=llm)  # type: ignore[arg-type]

    reply = service.handle_telegram_text("99", "199", "¿Cuánto cobra un taxi hasta la masía?")

    assert "No tengo información confirmada" in reply.text and reply.escalated
