from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from backend.app.content import get_content
from backend.app.domain.dates import _MONTH_PATTERN, find_dates
from backend.app.domain.text import normalize_text

_ARRIVAL_MARKERS = (
    "llegamos", "llegaremos", "llegare", "llegada", "llego", "aterrizo", "aterrizamos",
    "arriving", "arrival", "arrive", "landing", "land",
)  # fmt: skip
# Leaving the guest's own city for the wedding: the day flights and trains are searched.
_TRAVEL_MARKERS = (
    "viajaremos", "viajamos", "viajare", "viajaria", "viajar", "viajo", "saldremos", "saldre",
    "salimos", "saliendo", "salgo", "salida", "salir", "voy", "vamos", "iremos", "ire",
    "volaremos", "volamos", "volare", "vuelo",
    "traveling", "travelling", "travel", "flying", "fly", "flight", "leaving from",
    "leave from", "depart from", "departing from",
)  # fmt: skip
# Leaving the wedding area to go home.
_DEPARTURE_MARKERS = (
    "volveremos", "volvemos", "volvere", "volver", "vuelvo", "regres", "vuelta", "me voy",
    "nos vamos", "returning", "return", "fly back", "flying back", "come back", "go back",
    "get back", "going back", "leaving", "leave", "departure", "depart",
)  # fmt: skip

_CLAUSE_END = re.compile(r"[.?!;\n]")
_ONE_WAY = (
    "solo ida", "solo la ida", "solo de ida", "ida sola", "solo quiero la ida", "sin vuelta",
    "sin regreso", "no necesito vuelta", "no necesito regreso", "no vuelvo", "one way",
    "one-way", "oneway", "no return", "only outbound", "without return",
)  # fmt: skip
# "vuelvo desde Madrid", "mi regreso sale de Lisboa", "flying back from Paris"
_RETURN_CITY = re.compile(
    r"(?<!ida y )(?<!ida e )(?<!ida/)(?<!round )"
    r"\b(?:vuelvo|volvemos|volver|volvere|volveremos|regres\w*|vuelta|returning|return|"
    r"fly(?:ing)?\s+back|going\s+back|back)(?:\s+a\s+casa|\s+home)?"
    # "desde/from" may follow a date ("vuelvo el 28 desde Madrid"); a bare "de" may not,
    # or the "de" in "el 28 de mayo" would be read as a city.
    r"(?:[^.?!;\n]{0,40}?\b(?:desde|from)|[^.?!;\n\d]{0,25}?\bde)"
    r"\s+([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s'-]{1,80})",
    flags=re.IGNORECASE,
)
# A round trip names no return city: "ida y vuelta desde Madrid" leaves from Madrid.
_ROUND_TRIP = re.compile(r"\bida\s*(?:y|e|/)\s*vuelta\b|\bround[\s-]?trip\b")
_WEEKDAY_PATTERN = (
    "lunes|martes|miercoles|jueves|viernes|sabado|domingo|"
    "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
)
# Where an origin ends and the rest of the sentence (a date) begins.
_AFTER_ORIGIN = re.compile(
    rf"\s+(?:(?:el|en|on|in|the|at)\s+)?(?:\d|(?:{_MONTH_PATTERN}|{_WEEKDAY_PATTERN})\b)",
    flags=re.IGNORECASE,
)


@dataclass(slots=True)
class ProfileUpdate:
    preferred_language: str | None = None
    origin: str | None = None
    party_size: int | None = None
    travel_date: date | None = None  # day the guest leaves their origin
    arrival_date: date | None = None
    departure_date: date | None = None
    has_car: bool | None = None
    accommodation_status: str | None = None
    accommodation_name: str | None = None
    rsvp_status: str | None = None
    return_origin: str | None = None  # city the return trip starts from (None: the base town)
    one_way: bool = False  # the guest says they need no return trip
    ambiguous_date: date | None = None  # a date whose meaning (arrival or departure) is unclear

    def as_dict(self) -> dict[str, object | None]:
        return {
            "preferred_language": self.preferred_language,
            "origin": self.origin,
            "party_size": self.party_size,
            "travel_date": self.travel_date,
            "arrival_date": self.arrival_date,
            "departure_date": self.departure_date,
            "has_car": self.has_car,
            "accommodation_status": self.accommodation_status,
            "accommodation_name": self.accommodation_name,
            "rsvp_status": self.rsvp_status,
        }

    def has_guest_context_change(self) -> bool:
        return any(
            value is not None
            for key, value in self.as_dict().items()
            if key != "preferred_language"
        )


