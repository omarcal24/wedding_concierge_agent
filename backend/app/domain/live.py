"""Read-only live enrichment layered on top of curated answers (Phase 2).

Curated Phase 1 answers are produced first and are never altered. Live facts are
fetched through provider interfaces, normalized, and appended as a clearly
labelled section carrying source and retrieval time. When a provider is missing,
slow or empty, nothing is invented and the curated answer stands.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from backend.app.content import get_content
from backend.app.domain.orchestrator import Intent
from backend.app.domain.planning import (
    Alternative,
    format_alternative,
    format_duration,
    format_provenance,
    rank,
    tradeoffs,
)
from backend.app.domain.text import includes_any, normalize_text
from backend.app.domain.travel_window import (
    in_return_area,
    in_travel_window,
    outside_window_note,
    return_area_note,
    search_limit_note,
)
from backend.app.models import Guest
from backend.app.providers import ProviderRegistry
from backend.app.providers.limits import guest_scope
from backend.app.providers.models import AvailabilityStatus, TransitOption
from backend.app.tools import ToolErrorKind, ToolResult, ToolStatus, call_provider

CACHE_TTL = timedelta(minutes=15)
MAX_PLACES_PER_QUESTION = 2


def _town() -> str:
    return get_content().wedding.base_town.name


def _short_town() -> str:
    return get_content().wedding.base_town.short_name


def _gateways() -> tuple[str, ...]:
    return tuple(get_content().wedding.travel.gateway_cities)


OPEN_TERMS = {
    "open",
    "closed",
    "opening hours",
    "what time",
    "abierto",
    "abierta",
    "cerrado",
    "cerrada",
    "abre",
    "cierra",
    "horario de",
}

# (Spanish plural without article, English singular); lunes..viernes do not change in plural.
_WEEKDAYS = (
    ("lunes", "Monday"),
    ("martes", "Tuesday"),
    ("miércoles", "Wednesday"),
    ("jueves", "Thursday"),
    ("viernes", "Friday"),
    ("sábados", "Saturday"),
    ("domingos", "Sunday"),
)

_BAND_LABELS = {
    "morning": ("mañana", "morning"),
    "afternoon": ("tarde", "afternoon"),
    "evening": ("noche", "evening"),
}


@dataclass(frozen=True, slots=True)
class LiveSection:
    text: str
    sources: tuple[str, ...]


class LiveInfoService:
    def __init__(
        self,
        providers: ProviderRegistry,
        timeout: float = 8.0,
        clock: Callable[[], datetime] | None = None,
        properties: Callable[[], list[tuple[str, str]]] | None = None,
        attractions: Callable[[], list[tuple[str, str]]] | None = None,
    ) -> None:
        self.providers = providers
        self.timeout = timeout
        self._properties = properties or (lambda: [])
        self._attractions = attractions or (lambda: [])
        self._clock = clock or (lambda: datetime.now(UTC))
        self._cache: dict[tuple[object, ...], ToolResult[Any]] = {}

    async def enrich(
        self, intents: list[Intent], guest: Guest, language: str, text: str | None = None
    ) -> LiveSection | None:
        """Return a live section for the intents, or None when there is nothing reliable."""
        with guest_scope(str(guest.telegram_user_id)):  # paid searches are charged to this guest
            return await self._enrich(intents, guest, language, text)

    async def _enrich(
        self, intents: list[Intent], guest: Guest, language: str, text: str | None
    ) -> LiveSection | None:
        sections: list[LiveSection] = []
        if Intent.TRAVEL in intents:
            if section := await self.travel_section(guest, language):
                sections.append(section)
        if Intent.TRAVEL in intents:
            if section := await self.rail_section(guest, language):
                sections.append(section)
            if section := await self.return_section(guest, language):
                sections.append(section)
        if Intent.EXPLORE in intents:
            if section := await self.weather_section(guest, language):
                sections.append(section)
        if Intent.ACCOMMODATION in intents:
            if section := await self.availability_section(guest, language):
                sections.append(section)
        if text and (section := await self.places_section(text, language)):
            sections.append(section)
        if not sections:
            return None
        unique: list[LiveSection] = []
        for section in sections:  # the same limit can come from two sections: say it once
            if all(section.text != kept.text for kept in unique):
                unique.append(section)
        sections = unique
        return LiveSection(
            text="\n\n".join(s.text for s in sections),
            sources=tuple(sorted({src for s in sections for src in s.sources})),
        )

    # ── caching / provider calls ────────────────────────────────────────────

    async def _fetch(self, key: tuple[object, ...], source: str, operation: Any) -> ToolResult[Any]:
        now = self._clock()
        cached = self._cache.get(key)
        if cached is not None and not cached.is_stale(CACHE_TTL, now=now):
            return cached.model_copy(update={"from_cache": True})
        result = await call_provider(source, operation, timeout=self.timeout)
        if result.ok:
            self._cache[key] = result
        return result

    # ── travel (P2-02, P2-03, P2-04, P2-08) ─────────────────────────────────

    async def travel_section(self, guest: Guest, language: str) -> LiveSection | None:
        origin = guest.origin
        if not origin:
            return None
        travel_day = guest.travel_date or guest.arrival_date
        if travel_day and not in_travel_window(travel_day):
            return LiveSection(outside_window_note(language), ())  # no search, no quota used

        results: list[ToolResult[Any]] = []
        alternatives: list[Alternative] = []

        drive = await self._fetch(
            ("route", origin, _town()),
            self.providers.maps.name,
            lambda: self.providers.maps.get_route(origin, _town()),
        )
        results.append(drive)
        if drive.ok and drive.normalized_result:
            route = drive.normalized_result
            label = "En coche" if language != "en" else "Driving"
            alternatives.append(
                Alternative(
                    label=f"{label} {origin} → {_short_town()} ({route.distance_km:g} km)",
                    duration_minutes=route.duration_minutes,
                    needs_car=True,
                    sources=(drive.source,),
                    fetched_at=drive.fetched_at,
                    from_cache=drive.from_cache,
                )
            )

        if travel_day := guest.travel_date or guest.arrival_date:
            alternatives += await self._transit_alternatives(origin, travel_day, language, results)

        ok_results = [r for r in results if r.ok]
        failures = _outages(results)
        limited = _rate_limited(results)
        if not ok_results:
            if limited:
                return LiveSection(search_limit_note(language), ())
            return self._degraded_note(language) if failures else None

        ranked = rank(alternatives, guest.has_car)
        lines = [
            "📡 Información en vivo (estimaciones, pueden cambiar):"
            if language != "en"
            else "📡 Live information (estimates, may change):"
        ]
        lines += [format_alternative(a, language) for a in ranked]
        lines += [f"💡 {line}" for line in tradeoffs(ranked, guest.has_car, language)]
        if failures:
            lines.append(self._partial_note(language))
        if limited:
            lines.append(search_limit_note(language))
        sources = [src for a in ranked for src in a.sources]
        newest = max(r.fetched_at for r in ok_results)
        lines.append(
            format_provenance(sources, newest, any(r.from_cache for r in ok_results), language)
        )
        if note := _sandbox_note(sources, language):
            lines.append(note)
        return LiveSection("\n".join(lines), tuple(sorted(set(sources))))

    async def _transit_alternatives(
        self, origin: str, depart_on: date, language: str, results: list[ToolResult[Any]]
    ) -> list[Alternative]:
        travel = self.providers.travel
        direct_modes = (
            ("Tren" if language != "en" else "Train", travel.search_trains),
            ("Autobús" if language != "en" else "Bus", travel.search_buses),
        )
        calls = [
            self._fetch(
                (fn.__name__, origin, _town(), depart_on),
                travel.name,
                lambda fn=fn: fn(origin, _town(), depart_on),
            )
            for _, fn in direct_modes
        ]
        calls += [
            self._fetch(
                ("flights", origin, gw, depart_on),
                travel.name,
                lambda gw=gw: travel.search_flights(origin, gw, depart_on),
            )
            for gw in _gateways()
        ]
        fetched = await asyncio.gather(*calls)
        results.extend(fetched)

        alternatives: list[Alternative] = []
        for (label, _), result in zip(direct_modes, fetched[:2], strict=True):
            if best := _fastest(result):
                alternatives.append(
                    _to_alternative(
                        f"{label} {origin} → {_short_town()}", best, result, needs_car=False
                    )
                )

        flight_label = "Vuelo" if language != "en" else "Flight"
        for gateway, result in zip(_gateways(), fetched[2:], strict=True):
            picks = _picks(result, language)
            if not picks:
                continue
            leg = await self._fetch(
                ("route", gateway, _town()),
                self.providers.maps.name,
                lambda gw=gateway: self.providers.maps.get_route(gw, _town()),
            )
            results.append(leg)
            if not (leg.ok and leg.normalized_result):
                continue  # a flight without a known last leg is not a full alternative
            drive_on = (
                f"coche de alquiler a {_short_town()}"
                if language != "en"
                else f"rental car to {_short_town()}"
            )
            for tag, option in picks:
                alternatives.append(
                    _flight_alternative(
                        f"{flight_label} {origin} → {gateway} + {drive_on}",
                        option,
                        result,
                        language,
                        tag=tag,
                        needs_car=True,
                        leg=leg,
                    )
                )
        return alternatives

    # ── return trip ─────────────────────────────────────────────────────────

    async def return_section(self, guest: Guest, language: str) -> LiveSection | None:
        """Flights home from the city the guest named, else from the base town."""
        day, home = guest.departure_date, guest.origin
        if not (day and home):
            return None
        if not in_travel_window(day):
            return LiveSection(outside_window_note(language), ())
        if guest.return_origin and not in_return_area(guest.return_origin):
            return LiveSection(return_area_note(language), ())
        es = language != "en"
        start = guest.return_origin or _town()
        travel = self.providers.travel
        flight_word = "Vuelo" if es else "Flight"
        results: list[ToolResult[Any]] = []
        alternatives: list[Alternative] = []

        if guest.return_origin:  # already away from the base town: fly straight from there
            flights = await self._fetch(
                ("flights", start, home, day),
                travel.name,
                lambda: travel.search_flights(start, home, day),
            )
            results.append(flights)
            for tag, option in _picks(flights, language):
                alternatives.append(
                    _flight_alternative(
                        f"{flight_word} {start} → {home}",
                        option,
                        flights,
                        language,
                        tag=tag,
                        needs_car=False,
                    )
                )
        else:  # leaving from the base town: drive to an airport city, then fly
            for gateway in _gateways():
                flights = await self._fetch(
                    ("flights", gateway, home, day),
                    travel.name,
                    lambda gw=gateway: travel.search_flights(gw, home, day),
                )
                results.append(flights)
                picks = _picks(flights, language)
                if not picks:
                    continue
                leg = await self._fetch(
                    ("route", _town(), gateway),
                    self.providers.maps.name,
                    lambda gw=gateway: self.providers.maps.get_route(_town(), gw),
                )
                results.append(leg)
                if not (leg.ok and leg.normalized_result):
                    continue
                car, fly = ("Coche", "vuelo") if es else ("Car", "flight")
                for tag, option in picks:
                    alternatives.append(
                        _flight_alternative(
                            f"{car} {_short_town()} → {gateway} + {fly} {gateway} → {home}",
                            option,
                            flights,
                            language,
                            tag=tag,
                            needs_car=True,
                            leg=leg,
                        )
                    )

        ok_results = [r for r in results if r.ok]
        failures = _outages(results)
        limited = _rate_limited(results)
        if not alternatives:
            if limited:
                return LiveSection(search_limit_note(language), ())
            return self._degraded_note(language) if failures and not ok_results else None

        ranked = rank(alternatives, guest.has_car)
        lines = [
            f"↩️ Vuelta desde {start} a {home} (estimaciones, pueden cambiar):"
            if es
            else f"↩️ Return from {start} to {home} (estimates, may change):"
        ]
        lines += [format_alternative(a, language) for a in ranked]
        lines += [f"💡 {line}" for line in tradeoffs(ranked, guest.has_car, language)]
        if limited:
            lines.append(search_limit_note(language))
        sources = [src for a in ranked for src in a.sources]
        newest = max(r.fetched_at for r in ok_results)
        lines.append(
            format_provenance(sources, newest, any(r.from_cache for r in ok_results), language)
        )
        if note := _sandbox_note(sources, language):
            lines.append(note)
        return LiveSection("\n".join(lines), tuple(sorted(set(sources))))

    # ── rail guidance (P2-04) ───────────────────────────────────────────────

    async def rail_section(self, guest: Guest, language: str) -> LiveSection | None:
        """Typical train service from the published timetable; never specific departures."""
        origin = guest.origin
        wedding = get_content().wedding
        station = wedding.travel.rail_station
        if not (origin and station):
            return None
        on_date = (
            guest.travel_date
            or guest.arrival_date
            or wedding.dates.pre_wedding
            or wedding.dates.wedding
        )
        rail = self.providers.rail
        result = await self._fetch(
            ("rail", origin, station, on_date),
            rail.name,
            lambda: rail.get_rail_summary(origin, station, on_date),
        )
        if not (result.ok and result.normalized_result):
            return None  # no station match or provider down: say nothing rather than guess
        summary = result.normalized_result
        es = language != "en"
        route = f"{summary.origin_station} → {summary.destination_station}"
        lines = [
            "🚆 Tren (servicio habitual según el horario publicado de Renfe):"
            if es
            else "🚆 Train (typical service from Renfe's published timetable):"
        ]
        if summary.direct_trips_per_day == 0:
            lines.append(
                f"- {route}: no hay trenes directos en el horario publicado; "
                "puede haber opciones con transbordo."
                if es
                else f"- {route}: no direct trains in the published timetable; "
                "options with a change may exist."
            )
        else:
            assert summary.duration_min_minutes is not None
            assert summary.duration_max_minutes is not None
            low, high = summary.duration_min_minutes, summary.duration_max_minutes
            duration = (
                format_duration(low)
                if low == high
                else f"{format_duration(low)}–{format_duration(high)}"
            )
            labels = [_BAND_LABELS[b][0 if es else 1] for b in summary.time_bands]
            bands = " y ".join(labels) if es else " and ".join(labels)
            trips = summary.direct_trips_per_day
            spread = (
                ""
                if summary.trips_per_day_min == summary.trips_per_day_max
                else (
                    f" ({summary.trips_per_day_min}–{summary.trips_per_day_max} según el día)"
                    if es
                    else f" ({summary.trips_per_day_min}–{summary.trips_per_day_max} depending "
                    "on the day)"
                )
            )
            day_es, day_en = _WEEKDAYS[summary.weekday]
            if summary.covers_requested_date:
                lines.append(
                    f"- {route}: unos {trips} tren(es) directo(s) al día, {duration}, "
                    f"salidas por la {bands}."
                    if es
                    else f"- {route}: about {trips} direct train(s) a day, {duration}, "
                    f"departing in the {bands}."
                )
            else:
                lines.append(
                    f"- {route}: los {day_es} suele haber unos {trips} tren(es) directo(s)"
                    f"{spread}, {duration}, salidas por la {bands}."
                    if es
                    else f"- {route}: on {day_en}s there are usually about {trips} direct "
                    f"train(s){spread}, {duration}, departing in the {bands}."
                )
        if not summary.covers_requested_date:
            day_es, day_en = _WEEKDAYS[summary.weekday]
            span = f"{summary.basis_from.isoformat()} – {summary.basis_to.isoformat()}"
            lines.append(
                f"Aún no hay horarios publicados para tu fecha. Es una referencia basada en "
                f"cómo se comportan los {day_es} en el horario publicado ({span}, "
                f"{summary.sample_days} días); puede variar por temporada."
                if es
                else f"Timetables for your date aren't published yet. This is a reference "
                f"based on how {day_en}s behave in the published timetable ({span}, "
                f"{summary.sample_days} days); it may vary by season."
            )
        lines.append(
            "Los horarios cambian: comprueba siempre en renfe.com antes de viajar."
            if es
            else "Timetables change: always check renfe.com before travelling."
        )
        lines.append(
            format_provenance([result.source], result.fetched_at, result.from_cache, language)
        )
        return LiveSection("\n".join(lines), (result.source,))

    # ── weather (P2-05) ─────────────────────────────────────────────────────

    async def weather_section(self, guest: Guest, language: str) -> LiveSection | None:
        if not (guest.arrival_date and guest.departure_date):
            return None
        start, end = guest.arrival_date, guest.departure_date
        result = await self._fetch(
            ("weather", _town(), start, end),
            self.providers.weather.name,
            lambda: self.providers.weather.get_forecast(_town(), start, end),
        )
        if not (result.ok and result.normalized_result):
            return None  # beyond forecast horizon or provider down: say nothing rather than guess
        forecast = result.normalized_result
        header = (
            f"🌤️ Previsión para {_town()} (úsala para elegir actividades):"
            if language != "en"
            else f"🌤️ Forecast for {_town()} (use it to pick activities):"
        )
        lines = [header]
        for day in forecast.days:
            rain = day.precipitation_probability_pct
            rain_txt = (
                f", lluvia {rain}%"
                if rain is not None and language != "en"
                else (f", rain {rain}%" if rain is not None else "")
            )
            lines.append(
                f"- {day.day.isoformat()}: {day.temp_min_c:g}–{day.temp_max_c:g} °C{rain_txt}"
            )
        lines.append(self._outdoor_advice(forecast.days, language))
        lines.append(
            format_provenance([result.source], result.fetched_at, result.from_cache, language)
        )
        return LiveSection("\n".join(lines), (result.source,))

    @staticmethod
    def _outdoor_advice(days: list[Any], language: str) -> str:
        rainy = any((d.precipitation_probability_pct or 0) >= 50 for d in days)
        hot = any(d.temp_max_c >= 35 for d in days)
        if rainy:
            return (
                "Hay probabilidad alta de lluvia: mejor planes cubiertos (museos, restaurantes)."
                if language != "en"
                else "Rain is likely: indoor plans (museums, restaurants) may be better."
            )
        if hot:
            return (
                "Hará mucho calor: evita las horas centrales para pasear."
                if language != "en"
                else "It will be very hot: avoid walking at midday."
            )
        return (
            "Buen tiempo para planes al aire libre."
            if language != "en"
            else "Good conditions for outdoor plans."
        )

    # ── accommodation availability (P2-06) ──────────────────────────────────

    async def availability_section(self, guest: Guest, language: str) -> LiveSection | None:
        if not (guest.arrival_date and guest.departure_date):
            return None
        check_in, check_out = guest.arrival_date, guest.departure_date
        provider = self.providers.accommodation
        # Only properties the organizers listed; availability never implies a booking.
        observations: list[ToolResult[Any]] = []
        for name, town in self._properties():
            observations.append(
                await self._fetch(
                    ("availability", name, check_in, check_out),
                    provider.name,
                    lambda n=name, t=town: provider.search_availability(n, t, check_in, check_out),
                )
            )
        oks = [r for r in observations if r.ok and r.normalized_result]
        if not oks:
            return None
        lines = [
            "🏨 Disponibilidad consultada (no es una reserva):"
            if language != "en"
            else "🏨 Availability checked (this is not a booking):"
        ]
        for r in oks:
            obs = r.normalized_result
            status = (
                (
                    "hay habitaciones"
                    if obs.status == AvailabilityStatus.AVAILABLE
                    else "sin habitaciones"
                )
                if language != "en"
                else (
                    "rooms available" if obs.status == AvailabilityStatus.AVAILABLE else "no rooms"
                )
            )
            lines.append(f"- {obs.property_name}: {status}")
        newest = max(r.fetched_at for r in oks)
        lines.append(
            format_provenance(
                [r.source for r in oks], newest, any(r.from_cache for r in oks), language
            )
        )
        return LiveSection("\n".join(lines), tuple(sorted({r.source for r in oks})))

    # ── tourism: is it open? (P2-07) ────────────────────────────────────────

    async def places_section(self, text: str, language: str) -> LiveSection | None:
        """Opening status for curated attractions the guest names while asking if they are open."""
        normalized = normalize_text(text)
        if not includes_any(normalized, OPEN_TERMS):
            return None
        provider = self.providers.places
        named = [
            (name, town) for name, town in self._attractions() if normalize_text(name) in normalized
        ][:MAX_PLACES_PER_QUESTION]
        results = [
            await self._fetch(
                ("place", name, town),
                provider.name,
                lambda n=name, t=town: provider.get_place_status(n, t),
            )
            for name, town in named
        ]
        oks = [r for r in results if r.ok and r.normalized_result]
        if not oks:
            return None
        lines = []
        for r in oks:
            lines.append(_format_place(r.normalized_result, language))
        newest = max(r.fetched_at for r in oks)
        lines.append(
            format_provenance(
                [r.source for r in oks], newest, any(r.from_cache for r in oks), language
            )
        )
        lines.append(
            "Confirma el horario con el lugar antes de ir."
            if language != "en"
            else "Please confirm hours with the venue before going."
        )
        return LiveSection("\n".join(lines), tuple(sorted({r.source for r in oks})))

    # ── notes ───────────────────────────────────────────────────────────────

    @staticmethod
    def _degraded_note(language: str) -> LiveSection:
        text = (
            "No he podido consultar datos en vivo ahora mismo; arriba tienes la orientación curada."
            if language != "en"
            else "I couldn't retrieve live data right now; "
            "the curated guidance above still applies."
        )
        return LiveSection(text, ())

    @staticmethod
    def _partial_note(language: str) -> str:
        return (
            "Algunas consultas en vivo no estuvieron disponibles."
            if language != "en"
            else "Some live lookups were unavailable."
        )


def _sandbox_note(sources: list[str] | tuple[str, ...], language: str) -> str | None:
    """Prices and times from a provider's test mode are generated, not real."""
    if not any(source.endswith("-test") for source in sources):
        return None
    return (
        "⚠️ Duffel está en modo de prueba: estos vuelos, horarios y precios no son reales."
        if language != "en"
        else "⚠️ Duffel is in test mode: these flights, times and prices are not real."
    )


