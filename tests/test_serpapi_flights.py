import logging
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from backend.app.core.config import Settings
from backend.app.core.logging import configure_logging
from backend.app.domain.airports import airport_codes
from backend.app.providers.adapters.serpapi_flights import (
    ALLOWED_ENGINES,
    ForbiddenSerpApiRequestError,
    SerpApiClient,
    SerpApiFlightProvider,
    _TtlCache,
)
from backend.app.providers.limits import DailyCallLimiter
from backend.app.providers.models import TransitOption, TransportMode
from backend.app.providers.registry import build_registry
from backend.app.tools import ToolStatus, call_provider

KEY = SecretStr("serp-secret-key-123")
DAY = date(2028, 6, 6)


def _leg(src: str, dst: str, dep: str, arr: str, minutes: int, airline: str) -> dict:
    return {
        "departure_airport": {"name": src, "id": src, "time": dep},
        "arrival_airport": {"name": dst, "id": dst, "time": arr},
        "duration": minutes,
        "airline": airline,
        "flight_number": "XX 1",
    }


PAYLOAD = {
    "best_flights": [
        {
            "flights": [
                _leg("LIM", "MAD", "2028-06-06 20:25", "2028-06-07 13:15", 590, "Air Europa")
            ],
            "layovers": [],
            "total_duration": 590,
            "price": 612,
            "type": "One way",
        }
    ],
    "other_flights": [
        {
            "flights": [
                _leg("LIM", "MAD", "2028-06-06 10:03", "2028-06-07 04:30", 687, "Iberia"),
                _leg("MAD", "GRO", "2028-06-07 07:00", "2028-06-07 08:05", 65, "Vueling"),
            ],
            "layovers": [{"duration": 150, "name": "Madrid", "id": "MAD"}],
            "total_duration": 902,
            "price": 540.5,
            "type": "One way",
        }
    ],
}


def _provider(handler, *, limit: int = 100, **kwargs) -> tuple[SerpApiFlightProvider, list]:
    seen: list[httpx.Request] = []

    def tracking(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(tracking))
    provider = SerpApiFlightProvider(
        client,
        KEY,
        DailyCallLimiter(limit),
        cache=_TtlCache(),
        places={},
        **kwargs,
    )
    return provider, seen


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=PAYLOAD)


async def search(provider, origin="Lima", destination="Girona", day=DAY):
    return await call_provider(
        provider.name, lambda: provider.search_flights(origin, destination, day)
    )


async def test_offers_are_normalized_with_real_stops_and_times() -> None:
    provider, seen = _provider(ok)
    result = await search(provider)
    assert result.ok and result.source == "serpapi" and result.fetched_at
    direct, connecting = result.normalized_result
    assert isinstance(direct, TransitOption) and direct.mode == TransportMode.FLIGHT
    assert direct.operator == "Air Europa" and direct.transfers == 0
    assert str(direct.price) == "612" and direct.currency == "EUR"
    assert direct.duration_minutes == 590  # from the provider, not local time differences
    assert connecting.transfers == 1 and connecting.operator == "Iberia + Vueling"
    assert connecting.duration_minutes == 902 and str(connecting.price) == "540.5"
    assert len(seen) == 1  # airport codes came from the built-in table: no lookup call


async def test_request_is_a_one_way_google_flights_search() -> None:
    provider, seen = _provider(ok, currency="EUR")
    await search(provider, "Lima Ciudad", "Madrid")
    request = seen[0]
    assert request.method == "GET" and request.url.path == "/search"
    params = dict(request.url.params)
    assert params["engine"] == "google_flights" and params["type"] == "2"
    assert params["departure_id"] == "LIM" and params["arrival_id"] == "MAD"
    assert params["outbound_date"] == "2028-06-06" and params["currency"] == "EUR"
    assert params["api_key"] == "serp-secret-key-123"


async def test_a_city_with_several_airports_sends_them_all() -> None:
    provider, seen = _provider(ok)
    await search(provider, "Nueva York", "Madrid")
    assert dict(seen[0].url.params)["departure_id"] == "JFK,EWR,LGA"


async def test_no_results_is_empty_not_invented() -> None:
    provider, _ = _provider(
        lambda r: httpx.Response(200, json={"error": "Google Flights hasn't returned any results."})
    )
    result = await search(provider)
    assert result.status == ToolStatus.EMPTY and result.normalized_result is None


async def test_a_provider_error_is_contained_and_never_leaks_the_key() -> None:
    provider, _ = _provider(lambda r: httpx.Response(401, json={"error": "Invalid API key"}))
    result = await search(provider)
    assert result.status == ToolStatus.ERROR and result.normalized_result is None
    assert "serp-secret-key-123" not in (result.error.message or "")
    other, _ = _provider(lambda r: httpx.Response(200, json={"error": "Something broke"}))
    broken = await search(other)
    assert broken.status == ToolStatus.ERROR


