from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from pydantic import SecretStr

from backend.app.domain.airports import airport_codes
from backend.app.domain.text import normalize_text
from backend.app.domain.travel_window import in_travel_window
from backend.app.providers.limits import DailyCallLimiter, GuestBudget, current_guest
from backend.app.providers.models import Layover, TransitOption, TransportMode
from backend.app.tools import Confidence, ToolResult
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

SERPAPI_URL = "https://serpapi.com/search"

# Read-only: only Google Flights searches and its place autocomplete may be requested. SerpApi
# can run many other engines (and booking-token lookups); none of those are reachable from here.
ALLOWED_ENGINES = frozenset({"google_flights", "google_flights_autocomplete"})

MAX_OFFERS = 10
MAX_AUTOCOMPLETE_AIRPORTS = 3
DEFAULT_DAILY_CALL_LIMIT = 10  # the free plan is 250 searches a month
DEFAULT_GUEST_DAILY_LIMIT = 4
DEFAULT_CACHE_TTL = timedelta(hours=6)
_NO_RESULTS_HINTS = ("hasn't returned any results", "no results", "did not return any results")


class ForbiddenSerpApiRequestError(Exception):
    """Raised when code asks SerpApi for an engine outside ``ALLOWED_ENGINES``."""


class _TtlCache:
    """Remembers results so the same question from several guests costs one search."""

    def __init__(self) -> None:
        self._items: dict[tuple[Any, ...], tuple[datetime, ToolResult[Any]]] = {}

    def get(self, key: tuple[Any, ...], ttl: timedelta, now: datetime) -> ToolResult[Any] | None:
        stored = self._items.get(key)
        if stored is None or now - stored[0] > ttl:
            return None
        return stored[1]

    def put(self, key: tuple[Any, ...], value: ToolResult[Any], now: datetime) -> None:
        self._items[key] = (now, value)


_shared_limiter = DailyCallLimiter(DEFAULT_DAILY_CALL_LIMIT)
_shared_guest_budget = GuestBudget(DEFAULT_GUEST_DAILY_LIMIT)
_shared_cache = _TtlCache()
_shared_places: dict[str, str] = {}


def shared_limiter(limit: int) -> DailyCallLimiter:
    _shared_limiter.limit = limit
    return _shared_limiter


def shared_guest_budget(limit: int) -> GuestBudget:
    _shared_guest_budget.limit = limit
    return _shared_guest_budget


