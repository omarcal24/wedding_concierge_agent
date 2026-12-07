import pytest
from sqlalchemy.orm import Session

from backend.app.calls.schemas import ProviderCallEvent, ProviderEventKind
from backend.app.calls.service import NotReadyError, RequestLockedError
from backend.app.calls.states import (
    TERMINAL,
    TRANSITIONS,
    CallStatus,
    InvalidTransitionError,
    check_transition,
)
from backend.app.models import CallRequest, CallResult
from tests.phase3_fakes import (
    CHECK_IN,
    CHECK_OUT,
    CLEAR_CALL,
    CLEAR_RAW,
    INSIDE_HOURS,
    OUTSIDE_HOURS,
    FakeExtractor,
    FakeVoiceProvider,
    RecordingNotifier,
    accommodation,
    confirmed_request,
    ended,
    make_service,
    new_guest,
    turns,
)

S = CallStatus


# ── the lifecycle only allows valid moves (AC-P3-LIFE-01) ───────────────────


def test_every_required_state_exists() -> None:
    assert {s.value for s in S} == {
        "pending_confirmation", "confirmed", "queued", "in_progress",
        "completed", "failed", "cancelled",
    }  # fmt: skip


@pytest.mark.parametrize("state", sorted(TERMINAL, key=lambda s: s.value))
def test_finished_calls_cannot_move_again(state: CallStatus) -> None:
    assert TRANSITIONS[state] == frozenset()
    with pytest.raises(InvalidTransitionError):
        check_transition(state, S.QUEUED)


@pytest.mark.parametrize(
    ("current", "wanted"),
    [
        (S.PENDING_CONFIRMATION, S.QUEUED),  # cannot skip the confirmation
        (S.PENDING_CONFIRMATION, S.IN_PROGRESS),
        (S.PENDING_CONFIRMATION, S.COMPLETED),
        (S.CONFIRMED, S.IN_PROGRESS),  # must be queued first
        (S.CONFIRMED, S.COMPLETED),
        (S.QUEUED, S.COMPLETED),
        (S.IN_PROGRESS, S.QUEUED),
        (S.IN_PROGRESS, S.CANCELLED),  # a call already under way cannot be cancelled
    ],
)
def test_invalid_moves_are_refused(current: CallStatus, wanted: CallStatus) -> None:
    with pytest.raises(InvalidTransitionError):
        check_transition(current, wanted)


# ── confirmation evidence (AC-P3-CONF-04, FR-P3-CONF-05) ────────────────────


def test_confirmation_stores_what_the_guest_said_and_agreed_to(session: Session) -> None:
    service = make_service(session)
    guest = new_guest(session)
    request = confirmed_request(session, service, guest)
    assert request.status == "confirmed" and request.confirmed_at is not None
    assert request.confirmation_text == "sí" and request.confirmation_summary == "resumen mostrado"
    assert request.confirmed_params["check_in"] == CHECK_IN.isoformat()
    event = next(e for e in request.events if e.kind == "confirmed")
    assert event.detail["guest_said"] == "sí" and event.detail["party_size"] == 2


def test_cannot_confirm_while_details_are_missing(session: Session) -> None:
    service = make_service(session)
    request = service.start_draft(new_guest(session), "es", accommodation_id=1)
    assert set(service.missing(request)) == {"check_in", "check_out", "party_size", "rooms"}
    with pytest.raises(NotReadyError):
        service.confirm(request, "sí", "x")
    assert request.status == "pending_confirmation"


def test_confirming_twice_changes_nothing(session: Session) -> None:
    service = make_service(session)
    request = confirmed_request(session, service, new_guest(session))
    first_time = request.confirmed_at
    assert service.confirm(request, "sí otra vez", "x") is False
    assert request.confirmed_at == first_time and request.confirmation_text == "sí"


# ── re-confirmation after a material change (AC-P3-CONF-05) ─────────────────


def test_a_material_change_after_confirming_needs_a_new_yes(session: Session) -> None:
    service = make_service(session)
    request = confirmed_request(session, service, new_guest(session))
    assert service.update_details(request, party_size=4) is True
    assert request.status == "pending_confirmation"
    assert request.confirmed_at is None and request.confirmation_text is None
    assert any(e.kind == "reconfirmation_required" for e in request.events)


