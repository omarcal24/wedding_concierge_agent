"""Where live travel searches are allowed: the wedding's travel window and area.

Searches cost money and the bot is for wedding guests, so they are limited to the weeks
around the wedding and to routes that make sense for it. This is code, not a request to
the language model, so it cannot be talked around.
"""

from __future__ import annotations

from datetime import date

from backend.app.content import get_content
from backend.app.content.formatting import day_and_month
from backend.app.domain.airports import airport_codes


def window() -> tuple[date, date]:
    travel = get_content().wedding.travel
    return travel.search_from, travel.search_until


def in_travel_window(day: date) -> bool:
    start, end = window()
    return start <= day <= end


def window_label(language: str) -> str:
    start, end = window()
    if start.year != end.year:
        first = f"{day_and_month(start, language)} {start.year}"
    else:
        first = day_and_month(start, language)
    joiner = " " if language == "en" else " de "
    return f"{first} – {day_and_month(end, language)}{joiner}{end.year}"


def outside_window_note(language: str) -> str:
    label = window_label(language)
    return (
        f"Solo busco viajes para las fechas de la boda ({label}), "
        "así que no consulto vuelos para esas fechas."
        if language != "en"
        else f"I only search trips for the wedding dates ({label}), "
        "so I'm not looking up flights for those dates."
    )


def in_return_area(city: str) -> bool:
    """Whether a return trip may start from this city (travel.return_cities)."""
    codes = airport_codes(city)
    allowed = {airport_codes(name) for name in get_content().wedding.travel.return_cities}
    return codes is not None and codes in allowed


def return_area_note(language: str) -> str:
    area = get_content().wedding.travel.return_area.get(language)
    return (
        f"Solo busco vuelos de vuelta desde ciudades de {area}."
        if language != "en"
        else f"I only search return flights from cities in {area}."
    )


def search_limit_note(language: str) -> str:
    return (
        "Has llegado al límite de búsquedas de vuelos de hoy. Mañana podrás hacer más; "
        "si es urgente, escribe a los organizadores."
        if language != "en"
        else "You've reached today's limit of flight searches. You can search more tomorrow; "
        "if it's urgent, write to the organizers."
    )
