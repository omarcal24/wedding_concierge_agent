import json
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from backend.app.core.config import Settings
from backend.app.providers.adapters.duffel import (
    ALLOWED_REQUESTS,
    DuffelClient,
    DuffelFlightProvider,
    ForbiddenDuffelRequestError,
    place_queries,
)
from backend.app.providers.registry import build_registry
from backend.app.tools import ToolStatus, call_provider

TOKEN = SecretStr("duffel_live_dummy")


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _offer(price: str = "120.50", segments: int = 1) -> dict:
    segs = [
        {"departing_at": "2028-06-09T08:00:00", "arriving_at": "2028-06-09T09:10:00"}
        for _ in range(segments)
    ]
    segs[-1] = {"departing_at": "2028-06-09T10:00:00", "arriving_at": "2028-06-09T11:10:00"}
    return {
        "total_amount": price,
        "total_currency": "EUR",
        "owner": {"name": "Iberia"},
        "slices": [{"segments": segs}],
    }


async def test_search_normalizes_offers_with_provenance() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": {"offers": [_offer(), _offer("80", 2)]}})

    provider = DuffelFlightProvider(_client(handler), TOKEN)
    result = await call_provider(
        provider.name, lambda: provider.search_flights("MAD", "GRO", date(2028, 6, 9))
    )
    assert result.ok and result.source == "duffel" and result.fetched_at
    first, second = result.normalized_result
    assert first.price is not None and str(first.price) == "120.50" and first.currency == "EUR"
    assert first.operator == "Iberia" and first.transfers == 0
    assert second.transfers == 1
    assert len(seen) == 1
    assert seen[0].method == "POST" and seen[0].url.path == "/air/offer_requests"
    assert seen[0].headers["authorization"] == "Bearer duffel_live_dummy"
    body = json.loads(seen[0].content)["data"]
    assert body["slices"][0]["departure_date"] == "2028-06-09"


async def test_city_names_resolve_through_place_suggestions() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/places/suggestions":
            code = {"Madrid": "MAD", "Girona": "GRO"}[request.url.params["query"]]
            return httpx.Response(200, json={"data": [{"iata_code": code}]})
        slice_ = json.loads(request.content)["data"]["slices"][0]
        assert (slice_["origin"], slice_["destination"]) == ("MAD", "GRO")
        return httpx.Response(200, json={"data": {"offers": [_offer()]}})

    provider = DuffelFlightProvider(_client(handler), TOKEN)
    result = await call_provider(
        provider.name, lambda: provider.search_flights("Madrid", "Girona", date(2028, 6, 9))
    )
    assert result.ok


async def test_no_offers_is_empty_not_invented() -> None:
    provider = DuffelFlightProvider(
        _client(lambda r: httpx.Response(200, json={"data": {"offers": []}})), TOKEN
    )
    result = await call_provider(
        provider.name, lambda: provider.search_flights("MAD", "GRO", date(2028, 6, 9))
    )
    assert result.status == ToolStatus.EMPTY and result.normalized_result is None


async def test_http_error_is_contained() -> None:
    provider = DuffelFlightProvider(_client(lambda r: httpx.Response(500)), TOKEN)
    result = await call_provider(
        provider.name, lambda: provider.search_flights("MAD", "GRO", date(2028, 6, 9))
    )
    assert result.status == ToolStatus.ERROR and result.normalized_result is None


async def test_rail_and_bus_are_not_served() -> None:
    provider = DuffelFlightProvider(_client(lambda r: httpx.Response(500)), TOKEN)
    rail = await call_provider(
        provider.name, lambda: provider.search_trains("MAD", "GRO", date(2028, 6, 9))
    )
    bus = await call_provider(
        provider.name, lambda: provider.search_buses("MAD", "GRO", date(2028, 6, 9))
    )
    assert rail.status == ToolStatus.ERROR and bus.status == ToolStatus.ERROR


# FR-P2-SAFE-01/02: even with a read-write token, nothing outside search can be sent.
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/air/orders"),
        ("POST", "/air/payments"),
        ("POST", "/air/order_cancellations"),
        ("POST", "/air/order_change_requests"),
        ("POST", "/air/orders/ord_123/actions/cancel"),
        ("GET", "/air/orders"),
        ("DELETE", "/air/offer_requests"),
        ("GET", "/air/offer_requests"),
    ],
)
async def test_non_search_requests_are_refused_before_sending(method: str, path: str) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    duffel = DuffelClient(_client(handler), TOKEN)
    with pytest.raises(ForbiddenDuffelRequestError):
        await duffel.request(method, path)
    assert sent == []


def test_allowlist_is_search_only() -> None:
    assert ALLOWED_REQUESTS == {
        ("POST", "/air/offer_requests"),
        ("GET", "/places/suggestions"),
    }


