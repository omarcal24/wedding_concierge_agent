from datetime import date

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.orm import Session

from backend.app.conversation import ConversationService
from backend.app.core.config import Settings
from backend.app.domain.live import LiveInfoService
from backend.app.domain.orchestrator import Intent
from backend.app.domain.planning import Alternative, tradeoffs
from backend.app.domain.travel_window import (
    in_return_area,
    in_travel_window,
    outside_window_note,
    window,
)
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry
from backend.app.providers.adapters.duffel import DuffelFlightProvider
from backend.app.providers.adapters.serpapi_flights import SerpApiFlightProvider, _TtlCache
from backend.app.providers.limits import DailyCallLimiter
from backend.app.tools import ToolStatus, call_provider
from tests.phase2_fakes import FakeMaps, FakeTravel, flight

IN = date(2028, 6, 6)


def test_the_window_comes_from_the_wedding_file() -> None:
    assert window() == (date(2028, 5, 1), date(2028, 7, 31))
    assert in_travel_window(date(2028, 5, 1)) and in_travel_window(date(2028, 7, 31))
    for outside in (date(2028, 4, 30), date(2028, 8, 1), date(2026, 11, 22), date(2029, 6, 9)):
        assert not in_travel_window(outside)


# ── the providers refuse before spending anything ───────────────────────────


@pytest.mark.parametrize("day", [date(2028, 4, 29), date(2028, 8, 5), date(2029, 1, 1)])
async def test_serpapi_never_searches_outside_the_window(day: date) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    provider = SerpApiFlightProvider(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        SecretStr("k"),
        DailyCallLimiter(10),
        cache=_TtlCache(),
        places={},
    )
    # an unlisted city would normally cost an autocomplete call as well
    result = await call_provider(
        provider.name, lambda: provider.search_flights("Atlantis", "MAD", day)
    )
    assert result.status == ToolStatus.ERROR and result.error.kind.value == "unsupported"
    assert sent == []


async def test_duffel_never_searches_outside_the_window() -> None:
    sent: list[httpx.Request] = []
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, json={}))
    )
    provider = DuffelFlightProvider(client, SecretStr("duffel_live_x"))
    result = await call_provider(
        provider.name, lambda: provider.search_flights("LIM", "MAD", date(2028, 12, 1))
    )
    assert result.status == ToolStatus.ERROR and sent == []


# ── the service says why instead of going quiet ─────────────────────────────


def guest(**kw) -> Guest:
    base = dict(telegram_user_id="1", origin="Valencia")
    base.update(kw)
    return Guest(telegram_user_id=base.pop("telegram_user_id"), **base)


class CountingTravel(FakeTravel):
    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.searches: list[tuple[str, str, date]] = []

    async def search_flights(self, origin: str, destination: str, depart_on: date):
        self.searches.append((origin, destination, depart_on))
        return await super().search_flights(origin, destination, depart_on)


def service(travel=None, maps=None) -> tuple[LiveInfoService, CountingTravel, FakeMaps]:
    travel = travel or CountingTravel(flights=[flight("Girona", 70), flight("Valencia", 75)])
    maps = maps or FakeMaps({"Valencia": 480, "Girona": 120, "Figueres": 150})
    return LiveInfoService(ProviderRegistry(maps=maps, travel=travel)), travel, maps


async def test_a_date_outside_the_window_gets_an_explanation_and_no_searches() -> None:
    svc, travel, maps = service()
    section = await svc.travel_section(guest(travel_date=date(2028, 12, 5)), "es")
    assert section is not None and outside_window_note("es") in section.text
    assert "1 de mayo – 31 de julio de 2028" in section.text
    assert travel.searches == [] and maps.calls == []


async def test_the_limit_is_said_once_even_when_both_directions_are_outside() -> None:
    svc, travel, _ = service()
    g = guest(travel_date=date(2028, 12, 5), departure_date=date(2028, 12, 12))
    section = await svc.enrich([Intent.TRAVEL], g, "es")
    assert section is not None and section.text.count("Solo busco viajes") == 1
    assert travel.searches == []


async def test_dates_inside_the_window_are_searched() -> None:
    svc, travel, _ = service()
    section = await svc.travel_section(guest(travel_date=IN), "es")
    assert section is not None and travel.searches  # outbound flights were looked up


async def test_a_return_outside_the_window_is_not_searched() -> None:
    svc, travel, _ = service()
    section = await svc.return_section(guest(departure_date=date(2028, 11, 20)), "es")
    assert section is not None and "Solo busco viajes" in section.text and travel.searches == []


@pytest.mark.parametrize("city", ["Tokio", "Nueva York", "Atlantis"])
async def test_returns_only_start_from_the_configured_cities(city: str) -> None:
    svc, travel, _ = service()
    g = guest(departure_date=IN, return_origin=city)
    section = await svc.return_section(g, "es")
    assert section is not None and "ciudades de España" in section.text
    assert travel.searches == []


@pytest.mark.parametrize("city", ["Madrid", "Bilbao", "Barcelona", "Girona"])
async def test_returns_from_configured_cities_are_searched(city: str) -> None:
    svc, travel, _ = service(CountingTravel(flights=[flight("Valencia", 75)]))
    g = guest(departure_date=IN, return_origin=city)
    section = await svc.return_section(g, "es")
    assert section is not None and "Vuelta desde" in section.text
    assert travel.searches == [(city, "Valencia", IN)]


def test_in_return_area() -> None:
    assert in_return_area("Madrid") and in_return_area("Santiago de Compostela")
    assert not in_return_area("Paris") and not in_return_area("Atlantis")
    assert not in_return_area("Santiago")  # ambiguous with Santiago de Chile: not allowed


# ── the guest is told before saving ─────────────────────────────────────────


def say(session: Session, text: str):
    service_ = ConversationService(session, settings=Settings(_env_file=None))
    return service_.handle_telegram_text("101", "chat-101", text)


def test_the_confirmation_warns_about_a_date_outside_the_window(session: Session) -> None:
    ask = say(session, "salgo de Valencia el 3 de diciembre de 2028")
    assert "Salida (Valencia → Figueres)" in ask.text
    assert "⚠️ Solo busco viajes para las fechas de la boda" in ask.text


def test_the_confirmation_warns_about_a_faraway_return_city(session: Session) -> None:
    ask = say(
        session,
        "salgo de Valencia el 6 de junio de 2028 y vuelvo desde Tokio el 12 de junio",
    )
    assert "Vuelta (Tokio → Valencia)" in ask.text
    assert "⚠️ Solo busco vuelos de vuelta desde ciudades de España" in ask.text
    assert "fuera" not in ask.text  # the dates themselves are fine


def test_no_warning_for_a_normal_trip(session: Session) -> None:
    ask = say(
        session,
        "salgo de Valencia el 6 de junio de 2028 y vuelvo desde Madrid el 12 de junio",
    )
    assert "⚠️" not in ask.text


# ── wording ─────────────────────────────────────────────────────────────────


def test_the_fewest_changes_line_covers_flights_and_trains() -> None:
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    flights = [
        Alternative("A", 100, False, ("x",), now, transfers=0),
        Alternative("B", 90, False, ("x",), now, transfers=1),
    ]
    es = " ".join(tradeoffs(flights, None, "es"))
    en = " ".join(tradeoffs(flights, None, "en"))
    assert "Menos escalas o trasbordos: A" in es and "trasbordos:" in es
    assert "Fewest stops or transfers: A" in en
    assert "Menos trasbordos:" not in es