_QUIET_ERRORS = (
    ToolErrorKind.NOT_CONFIGURED,
    ToolErrorKind.UNSUPPORTED,
    ToolErrorKind.RATE_LIMITED,
)


def _outages(results: list[ToolResult[Any]]) -> list[ToolResult[Any]]:
    """Real failures. 'Not served here' and 'limit reached' are not outages."""
    return [
        r
        for r in results
        if r.status == ToolStatus.ERROR
        and r.error is not None
        and r.error.kind not in _QUIET_ERRORS
    ]


def _rate_limited(results: list[ToolResult[Any]]) -> bool:
    return any(
        r.status == ToolStatus.ERROR
        and r.error is not None
        and r.error.kind == ToolErrorKind.RATE_LIMITED
        for r in results
    )


def _picks(
    result: ToolResult[list[TransitOption]], language: str
) -> list[tuple[str | None, TransitOption]]:
    """The fastest option and, when it differs, the cheapest, each tagged so the guest sees why."""
    options = result.normalized_result if result.ok else None
    if not options:
        return []
    fastest = min(options, key=lambda o: o.duration_minutes)
    priced = [o for o in options if o.price is not None]
    cheapest = min(priced, key=lambda o: (o.price, o.duration_minutes)) if priced else None
    if cheapest is None or cheapest is fastest or cheapest.price == fastest.price:
        return [(None, fastest)]
    es = language != "en"
    return [
        ("la más rápida" if es else "fastest", fastest),
        ("la más barata" if es else "cheapest", cheapest),
    ]