class ProfileExtractor:
    def extract(self, text: str, language: str) -> ProfileUpdate:
        update = ProfileUpdate(preferred_language=language)
        normalized = normalize_text(text)

        update.has_car = self._extract_car_access(normalized)
        update.party_size = self._extract_party_size(normalized)
        return_origin, span = self._extract_return_origin(text)
        origin_text = f"{text[: span[0]]} {text[span[1] :]}" if span else text
        update.origin = self._extract_origin(origin_text)
        update.return_origin = return_origin
        update.one_way = any(marker in normalized for marker in _ONE_WAY)
        (
            update.travel_date,
            update.arrival_date,
            update.departure_date,
            update.ambiguous_date,
        ) = self._extract_dates(text)
        update.accommodation_status = self._extract_accommodation_status(normalized)
        update.rsvp_status = self._extract_rsvp_status(normalized)
        return update

    def _extract_car_access(self, normalized: str) -> bool | None:
        negative_markers = {
            "no car",
            "without a car",
            "dont have a car",
            "do not have a car",
            "no tenemos coche",
            "sin coche",
            "no tengo coche",
        }
        positive_markers = {
            "we have a car",
            "i have a car",
            "have a car",
            "with a car",
            "tenemos coche",
            "tengo coche",
            "con coche",
            "vamos en coche",
        }
        if any(marker in normalized for marker in negative_markers):
            return False
        if any(marker in normalized for marker in positive_markers):
            return True
        return None

    def _extract_party_size(self, normalized: str) -> int | None:
        patterns = [
            r"\bwe are (\d{1,2})\b",
            r"\bparty of (\d{1,2})\b",
            r"\bsomos (\d{1,2})\b",
            r"\bseremos (\d{1,2})\b",
        ]
        for pattern in patterns:
            match = re.search(pattern, normalized)
            if match:
                value = int(match.group(1))
                return value if value > 0 else None
        return None

    def _extract_origin(self, text: str) -> str | None:
        patterns = [
            r"\bfrom\s+([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s'-]{1,80})",
            r"\bdesde\s+([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s'-]{1,80})",
            r"\b(?:salgo|salimos|saldre|saldremos|saliendo|salir|vuelo|volamos|volar|viajo|viajamos|viajar"
            r"|viajare"
            r"|vengo|venimos)\s+de\s+([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s'-]{1,80})",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match and (city := _clean_city(match.group(1))):
                return city
        return None

    def _extract_return_origin(self, text: str) -> tuple[str | None, tuple[int, int] | None]:
        """City the return trip starts from, and where it was written (to keep it out of origin)."""
        match = _RETURN_CITY.search(text)
        if not match:
            return None, None
        return _clean_city(match.group(1)), match.span()

    def _extract_dates(
        self, text: str
    ) -> tuple[date | None, date | None, date | None, date | None]:
        """Assign each date to travel, arrival, departure or unclear from the words around it."""
        normalized = normalize_text(text)
        # keep offsets: blank the phrase so "vuelta" in "ida y vuelta" is not a return marker
        markers_text = _ROUND_TRIP.sub(lambda m: " " * len(m.group()), normalized)
        slots: dict[str, date | None] = {"travel": None, "arrival": None, "departure": None}
        unclear: date | None = None
        for found in find_dates(text):
            kind = _marker_kind(markers_text, found.start, found.end)
            if kind in slots and slots[kind] is None:
                slots[kind] = found.day
            elif unclear is None:
                unclear = found.day
        return slots["travel"], slots["arrival"], slots["departure"], unclear

    def _extract_accommodation_status(self, normalized: str) -> str | None:
        if any(marker in normalized for marker in {"booked hotel", "booked accommodation"}):
            return "booked"
        if any(
            marker in normalized for marker in {"looking for hotel", "looking for accommodation"}
        ):
            return "looking"
        if any(
            marker in normalized
            for marker in {"tengo hotel", "tenemos hotel", "alojamiento reservado"}
        ):
            return "booked"
        if any(
            marker in normalized
            for marker in {"busco hotel", "buscamos hotel", "busco alojamiento"}
        ):
            return "looking"
        return None

    def _extract_rsvp_status(self, normalized: str) -> str | None:
        if not get_content().wedding.rsvp_is_open():
            return None
        if any(
            marker in normalized
            for marker in {"i confirm", "we confirm", "confirmo", "confirmamos"}
        ):
            return "confirmed"
        if any(
            marker in normalized
            for marker in {"i cannot attend", "we cannot attend", "no puedo ir"}
        ):
            return "declined"
        return None


def _leaves_base_town(text: str) -> bool:
    return bool(re.search(rf"\b(?:de|desde|from)\s+{get_content().base_pattern}\b", text))


def _marker_kind(normalized: str, start: int, end: int) -> str:
    """Classify a date by the closest marker word in its own clause (before it, else after)."""
    before = _CLAUSE_END.split(normalized[max(0, start - 70) : start])[-1]
    after = _CLAUSE_END.split(normalized[end : end + 30])[0]
    for window, nearest in ((before, max), (after, min)):
        hits: list[tuple[int, str]] = []
        for kind, markers in (
            ("arrival", _ARRIVAL_MARKERS),
            ("travel", _TRAVEL_MARKERS),
            ("departure", _DEPARTURE_MARKERS),
        ):
            for marker in markers:
                position = window.rfind(marker) if nearest is max else window.find(marker)
                if position >= 0 and not _is_part_of_return_phrase(window, position, marker):
                    hits.append((position, kind))
        if hits:
            kind = nearest(hits)[1]
            # Leaving the base town is the trip home, not the trip out.
            if kind == "travel" and _leaves_base_town(before + " " + after):
                return "departure"
            return kind
    return "unclear"


def _clean_city(candidate: str) -> str | None:
    """A city name without trailing date words and connectors. The base town is not an origin."""
    candidate = re.split(r"[?.!,;]", candidate, maxsplit=1)[0]
    # "salir de Lima a la boda": the city ends where the destination begins
    candidate = re.split(r"\s+(?:a\s+(?:la|el|los|las)|al|hacia)\b", candidate, maxsplit=1)[0]
    candidate = re.split(
        r"\b(?:to|towards|hasta|para|and|y|but|pero|then|luego|saliendo|salgo|salimos|viajando"
        r"|viajo|voy|vamos|regresando|volviendo|vuelvo|llego|llegando|llegamos|con|sin)\b",
        candidate,
        maxsplit=1,
        flags=re.I,
    )[0]
    candidate = _AFTER_ORIGIN.split(candidate, maxsplit=1)[0]
    candidate = re.sub(r"\s+(?:el|en|on|in|the|at|dia)\s*$", "", candidate, flags=re.I)
    candidate = candidate.strip(" -'")
    if not candidate or re.match(rf"{get_content().base_pattern}\b", normalize_text(candidate)):
        return None
    small = {"de", "del", "la", "las", "los", "of", "the", "and"}
    return " ".join(
        word.lower() if word.lower() in small else word.capitalize() for word in candidate.split()
    )


def _is_part_of_return_phrase(window: str, position: int, marker: str) -> bool:
    """'voy' inside 'me voy', 'vamos' inside 'nos vamos': those are the return markers."""
    return marker in ("voy", "vamos") and window[:position].endswith(("me ", "nos "))