async def test_a_changed_request_is_never_dialled_until_confirmed_again(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider)
    request = confirmed_request(session, service, new_guest(session))
    service.update_details(request, check_out=CHECK_OUT.replace(day=20))
    session.commit()
    assert await service.dispatch(request.id) == "not_confirmed"
    assert provider.orders == []


async def test_what_was_confirmed_must_match_what_would_be_asked(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider)
    request = confirmed_request(session, service, new_guest(session))
    request.party_size = 9  # changed behind the guest's back, without a new confirmation
    session.commit()
    assert await service.dispatch(request.id) == "not_confirmed"
    assert provider.orders == []


def test_a_call_already_on_its_way_cannot_be_edited(session: Session) -> None:
    service = make_service(session)
    request = confirmed_request(session, service, new_guest(session))
    request.status = "queued"
    with pytest.raises(RequestLockedError):
        service.update_details(request, party_size=3)


# ── dispatch (AC-P3-IDEMPOTENCY-01, FR-P3-LIFE-03) ──────────────────────────


async def test_a_confirmed_call_is_placed_with_the_confirmed_details(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider)
    guest = new_guest(session)
    request = confirmed_request(session, service, guest)
    assert await service.dispatch(request.id) == "started"
    (order,) = provider.orders
    assert order.to_phone == accommodation(session).phone and order.call_id == request.id
    assert (
        "2028-06-09" in order.script.system_prompt
        and "Hotel La Brújula" in order.script.system_prompt
    )
    assert guest.name not in order.script.system_prompt  # nothing identifying the guest is sent
    assert request.status == "in_progress"
    (attempt,) = request.attempts
    assert attempt.provider == "fake-voice" and attempt.provider_call_id == "fake-1"


async def test_the_same_call_submitted_twice_is_placed_once(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider)
    request = confirmed_request(session, service, new_guest(session))
    results = [await service.dispatch(request.id) for _ in range(3)]
    assert results == ["started", "not_confirmed", "not_confirmed"]
    assert len(provider.orders) == 1 and len(request.attempts) == 1


async def test_an_unconfirmed_request_is_never_dialled(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider)
    request = service.start_draft(
        new_guest(session), "es", accommodation_id=accommodation(session).id,
        check_in=CHECK_IN, check_out=CHECK_OUT, party_size=2, rooms=1,
    )  # fmt: skip
    session.commit()
    assert await service.dispatch(request.id) == "not_confirmed"
    assert provider.orders == []


async def test_a_vendor_failure_is_recorded_and_tells_the_guest_nothing_false(
    session: Session,
) -> None:
    notifier = RecordingNotifier()
    service = make_service(session, provider=FakeVoiceProvider(fail=True), notifier=notifier)
    request = confirmed_request(session, service, new_guest(session))
    assert await service.dispatch(request.id) == "failed:provider_error"
    assert request.status == "failed" and request.attempts[0].status == "failed"
    ((_, text),) = notifier.messages
    assert "No sé si tienen habitaciones" in text and "no se ha creado ninguna reserva" in text
    assert "Dijeron que sí" not in text


@pytest.mark.parametrize(
    ("overrides", "now", "reason"),
    [
        ({}, OUTSIDE_HOURS, "outside_hours"),
        ({"calls_enabled": False}, INSIDE_HOURS, "disabled"),
    ],
)
async def test_calls_are_refused_outside_hours_or_when_switched_off(
    session: Session, overrides: dict, now, reason: str
) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider, now=INSIDE_HOURS)
    request = confirmed_request(session, service, new_guest(session))
    later = make_service(session, provider=provider, now=now, **overrides)
    assert await later.dispatch(request.id) == f"failed:{reason}"
    assert provider.orders == []


