import json
from datetime import date

import httpx

from backend.app.providers.adapters.open_meteo import OpenMeteoWeatherProvider
from backend.app.providers.adapters.osrm import OsrmMapsProvider
from backend.app.tools import ToolStatus, call_provider


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _geocode(request: httpx.Request) -> httpx.Response:
    name = request.url.params["name"]
    coords = {"Madrid": (40.4, -3.7), "Figueres": (42.27, 2.96)}
    if name not in coords:
        return httpx.Response(200, json={})
    lat, lon = coords[name]
    return httpx.Response(200, json={"results": [{"latitude": lat, "longitude": lon}]})


async def test_osrm_returns_normalized_distance_and_duration() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(
            200, json={"code": "Ok", "routes": [{"distance": 420_400, "duration": 16_200}]}
        )

    provider = OsrmMapsProvider(_client(handler))
    result = await call_provider(provider.name, lambda: provider.get_route("Madrid", "Figueres"))
    assert result.ok and result.source == "osrm"
    assert result.normalized_result.distance_km == 420.4
    assert result.normalized_result.duration_minutes == 270
    assert result.raw_reference and "router.project-osrm.org" in result.raw_reference


async def test_osrm_unknown_place_is_error_not_data() -> None:
    provider = OsrmMapsProvider(_client(_geocode))
    result = await call_provider(provider.name, lambda: provider.get_route("Nowhere", "Madrid"))
    assert result.status == ToolStatus.ERROR and result.normalized_result is None


async def test_osrm_http_failure_is_contained() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(503)

    provider = OsrmMapsProvider(_client(handler))
    result = await call_provider(provider.name, lambda: provider.get_route("Madrid", "Madrid"))
    assert result.status == ToolStatus.ERROR


def _forecast_payload() -> dict:
    return {
        "daily": {
            "time": ["2026-11-02", "2026-11-03"],
            "temperature_2m_max": [24.0, 30.5],
            "temperature_2m_min": [12.0, 14.0],
            "precipitation_probability_max": [10, 70],
            "weather_code": [0, 63],
        }
    }


async def test_open_meteo_normalizes_forecast() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(200, content=json.dumps(_forecast_payload()))

    provider = OpenMeteoWeatherProvider(_client(handler))
    result = await call_provider(
        provider.name,
        lambda: provider.get_forecast("Madrid", date(2026, 11, 2), date(2026, 11, 3)),
    )
    assert result.ok and result.source == "open-meteo"
    days = result.normalized_result.days
    assert [d.temp_max_c for d in days] == [24.0, 30.5]
    assert days[1].precipitation_probability_pct == 70 and days[1].summary == "rain"


async def test_open_meteo_beyond_horizon_is_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(400, json={"error": True})

    provider = OpenMeteoWeatherProvider(_client(handler))
    result = await call_provider(
        provider.name,
        lambda: provider.get_forecast("Madrid", date(2028, 6, 9), date(2028, 6, 10)),
    )
    assert result.status == ToolStatus.EMPTY and result.normalized_result is None


async def test_osrm_rejects_a_route_whose_points_are_nowhere_near_a_road() -> None:
    """A country centroid in another continent snaps to a faraway road: not a drivable route."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [{"distance": 376_700, "duration": 16_860}],
                "waypoints": [{"distance": 5_800_000}, {"distance": 12}],
            },
        )

    provider = OsrmMapsProvider(_client(handler))
    result = await call_provider(provider.name, lambda: provider.get_route("Madrid", "Figueres"))
    assert result.status == ToolStatus.ERROR and result.error.kind.value == "unsupported"
    assert result.normalized_result is None


async def test_osrm_accepts_points_that_are_close_to_a_road() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return _geocode(request)
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [{"distance": 420_400, "duration": 16_200}],
                "waypoints": [{"distance": 35}, {"distance": 12}],
            },
        )

    provider = OsrmMapsProvider(_client(handler))
    result = await call_provider(provider.name, lambda: provider.get_route("Madrid", "Figueres"))
    assert result.ok and result.normalized_result.distance_km == 420.4
