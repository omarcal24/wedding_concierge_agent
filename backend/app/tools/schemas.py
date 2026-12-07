from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ToolStatus(StrEnum):
    OK = "ok"
    EMPTY = "empty"
    ERROR = "error"


class ToolErrorKind(StrEnum):
    TIMEOUT = "timeout"
    PROVIDER_ERROR = "provider_error"
    NOT_CONFIGURED = "not_configured"
    UNSUPPORTED = "unsupported"
    RATE_LIMITED = "rate_limited"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ToolError(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: ToolErrorKind
    message: str


class ToolResult(BaseModel, Generic[T]):  # noqa: UP046
    """Common envelope for every live external fact (FR-P2-TOOL-03, FR-P2-SOURCE-01/02).

    ``normalized_result`` is only populated when ``status`` is OK. EMPTY and ERROR
    results carry no data, so callers cannot accidentally present invented values
    (FR-P2-TOOL-04).
    """

    model_config = ConfigDict(frozen=True)

    source: str
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: ToolStatus
    confidence: Confidence = Confidence.MEDIUM
    raw_reference: str | None = None
    normalized_result: T | None = None
    error: ToolError | None = None
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return self.status == ToolStatus.OK and self.normalized_result is not None

    def age(self, now: datetime | None = None) -> timedelta:
        return (now or datetime.now(UTC)) - self.fetched_at

    def is_stale(self, max_age: timedelta, now: datetime | None = None) -> bool:
        return self.age(now) > max_age

    @classmethod
    def success(
        cls,
        source: str,
        value: T,
        *,
        confidence: Confidence = Confidence.MEDIUM,
        raw_reference: str | None = None,
        fetched_at: datetime | None = None,
    ) -> ToolResult[T]:
        return cls(
            source=source,
            status=ToolStatus.OK,
            normalized_result=value,
            confidence=confidence,
            raw_reference=raw_reference,
            fetched_at=fetched_at or datetime.now(UTC),
        )

    @classmethod
    def empty(cls, source: str, *, raw_reference: str | None = None) -> ToolResult[T]:
        return cls(source=source, status=ToolStatus.EMPTY, raw_reference=raw_reference)

    @classmethod
    def failure(cls, source: str, kind: ToolErrorKind, message: str) -> ToolResult[T]:
        return cls(
            source=source,
            status=ToolStatus.ERROR,
            confidence=Confidence.LOW,
            error=ToolError(kind=kind, message=message),
        )