class SerpApiClient:
    """The only path to SerpApi. Checks the engine, counts calls and hides the key."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        limiter: DailyCallLimiter,
        url: str = SERPAPI_URL,
        guest_budget: GuestBudget | None = None,
    ) -> None:
        self._client = client
        self._api_key = api_key
        self._limiter = limiter
        self._url = url
        self._guest_budget = guest_budget

    async def search(self, params: dict[str, str]) -> dict[str, Any]:
        if params.get("engine") not in ALLOWED_ENGINES:
            raise ForbiddenSerpApiRequestError(f"engine {params.get('engine')!r} is not allowed")
        guest = current_guest.get()
        if guest is not None and self._guest_budget is not None:
            if not self._guest_budget.acquire(guest):
                raise ProviderUnavailableError(
                    "daily search limit for this guest reached", ToolErrorKind.RATE_LIMITED
                )
        if not self._limiter.acquire():
            raise ProviderUnavailableError(
                "daily serpapi call limit reached", ToolErrorKind.UNSUPPORTED
            )
        try:
            response = await self._client.get(
                self._url, params={**params, "api_key": self._api_key.get_secret_value()}
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # The key is in the request URL, which httpx puts in its error text: do not pass it on.
            raise ProviderUnavailableError(
                f"serpapi returned http {exc.response.status_code}", ToolErrorKind.PROVIDER_ERROR
            ) from None
        return response.json()  # type: ignore[no-any-return]


class SerpApiFlightProvider:
    """Live flight search from Google Flights through SerpApi (FR-P2-FLIGHT-01/02).

    One-way searches only, read-only, never a booking. Results are cached and the number of
    searches per day is capped, because each one uses a unit of the plan's quota.
    """

    name = "serpapi"

    def __init__(
        self,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        limiter: DailyCallLimiter | None = None,
        *,
        currency: str = "EUR",
        language: str = "es",
        cache_ttl: timedelta = DEFAULT_CACHE_TTL,
        cache: _TtlCache | None = None,
        places: dict[str, str] | None = None,
        guest_budget: GuestBudget | None = None,
    ) -> None:
        self._serp = SerpApiClient(
            client,
            api_key,
            limiter or shared_limiter(DEFAULT_DAILY_CALL_LIMIT),
            guest_budget=guest_budget,
        )
        self._currency = currency
        self._language = language
        self._ttl = cache_ttl
        self._cache = cache if cache is not None else _shared_cache
        self._places = places if places is not None else _shared_places

    async def search_flights(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        if not in_travel_window(depart_on):
            raise ProviderUnavailableError(
                "outside the wedding travel window", ToolErrorKind.UNSUPPORTED
            )
        departure_id = await self._place(origin)
        arrival_id = await self._place(destination)
        key = ("flights", departure_id, arrival_id, depart_on, self._currency)
        now = datetime.now(UTC)
        if (cached := self._cache.get(key, self._ttl, now)) is not None:
            return cached.model_copy(update={"from_cache": True})

        payload = await self._serp.search(
            {
                "engine": "google_flights",
                "departure_id": departure_id,
                "arrival_id": arrival_id,
                "outbound_date": depart_on.isoformat(),
                "type": "2",  # one way: each direction is searched on its own date
                "currency": self._currency,
                "hl": self._language,
                "adults": "1",
            }
        )
        if error := payload.get("error"):
            if any(hint in str(error).lower() for hint in _NO_RESULTS_HINTS):
                result: ToolResult[list[TransitOption]] = ToolResult.empty(self.name)
                self._cache.put(key, result, now)
                return result
            raise ProviderUnavailableError(f"serpapi: {error}", ToolErrorKind.PROVIDER_ERROR)

        items = [*(payload.get("best_flights") or []), *(payload.get("other_flights") or [])]
        options = [_to_option(item, origin, destination, self._currency) for item in items]
        found = [option for option in options[:MAX_OFFERS] if option is not None]
        result = (
            ToolResult.success(self.name, found, confidence=Confidence.MEDIUM)
            if found
            else ToolResult.empty(self.name)
        )
        self._cache.put(key, result, now)
        return result

    async def search_trains(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise ProviderUnavailableError("serpapi flights does not serve rail")

    async def search_buses(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise ProviderUnavailableError("serpapi flights does not serve intercity bus")

    async def _place(self, place: str) -> str:
        """Airport codes for a place: the built-in table first, then one remembered lookup."""
        if codes := airport_codes(place):
            return codes
        wanted = normalize_text(place)
        if wanted in self._places:
            return self._places[wanted]
        payload = await self._serp.search(
            {
                "engine": "google_flights_autocomplete",
                "q": place,
                "hl": self._language,
                "exclude_regions": "true",
            }
        )
        for suggestion in payload.get("suggestions") or []:
            airports = [a.get("id") for a in suggestion.get("airports") or [] if a.get("id")]
            if airports:
                found = ",".join(airports[:MAX_AUTOCOMPLETE_AIRPORTS])
            elif str(suggestion.get("id", "")).startswith(("/m/", "/g/")):
                found = str(suggestion["id"])  # a city id covers all its airports
            else:
                continue
            self._places[wanted] = found
            return found
        raise ProviderUnavailableError(f"no airport found for {place!r}", ToolErrorKind.UNSUPPORTED)


def _local_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace(" ", "T"))


def _to_option(
    item: dict[str, Any], origin: str, destination: str, currency: str
) -> TransitOption | None:
    legs = item.get("flights") or []
    if not legs:
        return None
    try:
        departure = _local_time(legs[0]["departure_airport"]["time"])
        arrival = _local_time(legs[-1]["arrival_airport"]["time"])
        total = item.get("total_duration")
        if not isinstance(total, int):  # fall back to the legs plus the waits between them
            total = sum(int(leg.get("duration", 0)) for leg in legs) + sum(
                int(stop.get("duration", 0)) for stop in item.get("layovers") or []
            )
        airlines = list(dict.fromkeys(str(leg["airline"]) for leg in legs if leg.get("airline")))
        price = item.get("price")
        return TransitOption(
            mode=TransportMode.FLIGHT,
            origin=origin,
            destination=destination,
            departure=departure,
            arrival=arrival,
            operator=" + ".join(airlines) or None,
            transfers=len(legs) - 1,
            price=Decimal(str(price)) if price is not None else None,
            currency=currency if price is not None else None,
            total_minutes=total,
            layovers=[
                Layover(place=_stop_name(stop), minutes=int(stop.get("duration", 0)))
                for stop in item.get("layovers") or []
            ],
        )
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return None


def _stop_name(stop: dict[str, Any]) -> str:
    """'Madrid–Barajas Airport' plus its code, kept short for a chat message."""
    name = str(stop.get("name") or "").replace(" International Airport", "")
    name = name.replace(" Airport", "").replace("Aeropuerto de ", "").replace("Aeropuerto ", "")
    name = name.replace("Internacional ", "").replace(" Internacional", "")
    name, code = name.strip(), stop.get("id")
    if name and code:
        return f"{name} ({code})"
    return name or str(code or "?")
