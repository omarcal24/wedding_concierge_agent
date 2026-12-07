from __future__ import annotations

import httpx

from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


async def geocode(client: httpx.AsyncClient, place: str) -> tuple[float, float]:
    """Resolve a free-text place to (latitude, longitude) via Open-Meteo geocoding."""
    response = await client.get(GEOCODING_URL, params={"name": place, "count": 1})
    response.raise_for_status()
    results = response.json().get("results") or []
    if not results:
        raise ProviderUnavailableError(f"could not locate {place!r}", ToolErrorKind.UNSUPPORTED)
    return float(results[0]["latitude"]), float(results[0]["longitude"])