async def test_only_google_flights_engines_can_be_called() -> None:
    assert ALLOWED_ENGINES == {"google_flights", "google_flights_autocomplete"}
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    client = SerpApiClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)), KEY, DailyCallLimiter(10)
    )
    for engine in ("google", "google_maps", "google_hotels", "google_flights_booking"):
        with pytest.raises(ForbiddenSerpApiRequestError):
            await client.search({"engine": engine, "q": "x"})
    assert sent == []


async def test_the_same_question_is_answered_from_memory() -> None:
    provider, seen = _provider(ok)
    first = await search(provider)
    second = await search(provider)
    assert len(seen) == 1 and second.from_cache and second.fetched_at == first.fetched_at
    await search(provider, day=date(2028, 6, 7))  # another day is a new search
    assert len(seen) == 2


async def test_the_daily_limit_stops_searches_before_the_quota_does() -> None:
    provider, seen = _provider(ok, limit=2)
    results = [await search(provider, day=date(2028, 6, 2 + i)) for i in range(3)]
    assert [r.ok for r in results] == [True, True, False] and len(seen) == 2
    assert results[2].error.kind.value == "unsupported"


async def test_an_unlisted_city_is_looked_up_once_then_remembered() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["engine"] == "google_flights_autocomplete":
            return httpx.Response(
                200,
                json={"suggestions": [{"id": "/m/1", "airports": [{"id": "ZZZ"}, {"id": "YYY"}]}]},
            )
        return httpx.Response(200, json=PAYLOAD)

    provider, seen = _provider(handler)
    await search(provider, "Atlantis", "Madrid", DAY)
    await search(provider, "Atlantis", "Madrid", date(2028, 6, 12))
    engines = [r.url.params["engine"] for r in seen]
    assert engines == ["google_flights_autocomplete", "google_flights", "google_flights"]
    assert dict(seen[1].url.params)["departure_id"] == "ZZZ,YYY"


async def test_a_city_that_cannot_be_placed_is_unsupported_not_an_outage() -> None:
    provider, _ = _provider(lambda r: httpx.Response(200, json={"suggestions": []}))
    result = await search(provider, "Atlantis", "Madrid")
    assert result.status == ToolStatus.ERROR and result.error.kind.value == "unsupported"


async def test_rail_and_bus_are_not_served() -> None:
    provider, _ = _provider(ok)
    rail = await call_provider(provider.name, lambda: provider.search_trains("A", "B", DAY))
    bus = await call_provider(provider.name, lambda: provider.search_buses("A", "B", DAY))
    assert rail.status == ToolStatus.ERROR and bus.status == ToolStatus.ERROR


async def test_the_api_key_never_appears_in_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    """The key travels in the URL, which httpx logs at INFO unless logging keeps it quiet."""
    configure_logging("INFO")
    caplog.set_level(logging.INFO)
    provider, _ = _provider(ok)
    await search(provider)
    assert "serp-secret-key-123" not in caplog.text
    assert logging.getLogger("httpx").level == logging.WARNING


def test_registry_wiring_and_secret_hidden() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(ok))
    assert build_registry(Settings(_env_file=None), client).travel.name == "unconfigured"
    on = build_registry(
        Settings(_env_file=None, flights_provider="serpapi", serpapi_api_key="serp-secret-key-123"),
        client,
    )
    assert on.travel.name == "serpapi"
    missing_key = build_registry(Settings(_env_file=None, flights_provider="serpapi"), client)
    assert missing_key.travel.name == "unconfigured"  # fails closed
    leaked = Settings(_env_file=None, serpapi_api_key="serp-secret-key-123")
    assert "serp-secret-key-123" not in repr(leaked)


@pytest.mark.parametrize(
    ("place", "codes"),
    [
        ("Lima", "LIM"), ("Lima Ciudad", "LIM"), ("Ciudad de México", "MEX"),
        ("Nueva York", "JFK,EWR,LGA"), ("Valencia", "VLC"), ("mad", None), ("MAD", "MAD"),
        ("JFK,EWR", "JFK,EWR"), ("Atlantis", None), ("Figueres", None),
    ],
)  # fmt: skip
def test_airport_codes(place: str, codes: str | None) -> None:
    assert airport_codes(place) == codes


def test_a_total_travel_time_overrides_local_clock_differences() -> None:
    from datetime import datetime

    option = TransitOption(
        mode=TransportMode.FLIGHT,
        origin="LIM",
        destination="MAD",
        departure=datetime(2028, 6, 6, 20, 25),
        arrival=datetime(2028, 6, 7, 13, 15),
        total_minutes=590,
    )
    assert option.duration_minutes == 590  # local times alone would say 16h 50
    plain = option.model_copy(update={"total_minutes": None})
    assert plain.duration_minutes == 16 * 60 + 50
