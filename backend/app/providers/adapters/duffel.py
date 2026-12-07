from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import SecretStr

from backend.app.domain.text import normalize_text
from backend.app.domain.travel_window import in_travel_window
from backend.app.providers.models import TransitOption, TransportMode
from backend.app.tools import Confidence, ToolResult
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

DUFFEL_URL = "https://api.duffel.com"
DUFFEL_VERSION = "v2"

# The token may be read-write, so read-only behaviour is enforced here (FR-P2-SAFE-01/02).
# Offer requests are Duffel's search call; they create no order and charge nothing.
# Anything not listed (orders, payments, cancellations, ...) is refused before it is sent.
ALLOWED_REQUESTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/air/offer_requests"),
        ("GET", "/places/suggestions"),
    }
)

MAX_OFFERS = 10

# Guests write city names their own way; Duffel's place search wants the common English name.
_CITY_ALIASES = {
    "nueva york": "New York",
    "londres": "London",
    "roma": "Rome",
    "lisboa": "Lisbon",
    "bruselas": "Brussels",
    "viena": "Vienna",
    "ginebra": "Geneva",
    "estambul": "Istanbul",
    "el cairo": "Cairo",
    "tokio": "Tokyo",
    "pekin": "Beijing",
    "ciudad de mexico": "Mexico City",
    "ciudad de panama": "Panama City",
    "ciudad de guatemala": "Guatemala City",
    "san jose de costa rica": "San Jose Costa Rica",
}
_FILLER = re.compile(r"\b(?:ciudad(?:\s+de)?|city(?:\s+of)?|aeropuerto(?:\s+de)?|airport)\b", re.I)


def place_queries(place: str) -> list[str]:
    """The guest's wording first, then an alias and a version without filler words."""
    queries = [place.strip()]
    if alias := _CITY_ALIASES.get(normalize_text(place)):
        queries.append(alias)
    stripped = " ".join(_FILLER.sub(" ", place).split())
    if stripped:
        queries.append(stripped)
    return list(dict.fromkeys(queries))


class ForbiddenDuffelRequestError(Exception):
    """Raised when code tries to call a Duffel endpoint outside ``ALLOWED_REQUESTS``."""


class DuffelClient:
    """The only path to Duffel. Checks every call against the allowlist."""

    def __init__(
        self, client: httpx.AsyncClient, token: SecretStr, base_url: str = DUFFEL_URL
    ) -> None:
        self._client = client
        self._token = token
        self._base_url = base_url.rstrip("/")

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if (method.upper(), path) not in ALLOWED_REQUESTS:
            raise ForbiddenDuffelRequestError(f"{method.upper()} {path} is not allowed")
        response = await self._client.request(
            method.upper(),
            f"{self._base_url}{path}",
            params=params,
            json=json,
            headers={
                "Authorization": f"Bearer {self._token.get_secret_value()}",
                "Duffel-Version": DUFFEL_VERSION,
                "Accept": "application/json",
            },
        )
        response.raise_for_status()
        return response


class DuffelFlightProvider:
    """Live flight search from Duffel (FR-P2-FLIGHT-01/02). Rail and bus are not served."""

    name = "duffel"

    def __init__(
        self, client: httpx.AsyncClient, token: SecretStr, show_test_offers: bool = False
    ) -> None:
        self._duffel = DuffelClient(client, token)
        # Test-mode offers are generated (a fake carrier, identical times across airlines,
        # direct flights between cities that have none). They are not real availability or
        # prices, so guests never see them unless a developer asks for them.
        self._sandbox = token.get_secret_value().startswith("duffel_test_")
        self._blocked = self._sandbox and not show_test_offers
        if self._sandbox:
            self.name = "duffel-test"

    async def search_flights(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        if self._blocked:
            raise ProviderUnavailableError(
                "duffel is in test mode: sandbox flights are not real", ToolErrorKind.NOT_CONFIGURED
            )
        if not in_travel_window(depart_on):
            raise ProviderUnavailableError(
                "outside the wedding travel window", ToolErrorKind.UNSUPPORTED
            )
        origin_code = await self._iata(origin)
        destination_code = await self._iata(destination)
        response = await self._duffel.request(
            "POST",
            "/air/offer_requests",
            params={"return_offers": "true"},
            json={
                "data": {
                    "slices": [
                        {
                            "origin": origin_code,
                            "destination": destination_code,
                            "departure_date": depart_on.isoformat(),
                        }
                    ],
                    "passengers": [{"type": "adult"}],
                    "cabin_class": "economy",
                }
            },
        )
        offers = response.json().get("data", {}).get("offers") or []
        options = [_to_option(offer, origin, destination) for offer in offers[:MAX_OFFERS]]
        options = [option for option in options if option is not None]
        if not options:
            return ToolResult.empty(self.name)
        return ToolResult.success(self.name, options, confidence=Confidence.MEDIUM)

    async def search_trains(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise ProviderUnavailableError("duffel does not serve rail")

    async def search_buses(
        self, origin: str, destination: str, depart_on: date
    ) -> ToolResult[list[TransitOption]]:
        raise ProviderUnavailableError("duffel does not serve intercity bus")

    async def _iata(self, place: str) -> str:
        if len(place) == 3 and place.isalpha() and place.isupper():
            return place
        for query in place_queries(place):
            response = await self._duffel.request(
                "GET", "/places/suggestions", params={"query": query}
            )
            for suggestion in response.json().get("data") or []:
                if code := suggestion.get("iata_code"):
                    return str(code)
        raise ProviderUnavailableError(f"no airport found for {place!r}", ToolErrorKind.UNSUPPORTED)


def _zone(airport: dict[str, Any] | None) -> ZoneInfo | None:
    name = (airport or {}).get("time_zone")
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _to_option(offer: dict[str, Any], origin: str, destination: str) -> TransitOption | None:
    slices = offer.get("slices") or []
    segments = slices[0].get("segments") if slices else None
    if not segments:
        return None
    try:
        departure = datetime.fromisoformat(segments[0]["departing_at"])
        arrival = datetime.fromisoformat(segments[-1]["arriving_at"])
        # Duffel gives each time in its own airport's local time; without the zones the
        # difference between them is wrong by the time-zone gap (Lima to Madrid: 6 or 7 hours).
        from_zone = _zone(segments[0].get("origin"))
        to_zone = _zone(segments[-1].get("destination"))
        if from_zone and to_zone:
            departure = departure.replace(tzinfo=from_zone)
            arrival = arrival.replace(tzinfo=to_zone)
        return TransitOption(
            mode=TransportMode.FLIGHT,
            origin=origin,
            destination=destination,
            departure=departure,
            arrival=arrival,
            operator=(offer.get("owner") or {}).get("name"),
            transfers=len(segments) - 1,
            price=Decimal(offer["total_amount"]) if offer.get("total_amount") else None,
            currency=offer.get("total_currency"),
        )
    except (KeyError, ValueError, ArithmeticError):
        return None
