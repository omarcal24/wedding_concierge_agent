"""The call lifecycle: confirmation, dispatch, results and audit (P3-01, 05, 08, 09).

Every state change goes through ``_set_status``, which only allows the moves in
``states.TRANSITIONS`` and writes an audit event. Dialling is claimed with an atomic
``confirmed -> queued`` update, so a request submitted twice is only ever dialled once.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.calls.delivery import failure_message, result_message
from backend.app.calls.extraction import ResultExtractor, validate_extraction
from backend.app.calls.policy import build_script
from backend.app.calls.provider import UnconfiguredVoiceProvider, VoiceCallProvider
from backend.app.calls.schemas import (
    CallOrder,
    ProviderCallEvent,
    ProviderEventKind,
)
from backend.app.calls.states import (
    LOCKED,
    TERMINAL,
    CallStatus,
    check_transition,
)
from backend.app.content import get_content
from backend.app.core.config import Settings
from backend.app.models import (
    Accommodation,
    CallAttempt,
    CallEvent,
    CallRequest,
    CallResult,
    Conversation,
    Guest,
)

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=24)  # an unanswered confirmation question does not wait forever
MATERIAL_FIELDS = ("accommodation_id", "check_in", "check_out", "party_size", "rooms")


class GuestNotifier(Protocol):
    async def send(self, chat_id: str, text: str) -> bool: ...


class RequestLockedError(Exception):
    """The call is already on its way: its details can no longer be changed."""


class NotReadyError(Exception):
    """Confirmation was attempted while required details are missing."""


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


class CallService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        provider: VoiceCallProvider | None = None,
        notifier: GuestNotifier | None = None,
        extractor: ResultExtractor | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.provider = provider or UnconfiguredVoiceProvider()
        self.notifier = notifier
        self.extractor = extractor
        self._clock = clock or (lambda: datetime.now(UTC))

    # ── requests (P3-01) ────────────────────────────────────────────────────

    def now(self) -> datetime:
        return self._clock()

    def start_draft(self, guest: Guest, language: str, **details: Any) -> CallRequest:
        request = CallRequest(guest_id=guest.id, language=language, **details)
        self.session.add(request)
        self.session.flush()
        self._log(request, "created", {"details": self.params(request)})
        return request

    def open_request(self, guest: Guest) -> CallRequest | None:
        """The guest's request still waiting on them (not yet dialled), if it is not stale."""
        request = self.session.scalar(
            select(CallRequest)
            .where(
                CallRequest.guest_id == guest.id,
                CallRequest.status.in_(
                    [CallStatus.PENDING_CONFIRMATION.value, CallStatus.CONFIRMED.value]
                ),
            )
            .order_by(CallRequest.id.desc())
        )
        if request is None:
            return None
        updated = request.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        if self.now() - updated > STALE_AFTER:
            self._set_status(request, CallStatus.CANCELLED, "expired", reason="no answer")
            self.session.commit()
            return None
        return request

    @staticmethod
    def params(request: CallRequest) -> dict[str, Any]:
        return {name: _iso(getattr(request, name)) for name in MATERIAL_FIELDS}

    @staticmethod
    def missing(request: CallRequest) -> list[str]:
        return [name for name in MATERIAL_FIELDS if getattr(request, name) is None]

    def update_details(self, request: CallRequest, **changes: Any) -> bool:
        """Change details. After the guest said yes, a material change asks for a new yes."""
        status = CallStatus(request.status)
        if status in LOCKED:
            raise RequestLockedError(request.id)
        before = self.params(request)
        for name, value in changes.items():
            if value is not None:
                setattr(request, name, value)
        after = self.params(request)
        if after == before:
            return False
        if status == CallStatus.CONFIRMED:  # FR-P3-CONF-06
            self._log(request, "reconfirmation_required", {"before": before, "after": after})
            request.confirmed_at = None
            request.confirmation_text = None
            request.confirmation_summary = None
            request.confirmed_params = None
            self._set_status(request, CallStatus.PENDING_CONFIRMATION, "reconfirmation")
        else:
            self._log(request, "details_updated", {"before": before, "after": after})
        request.updated_at = self.now()
        return True

    def confirm(self, request: CallRequest, guest_text: str, summary: str) -> bool:
        """Record the guest's explicit yes. Returns False if it was already confirmed."""
        status = CallStatus(request.status)
        if status == CallStatus.CONFIRMED:
            return False  # the same confirmation twice changes nothing
        if self.missing(request):
            raise NotReadyError(request.id)
        check_transition(status, CallStatus.CONFIRMED)
        request.confirmed_at = self.now()
        request.confirmation_text = guest_text
        request.confirmation_summary = summary
        request.confirmed_params = self.params(request)
        evidence = {"guest_said": guest_text, "summary": summary, **self.params(request)}
        self._log(request, "confirmed", evidence)
        self._set_status(request, CallStatus.CONFIRMED, "confirmation_recorded")
        return True

    def cancel(self, request: CallRequest, reason: str) -> None:
        status = CallStatus(request.status)
        if status in TERMINAL or status == CallStatus.IN_PROGRESS:
            return
        self._set_status(request, CallStatus.CANCELLED, "cancelled", reason=reason)

    # ── limits and timing (guardrails) ──────────────────────────────────────

    def calls_available(self) -> bool:
        return self.settings.calls_enabled and not isinstance(
            self.provider, UnconfiguredVoiceProvider
        )

    def _zone(self) -> ZoneInfo:
        return ZoneInfo(self.settings.calls_timezone or get_content().wedding.timezone)

    def within_calling_hours(self) -> bool:
        local = self.now().astimezone(self._zone())
        return self.settings.calls_hours_start <= local.hour < self.settings.calls_hours_end

    def blocked_reason(self, request: CallRequest) -> str | None:
        """Why this call must not be placed right now, or None. Checked again at dispatch."""
        if not self.calls_available():
            return "disabled"
        if not self.within_calling_hours():
            return "outside_hours"
        spent = CallRequest.status.in_(
            [  # calls actually dialled; a confirmed request that is about to be dialled is not one
                CallStatus.QUEUED.value,
                CallStatus.IN_PROGRESS.value,
                CallStatus.COMPLETED.value,
                CallStatus.FAILED.value,
            ]
        )
        local = self.now().astimezone(self._zone())
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
        today = self.session.scalars(
            select(CallRequest.id).where(
                CallRequest.guest_id == request.guest_id,
                CallRequest.id != request.id,
                spent,
                CallRequest.confirmed_at >= day_start,
            )
        ).all()
        if len(today) >= self.settings.calls_per_guest_per_day:
            return "guest_limit"
        recent = self.session.scalars(
            select(CallRequest.id).where(
                CallRequest.id != request.id,
                CallRequest.accommodation_id == request.accommodation_id,
                CallRequest.check_in == request.check_in,
                CallRequest.check_out == request.check_out,
                CallRequest.status.in_(
                    [
                        CallStatus.QUEUED.value,
                        CallStatus.IN_PROGRESS.value,
                        CallStatus.COMPLETED.value,
                    ]
                ),
                CallRequest.confirmed_at
                >= self.now() - timedelta(hours=self.settings.calls_cooldown_hours),
            )
        ).first()
        return "cooldown" if recent is not None else None

    # ── dispatch (P3-05) ────────────────────────────────────────────────────

    async def dispatch(self, call_id: int) -> str:
        """Place the call for a confirmed request. Safe to call twice: only one call is made."""
        request = self.session.get(CallRequest, call_id)
        if request is None or request.status != CallStatus.CONFIRMED.value:
            return "not_confirmed"
        if not request.confirmed_at or request.confirmed_params != self.params(request):
            return "not_confirmed"  # what was agreed no longer matches what would be asked
        if not self._claim(request):
            return "duplicate"
        self._log(request, "status_queued", {"from": "confirmed", "why": "claimed"})

        accommodation = self.session.get(Accommodation, request.accommodation_id)
        if accommodation is None or not accommodation.phone:
            await self._fail(request, "failed", accommodation, "no phone number")
            return "failed:no_phone"
        if (reason := self.blocked_reason(request)) is not None:
            await self._fail(request, reason, accommodation, reason)
            return f"failed:{reason}"

        order = CallOrder(
            call_id=request.id,
            to_phone=accommodation.phone,
            language="es",  # the properties are Spanish-speaking, whatever the guest speaks
            script=build_script(
                accommodation.name,
                request.check_in,
                request.check_out,
                request.party_size,
                request.rooms,
            ),
            max_duration_seconds=self.settings.calls_max_duration_seconds,
        )
        attempt = CallAttempt(
            call_request_id=request.id,
            provider=self.provider.name,
            status="started",
            started_at=self.now(),
        )
        self.session.add(attempt)
        try:
            started = await self.provider.start_call(order)
        except Exception as exc:  # noqa: BLE001 - any vendor failure is a failed attempt
            attempt.status, attempt.ended_at = "failed", self.now()
            attempt.ended_reason = type(exc).__name__
            self._log(request, "attempt_failed", {"error": type(exc).__name__})
            await self._fail(request, "provider_error", accommodation, type(exc).__name__)
            return "failed:provider_error"
        attempt.provider_call_id = started.provider_call_id
        self._set_status(request, CallStatus.IN_PROGRESS, "attempt_started")
        self._log(request, "attempt_started", {"provider": self.provider.name})
        self.session.commit()
        return "started"

    def _claim(self, request: CallRequest) -> bool:
        """Atomically move confirmed -> queued. Only the first caller wins (NFR-P3-04)."""
        result = self.session.execute(
            update(CallRequest)
            .where(CallRequest.id == request.id, CallRequest.status == CallStatus.CONFIRMED.value)
            .values(status=CallStatus.QUEUED.value)
        )
        self.session.commit()
        if result.rowcount != 1:
            return False
        self.session.refresh(request)
        return True

    # ── provider events and results (P3-06/07) ──────────────────────────────

    async def handle_event(self, event: ProviderCallEvent) -> str:
        attempt = self.session.scalar(
            select(CallAttempt).where(CallAttempt.provider_call_id == event.provider_call_id)
        )
        if attempt is None:
            return "unknown_call"
        request = attempt.request
        if CallStatus(request.status) in TERMINAL:
            return "ignored"  # vendors resend callbacks; the first outcome stands
        accommodation = self.session.get(Accommodation, request.accommodation_id)
        attempt.status = event.kind.value
        if event.kind in (ProviderEventKind.RINGING, ProviderEventKind.ANSWERED):
            self.session.commit()
            return "progress"

        attempt.ended_at = self.now()
        attempt.ended_reason = event.reason
        attempt.duration_seconds = event.duration_seconds
        if event.kind != ProviderEventKind.ENDED:
            reason = event.reason or event.kind.value
            await self._fail(request, event.kind.value, accommodation, reason)
            return f"failed:{event.kind.value}"
        return await self._complete(request, accommodation, event)

    async def _complete(
        self, request: CallRequest, accommodation: Accommodation | None, event: ProviderCallEvent
    ) -> str:
        transcript = event.transcript or []
        raw: dict[str, Any] = {}
        name = "none"
        if self.extractor is not None and any(t.role == "property" for t in transcript):
            name = self.extractor.name
            try:
                raw = await self.extractor.extract(transcript, request.language)
            except Exception:  # noqa: BLE001 - a broken extractor means "unclear", not a crash
                logger.exception("call_extraction_failed", extra={"call_id": request.id})
        data = validate_extraction(raw, transcript, name)
        spoke = any(t.role == "property" for t in transcript)
        if not spoke:
            await self._fail(request, "no_transcript", accommodation, "property said nothing")
            return "failed:no_transcript"

        keep = self.settings.calls_transcript_retention_days
        self.session.add(
            CallResult(
                call_request_id=request.id,
                data=data.model_dump(mode="json"),
                transcript=[t.model_dump() for t in transcript] if keep > 0 else None,
                transcript_expires_at=self.now() + timedelta(days=keep) if keep > 0 else None,
            )
        )
        self._log(request, "result_extracted", {"extractor": name, "flags": data.policy_flags})
        self._set_status(request, CallStatus.COMPLETED, "completed")
        self.session.commit()
        if accommodation is not None:
            text = result_message(data, request, accommodation, request.language)
            await self._deliver(request, text)
        return "completed"

    async def _fail(
        self,
        request: CallRequest,
        reason: str,
        accommodation: Accommodation | None,
        detail: str,
    ) -> None:
        self._set_status(request, CallStatus.FAILED, f"failed:{reason}", reason=detail)
        self.session.commit()
        if accommodation is not None:
            await self._deliver(request, failure_message(reason, accommodation, request.language))

    async def _deliver(self, request: CallRequest, text: str) -> None:
        if self.notifier is None:
            return
        guest = self.session.get(Guest, request.guest_id)
        if guest is None:
            return
        chat = self.session.scalar(
            select(Conversation.telegram_chat_id)
            .where(Conversation.guest_id == guest.id)
            .order_by(Conversation.id.desc())
        )
        sent = await self.notifier.send(str(chat or guest.telegram_user_id), text)
        self._log(request, "delivered" if sent else "delivery_failed")
        if sent and request.result is not None:
            request.result.delivered_at = self.now()
        self.session.commit()

    # ── privacy (P3-08) ─────────────────────────────────────────────────────

    def get_for_guest(self, guest_id: int, call_id: int) -> CallRequest | None:
        """A guest only ever reaches their own calls (FR-P3-PRIV-03)."""
        request = self.session.get(CallRequest, call_id)
        return request if request is not None and request.guest_id == guest_id else None

    def purge_expired_transcripts(self) -> int:
        """Delete transcripts past their retention date. The structured result stays."""
        expired = self.session.scalars(
            select(CallResult).where(CallResult.transcript_expires_at <= self.now())
        ).all()
        for result in expired:
            result.transcript = None
            result.transcript_expires_at = None  # also keeps it out of the next purge
            self._log(result.request, "transcript_purged")
        self.session.commit()
        return len(expired)

    # ── internals ───────────────────────────────────────────────────────────

    def _set_status(
        self, request: CallRequest, new: CallStatus, kind: str, reason: str | None = None
    ) -> None:
        old = CallStatus(request.status)
        check_transition(old, new)
        request.status = new.value
        if reason is not None:
            request.closed_reason = reason
        request.updated_at = self.now()
        self._log(request, f"status_{new.value}", {"from": old.value, "why": kind})

    def _log(self, request: CallRequest, kind: str, detail: dict[str, Any] | None = None) -> None:
        # through the relationship, so request.events is current without a refresh
        request.events.append(CallEvent(at=self.now(), kind=kind, detail=detail))
