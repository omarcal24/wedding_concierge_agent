"""Vendor-neutral shapes for calls: what we ask a provider to do and what comes back."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class TranscriptTurn(_Frozen):
    role: Literal["agent", "property"]
    text: str


class CallScript(_Frozen):
    system_prompt: str
    opening_line: str
    questions: list[str]


class CallOrder(_Frozen):
    """Everything a provider needs to place one call. Nothing about the guest's identity."""

    call_id: int
    to_phone: str
    language: str
    script: CallScript
    max_duration_seconds: int


class ProviderCall(_Frozen):
    provider_call_id: str


class ProviderEventKind(StrEnum):
    RINGING = "ringing"
    ANSWERED = "answered"
    ENDED = "ended"  # the call took place and finished
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"


class ProviderCallEvent(_Frozen):
    provider_call_id: str
    kind: ProviderEventKind
    reason: str | None = None
    duration_seconds: int | None = None
    transcript: list[TranscriptTurn] | None = None


class Certainty(StrEnum):
    STATED = "stated"  # said clearly by the property, with a quote to prove it
    UNCERTAIN = "uncertain"  # said, but unclear, partial or unverifiable
    UNKNOWN = "unknown"  # not established


class Fact(_Frozen):
    value: str | None = None
    certainty: Certainty = Certainty.UNKNOWN
    evidence: str | None = None  # the words from the property that support it


class Availability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    PARTIAL = "partial"
    UNCLEAR = "unclear"


class CallResultData(_Frozen):
    """What the call established. Anything not clearly said stays uncertain (FR-P3-RESULT-05)."""

    availability: Fact = Field(default_factory=Fact)
    room_types: Fact = Field(default_factory=Fact)
    price: Fact = Field(default_factory=Fact)
    booking_conditions: Fact = Field(default_factory=Fact)
    cancellation_conditions: Fact = Field(default_factory=Fact)
    how_to_book: Fact = Field(default_factory=Fact)
    notes: str | None = None
    policy_flags: list[str] = Field(default_factory=list)
    extractor: str = "none"
