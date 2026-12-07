import pytest

from backend.app.core.config import Settings
from backend.app.integrations import observability


class _FakeSpan:
    def __init__(self, fail_update: bool = False) -> None:
        self.updates: list[dict] = []
        self.fail_update = fail_update

    def update(self, **kwargs: object) -> None:
        if self.fail_update:
            raise ConnectionError("langfuse down")
        self.updates.append(kwargs)


class _FakeContext:
    def __init__(self, span: _FakeSpan) -> None:
        self.span = span

    def __enter__(self) -> _FakeSpan:
        return self.span

    def __exit__(self, *args: object) -> None:
        pass


class _FakeOtelSpan:
    def set_attribute(self, key: str, value: object) -> None:
        pass


class _FakeLangfuse:
    def __init__(self, span: _FakeSpan | None) -> None:
        self._span = span

    def create_trace_id(self) -> str:
        if self._span is None:
            raise ConnectionError("langfuse down")
        return "fake-trace-id"

    def start_as_current_observation(self, **kwargs: object) -> _FakeContext:
        if self._span is None:
            raise ConnectionError("langfuse down")
        return _FakeContext(self._span)


class _FakeOtelTrace:
    @staticmethod
    def get_current_span() -> _FakeOtelSpan:
        return _FakeOtelSpan()


def _use(monkeypatch: pytest.MonkeyPatch, span: _FakeSpan | None) -> None:
    monkeypatch.setattr(observability, "_get_langfuse", lambda settings: _FakeLangfuse(span))
    monkeypatch.setattr(observability, "otel_trace", _FakeOtelTrace())


def _trace():
    return observability.trace_conversation(
        Settings(), user_id="1", session_id="2", input_text="hola"
    )


@pytest.mark.parametrize("span", [_FakeSpan(), None])
def test_error_inside_the_block_is_not_masked(
    monkeypatch: pytest.MonkeyPatch, span: _FakeSpan | None
) -> None:
    _use(monkeypatch, span)
    with pytest.raises(KeyError, match="boom"), _trace():
        raise KeyError("boom")


@pytest.mark.parametrize("span", [_FakeSpan(fail_update=True), None])
def test_tracing_failures_never_break_the_reply(
    monkeypatch: pytest.MonkeyPatch, span: _FakeSpan | None
) -> None:
    _use(monkeypatch, span)
    with _trace() as handle:
        handle.update(output="respuesta")


def test_output_is_recorded_on_the_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    span = _FakeSpan()
    _use(monkeypatch, span)
    with _trace() as handle:
        handle.update(output="respuesta")
    assert span.updates == [{"output": "respuesta"}]
