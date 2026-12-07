from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, runtime_checkable

from backend.app.tools.schemas import ToolErrorKind, ToolResult

T = TypeVar("T")

DEFAULT_TIMEOUT_SECONDS = 8.0

logger = logging.getLogger(__name__)


class ProviderUnavailableError(Exception):
    """Raised by an adapter that is not configured or cannot serve the request."""

    def __init__(self, message: str, kind: ToolErrorKind = ToolErrorKind.NOT_CONFIGURED) -> None:
        super().__init__(message)
        self.kind = kind


@runtime_checkable
class ReadOnlyProvider(Protocol):
    """Marker for external providers. Providers expose read operations only (FR-P2-SAFE-01)."""

    name: str


async def call_provider(  # noqa: UP047
    source: str,
    operation: Callable[[], Awaitable[ToolResult[T]]],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> ToolResult[T]:
    """Run a provider call, converting timeouts and failures into ERROR results.

    Never raises for provider problems and never produces data (NFR-P2-04, FR-P2-TOOL-04).
    """
    try:
        return await asyncio.wait_for(operation(), timeout=timeout)
    except TimeoutError:
        logger.warning("provider_timeout", extra={"source": source, "timeout": timeout})
        return ToolResult.failure(source, ToolErrorKind.TIMEOUT, f"timed out after {timeout}s")
    except ProviderUnavailableError as exc:
        logger.info("provider_unavailable", extra={"source": source, "reason": str(exc)})
        return ToolResult.failure(source, exc.kind, str(exc))
    except Exception as exc:  # noqa: BLE001 - provider boundary must not leak vendor errors
        logger.warning("provider_error", extra={"source": source, "error": type(exc).__name__})
        return ToolResult.failure(source, ToolErrorKind.PROVIDER_ERROR, type(exc).__name__)
