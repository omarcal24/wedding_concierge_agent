"""Langfuse observability: tracing LLM calls, conversations and metrics."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace as otel_trace

from backend.app.core.config import Settings

logger = logging.getLogger(__name__)

_langfuse: Any = None


def _get_langfuse(settings: Settings) -> Any:
    global _langfuse
    if _langfuse is not None:
        return _langfuse
    if not settings.langfuse_enabled:
        return None
    try:
        from langfuse import Langfuse

        _langfuse = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value()
            if settings.langfuse_secret_key
            else None,
            host=settings.langfuse_host,
        )
        return _langfuse
    except Exception:
        logger.exception("langfuse_init_failed")
        return None


def _export_credentials(settings: Settings) -> None:
    """The OpenAI wrapper reads the process environment, which .env loading does not fill."""
    secret = settings.langfuse_secret_key
    for name, value in (
        ("LANGFUSE_PUBLIC_KEY", settings.langfuse_public_key),
        ("LANGFUSE_SECRET_KEY", secret.get_secret_value() if secret else None),
        ("LANGFUSE_HOST", settings.langfuse_host),
    ):
        if value:
            os.environ.setdefault(name, value)


def get_openai_class(settings: Settings) -> type:
    """Return the OpenAI client class — Langfuse-wrapped when enabled, plain otherwise."""
    if settings.langfuse_enabled:
        _export_credentials(settings)
        try:
            from langfuse.openai import OpenAI

            return OpenAI
        except Exception:
            logger.warning("langfuse_openai_import_failed, falling back to plain OpenAI")
    from openai import OpenAI

    return OpenAI


@contextmanager
def trace_conversation(
    settings: Settings,
    *,
    user_id: str,
    session_id: str,
    input_text: str,
    name: str = "conversation_turn",
    metadata: dict[str, Any] | None = None,
) -> Generator[_TraceHandle, None, None]:
    """Create a Langfuse trace for a full conversation turn.

    Uses the Langfuse 5.x OTel-based API: ``start_as_current_observation`` sets
    up the ambient context so the OpenAI wrapper auto-links its generations to
    this trace.
    """
    lf = _get_langfuse(settings)
    if lf is None:
        yield _TraceHandle(None, None)
        return

    try:
        trace_id = lf.create_trace_id()
        ctx = lf.start_as_current_observation(
            trace_context={"trace_id": trace_id},
            name=name,
            input=input_text,
            metadata=metadata or {},
        )
        span = ctx.__enter__()

        otel_span = otel_trace.get_current_span()
        otel_span.set_attribute("user.id", user_id)
        otel_span.set_attribute("session.id", session_id)
        if metadata:
            otel_span.set_attribute("langfuse.trace.metadata", json.dumps(metadata))
    except Exception:
        logger.exception("langfuse_trace_start_failed")
        yield _TraceHandle(None, None)
        return

    handle = _TraceHandle(span, ctx)
    try:
        yield handle
    finally:
        try:
            update_kwargs: dict[str, Any] = {}
            if handle._output is not None:
                update_kwargs["output"] = handle._output
            if handle._extra_metadata:
                merged = {**(metadata or {}), **handle._extra_metadata}
                update_kwargs["metadata"] = merged
            if update_kwargs:
                span.update(**update_kwargs)
            ctx.__exit__(None, None, None)
        except Exception:
            logger.exception("langfuse_trace_end_failed")


class _TraceHandle:
    def __init__(self, span: Any, ctx: Any) -> None:
        self._span = span
        self._ctx = ctx
        self._output: str | None = None
        self._extra_metadata: dict[str, Any] = {}

    def update(
        self,
        *,
        output: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if output is not None:
            self._output = output
        if metadata:
            self._extra_metadata.update(metadata)

    @property
    def trace_id(self) -> str | None:
        if self._span is None:
            return None
        try:
            from langfuse import Langfuse

            return Langfuse().get_current_trace_id()
        except Exception:
            return None


def flush(settings: Settings) -> None:
    lf = _get_langfuse(settings)
    if lf is not None:
        try:
            lf.flush()
        except Exception:
            logger.exception("langfuse_flush_failed")


def shutdown(settings: Settings) -> None:
    global _langfuse
    lf = _get_langfuse(settings)
    if lf is not None:
        try:
            lf.shutdown()
        except Exception:
            logger.exception("langfuse_shutdown_failed")
        finally:
            _langfuse = None
