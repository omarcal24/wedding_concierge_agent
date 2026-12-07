from __future__ import annotations

from datetime import date

import httpx

from backend.app.providers.adapters.geocoding import geocode
from backend.app.providers.models import DailyForecast, WeatherForecast
from backend.app.tools import Confidence, ToolResult

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

_CODE_SUMMARIES: dict[range | int, str] = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "fog",
    range(51, 68): "rain",
    range(71, 78): "snow",
    range(80, 83): "showers",
    range(95, 100): "thunderstorm",
}


def _summarize(code: int | None) -> str | None:
    if code is None:
        return None
    for key, text in _CODE_SUMMARIES.items():
        if (isinstance(key, int) and key == code) or (isinstance(key, range) and code in key):
            return text
    return None


class OpenMeteoWeatherProvider:
    """Daily forecasts from Open-Meteo (FR-P2-WEATHER-01).

    Open-Meteo only forecasts a couple of weeks ahead; dates beyond that return an
    empty result rather than a guess.
    """

    name = "open-meteo"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def get_forecast(
        self, location: str, start: date, end: date
    ) -> ToolResult[WeatherForecast]:
        lat, lon = await geocode(self._client, location)
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": (
                "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
            ),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "timezone": "auto",
        }
        response = await self._client.get(FORECAST_URL, params=params)
        if response.status_code == 400:  # dates outside the forecast horizon
            return ToolResult.empty(self.name, raw_reference=str(response.url))
        response.raise_for_status()
        daily = response.json().get("daily") or {}
        days = [
            DailyForecast(
                day=date.fromisoformat(day),
                temp_min_c=float(daily["temperature_2m_min"][i]),
                temp_max_c=float(daily["temperature_2m_max"][i]),
                precipitation_probability_pct=_int_or_none(
                    daily.get("precipitation_probability_max", [None] * len(daily["time"]))[i]
                ),
                summary=_summarize(
                    _int_or_none(daily.get("weather_code", [None] * len(daily["time"]))[i])
                ),
            )
            for i, day in enumerate(daily.get("time", []))
            if daily["temperature_2m_min"][i] is not None
            and daily["temperature_2m_max"][i] is not None
        ]
        if not days:
            return ToolResult.empty(self.name, raw_reference=str(response.url))
        return ToolResult.success(
            self.name,
            WeatherForecast(location=location, days=days),
            confidence=Confidence.MEDIUM,
            raw_reference=str(response.url),
        )


def _int_or_none(value: object) -> int | None:
    return None if value is None else int(value)  # type: ignore[call-overload]
