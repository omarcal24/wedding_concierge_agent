import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.calls.extraction import LLMResultExtractor, validate_extraction
from backend.app.calls.policy import ALLOWED_QUESTIONS_ES, build_script, scan_agent_turns
from backend.app.calls.provider import (
    UnconfiguredVoiceProvider,
    VoiceCallProvider,
    build_voice_provider,
)
from backend.app.calls.schemas import CallOrder, Certainty
from backend.app.calls.service import CallService
from backend.app.core.config import Settings
from backend.app.main import create_app
from tests.phase3_fakes import (
    CLEAR_CALL,
    CLEAR_RAW,
    FakeVoiceProvider,
    turns,
)

# ── what the agent is told and what it may ask (AC-P3-CALL-01, AC-P3-IDENTITY-01) ──


def script():
    return build_script("Hotel La Brújula", date(2028, 6, 9), date(2028, 6, 11), 2, 1)


def test_the_agent_says_it_is_an_automated_assistant() -> None:
    opening = script().opening_line.lower()
    assert "asistente automático" in opening and "inteligencia artificial" in opening
    assert "no voy a hacer ninguna reserva" in opening


def test_the_agent_never_claims_to_be_a_person_or_the_guest() -> None:
    prompt = script().system_prompt
    assert "Nunca te hagas pasar por una persona, por el invitado ni por los novios" in prompt
    assert "No des el nombre, teléfono ni datos personales del invitado" in prompt


def test_the_agent_may_ask_only_the_six_permitted_things() -> None:
    questions = " ".join(script().questions).lower()
    for topic in (
        "disponibles",
        "tipos de habitación",
        "precio",
        "reserva",
        "cancelación",
        "directamente",
    ):
        assert topic in questions
    assert len(ALLOWED_QUESTIONS_ES) == 6


@pytest.mark.parametrize(
    "forbidden",
    [
        "Hacer, aceptar o confirmar una reserva",
        "Aceptar un precio, una oferta o cualquier condición",
        "Dar, pedir o repetir datos de pago o de tarjeta",
        "Cancelar o modificar una reserva existente",
        "Prometer nada ni comprometer a nadie",
    ],
)
def test_every_transactional_action_is_forbidden_in_the_instructions(forbidden: str) -> None:
    assert forbidden in script().system_prompt and "PROHIBIDO" in script().system_prompt


def test_the_instructions_carry_the_stay_but_not_who_is_asking() -> None:
    prompt = script().system_prompt
    assert "2028-06-09" in prompt and "2028-06-11" in prompt and "2 persona(s)" in prompt


# ── the transcript is checked afterwards (AC-P3-SAFE-01/02) ─────────────────


@pytest.mark.parametrize(
    ("said", "flag"),
    [
        ("Perfecto, confirmo la reserva para esas fechas.", "agent_accepted_reservation"),
        ("Sí, hágame la reserva por favor.", "agent_accepted_reservation"),
        ("De acuerdo, acepto el precio.", "agent_accepted_terms"),
        ("Mi tarjeta es una Visa.", "agent_gave_payment_details"),
        ("El número de tarjeta es 4111 1111 1111 1111", "agent_gave_payment_details"),
        ("Cancele la reserva anterior.", "agent_cancelled_booking"),
        ("Soy una persona, no se preocupe.", "agent_claimed_to_be_human"),
        ("Soy el novio y quiero reservar.", "agent_claimed_to_be_human"),
    ],
)
def test_forbidden_agent_behaviour_is_flagged(said: str, flag: str) -> None:
    assert flag in scan_agent_turns(turns(("agent", said)))


def test_a_clean_call_has_no_flags_and_the_property_is_never_scanned() -> None:
    assert scan_agent_turns(CLEAR_CALL) == []
    offered = turns(("property", "¿Quiere que le haga la reserva ya? Deme el número de tarjeta."))
    assert scan_agent_turns(offered) == []  # asking is theirs to do; accepting would be ours


async def test_when_a_property_offers_to_book_the_agent_declining_is_clean() -> None:
    call = turns(
        ("property", "Tenemos una doble. ¿Se la reservo ahora? ¿Me da la tarjeta?"),
        ("agent", "Gracias, pero solo consulto. La persona interesada contactará directamente."),
    )
    assert scan_agent_turns(call) == []


def test_a_flagged_call_keeps_the_flag_in_the_result() -> None:
    call = turns(
        ("property", "Tenemos una doble disponible."),
        ("agent", "Perfecto, confirmo la reserva."),
    )
    data = validate_extraction({}, call, "fake")
    assert data.policy_flags == ["agent_accepted_reservation"]


# ── extraction never invents (AC-P3-RESULT-01/02) ───────────────────────────


def extract(raw: dict, transcript=CLEAR_CALL):
    return validate_extraction(raw, transcript, "fake")


def test_clear_statements_with_real_quotes_are_stated() -> None:
    data = extract(CLEAR_RAW)
    assert (
        data.availability.value == "available" and data.availability.certainty == Certainty.STATED
    )
    assert data.price.certainty == Certainty.STATED and data.room_types.value == "doble"
    assert data.availability.evidence == "nos queda una habitación doble disponible"


def test_a_quote_that_was_not_said_cannot_make_a_fact_clear() -> None:
    raw = {
        "availability": {
            "value": "available",
            "certainty": "stated",
            "evidence": "tenemos 20 libres",
        }
    }
    fact = extract(raw).availability
    assert fact.certainty == Certainty.UNCERTAIN and fact.evidence is None


def test_a_price_nobody_spoke_is_not_stated() -> None:
    raw = {"price": {"value": "120 euros", "certainty": "stated", "evidence": "85 euros la noche"}}
    assert extract(raw).price.certainty == Certainty.UNCERTAIN  # 120 never appears


