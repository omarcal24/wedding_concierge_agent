"""The voice provider behind an abstraction (NFR-P3-01/02/03).

The domain never imports a vendor. Tests use a scripted fake, so no test can ring a phone.
"""

from __future__ import annotations

from typing import Any, Protocol

from backend.app.calls.schemas import CallOrder, ProviderCall, ProviderCallEvent
from backend.app.core.config import Settings
from backend.app.tools.base import ProviderUnavailableError


class VoiceCallProvider(Protocol):
    name: str

    async def start_call(self, order: CallOrder) -> ProviderCall:
        """Ask the vendor to place the call. Returns as soon as the vendor accepts it."""
        ...

    def parse_event(self, payload: dict[str, Any]) -> ProviderCallEvent | None:
        """Turn a vendor callback into a normalized event, or None if it is not about a call."""
        ...


class UnconfiguredVoiceProvider:
    """Fails closed: with no provider configured, no call can be placed."""

    name = "unconfigured"

    async def start_call(self, order: CallOrder) -> ProviderCall:
        raise ProviderUnavailableError("no voice provider configured")

    def parse_event(self, payload: dict[str, Any]) -> ProviderCallEvent | None:
        return None


def build_voice_provider(settings: Settings) -> VoiceCallProvider:
    """No vendor adapter ships in stage A; an unknown or empty name fails closed."""
    return UnconfiguredVoiceProvider()
