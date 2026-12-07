import io
import zipfile
from datetime import UTC, date, datetime, timedelta

import httpx

from backend.app.core.config import Settings
from backend.app.domain.live import LiveInfoService
from backend.app.domain.orchestrator import Intent
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry
from backend.app.providers.adapters.gtfs_rail import GtfsFeedStore, GtfsRailProvider
from backend.app.providers.registry import build_registry
from backend.app.tools import ToolStatus, call_provider

URL = "https://example.test/gtfs.zip"
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


def _csv(header: str, *rows: str) -> str:
    # Renfe pads cells with spaces; the parser must cope.
    return "\n".join([header + "      ", *[r + "      " for r in rows]]) + "\n"


def feed_zip() -> bytes:
    files = {
        "stops.txt": _csv(
            "stop_id,stop_name",
            "1,Madrid-Atocha Cercanías",
            "2,Figueres",
            "3,Girona",
            "4,Reus",
        ),
        "trips.txt": _csv(
            "route_id,service_id,trip_id",
            "R,S1,T1",
            "R,S1,T2",
            "R,S1,T3",
            "R,S1,T4",
            "R,S2,T5",
            "R,S3,T6",
        ),
        "calendar.txt": _csv(
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
            "start_date,end_date",
            "S1,1,1,1,1,1,1,1,20261101,20270131",
            "S2,0,0,0,0,0,0,0,20261101,20270131",  # runs only on added dates
            "S3,1,1,1,1,1,1,1,20261101,20270131",  # keeps the feed continuous
        ),
        "calendar_dates.txt": _csv(
            "service_id,date,exception_type", "S1,20261110,2", "S2,20261224,1"
        ),
        "stop_times.txt": _csv(
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence",
            "T1,8:00:00,8:00:00,1,01",
            "T1,11:30:00,11:30:00,2,02",
            "T2,17:00:00,17:00:00,1,01",
            "T2,20:40:00,20:40:00,2,02",
            "T3,9:00:00,9:00:00,3,01",
            "T3,10:30:00,10:30:00,2,02",
            # a trip that runs the other way must not count as Madrid -> Figueres
            "T4,9:00:00,9:00:00,2,01",
            "T4,12:30:00,12:30:00,1,02",
            "T5,22:00:00,22:00:00,1,01",
            "T5,25:30:00,25:30:00,2,02",  # GTFS times may pass midnight
            "T6,7:00:00,7:00:00,4,01",
            "T6,9:00:00,9:00:00,3,02",
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def provider(handler=None) -> tuple[GtfsRailProvider, list[httpx.Request], GtfsFeedStore]:
    seen: list[httpx.Request] = []

    def default(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=feed_zip(), headers={"etag": '"v1"'})

    def tracking(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(tracking if handler else default))
    store = GtfsFeedStore(client, URL, timedelta(hours=24), clock=lambda: NOW)
    return GtfsRailProvider(store), seen, store


async def summary(p: GtfsRailProvider, origin: str, destination: str, day: date):
    return await call_provider(p.name, lambda: p.get_rail_summary(origin, destination, day))


async def test_typical_service_for_a_covered_date() -> None:
    p, _, _ = provider()
    result = await summary(p, "Madrid", "Figueres", date(2026, 12, 1))
    assert result.ok and result.source == "renfe-gtfs" and result.fetched_at == NOW
    s = result.normalized_result
    assert s.origin_station == "Madrid-Atocha Cercanías" and s.destination_station == "Figueres"
    assert s.direct_trips_per_day == 2  # the Figueres -> Madrid trip is not counted
    assert (s.duration_min_minutes, s.duration_max_minutes) == (210, 220)
    assert s.time_bands == ["morning", "afternoon"]
    assert s.covers_requested_date and s.sample_days == 1
    assert s.basis_from == s.basis_to == date(2026, 12, 1)
    assert s.trips_per_day_min == s.trips_per_day_max == 2
    assert s.feed_valid_until == date(2027, 1, 31)


async def test_date_beyond_the_feed_uses_the_weekday_pattern_of_the_published_period() -> None:
    p, _, _ = provider()
    wedding = date(2028, 6, 9)  # a Friday
    s = (await summary(p, "Madrid", "Figueres", wedding)).normalized_result
    assert not s.covers_requested_date and s.weekday == 4
    assert s.sample_days == 12  # capped at the most recent published Fridays
    assert date(2026, 11, 8) <= s.basis_from <= s.basis_to <= s.feed_valid_until
    assert s.direct_trips_per_day == 2  # median ignores one-off extra service
    assert (s.duration_min_minutes, s.duration_max_minutes) == (210, 220)
    assert s.time_bands == ["morning", "afternoon"]


async def test_weekdays_are_sampled_separately_from_other_days() -> None:
    p, _, _ = provider()
    # Dec 24 2026 is a Thursday with an extra evening train; Fridays never have it.
    thursday = (await summary(p, "Madrid", "Figueres", date(2028, 6, 8))).normalized_result
    friday = (await summary(p, "Madrid", "Figueres", date(2028, 6, 9))).normalized_result
    assert thursday.weekday == 3 and thursday.trips_per_day_max == 3
    assert "evening" in thursday.time_bands
    assert friday.trips_per_day_max == 2 and "evening" not in friday.time_bands


async def test_calendar_exceptions_add_and_remove_service() -> None:
    p, _, _ = provider()
    added = (await summary(p, "Madrid", "Figueres", date(2026, 12, 24))).normalized_result
    assert added.direct_trips_per_day == 3 and added.time_bands[-1] == "evening"
    assert added.duration_max_minutes == 220  # T5 runs 22:00 -> 25:30 (3h30); T2 is 3h40
    removed = (await summary(p, "Madrid", "Figueres", date(2026, 11, 10))).normalized_result
    assert removed.direct_trips_per_day == 0


async def test_station_without_a_direct_train_reports_zero_not_a_guess() -> None:
    p, _, _ = provider()
    s = (await summary(p, "Reus", "Figueres", date(2026, 12, 1))).normalized_result
    assert s.direct_trips_per_day == 0 and s.duration_min_minutes is None


async def test_unknown_origin_is_empty() -> None:
    p, _, _ = provider()
    result = await summary(p, "Valencia", "Figueres", date(2026, 12, 1))
    assert result.status == ToolStatus.EMPTY and result.normalized_result is None


async def test_feed_is_cached_then_refreshed_with_etag() -> None:
    clock = [NOW]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=feed_zip(), headers={"etag": '"v1"'})

    p, seen, store = provider(handler)
    store._clock = lambda: clock[0]
    await summary(p, "Madrid", "Figueres", date(2026, 12, 1))
    await summary(p, "Madrid", "Figueres", date(2026, 12, 2))
    assert len(seen) == 1  # second call served from the stored feed
    clock[0] = NOW + timedelta(hours=25)
    await summary(p, "Madrid", "Figueres", date(2026, 12, 1))
    assert len(seen) == 2 and seen[1].headers["if-none-match"] == '"v1"'


async def test_failed_refresh_keeps_serving_the_last_good_feed() -> None:
    clock = [NOW]
    state = {"fail": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["fail"]:
            return httpx.Response(500)
        return httpx.Response(200, content=feed_zip())

    p, _, store = provider(handler)
    store._clock = lambda: clock[0]
    assert (await summary(p, "Madrid", "Figueres", date(2026, 12, 1))).ok
    state["fail"] = True
    clock[0] = NOW + timedelta(hours=30)
    assert (await summary(p, "Madrid", "Figueres", date(2026, 12, 1))).ok


async def test_no_feed_at_all_is_an_error_result() -> None:
    p, _, _ = provider(lambda r: httpx.Response(500))
    result = await summary(p, "Madrid", "Figueres", date(2026, 12, 1))
    assert result.status == ToolStatus.ERROR and result.normalized_result is None


def test_registry_wiring() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert build_registry(Settings(_env_file=None), client).rail.name == "unconfigured"
    on = build_registry(Settings(_env_file=None, rail_provider="renfe_gtfs"), client)
    assert on.rail.name == "renfe-gtfs"


def _live(p: GtfsRailProvider) -> LiveInfoService:
    return LiveInfoService(ProviderRegistry(rail=p))


async def test_travel_answer_describes_typical_service_and_defers_to_renfe() -> None:
    p, _, _ = provider()
    guest = Guest(telegram_user_id="1", origin="Madrid", arrival_date=date(2028, 6, 9))
    section = await _live(p).rail_section(guest, "en")
    assert section is not None
    assert "3h 30min–3h 40min" in section.text
    assert "morning and afternoon" in section.text
    assert "on Fridays there are usually about 2 direct train(s)" in section.text
    assert "aren't published yet" in section.text and "Fridays behave" in section.text
    assert "renfe.com" in section.text and "renfe-gtfs" in section.text
    assert "08:00" not in section.text  # no specific departures


async def test_spanish_answer_and_silence_without_a_match() -> None:
    p, _, _ = provider()
    guest = Guest(telegram_user_id="1", origin="Madrid", arrival_date=date(2026, 12, 1))
    section = await _live(p).rail_section(guest, "es")
    assert section is not None and "servicio habitual" in section.text
    assert "mañana y tarde" in section.text
    assert "Aún no hay horarios" not in section.text and "suele haber" not in section.text
    nowhere = Guest(telegram_user_id="2", origin="Valencia", arrival_date=date(2026, 12, 1))
    assert await _live(p).rail_section(nowhere, "es") is None


async def test_spanish_weekday_plurals_read_correctly() -> None:
    p, _, _ = provider()
    friday = Guest(telegram_user_id="1", origin="Madrid", arrival_date=date(2028, 6, 9))
    saturday = Guest(telegram_user_id="1", origin="Madrid", arrival_date=date(2028, 6, 10))
    assert "los viernes suele haber" in (await _live(p).rail_section(friday, "es")).text
    assert "los sábados suele haber" in (await _live(p).rail_section(saturday, "es")).text


async def test_enrich_includes_rail_for_travel_intent() -> None:
    p, _, _ = provider()
    guest = Guest(telegram_user_id="1", origin="Madrid", arrival_date=date(2026, 12, 1))
    section = await _live(p).enrich([Intent.TRAVEL], guest, "en")
    assert section is not None and "renfe-gtfs" in section.sources


async def test_the_day_the_guest_leaves_their_city_is_the_day_searched() -> None:
    p, seen, _ = provider()
    guest = Guest(
        telegram_user_id="1",
        origin="Madrid",
        travel_date=date(2026, 12, 1),
        arrival_date=date(2028, 6, 9),
    )
    section = await _live(p).rail_section(guest, "en")
    assert section is not None and "about 2 direct train(s) a day" in section.text
    assert "aren't published yet" not in section.text  # 2026-12-01 is inside the feed
