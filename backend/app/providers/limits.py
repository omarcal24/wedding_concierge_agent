"""Process-wide brakes for paid or quota-limited providers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime


class DailyCallLimiter:
    """Per-process daily call counter, a second brake behind a vendor's own quota.

    Shared across provider instances because the registry is rebuilt per request.
    """

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._day: date | None = None
        self._count = 0

    def acquire(self, today: date | None = None) -> bool:
        today = today or datetime.now(UTC).date()
        if self._day != today:
            self._day, self._count = today, 0
        if self._count >= self.limit:
            return False
        self._count += 1
        return True


class GuestBudget:
    """Paid searches one guest may trigger per day, so nobody can use up the whole quota."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._day: date | None = None
        self._counts: dict[str, int] = {}

    def acquire(self, guest: str, today: date | None = None) -> bool:
        today = today or datetime.now(UTC).date()
        if self._day != today:
            self._day, self._counts = today, {}
        if self._counts.get(guest, 0) >= self.limit:
            return False
        self._counts[guest] = self._counts.get(guest, 0) + 1
        return True


# Who the current request is for. Set by the live-info service so a provider deep in the call
# can charge the search to the right guest without every function passing a guest around.
current_guest: ContextVar[str | None] = ContextVar("current_guest", default=None)


@contextmanager
def guest_scope(guest: str) -> Iterator[None]:
    token = current_guest.set(guest)
    try:
        yield
    finally:
        current_guest.reset(token)
