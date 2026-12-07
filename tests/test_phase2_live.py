import inspect
from datetime import UTC, date, datetime, timedelta

from backend.app.domain.live import LiveInfoService
from backend.app.domain.orchestrator import Intent
from backend.app.domain.planning import Alternative, rank, tradeoffs
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry, interfaces
from backend.app.providers.models import DailyForecast
from backend.app.tools import ToolErrorKind
from backend.app.tools.base import ProviderUnavailableError
from tests.phase2_fakes import (
    FakeAccommodation,
    FakeMaps,
    FakePlaces,
    FakeTravel,
    FakeWeather,
    bus,
    flight,
)


def guest(**kw) -> Guest:
    base = dict(telegram_user_id="1", origin="Valencia")
    base.update(kw)
    return Guest(**base)


def service(**providers) -> LiveInfoService:
    maps = providers.pop("maps", FakeMaps({"Valencia": 480, "Barcelona": 270, "Girona": 120}))
    return LiveInfoService(ProviderRegistry(maps=maps, **providers))


# AC-P2-MAPS-01
async def test_driving_route_uses_external_distance_and_duration() -> None:
    section = await service().travel_section(guest(), "en")
    assert section is not None
    assert "Driving Valencia → Figueres (480 km): ~8h" in section.text
    assert "fake-maps" in section.text and "UTC" in section.text


# AC-P2-TRAVEL-01 + AC-P2-FLIGHT-01
async def test_travel_compares_alternatives_with_tradeoffs_and_provenance() -> None:
    travel = FakeTravel(
        flights=[flight("Girona", 70), flight("Barcelona", 60, "50")], buses=[bus()]
    )
    svc = service(travel=travel)
    section = await svc.travel_section(guest(arrival_date=date(2028, 6, 9), has_car=False), "en")
    assert section is not None
    assert "Flight Valencia → Barcelona + rental car to Figueres" in section.text
    assert "Bus Valencia → Figueres" in section.text
    assert "Fastest:" in section.text
    assert "renting one" in section.text  # no car, car-based options flagged
    assert set(section.sources) >= {"fake-maps", "fake-travel"}
    assert "guarantee" not in section.text.lower()


async def test_guest_without_car_ranks_car_free_options_first() -> None:
    now = datetime.now(UTC)
    alts = [
        Alternative("drive", 100, True, ("m",), now),
        Alternative("bus", 300, False, ("t",), now),
    ]
    assert rank(alts, has_car=False)[0].label == "bus"
    assert rank(alts, has_car=True)[0].label == "drive"
    assert len(tradeoffs(rank(alts, False), False, "en")) >= 2
    assert tradeoffs(alts[:1], True, "en") == []


# AC-P2-FLIGHT-02
async def test_empty_flight_results_invent_nothing() -> None:
    svc = service(travel=FakeTravel())
    section = await svc.travel_section(guest(arrival_date=date(2028, 6, 9)), "en")
    assert section is not None
    assert "Flight" not in section.text and "EUR" not in section.text


# AC-P2-PROVIDER-01
async def test_timeout_falls_back_without_fabrication() -> None:
    svc = LiveInfoService(ProviderRegistry(maps=FakeMaps(delay=1)), timeout=0.01)
    section = await svc.travel_section(guest(), "en")
    assert section is not None
    assert "couldn't retrieve live data" in section.text
    assert "km" not in section.text and section.sources == ()


async def test_vendor_exception_falls_back() -> None:
    svc = service(travel=FakeTravel(fail=True), maps=FakeMaps({}))
    section = await svc.travel_section(guest(arrival_date=date(2028, 6, 9)), "es")
    assert section is not None and "No he podido consultar" in section.text


async def test_unconfigured_providers_add_nothing() -> None:
    svc = LiveInfoService(ProviderRegistry())
    assert (
        await svc.enrich([Intent.TRAVEL, Intent.EXPLORE, Intent.ACCOMMODATION], guest(), "es")
        is None
    )


