from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
from pydantic import SecretStr

from backend.app.content import get_content
from backend.app.core.config import Settings
from backend.app.domain.live import LiveInfoService, _picks, _stops_detail
from backend.app.domain.orchestrator import Intent
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry
from backend.app.providers.adapters.serpapi_flights import SerpApiFlightProvider, _TtlCache
from backend.app.providers.limits import DailyCallLimiter, GuestBudget, current_guest, guest_scope
from backend.app.providers.models import Layover, TransitOption, TransportMode
from backend.app.tools import ToolResult, ToolStatus, call_provider
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind
from tests.phase2_fakes import FakeMaps, FakeTravel

DAY = date(2028, 6, 6)
T0 = datetime(2028, 6, 6, 8, 0, tzinfo=UTC)


def option(
    minutes: int, price: str | None, stops: int = 0, layovers: list[Layover] | None = None
) -> TransitOption:
    return TransitOption(
        mode=TransportMode.FLIGHT,
        origin="Lima",
        destination="Girona",
        departure=T0,
        arrival=T0 + timedelta(minutes=minutes),
        transfers=stops,
        price=Decimal(price) if price else None,
        currency="EUR" if price else None,
        total_minutes=minutes,
        layovers=layovers or [],
    )


def result(options: list[TransitOption]) -> ToolResult[list[TransitOption]]:
    return ToolResult.success("fake-travel", options)


# ── fastest and cheapest ────────────────────────────────────────────────────


def test_a_different_cheapest_option_is_shown_next_to_the_fastest() -> None:
    fast, cheap = option(800, "669", 1), option(890, "617", 1)
    picks = _picks(result([cheap, fast]), "es")
    assert picks == [("la más rápida", fast), ("la más barata", cheap)]
    assert _picks(result([cheap, fast]), "en")[1][0] == "cheapest"


def test_one_option_when_the_fastest_is_also_the_cheapest() -> None:
    best = option(800, "600")
    assert _picks(result([best, option(900, "700")]), "es") == [(None, best)]
    assert _picks(result([best, option(900, "600")]), "es") == [(None, best)]  # same price


def test_without_prices_only_the_fastest_is_shown() -> None:
    fast = option(800, None)
    assert _picks(result([fast, option(900, None)]), "es") == [(None, fast)]
    assert _picks(ToolResult.empty("x"), "es") == []


# ── where the stop is ───────────────────────────────────────────────────────


def test_the_layover_city_and_wait_are_spelled_out() -> None:
    one = option(902, "540", 1, [Layover(place="Madrid–Barajas (MAD)", minutes=150)])
    assert _stops_detail(one, "es") == "1 escala en Madrid–Barajas (MAD), 2h 30min"
    assert _stops_detail(one, "en") == "1 stop in Madrid–Barajas (MAD), 2h 30min"
    two = option(
        1200,
        "500",
        2,
        [Layover(place="Madrid (MAD)", minutes=90), Layover(place="Lisboa (LIS)", minutes=65)],
    )
    assert _stops_detail(two, "es") == "2 escalas: Madrid (MAD), 1h 30min; Lisboa (LIS), 1h 05min"
    assert _stops_detail(option(500, "400"), "es") is None  # direct: nothing to add
    assert _stops_detail(option(500, "400", 1), "es") is None  # stop count known, city not


class Travel(FakeTravel):
    def __init__(self, by_destination: dict[str, list[TransitOption]]) -> None:
        super().__init__()
        self.by_destination = by_destination
        self.scopes: list[str | None] = []

    async def search_flights(self, origin: str, destination: str, depart_on: date):
        self.scopes.append(current_guest.get())
        options = self.by_destination.get(destination)
        return ToolResult.success(self.name, options) if options else ToolResult.empty(self.name)


def guest(**kw) -> Guest:
    base = dict(telegram_user_id="7", origin="Lima", travel_date=DAY, has_car=True)
    base.update(kw)
    return Guest(**base)