def _stops_detail(option: TransitOption, language: str) -> str | None:
    """'1 escala en Madrid (MAD) (2h 30min)': where the stop is and how long the wait is."""
    if not option.transfers or not option.layovers:
        return None
    waits = [f"{stop.place}, {format_duration(stop.minutes)}" for stop in option.layovers]
    es = language != "en"
    if len(waits) == 1:
        return f"1 escala en {waits[0]}" if es else f"1 stop in {waits[0]}"
    count = len(waits)
    return f"{count} escalas: " + "; ".join(waits) if es else f"{count} stops: " + "; ".join(waits)


def _flight_alternative(
    label: str,
    option: TransitOption,
    result: ToolResult[Any],
    language: str,
    *,
    tag: str | None,
    needs_car: bool,
    leg: ToolResult[Any] | None = None,
) -> Alternative:
    """A flight, optionally joined to the drive to or from the airport."""
    extra = leg.normalized_result.duration_minutes if leg and leg.normalized_result else 0
    return Alternative(
        label=label,
        duration_minutes=option.duration_minutes + extra,
        needs_car=needs_car,
        sources=(result.source, leg.source) if leg else (result.source,),
        fetched_at=min(result.fetched_at, leg.fetched_at) if leg else result.fetched_at,
        transfers=option.transfers,
        price=option.price,
        currency=option.currency,
        from_cache=result.from_cache or bool(leg and leg.from_cache),
        stops_detail=_stops_detail(option, language),
        tag=tag,
    )


