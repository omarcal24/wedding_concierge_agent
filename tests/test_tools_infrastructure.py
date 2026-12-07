import asyncio
from datetime import UTC, datetime, timedelta

from backend.app.tools import (
    Confidence,
    ReadOnlyProvider,
    ToolErrorKind,
    ToolResult,
    ToolStatus,
    call_provider,
)
from backend.app.tools.base import ProviderUnavailableError


def test_success_retains_source_timestamp_and_value() -> None:
    result = ToolResult[int].success("fake-maps", 42, raw_reference="req-1")
    assert result.ok
    assert result.source == "fake-maps"
    assert result.normalized_result == 42
    assert result.raw_reference == "req-1"
    assert result.fetched_at.tzinfo is not None


def test_empty_and_error_results_carry_no_data() -> None:
    empty = ToolResult[int].empty("fake")
    failed = ToolResult[int].failure("fake", ToolErrorKind.TIMEOUT, "slow")
    for result in (empty, failed):
        assert not result.ok
        assert result.normalized_result is None
    assert empty.status == ToolStatus.EMPTY
    assert failed.status == ToolStatus.ERROR
    assert failed.confidence == Confidence.LOW


def test_staleness() -> None:
    fetched = datetime(2027, 1, 1, tzinfo=UTC)
    result = ToolResult[int].success("fake", 1, fetched_at=fetched)
    now = fetched + timedelta(hours=2)
    assert result.is_stale(timedelta(hours=1), now=now)
    assert not result.is_stale(timedelta(hours=3), now=now)


async def test_call_provider_passes_through_success() -> None:
    async def op() -> ToolResult[str]:
        return ToolResult[str].success("fake", "ok")

    result = await call_provider("fake", op)
    assert result.ok and result.normalized_result == "ok"


async def test_call_provider_timeout_yields_error_not_data() -> None:
    async def op() -> ToolResult[str]:
        await asyncio.sleep(1)
        return ToolResult[str].success("fake", "late")

    result = await call_provider("fake", op, timeout=0.01)
    assert result.status == ToolStatus.ERROR
    assert result.error is not None and result.error.kind == ToolErrorKind.TIMEOUT
    assert result.normalized_result is None


async def test_call_provider_vendor_exception_is_contained() -> None:
    async def op() -> ToolResult[str]:
        raise RuntimeError("secret-key=abc123")

    result = await call_provider("fake", op)
    assert result.error is not None
    assert result.error.kind == ToolErrorKind.PROVIDER_ERROR
    assert "abc123" not in result.error.message


async def test_call_provider_not_configured() -> None:
    async def op() -> ToolResult[str]:
        raise ProviderUnavailableError("no api key")

    result = await call_provider("fake", op)
    assert result.error is not None and result.error.kind == ToolErrorKind.NOT_CONFIGURED


def test_read_only_provider_protocol() -> None:
    class Fake:
        name = "fake"

    assert isinstance(Fake(), ReadOnlyProvider)
