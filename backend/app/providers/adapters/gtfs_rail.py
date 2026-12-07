from __future__ import annotations

import asyncio
import csv
import io
import logging
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import httpx

from backend.app.domain.text import normalize_text
from backend.app.providers.models import RailSummary
from backend.app.tools import Confidence, ToolResult
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

logger = logging.getLogger(__name__)

RENFE_GTFS_URL = "https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip"
COVERAGE_SCAN_DAYS = 800
MIN_STATION_QUERY_LENGTH = 3

# Renfe pads values with spaces, so every cell is stripped when read.


def _rows(archive: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    with archive.open(name) as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
        for row in reader:
            yield {(k or "").strip(): (v or "").strip() for k, v in row.items()}


def _minutes(value: str) -> int | None:
    """GTFS times may pass 24:00 for trips that run past midnight."""
    try:
        hours, minutes, *_ = value.split(":")
        return int(hours) * 60 + int(minutes)
    except ValueError:
        return None


def _day(value: str) -> date:
    return date(int(value[:4]), int(value[4:6]), int(value[6:8]))


@dataclass(slots=True)
class GtfsFeed:
    stops: dict[str, str]
    trip_service: dict[str, str]
    trip_stops: dict[str, list[tuple[int, str, int | None, int | None]]]
    trips_by_stop: dict[str, set[str]]
    calendar: dict[str, tuple[frozenset[int], date, date]]
    exceptions: dict[str, dict[date, int]]
    fetched_at: datetime
    etag: str | None = None
    valid_until: date | None = field(default=None)
    used_services: frozenset[str] = frozenset()

    def active_services(self, day: date) -> set[str]:
        active = {
            service
            for service, (weekdays, start, end) in self.calendar.items()
            if start <= day <= end and day.weekday() in weekdays
        }
        for service, days in self.exceptions.items():
            kind = days.get(day)
            if kind == 1:
                active.add(service)
            elif kind == 2:
                active.discard(service)
        return active

    def has_service(self, day: date) -> bool:
        return not self.active_services(day).isdisjoint(self.used_services)

    def compute_valid_until(self, since: date) -> date | None:
        """Last day of the unbroken run of service days starting at ``since``."""
        last: date | None = None
        day = since
        for _ in range(COVERAGE_SCAN_DAYS):
            if not self.has_service(day):
                break
            last = day
            day += timedelta(days=1)
        return last

    def stations_matching(self, query: str) -> dict[str, str]:
        wanted = normalize_text(query)
        if len(wanted) < MIN_STATION_QUERY_LENGTH:
            return {}
        return {
            stop_id: name for stop_id, name in self.stops.items() if wanted in normalize_text(name)
        }


def parse_feed(data: bytes, fetched_at: datetime, etag: str | None, today: date) -> GtfsFeed:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        stops = {r["stop_id"]: r["stop_name"] for r in _rows(archive, "stops.txt")}
        trip_service = {r["trip_id"]: r["service_id"] for r in _rows(archive, "trips.txt")}
        calendar: dict[str, tuple[frozenset[int], date, date]] = {}
        names = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        for r in _rows(archive, "calendar.txt"):
            weekdays = frozenset(i for i, n in enumerate(names) if r.get(n) == "1")
            calendar[r["service_id"]] = (weekdays, _day(r["start_date"]), _day(r["end_date"]))
        exceptions: dict[str, dict[date, int]] = defaultdict(dict)
        if "calendar_dates.txt" in archive.namelist():
            for r in _rows(archive, "calendar_dates.txt"):
                exceptions[r["service_id"]][_day(r["date"])] = int(r["exception_type"])
        trip_stops: dict[str, list[tuple[int, str, int | None, int | None]]] = defaultdict(list)
        trips_by_stop: dict[str, set[str]] = defaultdict(set)
        for r in _rows(archive, "stop_times.txt"):
            trip_stops[r["trip_id"]].append(
                (
                    int(r["stop_sequence"]),
                    r["stop_id"],
                    _minutes(r["arrival_time"]),
                    _minutes(r["departure_time"]),
                )
            )
            trips_by_stop[r["stop_id"]].add(r["trip_id"])
    for sequence in trip_stops.values():
        sequence.sort()
    feed = GtfsFeed(
        stops=stops,
        trip_service=trip_service,
        trip_stops=dict(trip_stops),
        trips_by_stop=dict(trips_by_stop),
        calendar=calendar,
        exceptions=dict(exceptions),
        fetched_at=fetched_at,
        etag=etag,
        used_services=frozenset(trip_service.values()),
    )
    feed.valid_until = feed.compute_valid_until(today)
    return feed


class GtfsFeedStore:
    """Keeps one parsed feed per process and refreshes it on a schedule.

    The registry is rebuilt per request, so the store is shared. Refreshes send the
    stored ETag, and a failed refresh keeps serving the previous feed.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        refresh_after: timedelta,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client
        self.url = url
        self._refresh_after = refresh_after
        self._clock = clock or (lambda: datetime.now(UTC))
        self._feed: GtfsFeed | None = None
        self._checked_at: datetime | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> GtfsFeed:
        async with self._lock:
            now = self._clock()
            if (
                self._feed is not None
                and self._checked_at is not None
                and now - self._checked_at < self._refresh_after
            ):
                return self._feed
            try:
                await self._refresh(now)
            except Exception as exc:  # noqa: BLE001 - keep serving the last good feed
                if self._feed is None:
                    raise ProviderUnavailableError(
                        f"rail timetable unavailable ({type(exc).__name__})",
                        ToolErrorKind.PROVIDER_ERROR,
                    ) from exc
                logger.warning("gtfs_refresh_failed", extra={"error": type(exc).__name__})
                self._checked_at = now
            assert self._feed is not None
            return self._feed

    async def _refresh(self, now: datetime) -> None:
        headers = {"If-None-Match": self._feed.etag} if self._feed and self._feed.etag else {}
        response = await self._client.get(self.url, headers=headers, follow_redirects=True)
        if response.status_code == 304 and self._feed is not None:
            self._checked_at = now
            return
        response.raise_for_status()
        feed = await asyncio.to_thread(
            parse_feed, response.content, now, response.headers.get("etag"), now.date()
        )
        self._feed = feed
        self._checked_at = now


_shared_stores: dict[str, GtfsFeedStore] = {}


def shared_store(client: httpx.AsyncClient, url: str, refresh_hours: float) -> GtfsFeedStore:
    store = _shared_stores.get(url)
    if store is None:
        store = GtfsFeedStore(client, url, timedelta(hours=refresh_hours))
        _shared_stores[url] = store
    return store


def _band(minute_of_day: int) -> str:
    hour = (minute_of_day // 60) % 24
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    return "evening"


@dataclass(frozen=True, slots=True)
class _Trip:
    departure: int
    duration: int
    from_station: str
    to_station: str


MAX_SAMPLE_DAYS = 12


class GtfsRailProvider:
    """Typical rail service between two places from a published GTFS timetable.

    Only direct trips are described. For a date the feed covers, the summary is that
    day. For a later date it describes how that day of the week behaves across the
    published period (``covers_requested_date`` is False), so a Friday is judged by
    the published Fridays and a Sunday by the published Sundays.
    """

    name = "renfe-gtfs"

    def __init__(self, store: GtfsFeedStore) -> None:
        self._store = store

    async def get_rail_summary(
        self, origin: str, destination: str, on_date: date
    ) -> ToolResult[RailSummary]:
        feed = await self._store.get()
        if feed.valid_until is None:
            raise ProviderUnavailableError("rail timetable has no current service")
        origins = feed.stations_matching(origin)
        destinations = feed.stations_matching(destination)
        if not origins or not destinations:
            return ToolResult.empty(self.name, raw_reference=self._store.url)

        covers = self._covers(feed, on_date)
        days = [on_date] if covers else self._sample_days(feed, on_date)
        per_day = [self._trips_on(feed, day, set(origins), set(destinations)) for day in days]
        counts = sorted(len(trips) for trips in per_day)
        trips = [t for day_trips in per_day for t in day_trips]

        summary = RailSummary(
            origin_station=trips[0].from_station if trips else next(iter(origins.values())),
            destination_station=trips[0].to_station if trips else next(iter(destinations.values())),
            weekday=on_date.weekday(),
            direct_trips_per_day=counts[len(counts) // 2],  # median: robust to holiday days
            trips_per_day_min=counts[0],
            trips_per_day_max=counts[-1],
            duration_min_minutes=min(t.duration for t in trips) if trips else None,
            duration_max_minutes=max(t.duration for t in trips) if trips else None,
            time_bands=sorted({_band(t.departure) for t in trips}, key=_BAND_ORDER.index),
            basis_from=days[0],
            basis_to=days[-1],
            sample_days=len(days),
            covers_requested_date=covers,
            feed_valid_until=feed.valid_until,
        )
        return ToolResult.success(
            self.name,
            summary,
            confidence=Confidence.MEDIUM if covers else Confidence.LOW,
            raw_reference=self._store.url,
            fetched_at=feed.fetched_at,
        )

    @staticmethod
    def _covers(feed: GtfsFeed, day: date) -> bool:
        return feed.valid_until is not None and day <= feed.valid_until and feed.has_service(day)

    @staticmethod
    def _sample_days(feed: GtfsFeed, day: date) -> list[date]:
        """Up to the last ``MAX_SAMPLE_DAYS`` published days with the same weekday."""
        assert feed.valid_until is not None
        since = feed.fetched_at.date()
        sample: list[date] = []
        candidate = feed.valid_until
        while candidate >= since and len(sample) < MAX_SAMPLE_DAYS:
            if candidate.weekday() == day.weekday() and feed.has_service(candidate):
                sample.append(candidate)
            candidate -= timedelta(days=1)
        return sorted(sample) or [feed.valid_until]

    def _trips_on(
        self, feed: GtfsFeed, day: date, origins: set[str], destinations: set[str]
    ) -> list[_Trip]:
        services = feed.active_services(day)
        candidates = {t for stop in origins for t in feed.trips_by_stop.get(stop, ())}
        candidates &= {t for stop in destinations for t in feed.trips_by_stop.get(stop, ())}
        trips: list[_Trip] = []
        for trip_id in candidates:
            if feed.trip_service.get(trip_id) not in services:
                continue
            if leg := self._leg(feed, trip_id, origins, destinations):
                departure, arrival, from_stop, to_stop = leg
                trips.append(
                    _Trip(
                        departure, arrival - departure, feed.stops[from_stop], feed.stops[to_stop]
                    )
                )
        return trips

    @staticmethod
    def _leg(
        feed: GtfsFeed, trip_id: str, origins: set[str], destinations: set[str]
    ) -> tuple[int, int, str, str] | None:
        departure: tuple[int, str] | None = None
        for _, stop_id, arrival, leaves in feed.trip_stops.get(trip_id, ()):
            if departure is None:
                if stop_id in origins and leaves is not None:
                    departure = (leaves, stop_id)
            elif stop_id in destinations and arrival is not None and arrival >= departure[0]:
                return departure[0], arrival, departure[1], stop_id
        return None


_BAND_ORDER = ["morning", "afternoon", "evening"]
