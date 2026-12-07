"""Deterministic date reading for Spanish and English guest messages.

Dates are never guessed by a model. Every date found here is shown back to the guest
for confirmation before it is saved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from backend.app.content import get_content
from backend.app.domain.text import normalize_text

_MONTHS: dict[str, int] = {
    "enero": 1, "january": 1, "jan": 1, "ene": 1,
    "febrero": 2, "february": 2, "feb": 2,
    "marzo": 3, "march": 3, "mar": 3,
    "abril": 4, "april": 4, "apr": 4, "abr": 4,
    "mayo": 5, "may": 5,
    "junio": 6, "june": 6, "jun": 6,
    "julio": 7, "july": 7, "jul": 7,
    "agosto": 8, "august": 8, "aug": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "september": 9, "sept": 9, "sep": 9,
    "octubre": 10, "october": 10, "oct": 10,
    "noviembre": 11, "november": 11, "nov": 11,
    "diciembre": 12, "december": 12, "dec": 12, "dic": 12,
}  # fmt: skip

_MONTH_PATTERN = "|".join(sorted(_MONTHS, key=len, reverse=True))

_ISO = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")
_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2}|\d{2})\b")
# "3 de mayo de 2031", "3 may", "saturday 3rd of may 2031"
_DAY_MONTH = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th|o|º)?\s*(?:de\s+|of\s+)?({_MONTH_PATTERN})\b"
    rf"(?:\s*(?:de\s+|del\s+|,\s*)?(20\d{{2}}))?"
)
# "may 3", "may 3rd, 2031"
_MONTH_DAY = re.compile(
    rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:\s*,?\s*(20\d{{2}}))?"
)


# "el 28 de ese mismo mes", "the 28th of the same month": the month of the date before it
_SAME_MONTH = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:de(?:l)?\s+|of\s+)?"
    r"(?:(?:ese|este|dicho)\s+(?:mismo\s+)?|mismo\s+|the\s+same\s+|that\s+|this\s+)"
    r"(?:mes|month)\b"
)


# "saliendo el 3 de mayo y regresando el 7": a day alone takes the previous date's month
_BARE_DAY = re.compile(r"\b(?:el|the)\s+(?:dia\s+)?(\d{1,2})(?:st|nd|rd|th)?\b")


@dataclass(frozen=True, slots=True)
class FoundDate:
    day: date
    start: int  # offsets into the normalized text
    end: int


def _build(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def dated(day: int, month: int, year: str | None = None) -> date | None:
    """A date as written. Without a year it is the wedding's, unless only the neighbouring
    year puts it inside the travel window (a window that crosses New Year).
    """
    if year:
        return _build(int(year), month, day)
    wedding = get_content().wedding
    this_year = wedding.dates.wedding.year
    for candidate_year in (this_year, this_year - 1, this_year + 1):
        candidate = _build(candidate_year, month, day)
        if candidate and wedding.travel.search_from <= candidate <= wedding.travel.search_until:
            return candidate
    return _build(this_year, month, day)


def find_dates(text: str) -> list[FoundDate]:
    """Every date in ``text``, in reading order. Invalid dates are skipped."""
    normalized = normalize_text(text)
    found: list[FoundDate] = []
    taken: list[tuple[int, int]] = []

    def add(match: re.Match[str], day: date | None) -> None:
        if day is None or any(match.start() < e and s < match.end() for s, e in taken):
            return
        taken.append((match.start(), match.end()))
        found.append(FoundDate(day, match.start(), match.end()))

    for m in _ISO.finditer(normalized):
        add(m, _build(int(m[1]), int(m[2]), int(m[3])))
    for m in _NUMERIC.finditer(normalized):
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        add(m, _build(year, int(m[2]), int(m[1])))  # day first, as in Spain
    for m in _DAY_MONTH.finditer(normalized):
        add(m, dated(int(m[1]), _MONTHS[m[2]], m[3]))
    for m in _MONTH_DAY.finditer(normalized):
        add(m, dated(int(m[2]), _MONTHS[m[1]], m[3]))
    for m in _SAME_MONTH.finditer(normalized):
        earlier = [f for f in found if f.end <= m.start()]
        if earlier:
            previous = max(earlier, key=lambda f: f.start).day
            add(m, _build(previous.year, previous.month, int(m[1])))
    for m in _BARE_DAY.finditer(normalized):
        earlier = [f for f in found if f.end <= m.start()]
        if earlier:
            previous = max(earlier, key=lambda f: f.start).day
            add(m, _build(previous.year, previous.month, int(m[1])))
    return sorted(found, key=lambda f: f.start)