def _fastest(result: ToolResult[list[TransitOption]]) -> TransitOption | None:
    options = result.normalized_result if result.ok else None
    return min(options, key=lambda o: o.duration_minutes) if options else None


def _to_alternative(
    label: str, option: TransitOption, result: ToolResult[Any], *, needs_car: bool
) -> Alternative:
    return Alternative(
        label=label,
        duration_minutes=option.duration_minutes,
        needs_car=needs_car,
        sources=(result.source,),
        fetched_at=result.fetched_at,
        transfers=option.transfers,
        price=option.price,
        currency=option.currency,
        from_cache=result.from_cache,
    )


def _format_place(place: Any, language: str) -> str:
    es = language != "en"
    if place.business_status == "CLOSED_PERMANENTLY":
        state = "cerrado permanentemente" if es else "permanently closed"
    elif place.business_status == "CLOSED_TEMPORARILY":
        state = "cerrado temporalmente" if es else "temporarily closed"
    elif place.open_now is True:
        state = "abierto ahora" if es else "open now"
    elif place.open_now is False:
        state = "cerrado ahora" if es else "closed right now"
    else:
        state = "estado desconocido" if es else "status unknown"
    line = f"🕒 {place.name}: {state}"
    if place.opening_hours:
        today = place.opening_hours[datetime.now(UTC).weekday() % len(place.opening_hours)]
        line += f" ({today})"
    return line
