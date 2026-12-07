from __future__ import annotations

import httpx

from backend.app.providers.adapters.geocoding import geocode
from backend.app.providers.models import RouteInfo
from backend.app.tools import Confidence, ToolResult
from backend.app.tools.base import ProviderUnavailableError
from backend.app.tools.schemas import ToolErrorKind

OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
# OSRM snaps a point to the nearest road however far away; a place across an ocean would get
# a route from the other coast. A real route starts and ends close to a road.
MAX_SNAP_METERS = 10_000


class OsrmMapsProvider:
    """Driving routes from an OSRM server (FR-P2-MAPS-01/02)."""

    name = "osrm"

    def __init__(self, client: httpx.AsyncClient, base_url: str = OSRM_URL) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")

    async def get_route(self, origin: str, destination: str) -> ToolResult[RouteInfo]:
        o_lat, o_lon = await geocode(self._client, origin)
        d_lat, d_lon = await geocode(self._client, destination)
        url = f"{self._base_url}/{o_lon},{o_lat};{d_lon},{d_lat}"
        response = await self._client.get(url, params={"overview": "false"})
        response.raise_for_status()
        payload = response.json()
        routes = payload.get("routes") or []
        if payload.get("code") != "Ok" or not routes:
            raise ProviderUnavailableError("no driving route found", ToolErrorKind.UNSUPPORTED)
        for waypoint in payload.get("waypoints") or []:
            if float(waypoint.get("distance", 0)) > MAX_SNAP_METERS:
                raise ProviderUnavailableError(
                    "no road close to the place", ToolErrorKind.UNSUPPORTED
                )
        best = routes[0]
        return ToolResult.success(
            self.name,
            RouteInfo(
                origin=origin,
                destination=destination,
                distance_km=round(float(best["distance"]) / 1000, 1),
                duration_minutes=round(float(best["duration"]) / 60),
            ),
            confidence=Confidence.MEDIUM,
            raw_reference=url,
        )