async def test_each_guest_has_a_daily_limit(session: Session) -> None:
    provider = FakeVoiceProvider()
    service = make_service(session, provider=provider, calls_per_guest_per_day=1)
    guest = new_guest(session)
    first = confirmed_request(session, service, guest)
    second = service.start_draft(
        guest, "es", accommodation_id=accommodation(session, "Posada La Veleta").id,
        check_in=CHECK_IN, check_out=CHECK_OUT, party_size=2, rooms=1,
    )  # fmt: skip
    service.confirm(second, "sí", "x")
    session.commit()
    assert await service.dispatch(first.id) == "started"
    assert service.blocked_reason(second) == "guest_limit"
    other_guest = new_guest(session, "107")
    elsewhere = service.start_draft(
        other_guest, "es", accommodation_id=accommodation(session, "Posada La Veleta").id,
        check_in=CHECK_IN, check_out=CHECK_OUT, party_size=2, rooms=1,
    )  # fmt: skip
    service.confirm(elsewhere, "sí", "x")
    session.commit()
    # a different guest and property: one guest cannot use up another's calls
    assert service.blocked_reason(elsewhere) is None


async def test_a_property_is_not_called_twice_for_the_same_dates(session: Session) -> None:
    service = make_service(session)
    first = confirmed_request(session, service, new_guest(session, "108"))
    assert await service.dispatch(first.id) == "started"
    again = confirmed_request(session, service, new_guest(session, "107"))
    assert service.blocked_reason(again) == "cooldown"


# ── results (AC-P3-RESULT-01/03, AC-P3-FAIL-01) ─────────────────────────────


async def started(session: Session, **kw):
    notifier = RecordingNotifier()
    service = make_service(session, notifier=notifier, **kw)
    request = confirmed_request(session, service, new_guest(session))
    await service.dispatch(request.id)
    return service, request, notifier


async def test_a_clear_call_becomes_a_structured_result_and_is_reported(session: Session) -> None:
    service, request, notifier = await started(session, extractor=FakeExtractor(CLEAR_RAW))
    assert await service.handle_event(ended("fake-1", CLEAR_CALL)) == "completed"
    assert request.status == "completed"
    data = session.query(CallResult).one().data
    assert data["availability"]["value"] == "available"
    assert data["availability"]["certainty"] == "stated" and data["price"]["certainty"] == "stated"
    ((_, text),) = notifier.messages
    assert "Dijeron que sí tienen disponibilidad" in text and "85 euros la noche" in text
    assert "no se ha creado ninguna reserva" in text  # FR-P3-RESULT-04
    assert accommodation(session).phone in text  # how to book directly


async def test_an_unclear_call_stays_unclear(session: Session) -> None:
    unsure = turns(("property", "Uy, no sé, quizá algo quede, mejor llame mañana."))
    raw = {
        "availability": {
            "value": "available",
            "certainty": "stated",
            "evidence": "quizá algo quede",
        },
        "price": {"value": "90 euros", "certainty": "stated", "evidence": "noventa euros"},
    }
    service, _, notifier = await started(session, extractor=FakeExtractor(raw))
    await service.handle_event(ended("fake-1", unsure))
    data = session.query(CallResult).one().data
    assert data["availability"]["certainty"] == "uncertain"  # a hedge is not a clear yes
    assert data["price"]["certainty"] == "uncertain"  # the quote was never said
    ((_, text),) = notifier.messages
    assert "No quedó claro si hay disponibilidad" in text and "Dijeron que sí" not in text
    assert "(⚠️ no quedó claro)" in text


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        (ProviderEventKind.NO_ANSWER, "no contestaron"),
        (ProviderEventKind.BUSY, "ocupada"),
        (ProviderEventKind.FAILED, "no se pudo completar"),
    ],
)
async def test_a_call_that_never_connected_says_nothing_about_rooms(
    session: Session, kind: ProviderEventKind, reason: str
) -> None:
    service, request, notifier = await started(session)
    event = ProviderCallEvent(provider_call_id="fake-1", kind=kind)
    assert await service.handle_event(event) == f"failed:{kind.value}"
    assert request.status == "failed" and session.query(CallResult).count() == 0
    ((_, text),) = notifier.messages
    assert reason in text and "No sé si tienen habitaciones" in text
    assert "tienen disponibilidad" not in text.replace("No sé si tienen", "")