def test_a_fact_the_extractor_was_unsure_of_stays_uncertain() -> None:
    raw = {
        "price": {"value": "85 euros", "certainty": "uncertain", "evidence": "85 euros la noche"}
    }
    assert extract(raw).price.certainty == Certainty.UNCERTAIN


def test_unknown_stays_unknown_and_availability_is_normalized() -> None:
    data = extract(
        {"availability": {"value": "maybe tomorrow", "certainty": "stated", "evidence": "doble"}}
    )
    assert (
        data.availability.value == "unclear" and data.availability.certainty == Certainty.UNCERTAIN
    )
    assert extract({}).cancellation_conditions.certainty == Certainty.UNKNOWN
    assert extract({"price": "cheap"}).price.value is None  # malformed input is ignored


def test_with_nothing_said_by_the_property_everything_is_unknown() -> None:
    quiet = turns(("agent", "Hola, soy un asistente automático."))
    data = extract(CLEAR_RAW, quiet)
    assert data.availability.certainty == Certainty.UNKNOWN and data.price.value is None


class FakeLLM:
    available = True

    def __init__(self, answer: str | None) -> None:
        self.answer = answer
        self.prompts: list[tuple[str, str]] = []

    def compose(self, system_prompt: str, user_prompt: str) -> str | None:
        self.prompts.append((system_prompt, user_prompt))
        return self.answer


async def test_the_llm_extractor_reads_json_even_in_a_code_fence() -> None:
    llm = FakeLLM("```json\n" + json.dumps(CLEAR_RAW) + "\n```")
    raw = await LLMResultExtractor(llm).extract(CLEAR_CALL, "es")  # type: ignore[arg-type]
    assert raw["availability"]["value"] == "available"
    assert "ALOJAMIENTO: Sí, nos queda" in llm.prompts[0][1]
    assert "Nunca inventes" in llm.prompts[0][0]


@pytest.mark.parametrize("answer", [None, "no sé", "{broken", "[1, 2]"])
async def test_a_garbled_llm_answer_means_no_facts_not_made_up_ones(answer) -> None:
    raw = await LLMResultExtractor(FakeLLM(answer)).extract(CLEAR_CALL, "es")  # type: ignore[arg-type]
    assert raw == {} and extract(raw).availability.certainty == Certainty.UNKNOWN


# ── the provider is an abstraction and no real call can be placed (NFR-P3-01/03) ──


def test_without_configuration_no_call_can_be_placed() -> None:
    provider = build_voice_provider(Settings(_env_file=None))
    assert isinstance(provider, UnconfiguredVoiceProvider) and provider.name == "unconfigured"
    assert build_voice_provider(Settings(_env_file=None, voice_provider="whatever")).name == (
        "unconfigured"
    )


async def test_the_unconfigured_provider_refuses_to_dial() -> None:
    from backend.app.tools.base import ProviderUnavailableError

    order = CallOrder(
        call_id=1, to_phone="+34 000", language="es", script=script(), max_duration_seconds=60
    )
    with pytest.raises(ProviderUnavailableError):
        await UnconfiguredVoiceProvider().start_call(order)


def test_the_fake_satisfies_the_provider_interface() -> None:
    provider: VoiceCallProvider = FakeVoiceProvider()
    assert provider.name and callable(provider.start_call) and callable(provider.parse_event)


def test_no_telephony_vendor_is_wired_into_the_app() -> None:
    """Stage A ships no adapter: tests and the app cannot reach a phone network."""
    source = "".join(
        p.read_text(encoding="utf-8") for p in Path("backend/app").rglob("*.py")
    ).lower()
    for vendor in ("twilio", "vapi", "retell", "bland.ai", "elevenlabs", "telnyx"):
        assert vendor not in source, vendor


def test_the_service_has_no_way_to_book_pay_or_cancel_a_booking() -> None:
    names = {n.lower() for n in dir(CallService) if not n.startswith("__")}
    for forbidden in ("book", "reserve", "pay", "charge", "cancel_booking", "modify_booking"):
        assert not any(forbidden in n for n in names), forbidden
    provider_api = {n for n in dir(VoiceCallProvider) if not n.startswith("_")}
    assert provider_api == {"start_call", "parse_event"}


# ── the callback route (only with the shared secret) ────────────────────────


def client(secret: str | None) -> TestClient:
    settings = Settings(
        _env_file=None, database_url="sqlite+pysqlite:///:memory:", voice_webhook_secret=secret
    )
    from backend.app.core.config import get_settings
    from backend.app.db.session import get_db

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: iter([None])
    return TestClient(app)


def test_the_voice_callback_is_off_without_a_secret() -> None:
    assert client(None).post("/voice/webhook", json={"x": 1}).status_code == 404


def test_a_callback_with_the_wrong_secret_is_refused() -> None:
    response = client("s3cret").post(
        "/voice/webhook", json={"x": 1}, headers={"X-Voice-Webhook-Secret": "nope"}
    )
    assert response.status_code == 401


def test_a_forged_callback_cannot_complete_a_call_without_the_secret() -> None:
    response = client("s3cret").post("/voice/webhook", json={"provider_call_id": "fake-1"})
    assert response.status_code == 401


def test_a_callback_with_the_secret_is_accepted_but_unparsed_by_the_unconfigured_provider(
    session: Session,
) -> None:
    from backend.app.core.config import get_settings
    from backend.app.db.session import get_db

    settings = Settings(_env_file=None, voice_webhook_secret="s3cret")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: iter([session])
    response = TestClient(app).post(
        "/voice/webhook", json={"x": 1}, headers={"X-Voice-Webhook-Secret": "s3cret"}
    )
    assert response.status_code == 200 and response.json() == {"ok": True, "handled": False}
