from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import httpx

from backend.app.content import get_content
from backend.app.core.config import Settings
from backend.app.providers.adapters.duffel import DuffelFlightProvider
from backend.app.providers.adapters.google_places import GooglePlacesProvider, shared_limiter
from backend.app.providers.adapters.gtfs_rail import GtfsRailProvider, shared_store
from backend.app.providers.adapters.open_meteo import OpenMeteoWeatherProvider
from backend.app.providers.adapters.osrm import OsrmMapsProvider
from backend.app.providers.adapters.serpapi_flights import (
    SerpApiFlightProvider,
    shared_guest_budget,
)
from backend.app.providers.adapters.serpapi_flights import shared_limiter as serpapi_limiter
from backend.app.providers.interfaces import (
    AccommodationProvider,
    MapsProvider,
    PlacesProvider,
    RailGuidanceProvider,
    TravelSearchProvider,
    WeatherProvider,
)
from backend.app.providers.unconfigured import (
    UnconfiguredAccommodation,
    UnconfiguredMaps,
    UnconfiguredPlaces,
    UnconfiguredRail,
    UnconfiguredTravelSearch,
    UnconfiguredWeather,
)


@dataclass(slots=True)
class ProviderRegistry:
    """The set of providers the domain layer may use. Replaceable in tests (NFR-P2-01)."""

    maps: MapsProvider = field(default_factory=UnconfiguredMaps)
    travel: TravelSearchProvider = field(default_factory=UnconfiguredTravelSearch)
    rail: RailGuidanceProvider = field(default_factory=UnconfiguredRail)
    weather: WeatherProvider = field(default_factory=UnconfiguredWeather)
    accommodation: AccommodationProvider = field(default_factory=UnconfiguredAccommodation)
    places: PlacesProvider = field(default_factory=UnconfiguredPlaces)


def build_registry(settings: Settings, client: httpx.AsyncClient) -> ProviderRegistry:
    """Wire configured adapters. Anything not configured fails closed."""
    registry = ProviderRegistry()
    if settings.maps_provider == "osrm":
        registry.maps = OsrmMapsProvider(client)
    if settings.weather_provider == "open_meteo":
        registry.weather = OpenMeteoWeatherProvider(client)
    if settings.flights_provider == "serpapi" and settings.serpapi_api_key:
        registry.travel = SerpApiFlightProvider(
            client,
            settings.serpapi_api_key,
            serpapi_limiter(settings.serpapi_daily_call_limit),
            guest_budget=shared_guest_budget(settings.serpapi_guest_daily_limit),
            currency=settings.serpapi_currency,
            cache_ttl=timedelta(hours=settings.serpapi_cache_hours),
        )
    elif settings.flights_provider == "duffel" and settings.duffel_access_token:
        registry.travel = DuffelFlightProvider(
            client, settings.duffel_access_token, settings.duffel_show_test_offers
        )
    if settings.rail_provider == "renfe_gtfs":
        registry.rail = GtfsRailProvider(
            shared_store(client, settings.rail_gtfs_url, settings.rail_feed_refresh_hours)
        )
    if settings.places_provider == "google" and settings.google_places_api_key:
        registry.places = GooglePlacesProvider(
            client,
            settings.google_places_api_key,
            shared_limiter(settings.places_daily_call_limit),
            region_code=get_content().wedding.country_code,
        )
    return registry