async def test_the_answer_names_the_stop_and_offers_fastest_and_cheapest() -> None:
    stop = [Layover(place="Madrid–Barajas (MAD)", minutes=150)]
    travel = Travel({"Girona": [option(800, "669", 1, stop), option(890, "617", 1, stop)]})
    svc = LiveInfoService(
        ProviderRegistry(maps=FakeMaps({"Lima": 1, "Girona": 120}), travel=travel)
    )
    section = await svc.travel_section(guest(), "es")
    assert section is not None
    assert "Vuelo Lima → Girona + coche de alquiler a Figueres (la más rápida)" in section.text
    assert "Vuelo Lima → Girona + coche de alquiler a Figueres (la más barata)" in section.text
    assert "1 escala en Madrid–Barajas (MAD), 2h 30min" in section.text
    assert "669 EUR" in section.text and "617 EUR" in section.text


# ── per-guest search budget ─────────────────────────────────────────────────

PAYLOAD = {"best_flights": [], "other_flights": []}


def provider(handler, budget: GuestBudget) -> tuple[SerpApiFlightProvider, list]:
    seen: list[httpx.Request] = []

    def tracking(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(tracking))
    prov = SerpApiFlightProvider(
        client, SecretStr("k"), DailyCallLimiter(100), cache=_TtlCache(), places={},
        guest_budget=budget,
    )  # fmt: skip
    return prov, seen


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=PAYLOAD)


async def search(prov, day):
    return await call_provider(prov.name, lambda: prov.search_flights("Lima", "Madrid", day))


async def test_a_guest_gets_four_searches_a_day_and_then_a_clear_refusal() -> None:
    prov, seen = provider(ok, GuestBudget(4))
    with guest_scope("alice"):
        results = [await search(prov, date(2028, 6, 2 + i)) for i in range(5)]
    assert [r.status != ToolStatus.ERROR for r in results] == [True] * 4 + [False]
    assert results[4].error.kind == ToolErrorKind.RATE_LIMITED and len(seen) == 4


async def test_one_guest_cannot_use_up_another_guests_searches() -> None:
    prov, seen = provider(ok, GuestBudget(1))
    with guest_scope("alice"):
        await search(prov, date(2028, 6, 2))
        assert (await search(prov, date(2028, 6, 3))).status == ToolStatus.ERROR
    with guest_scope("bob"):
        assert (await search(prov, date(2028, 6, 3))).status != ToolStatus.ERROR
    assert len(seen) == 2


async def test_a_repeated_question_is_free_because_it_is_answered_from_memory() -> None:
    prov, seen = provider(ok, GuestBudget(1))
    with guest_scope("alice"):
        for _ in range(3):
            assert (await search(prov, DAY)).status != ToolStatus.ERROR
    assert len(seen) == 1


async def test_no_guest_in_scope_means_no_guest_limit() -> None:
    prov, seen = provider(ok, GuestBudget(0))
    assert (await search(prov, DAY)).status != ToolStatus.ERROR and len(seen) == 1


def test_the_budget_resets_each_day() -> None:
    budget = GuestBudget(1)
    assert budget.acquire("a", date(2027, 1, 1)) and not budget.acquire("a", date(2027, 1, 1))
    assert budget.acquire("a", date(2027, 1, 2))


async def test_enrich_charges_searches_to_the_asking_guest() -> None:
    travel = Travel({"Girona": [option(800, "600")], "Madrid": [option(700, "650")]})
    svc = LiveInfoService(
        ProviderRegistry(maps=FakeMaps({"Lima": 1, "Girona": 120, "Madrid": 300}), travel=travel)
    )
    await svc.enrich([Intent.TRAVEL], guest(telegram_user_id="1000000001"), "es")
    assert travel.scopes and set(travel.scopes) == {"1000000001"}
    assert current_guest.get() is None  # the scope does not leak into the next request


class LimitedTravel(FakeTravel):
    async def search_flights(self, origin: str, destination: str, depart_on: date):
        raise ProviderUnavailableError("limit", ToolErrorKind.RATE_LIMITED)


async def test_a_guest_at_the_limit_is_told_so_instead_of_getting_silence() -> None:
    svc = LiveInfoService(ProviderRegistry(maps=FakeMaps({}), travel=LimitedTravel()))
    section = await svc.travel_section(guest(), "es")
    assert section is not None and "límite de búsquedas de vuelos de hoy" in section.text
    assert "No he podido consultar" not in section.text  # a limit is not an outage


