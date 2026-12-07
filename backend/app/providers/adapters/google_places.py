from __future__ import annotations

import httpx
from pydantic import SecretStr

from backend.app.providers.limits import DailyCallLimiter
from backend.app.providers.models import PlaceStatus
from backend.app.tools import Confidence, ToolResult
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"

# Only what the answer needs: it keeps each call in the cheapest SKU that has opening hours.
FIELD_MASK = (
    "places.displayName,places.businessStatus,"
    "places.currentOpeningHours.openNow,places.currentOpeningHours.weekdayDescriptions"
)

DEFAULT_DAILY_CALL_LIMIT = 200


_shared_limiter = DailyCallLimiter(DEFAULT_DAILY_CALL_LIMIT)


def shared_limiter(limit: int) -> DailyCallLimiter:
    _shared_limiter.limit = limit
    return _shared_limiter


class GooglePlacesProvider:
    """Current opening hours and business status from Google Places API (New).

    Read-only: a single Text Search call, never any write endpoint (FR-P2-SAFE-01).
    """

    name = "google-places"

    def __init__(
        self,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        limiter: DailyCallLimiter | None = None,
        region_code: str = "ES",
    ) -> None:
        self._region_code = region_code
        self._client = client
        self._api_key = api_key
        self._limiter = limiter or shared_limiter(DEFAULT_DAILY_CALL_LIMIT)

    async def get_place_status(self, name: str, town: str) -> ToolResult[PlaceStatus]:
        if not self._limiter.acquire():
            raise ProviderUnavailableError(
                "daily places call limit reached", ToolErrorKind.UNSUPPORTED
            )
        response = await self._client.post(
            SEARCH_URL,
            json={
                "textQuery": f"{name}, {town}",
                "languageCode": "es",
                "regionCode": self._region_code,
                "pageSize": 1,
            },
            headers={
                "X-Goog-Api-Key": self._api_key.get_secret_value(),
                "X-Goog-FieldMask": FIELD_MASK,
            },
        )
        response.raise_for_status()
        places = response.json().get("places") or []
        if not places:
            return ToolResult.empty(self.name)
        place = places[0]
        hours = place.get("currentOpeningHours") or {}
        status = place.get("businessStatus")
        if hours.get("openNow") is None and status in (None, "OPERATIONAL"):
            return ToolResult.empty(self.name)  # no hours published: say nothing rather than guess
        return ToolResult.success(
            self.name,
            PlaceStatus(
                name=(place.get("displayName") or {}).get("text") or name,
                open_now=hours.get("openNow"),
                opening_hours=list(hours.get("weekdayDescriptions") or []),
                business_status=status,
            ),
            confidence=Confidence.MEDIUM,
        )