async def test_no_origin_means_no_live_travel() -> None:
    assert await service().travel_section(guest(origin=None), "es") is None


# AC-P2-SOURCE-01 / freshness
async def test_cache_hits_are_identifiable() -> None:
    maps = FakeMaps({"Valencia": 480})
    svc = LiveInfoService(ProviderRegistry(maps=maps))
    first = await svc.travel_section(guest(), "en")
    second = await svc.travel_section(guest(), "en")
    assert "(cached)" not in first.text
    assert "(cached)" in second.text
    assert len(maps.calls) == 1


async def test_stale_cache_is_refetched() -> None:
    maps = FakeMaps({"Valencia": 480})
    clock = [datetime(2026, 1, 1, tzinfo=UTC)]
    svc = LiveInfoService(ProviderRegistry(maps=maps), clock=lambda: clock[0])
    await svc.travel_section(guest(), "en")
    clock[0] += timedelta(hours=1)
    # result.age() uses real now; entries far in the past count as stale
    svc._cache = {
        k: v.model_copy(update={"fetched_at": clock[0] - timedelta(hours=1)})
        for k, v in svc._cache.items()
    }
    await svc.travel_section(guest(), "en")
    assert len(maps.calls) == 2


# AC-P2-WEATHER-01
async def test_weather_adapts_recommendation() -> None:
    days = [
        DailyForecast(
            day=date(2026, 11, 2), temp_min_c=10, temp_max_c=18, precipitation_probability_pct=80
        )
    ]
    svc = service(weather=FakeWeather(days))
    section = await svc.weather_section(
        guest(arrival_date=date(2026, 11, 2), departure_date=date(2026, 11, 2)), "en"
    )
    assert section is not None and "indoor plans" in section.text and "fake-weather" in section.text


async def test_weather_unavailable_says_nothing() -> None:
    svc = service(weather=FakeWeather(None))
    g = guest(arrival_date=date(2028, 6, 9), departure_date=date(2028, 6, 10))
    assert await svc.weather_section(g, "en") is None


# AC-P2-ACC-01 / ACC-02
async def test_availability_reported_with_provenance_and_not_a_booking() -> None:
    svc = LiveInfoService(
        ProviderRegistry(accommodation=FakeAccommodation({"Hotel A": True})),
        properties=lambda: [("Hotel A", "Figueres"), ("Hotel B", "Figueres")],
    )
    g = guest(arrival_date=date(2028, 6, 9), departure_date=date(2028, 6, 11))
    section = await svc.availability_section(g, "en")
    assert section is not None
    assert "Hotel A: rooms available" in section.text and "not a booking" in section.text
    assert "Hotel B" not in section.text  # listing without live data is never "available"


async def test_listing_without_live_availability_claims_nothing() -> None:
    svc = LiveInfoService(ProviderRegistry(), properties=lambda: [("Hotel A", "Figueres")])
    g = guest(arrival_date=date(2028, 6, 9), departure_date=date(2028, 6, 11))
    assert await svc.availability_section(g, "en") is None


# AC-P2-SCOPE-01 / FR-P2-SAFE-01
def test_provider_interfaces_are_read_only() -> None:
    forbidden = ("book", "reserve", "purchase", "buy", "pay", "cancel", "call", "send")
    for iface in (
        interfaces.MapsProvider,
        interfaces.TravelSearchProvider,
        interfaces.WeatherProvider,
        interfaces.AccommodationProvider,
        interfaces.PlacesProvider,
    ):
        methods = [
            n for n, _ in inspect.getmembers(iface, inspect.isfunction) if not n.startswith("_")
        ]
        assert methods
        for method in methods:
            assert method.startswith(("get_", "search_")), (iface.__name__, method)
            assert not any(word in method for word in forbidden)


def test_places_fake_satisfies_interface_shape() -> None:
    assert hasattr(FakePlaces(), "get_place_status")


