"""The life of a call request. Only these moves are allowed (FR-P3-LIFE-02)."""

from __future__ import annotations

from enum import StrEnum


class CallStatus(StrEnum):
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TRANSITIONS: dict[CallStatus, frozenset[CallStatus]] = {
    CallStatus.PENDING_CONFIRMATION: frozenset({CallStatus.CONFIRMED, CallStatus.CANCELLED}),
    # back to pending when a material detail changes after the guest said yes
    CallStatus.CONFIRMED: frozenset(
        {CallStatus.QUEUED, CallStatus.PENDING_CONFIRMATION, CallStatus.CANCELLED}
    ),
    CallStatus.QUEUED: frozenset({CallStatus.IN_PROGRESS, CallStatus.FAILED, CallStatus.CANCELLED}),
    CallStatus.IN_PROGRESS: frozenset({CallStatus.COMPLETED, CallStatus.FAILED}),
    CallStatus.COMPLETED: frozenset(),
    CallStatus.FAILED: frozenset(),
    CallStatus.CANCELLED: frozenset(),
}

TERMINAL = frozenset({CallStatus.COMPLETED, CallStatus.FAILED, CallStatus.CANCELLED})
# After this point the call is on its way and its details can no longer change.
LOCKED = frozenset({CallStatus.QUEUED, CallStatus.IN_PROGRESS}) | TERMINAL


class InvalidTransitionError(Exception):
    def __init__(self, current: CallStatus, wanted: CallStatus) -> None:
        super().__init__(f"call request cannot go from {current.value} to {wanted.value}")
        self.current, self.wanted = current, wanted


def check_transition(current: CallStatus, wanted: CallStatus) -> None:
    if wanted not in TRANSITIONS[current]:
        raise InvalidTransitionError(current, wanted)
