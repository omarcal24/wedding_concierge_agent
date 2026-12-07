"""Default providers for capabilities with no configured source.

They fail closed with NOT_CONFIGURED so workflows fall back to curated data
instead of inventing results (FR-P2-FLIGHT-03, FR-P2-ACC-03).
"""

from __future__ import annotations

from datetime import date

from backend.app.providers.models import (
    AvailabilityObservation,
    PlaceStatus,
    RailSummary,
    RouteInfo,
    TransitOption,
    WeatherForecast,
)
from backend.app.tools import ToolResult
from backend.app.tools.base import ProviderUnavailableError

NAME = "unconfigured"


def _unavailable(capability: str) -> ProviderUnavailableError:
    return ProviderUnavailableError(f"no {capability} provider configured")


class UnconfiguredMaps:
    name = NAME

    async def get_route(self, origin: str, destination: str) -> ToolResult[RouteInfo]:
        raise _unavailable("maps")


class UnconfiguredTravelSearch:
    name = NAME

    async def search_flights(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise _unavailable("flight")

    async def search_trains(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise _unavailable("rail")

    async def search_buses(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise _unavailable("bus")


class UnconfiguredRail:
    name = NAME

    async def get_rail_summary(
        self, origin: str, destination: str, on_date: date
    ) -> ToolResult[RailSummary]:
        raise _unavailable("rail")


class UnconfiguredWeather:
    name = NAME

    async def get_forecast(
        self, location: str, start: date, end: date
    ) -> ToolResult[WeatherForecast]:
        raise _unavailable("weather")


class UnconfiguredAccommodation:
    name = NAME

    async def search_availability(
        self, property_name: str, town: str, check_in: date, check_out: date
    ) -> ToolResult[AvailabilityObservation]:
        raise _unavailable("accommodation availability")


class UnconfiguredPlaces:
    name = NAME

    async def get_place_status(self, name: str, town: str) -> ToolResult[PlaceStatus]:
        raise _unavailable("places")
