"""In-memory provider fakes. Phase 2 tests never touch a real provider (NFR-P2-02)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from backend.app.providers.models import (
    AvailabilityObservation,
    AvailabilityStatus,
    DailyForecast,
    PlaceStatus,
    RouteInfo,
    TransitOption,
    TransportMode,
    WeatherForecast,
)
from backend.app.tools import ToolResult
from backend.app.tools.base import ProviderUnavailableError


class FakeMaps:
    name = "fake-maps"

    def __init__(
        self, minutes_by_origin: dict[str, int] | None = None, *, delay: float = 0
    ) -> None:
        self.minutes = minutes_by_origin or {"Barcelona": 270, "Girona": 120}
        self.delay = delay
        self.calls: list[tuple[str, str]] = []

    async def get_route(self, origin: str, destination: str) -> ToolResult[RouteInfo]:
        self.calls.append((origin, destination))
        if self.delay:
            await asyncio.sleep(self.delay)
        if origin not in self.minutes:
            return ToolResult.empty(self.name)
        return ToolResult.success(
            self.name,
            RouteInfo(
                origin=origin,
                destination=destination,
                distance_km=float(self.minutes[origin]),
                duration_minutes=self.minutes[origin],
            ),
        )


class FakeTravel:
    name = "fake-travel"

    def __init__(
        self,
        flights: list[TransitOption] | None = None,
        trains: list[TransitOption] | None = None,
        buses: list[TransitOption] | None = None,
        *,
        fail: bool = False,
    ) -> None:
        self.flights, self.trains, self.buses, self.fail = flights, trains, buses, fail

    def _result(self, options: list[TransitOption] | None) -> ToolResult[list[TransitOption]]:
        if self.fail:
            raise RuntimeError("vendor exploded")
        if not options:
            return ToolResult.empty(self.name)
        return ToolResult.success(self.name, options)

    async def search_flights(self, origin: str, destination: str, depart_on: date):
        return self._result([f for f in (self.flights or []) if f.destination == destination])

    async def search_trains(self, origin: str, destination: str, depart_on: date):
        return self._result(self.trains)

    async def search_buses(self, origin: str, destination: str, depart_on: date):
        return self._result(self.buses)


class FakeWeather:
    name = "fake-weather"

    def __init__(self, days: list[DailyForecast] | None = None) -> None:
        self.days = days

    async def get_forecast(self, location: str, start: date, end: date):
        if not self.days:
            return ToolResult.empty(self.name)
        return ToolResult.success(self.name, WeatherForecast(location=location, days=self.days))


class FakeAccommodation:
    name = "fake-hotels"

    def __init__(self, available: dict[str, bool] | None = None) -> None:
        self.available = available or {}

    async def search_availability(self, property_name, town, check_in, check_out):
        if property_name not in self.available:
            raise ProviderUnavailableError("property not supported")
        status = (
            AvailabilityStatus.AVAILABLE
            if self.available[property_name]
            else AvailabilityStatus.UNAVAILABLE
        )
        return ToolResult.success(
            self.name,
            AvailabilityObservation(
                property_name=property_name, check_in=check_in, check_out=check_out, status=status
            ),
        )


class FakePlaces:
    name = "fake-places"

    async def get_place_status(self, name: str, town: str):
        return ToolResult.success(self.name, PlaceStatus(name=name, open_now=True))


def flight(destination: str, minutes: int = 60, price: str | None = "80") -> TransitOption:
    dep = datetime(2028, 6, 9, 8, 0, tzinfo=UTC)
    return TransitOption(
        mode=TransportMode.FLIGHT,
        origin="Valencia",
        destination=destination,
        departure=dep,
        arrival=dep + timedelta(minutes=minutes),
        transfers=0,
        price=Decimal(price) if price else None,
        currency="EUR" if price else None,
    )


def bus(minutes: int = 600) -> TransitOption:
    dep = datetime(2028, 6, 9, 6, 0, tzinfo=UTC)
    return TransitOption(
        mode=TransportMode.BUS,
        origin="Valencia",
        destination="Figueres",
        departure=dep,
        arrival=dep + timedelta(minutes=minutes),
        transfers=1,
    )
