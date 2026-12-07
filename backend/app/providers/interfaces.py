"""Domain-facing provider interfaces (FR-P2-TOOL-01/02).

All methods are read-only (FR-P2-SAFE-01): there is deliberately no way to book,
purchase, reserve, cancel, pay or contact anyone through these interfaces.
Implementations return ``ToolResult`` and may raise ``ProviderUnavailableError``;
``call_provider`` converts everything else into error results.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from backend.app.providers.models import (
    AvailabilityObservation,
    PlaceStatus,
    RailSummary,
    RouteInfo,
    TransitOption,
    WeatherForecast,
)
from backend.app.tools import ToolResult


class MapsProvider(Protocol):
    name: str

    async def get_route(self, origin: str, destination: str) -> ToolResult[RouteInfo]: ...


class TravelSearchProvider(Protocol):
    name: str

    async def search_flights(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]: ...

    async def search_trains(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]: ...

    async def search_buses(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]: ...


class RailGuidanceProvider(Protocol):
    """Typical rail service from a published timetable; not a live search."""

    name: str

    async def get_rail_summary(
        self, origin: str, destination: str, on_date: date
    ) -> ToolResult[RailSummary]: ...


class WeatherProvider(Protocol):
    name: str

    async def get_forecast(
        self, location: str, start: date, end: date
    ) -> ToolResult[WeatherForecast]: ...


class AccommodationProvider(Protocol):
    name: str

    async def search_availability(
        self, property_name: str, town: str, check_in: date, check_out: date
    ) -> ToolResult[AvailabilityObservation]: ...


class PlacesProvider(Protocol):
    name: str

    async def get_place_status(self, name: str, town: str) -> ToolResult[PlaceStatus]: ...
