import json
from datetime import date

import httpx
from pydantic import SecretStr

from backend.app.core.config import Settings
from backend.app.domain.live import LiveInfoService
from backend.app.domain.orchestrator import Intent
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry
from backend.app.providers.adapters.google_places import (
    DailyCallLimiter,
    GooglePlacesProvider,
)
from backend.app.providers.models import PlaceStatus
from backend.app.providers.registry import build_registry
from backend.app.tools import ToolResult, ToolStatus, call_provider

KEY = SecretStr("AIza-dummy")


def _provider(handler, limit: int = 100) -> GooglePlacesProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GooglePlacesProvider(client, KEY, DailyCallLimiter(limit))


def _place(**overrides) -> dict:
    place = {
        "displayName": {"text": "Castillo de Sant Ferran"},
        "businessStatus": "OPERATIONAL",
        "currentOpeningHours": {"openNow": True, "weekdayDescriptions": ["lunes: 10:00-18:00"] * 7},
    }
    place.update(overrides)
    return place


async def test_open_now_is_normalized_with_provenance() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"places": [_place()]})

    provider = _provider(handler)
    result = await call_provider(
        provider.name, lambda: provider.get_place_status("Castillo", "Figueres")
    )
    assert result.ok and result.source == "google-places" and result.fetched_at
    assert result.normalized_result.open_now is True
    assert result.normalized_result.name == "Castillo de Sant Ferran"
    request = seen[0]
    assert request.method == "POST" and request.url.path == "/v1/places:searchText"
    assert request.headers["x-goog-api-key"] == "AIza-dummy"
    assert "currentOpeningHours" in request.headers["x-goog-fieldmask"]
    assert "photos" not in request.headers["x-goog-fieldmask"]
    assert json.loads(request.content)["textQuery"] == "Castillo, Figueres"


async def test_closed_permanently_is_reported() -> None:
    provider = _provider(
        lambda r: httpx.Response(
            200,
            json={"places": [_place(businessStatus="CLOSED_PERMANENTLY", currentOpeningHours={})]},
        )
    )
    result = await call_provider(provider.name, lambda: provider.get_place_status("X", "Y"))
    assert result.ok and result.normalized_result.business_status == "CLOSED_PERMANENTLY"


async def test_no_hours_published_is_empty_not_guessed() -> None:
    provider = _provider(
        lambda r: httpx.Response(200, json={"places": [_place(currentOpeningHours={})]})
    )
    result = await call_provider(provider.name, lambda: provider.get_place_status("X", "Y"))
    assert result.status == ToolStatus.EMPTY and result.normalized_result is None


async def test_no_match_and_http_errors_are_contained() -> None:
    none = _provider(lambda r: httpx.Response(200, json={}))
    assert (await call_provider(none.name, lambda: none.get_place_status("X", "Y"))).status == (
        ToolStatus.EMPTY
    )
    broken = _provider(lambda r: httpx.Response(403))
    result = await call_provider(broken.name, lambda: broken.get_place_status("X", "Y"))
    assert result.status == ToolStatus.ERROR and result.normalized_result is None


async def test_daily_limit_stops_calls_before_google_does() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"places": [_place()]})

    provider = _provider(handler, limit=2)
    results = [
        await call_provider(provider.name, lambda: provider.get_place_status("X", "Y"))
        for _ in range(3)
    ]
    assert [r.ok for r in results] == [True, True, False]
    assert calls == 2


def test_limiter_resets_each_day() -> None:
    limiter = DailyCallLimiter(1)
    assert limiter.acquire(date(2027, 1, 1)) and not limiter.acquire(date(2027, 1, 1))
    assert limiter.acquire(date(2027, 1, 2))


def test_registry_wiring_and_secret_hidden() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert build_registry(Settings(_env_file=None), client).places.name == "unconfigured"
    settings = Settings(_env_file=None, places_provider="google", google_places_api_key="AIza-x")
    assert build_registry(settings, client).places.name == "google-places"
    assert "AIza-x" not in repr(settings)


# AC-P2-TOUR-01: the answer comes from the provider, not model memory.
class _Places:
    name = "fake-places"

    def __init__(self, status: PlaceStatus | None) -> None:
        self.status = status
        self.calls: list[tuple[str, str]] = []

    async def get_place_status(self, name: str, town: str):
        self.calls.append((name, town))
        if self.status is None:
            return ToolResult.empty(self.name)
        return ToolResult.success(self.name, self.status)


def _service(places: _Places) -> LiveInfoService:
    return LiveInfoService(
        ProviderRegistry(places=places),
        attractions=lambda: [("Castillo de Sant Ferran", "Figueres")],
    )


def _guest() -> Guest:
    return Guest(telegram_user_id="1")


async def test_is_it_open_uses_provider_result() -> None:
    places = _Places(PlaceStatus(name="Castillo de Sant Ferran", open_now=False))
    section = await _service(places).enrich(
        [Intent.EXPLORE], _guest(), "en", "Is the Castillo de Sant Ferran open today?"
    )
    assert section is not None
    assert "closed right now" in section.text and "fake-places" in section.text
    assert "UTC" in section.text and "confirm hours" in section.text
    assert places.calls == [("Castillo de Sant Ferran", "Figueres")]


async def test_no_provider_call_without_an_open_question_or_known_place() -> None:
    places = _Places(PlaceStatus(name="x", open_now=True))
    svc = _service(places)
    assert await svc.places_section("Tell me about the Castillo de Sant Ferran", "en") is None
    assert await svc.places_section("Is the Museo Inventado open?", "en") is None
    assert places.calls == []


async def test_empty_or_failed_lookup_says_nothing() -> None:
    svc = _service(_Places(None))
    assert await svc.places_section("¿Está abierto el Castillo de Sant Ferran?", "es") is None