async def test_a_call_where_the_property_said_nothing_is_a_failure(session: Session) -> None:
    only_agent = turns(("agent", "Hola, soy un asistente automático."))
    service, request, notifier = await started(session, extractor=FakeExtractor(CLEAR_RAW))
    assert await service.handle_event(ended("fake-1", only_agent)) == "failed:no_transcript"
    assert request.status == "failed" and session.query(CallResult).count() == 0
    assert "Dijeron que sí" not in notifier.messages[0][1]


async def test_a_broken_extractor_does_not_invent_a_result(session: Session) -> None:
    service, request, notifier = await started(session, extractor=FakeExtractor(crash=True))
    await service.handle_event(ended("fake-1", CLEAR_CALL))
    data = session.query(CallResult).one().data
    assert data["availability"]["certainty"] == "unknown" and data["price"]["value"] is None
    assert "No quedó claro si hay disponibilidad" in notifier.messages[0][1]


async def test_repeated_or_foreign_callbacks_are_ignored(session: Session) -> None:
    service, request, notifier = await started(session, extractor=FakeExtractor(CLEAR_RAW))
    await service.handle_event(ended("fake-1", CLEAR_CALL))
    assert await service.handle_event(ended("fake-1", CLEAR_CALL)) == "ignored"
    assert await service.handle_event(ended("someone-elses", CLEAR_CALL)) == "unknown_call"
    assert len(notifier.messages) == 1 and session.query(CallResult).count() == 1


async def test_ringing_only_updates_the_attempt(session: Session) -> None:
    service, request, notifier = await started(session)
    event = ProviderCallEvent(provider_call_id="fake-1", kind=ProviderEventKind.RINGING)
    assert await service.handle_event(event) == "progress"
    assert request.status == "in_progress" and request.attempts[0].status == "ringing"
    assert notifier.messages == []


# ── audit (NFR-P3-05) ───────────────────────────────────────────────────────


async def test_every_step_is_in_the_audit_trail_in_order(session: Session) -> None:
    service, request, _ = await started(session, extractor=FakeExtractor(CLEAR_RAW))
    await service.handle_event(ended("fake-1", CLEAR_CALL))
    kinds = [e.kind for e in request.events]
    expected = [
        "created", "confirmed", "status_confirmed", "status_queued", "status_in_progress",
        "attempt_started", "result_extracted", "status_completed", "delivered",
    ]  # fmt: skip
    positions = [kinds.index(k) for k in expected]
    assert positions == sorted(positions)
    assert all(e.at is not None for e in request.events)


# ── privacy and retention (P3-08) ───────────────────────────────────────────


def test_a_guest_only_reaches_their_own_calls(session: Session) -> None:
    service = make_service(session)
    mine = confirmed_request(session, service, new_guest(session, "108"))
    other = new_guest(session, "107")
    assert service.get_for_guest(mine.guest_id, mine.id) is mine
    assert service.get_for_guest(other.id, mine.id) is None


async def test_transcripts_expire_but_the_result_stays(session: Session) -> None:
    service, request, _ = await started(session, extractor=FakeExtractor(CLEAR_RAW))
    await service.handle_event(ended("fake-1", CLEAR_CALL))
    result = session.query(CallResult).one()
    assert result.transcript is not None and result.transcript_expires_at is not None
    assert service.purge_expired_transcripts() == 0  # not expired yet
    later = make_service(session, now=INSIDE_HOURS.replace(year=2027, month=1))
    assert later.purge_expired_transcripts() == 1
    assert result.transcript is None and result.data["availability"]["value"] == "available"
    assert later.purge_expired_transcripts() == 0
    assert any(e.kind == "transcript_purged" for e in request.events)


async def test_with_zero_retention_no_transcript_is_kept(session: Session) -> None:
    service, _, _ = await started(
        session, extractor=FakeExtractor(CLEAR_RAW), calls_transcript_retention_days=0
    )
    await service.handle_event(ended("fake-1", CLEAR_CALL))
    result = session.query(CallResult).one()
    assert result.transcript is None and result.data["availability"]["certainty"] == "stated"


def test_cancelling_a_draft_is_recorded(session: Session) -> None:
    service = make_service(session)
    request = service.start_draft(new_guest(session), "es")
    service.cancel(request, "guest cancelled")
    assert request.status == "cancelled" and request.closed_reason == "guest cancelled"
    assert session.query(CallRequest).count() == 1
