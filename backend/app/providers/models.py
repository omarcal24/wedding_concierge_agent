"""Vendor-neutral normalized models for live external facts (NFR-P2-03).

Adapters translate vendor payloads into these types; planning and domain logic
never sees vendor formats. Every instance is wrapped in a ``ToolResult`` so source
and retrieval time travel with the value.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class RouteInfo(_Frozen):
    origin: str
    destination: str
    distance_km: float
    duration_minutes: int


class TransportMode(StrEnum):
    FLIGHT = "flight"
    TRAIN = "train"
    BUS = "bus"


class Layover(_Frozen):
    """A stop between two flights of one ticket."""

    place: str
    minutes: int


class TransitOption(_Frozen):
    """A scheduled flight, train or intercity bus as reported by the provider."""

    mode: TransportMode
    origin: str
    destination: str
    departure: datetime
    arrival: datetime
    operator: str | None = None
    transfers: int | None = None
    price: Decimal | None = None
    currency: str | None = None
    # Local airport times differ by the time-zone gap, so a provider that knows the real
    # door-to-door time (layovers included) supplies it here.
    total_minutes: int | None = None
    layovers: list[Layover] = []

    @property
    def duration_minutes(self) -> int:
        if self.total_minutes is not None:
            return self.total_minutes
        return int((self.arrival - self.departure).total_seconds() // 60)


class DailyForecast(_Frozen):
    day: date
    temp_min_c: float
    temp_max_c: float
    precipitation_probability_pct: int | None = None
    summary: str | None = None


class WeatherForecast(_Frozen):
    location: str
    days: list[DailyForecast]


class AvailabilityStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class AvailabilityObservation(_Frozen):
    """Live room availability for one property. Never a booking (FR-P2-ACC-04)."""

    property_name: str
    check_in: date
    check_out: date
    status: AvailabilityStatus
    price_from: Decimal | None = None
    currency: str | None = None


class PlaceStatus(_Frozen):
    name: str
    open_now: bool | None = None
    opening_hours: list[str] = []
    business_status: str | None = None


class RailSummary(_Frozen):
    """Indicative rail service between two places, derived from a published timetable.

    Describes typical service (frequency, duration range, time of day), never
    specific departures, so guests are sent to the operator to check real trips.
    When the requested date is not published yet, the pattern is the behaviour of
    that day of the week across the published period (``sample_days`` days between
    ``basis_from`` and ``basis_to``).
    """

    origin_station: str
    destination_station: str
    weekday: int
    direct_trips_per_day: int
    trips_per_day_min: int
    trips_per_day_max: int
    duration_min_minutes: int | None = None
    duration_max_minutes: int | None = None
    time_bands: list[str] = []
    basis_from: date
    basis_to: date
    sample_days: int
    covers_requested_date: bool
    feed_valid_until: date