def test_the_guest_limit_defaults_to_four() -> None:
    assert Settings(_env_file=None).serpapi_guest_daily_limit == 4


def test_tradeoffs_do_not_compare_a_route_with_itself() -> None:
    from backend.app.domain.planning import Alternative, tradeoffs

    def alt(label, minutes, stops, price, tag=None):
        return Alternative(label, minutes, False, ("s",), T0, stops, Decimal(price), "EUR", tag=tag)

    fast = alt("Vuelo A → B", 600, 0, "567", "la más rápida")
    cheap = alt("Vuelo A → B", 780, 1, "346", "la más barata")
    lines = tradeoffs([fast, cheap], None, "es")
    assert not any(line.startswith("Más rápida:") for line in lines)  # the listing says it
    assert "Más barata según el proveedor: Vuelo A → B (la más barata)." in lines
    assert "Menos escalas o trasbordos: Vuelo A → B (la más rápida)." in lines
    other = alt("Vuelo A → C", 700, 0, "600")
    mixed = tradeoffs([fast, cheap, other], None, "es")
    assert any(line.startswith("Más rápida: Vuelo A → B (la más rápida)") for line in mixed)


def test_stop_names_are_short_and_in_either_language() -> None:
    from backend.app.providers.adapters.serpapi_flights import _stop_name

    bogota = {"name": "Aeropuerto Internacional El Dorado", "id": "BOG"}
    assert _stop_name(bogota) == "El Dorado (BOG)"
    assert _stop_name({"name": "Madrid–Barajas Airport", "id": "MAD"}) == "Madrid–Barajas (MAD)"
    assert _stop_name({"id": "LIS"}) == "LIS"


# ── the couple's guide is labelled apart from live data ─────────────────────


from sqlalchemy.orm import Session  # noqa: E402

from backend.app.conversation import GUIDE_HEADING, ConversationService  # noqa: E402
from backend.app.domain.live import LiveSection  # noqa: E402


class FakeLive:
    async def enrich(self, intents, guest, language, text=None):
        return LiveSection("📡 Información en vivo (prueba)", ("fake",))


def conversation(session: Session, live=None) -> ConversationService:
    return ConversationService(session, settings=Settings(_env_file=None), live_info=live)


async def test_the_guide_and_the_live_block_are_labelled_separately(session: Session) -> None:
    reply = await conversation(session, FakeLive()).handle_telegram_text_live(
        "108", "c108", "¿Cómo llego desde Valencia?"
    )
    heading, live = GUIDE_HEADING["es"], "📡 Información en vivo (prueba)"
    assert reply.text.startswith(heading) and reply.text.endswith(live)
    assert reply.text.index(heading) < reply.text.index(live)


async def test_no_guide_heading_for_questions_that_are_not_about_travel(session: Session) -> None:
    live = conversation(session, FakeLive())
    reply = await live.handle_telegram_text_live("108", "c108", "/boda")
    assert GUIDE_HEADING["es"] not in reply.text


async def test_the_heading_sits_after_the_confirmation_not_before_it(session: Session) -> None:
    svc = conversation(session, FakeLive())
    asked = "salgo de Valencia el 6 de junio de 2028"
    await svc.handle_telegram_text_live("107", "c107", asked)
    reply = await svc.handle_telegram_text_live("107", "c107", "sí")
    assert reply.text.startswith("✅ Confirmado")
    assert reply.text.count(GUIDE_HEADING["es"]) == 1
    assert reply.text.index("Aquí tienes tus opciones de viaje:") < reply.text.index(
        GUIDE_HEADING["es"]
    )
    assert reply.text.endswith("📡 Información en vivo (prueba)")


def test_the_example_routes_state_no_flight_facts_that_change() -> None:
    """Airlines, direct flights, flight times and prices come from live search."""
    routes = get_content().routes.routes
    text = " ".join(
        " ".join([r.title, r.summary, *r.steps, r.tradeoffs or ""]) for r in routes
    ).lower()
    for claim in ("vuelo directo", "iberia", "vueling", "ryanair", "con escala", "€", "unas "):
        assert claim not in text, claim