def test_registry_wires_duffel_only_when_configured() -> None:
    client = _client(lambda r: httpx.Response(200))
    off = build_registry(Settings(_env_file=None), client)
    assert off.travel.name == "unconfigured"
    on = build_registry(
        Settings(_env_file=None, flights_provider="duffel", duffel_access_token="duffel_live_x"),
        client,
    )
    assert on.travel.name == "duffel"
    leaked = Settings(_env_file=None, duffel_access_token="duffel_live_x")
    assert "duffel_live_x" not in repr(leaked)


def test_city_names_are_tried_in_simpler_forms() -> None:
    assert place_queries("Lima Ciudad") == ["Lima Ciudad", "Lima"]
    assert place_queries("Ciudad de México") == ["Ciudad de México", "Mexico City", "México"]
    assert place_queries("Nueva York") == ["Nueva York", "New York"]
    assert place_queries("Valencia") == ["Valencia"]


async def test_free_text_origin_resolves_through_a_simpler_query() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/places/suggestions":
            query = request.url.params["query"]
            queries.append(query)
            data = [{"iata_code": "LIM"}] if query == "Lima" else []
            return httpx.Response(200, json={"data": data})
        slice_ = json.loads(request.content)["data"]["slices"][0]
        assert slice_["origin"] == "LIM"
        return httpx.Response(200, json={"data": {"offers": [_offer()]}})

    provider = DuffelFlightProvider(_client(handler), TOKEN)
    result = await call_provider(
        provider.name, lambda: provider.search_flights("Lima Ciudad", "MAD", date(2028, 6, 6))
    )
    assert result.ok and queries == ["Lima Ciudad", "Lima"]


async def test_unknown_city_is_unsupported_not_a_failure() -> None:
    provider = DuffelFlightProvider(
        _client(lambda r: httpx.Response(200, json={"data": []})), TOKEN
    )
    result = await call_provider(
        provider.name, lambda: provider.search_flights("Atlantis", "MAD", date(2028, 6, 6))
    )
    assert result.status == ToolStatus.ERROR and result.error.kind.value == "unsupported"


async def test_duration_accounts_for_the_time_zone_gap() -> None:
    """Lima 14:00 to Madrid 06:00 the next day is 9 hours, not the 16 the local times suggest."""
    offer = {
        "total_amount": "500.00",
        "total_currency": "EUR",
        "owner": {"name": "Copa"},
        "slices": [
            {
                "segments": [
                    {
                        "departing_at": "2028-06-06T14:00:00",
                        "arriving_at": "2028-06-07T06:00:00",
                        "origin": {"time_zone": "America/Lima"},
                        "destination": {"time_zone": "Europe/Madrid"},
                    }
                ]
            }
        ],
    }
    provider = DuffelFlightProvider(
        _client(lambda r: httpx.Response(200, json={"data": {"offers": [offer]}})), TOKEN
    )
    result = await call_provider(
        provider.name, lambda: provider.search_flights("LIM", "MAD", date(2028, 6, 6))
    )
    assert result.normalized_result[0].duration_minutes == 9 * 60


async def test_missing_time_zones_fall_back_to_local_times() -> None:
    provider = DuffelFlightProvider(
        _client(lambda r: httpx.Response(200, json={"data": {"offers": [_offer()]}})), TOKEN
    )
    result = await call_provider(
        provider.name, lambda: provider.search_flights("MAD", "GRO", date(2028, 6, 9))
    )
    assert result.ok and result.normalized_result[0].duration_minutes == 70


async def test_a_test_mode_token_is_named_as_test_data() -> None:
    client = _client(lambda r: httpx.Response(200, json={"data": {"offers": [_offer()]}}))
    sandbox = DuffelFlightProvider(client, SecretStr("duffel_test_dummy"), show_test_offers=True)
    result = await call_provider(
        sandbox.name, lambda: sandbox.search_flights("MAD", "GRO", date(2028, 6, 9))
    )
    assert sandbox.name == "duffel-test" and result.source == "duffel-test"
    assert DuffelFlightProvider(client, TOKEN).name == "duffel"


async def test_sandbox_flights_are_never_shown_to_guests_by_default() -> None:
    """Duffel's test mode invents flights (direct routes that do not exist)."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"data": {"offers": [_offer()]}})

    provider = DuffelFlightProvider(_client(handler), SecretStr("duffel_test_dummy"))
    result = await call_provider(
        provider.name, lambda: provider.search_flights("LIM", "GRO", date(2028, 6, 6))
    )
    assert result.status == ToolStatus.ERROR and result.error.kind.value == "not_configured"
    assert result.normalized_result is None and sent == []  # nothing was even requested


def test_registry_passes_the_development_flag() -> None:
    client = _client(lambda r: httpx.Response(200))
    shown = build_registry(
        Settings(
            _env_file=None,
            flights_provider="duffel",
            duffel_access_token="duffel_test_x",
            duffel_show_test_offers=True,
        ),
        client,
    )
    hidden = build_registry(
        Settings(_env_file=None, flights_provider="duffel", duffel_access_token="duffel_test_x"),
        client,
    )
    assert shown.travel._blocked is False and hidden.travel._blocked is True