# An origin no provider can place (overseas, odd spelling) is "can't serve", not an outage.
class _CannotPlace:
    name = "cannot-place"

    async def get_route(self, origin: str, destination: str):
        raise ProviderUnavailableError("could not locate", ToolErrorKind.UNSUPPORTED)

    async def search_flights(self, origin: str, destination: str, depart_on: date):
        raise ProviderUnavailableError("no airport", ToolErrorKind.UNSUPPORTED)

    async def search_trains(self, origin: str, destination: str, depart_on: date):
        raise ProviderUnavailableError("no station", ToolErrorKind.UNSUPPORTED)

    search_buses = search_trains


async def test_unsupported_origin_is_not_reported_as_a_live_data_outage() -> None:
    svc = LiveInfoService(ProviderRegistry(maps=_CannotPlace(), travel=_CannotPlace()))
    guest_ = guest(origin="Atlantis", travel_date=date(2028, 6, 6))
    assert await svc.travel_section(guest_, "es") is None  # not "no he podido consultar"


def test_flight_requests_are_travel_questions() -> None:
    from backend.app.domain.orchestrator import IntentRouter

    router = IntentRouter()
    for text in ("quiero vuelos", "buscame opciones de vuelo", "Is there a flight on Tuesday?"):
        assert router.classify(text) == [Intent.TRAVEL], text


# ── return trip ─────────────────────────────────────────────────────────────


async def test_return_from_another_city_searches_flights_home_from_there() -> None:
    travel = FakeTravel(flights=[flight("Valencia", 75, "60")])
    svc = LiveInfoService(ProviderRegistry(maps=FakeMaps({}), travel=travel))
    g = guest(origin="Valencia", return_origin="Barcelona", departure_date=date(2028, 6, 13))
    section = await svc.return_section(g, "es")
    assert section is not None
    assert "Vuelta desde Barcelona a Valencia" in section.text
    assert "Vuelo Barcelona → Valencia" in section.text
    assert "fake-travel" in section.text


async def test_return_from_figueres_drives_to_an_airport_then_flies() -> None:
    travel = FakeTravel(flights=[flight("Valencia", 75, "60")])
    maps = FakeMaps({"Figueres": 150})
    svc = LiveInfoService(ProviderRegistry(maps=maps, travel=travel))
    g = guest(origin="Valencia", departure_date=date(2028, 6, 13))
    section = await svc.return_section(g, "en")
    assert section is not None and "Return from Figueres to Valencia" in section.text
    assert "Car Figueres → Girona + flight Girona → Valencia" in section.text


async def test_no_return_date_means_no_return_options() -> None:
    svc = LiveInfoService(ProviderRegistry(travel=FakeTravel(flights=[flight("Valencia")])))
    assert await svc.return_section(guest(origin="Valencia"), "es") is None
    one_way = guest(
        origin="Valencia", return_origin="Barcelona"
    )  # no date saved: nothing to search
    assert await svc.return_section(one_way, "es") is None


def test_stops_are_written_out_not_counted_as_transfers() -> None:
    from backend.app.domain.planning import format_alternative

    now = datetime.now(UTC)
    direct = Alternative("Vuelo A → B", 60, False, ("x",), now, transfers=0)
    one = Alternative("Vuelo A → B", 60, False, ("x",), now, transfers=1)
    text = format_alternative(direct, "es")
    assert "directo" in text and "trasbordo" not in text
    assert "1 escala" in format_alternative(one, "es") and "1 stop" in format_alternative(one, "en")


async def test_test_mode_flights_carry_a_warning() -> None:
    class SandboxTravel(FakeTravel):
        name = "duffel-test"

    travel = SandboxTravel(flights=[flight("Girona", 70)])
    svc = service(travel=travel)
    section = await svc.travel_section(guest(arrival_date=date(2028, 6, 9), has_car=False), "es")
    assert section is not None and "Duffel está en modo de prueba" in section.text
    assert "no son reales" in section.text
