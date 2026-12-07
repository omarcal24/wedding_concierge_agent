"""Confirm-before-save for guest travel dates.

Dates read from free text are proposals. They are stored as a pending update, shown to
the guest in a fixed format, and only written to the guest profile after the guest
confirms. Corrections replace the proposal and the cycle repeats.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from backend.app.content import get_content
from backend.app.content.formatting import MONTHS, WEEKDAYS, day_and_month
from backend.app.domain.profile import ProfileUpdate
from backend.app.domain.text import normalize_text
from backend.app.domain.travel_window import (
    in_return_area,
    in_travel_window,
    outside_window_note,
    return_area_note,
)

DATE_FIELDS = ("travel_date", "arrival_date", "departure_date")

_CONFIRM = {
    "si", "s", "ok", "okay", "vale", "correcto", "confirmo", "confirmado", "perfecto",
    "adelante", "exacto", "yes", "y", "yep", "correct", "confirm", "confirmed", "right",
    "great", "sure",
}  # fmt: skip
_CANCEL = {
    "no", "cancelar", "cancela", "cancel", "descartar", "descarta", "olvidalo", "nada",
    "discard", "nope", "nevermind",
}  # fmt: skip
_ARRIVAL_WORDS = {"llegada", "llego", "llegamos", "arrival", "arrive", "arriving", "arrives"}
_TRAVEL_WORDS = {
    "salida", "salgo", "salimos", "saliendo", "viaje", "viajo", "viajamos", "ida", "sales",
    "outbound", "depart", "departing", "leave", "leaving", "fly", "flying", "travel", "traveling",
}  # fmt: skip
_RETURN_WORDS = {"vuelta", "regreso", "vuelvo", "volvemos", "return", "returning", "back"}


@dataclass(slots=True)
class PendingProfile:
    """Proposed values awaiting confirmation, plus the question to answer afterwards."""

    fields: dict[str, date] = field(default_factory=dict)
    unclear_date: date | None = None
    question: str | None = None
    return_origin: str | None = None  # city the return trip starts from (None: the base town)
    one_way: bool = False
    fresh_trip: bool = False  # a new origin: the saved return belonged to another trip

    @classmethod
    def from_update(cls, update: ProfileUpdate, question: str | None = None) -> PendingProfile:
        pending = cls(question=question, unclear_date=update.ambiguous_date)
        pending.merge(update)
        return pending

    def is_empty(self) -> bool:
        return (
            not self.fields
            and self.unclear_date is None
            and self.return_origin is None
            and not self.one_way
        )

    def merge(self, update: ProfileUpdate) -> None:
        """A correction replaces earlier proposals, including a date given the wrong meaning."""
        if update.one_way:
            self.one_way = True
            self.fields.pop("departure_date", None)
            self.return_origin = None
        for name in DATE_FIELDS:
            value = getattr(update, name)
            if not isinstance(value, date):
                continue
            for other in DATE_FIELDS:
                if other != name and self.fields.get(other) == value:
                    del self.fields[other]  # the same day cannot be two different things
            self.fields[name] = value
            if name == "departure_date":
                self.one_way = False
            if self.unclear_date == value:
                self.unclear_date = None
        if update.return_origin:
            self.return_origin = update.return_origin
            self.one_way = False
        if update.ambiguous_date is not None:
            waiting_for_return_day = (
                self.return_origin  # a return city was given earlier, without its day
                and "departure_date" not in self.fields
                and not update.return_origin  # a follow-up message, not the same sentence
            )
            if waiting_for_return_day:
                self.fields["departure_date"] = update.ambiguous_date  # the day we were waiting for
            else:
                self.unclear_date = update.ambiguous_date

    def resolve_unclear(self, text: str) -> bool:
        """Use an 'arrival' or 'departure' answer to place the unclear date."""
        if self.unclear_date is None:
            return False
        normalized = normalize_text(text)
        words = set(normalized.replace(",", " ").split())
        base = get_content().base_pattern
        leaves_base = re.search(rf"\b(?:de|desde|from)\s+{base}\b", normalized)
        to_base = re.search(rf"\b(?:a|hacia|para|to)\s+{base}\b", normalized)
        if words & _ARRIVAL_WORDS:
            field_name: str | None = "arrival_date"
        elif words & _RETURN_WORDS or (words & _TRAVEL_WORDS and leaves_base and not to_base):
            field_name = "departure_date"  # leaving the base town is the trip home
        elif words & _TRAVEL_WORDS:
            field_name = "travel_date"
        else:
            field_name = None
        if field_name is None:
            return False
        self.fields[field_name] = self.unclear_date
        self.unclear_date = None
        return True

    def to_json(self) -> str:
        return json.dumps(
            {
                "fields": {k: v.isoformat() for k, v in self.fields.items()},
                "unclear_date": self.unclear_date.isoformat() if self.unclear_date else None,
                "question": self.question,
                "return_origin": self.return_origin,
                "one_way": self.one_way,
                "fresh_trip": self.fresh_trip,
            }
        )

    @classmethod
    def from_json(cls, raw: str | None) -> PendingProfile | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return cls(
                fields={k: date.fromisoformat(v) for k, v in data.get("fields", {}).items()},
                unclear_date=(
                    date.fromisoformat(data["unclear_date"]) if data.get("unclear_date") else None
                ),
                question=data.get("question"),
                return_origin=data.get("return_origin"),
                one_way=bool(data.get("one_way")),
                fresh_trip=bool(data.get("fresh_trip")),
            )
        except (ValueError, TypeError, AttributeError):
            return None


def classify_reply(text: str) -> str:
    """'confirm', 'cancel' or 'other' for a short answer to a confirmation request."""
    words = normalize_text(text).replace("¡", " ").replace("!", " ").replace(",", " ").split()
    words = [w.strip(".?¿") for w in words]
    if not words or len(words) > 6:
        return "other"
    # "no" alone discards; "no, sin vuelta" or "no, salgo el 15" is a correction, not a refusal.
    if words[0] in _CANCEL and len(words) <= 2:
        return "cancel"
    if words[0] in _CONFIRM:
        return "confirm"
    return "other"


def format_date(day: date, language: str) -> str:
    lang = "en" if language == "en" else "es"
    weekday = WEEKDAYS[lang][day.weekday()]
    month = MONTHS[lang][day.month - 1]
    if lang == "en":
        return f"{weekday}, {month} {day.day}, {day.year} ({day.isoformat()})"
    return f"{weekday} {day.day} de {month} de {day.year} ({day.isoformat()})"


def _label(field_name: str, language: str) -> str:
    town = get_content().wedding.base_town.short_name
    if language == "en":
        return "Departure" if field_name == "travel_date" else f"Arrival in {town}"
    return "Salida" if field_name == "travel_date" else f"Llegada a {town}"


def _date_lines(
    pending: PendingProfile,
    language: str,
    origin: str | None,
    saved_fields: dict[str, date] | None = None,
    saved_return_origin: str | None = None,
) -> list[str]:
    """The whole trip: what is proposed plus what is already saved, so nothing looks ignored."""
    es = language != "en"
    base = get_content().wedding.base_town
    effective = {**(saved_fields or {}), **pending.fields}
    if pending.one_way:
        effective.pop("departure_date", None)
    if pending.return_origin or "departure_date" in pending.fields:
        return_origin = pending.return_origin  # None here means it starts in the base town
    else:
        return_origin = saved_return_origin
    already = " (ya guardado)" if es else " (already saved)"
    lines: list[str] = []
    for name in DATE_FIELDS:
        if name not in effective:
            continue
        value = format_date(effective[name], language)
        note = already if name not in pending.fields else ""
        if name == "travel_date":
            route = f" ({origin} → {base.name})" if origin else ""
            lines.append(f"• {_label(name, language)}{route}: {value}{note}")
        elif name == "arrival_date":
            lines.append(f"• {_label(name, language)}: {value}{note}")
        else:  # the return trip may start from any city, not only the base town
            start = return_origin or base.short_name
            if origin:
                route = f" ({start} → {origin})"
            else:
                route = f" (desde {start})" if es else f" (from {start})"
            lines.append(f"• {'Vuelta' if es else 'Return'}{route}: {value}{note}")
    if pending.one_way:
        lines.append("• Solo ida (sin vuelta)" if es else "• One way (no return trip)")
    elif return_origin and "departure_date" not in effective:
        lines.append(
            f"• Vuelta desde {return_origin}: ¿qué día?"
            if es
            else f"• Return from {return_origin}: which day?"
        )
    return lines


def _limit_warnings(
    pending: PendingProfile, language: str, saved_fields: dict[str, date] | None
) -> list[str]:
    """Say up front what the bot will not search, instead of leaving the guest to wonder."""
    dates = [*(saved_fields or {}).values(), *pending.fields.values()]
    if pending.unclear_date is not None:
        dates.append(pending.unclear_date)
    warnings: list[str] = []
    if any(not in_travel_window(day) for day in dates):
        warnings.append(f"⚠️ {outside_window_note(language)}")
    if pending.return_origin and not in_return_area(pending.return_origin):
        warnings.append(f"⚠️ {return_area_note(language)}")
    return warnings


def confirmation_message(
    pending: PendingProfile,
    language: str,
    origin: str | None = None,
    saved_fields: dict[str, date] | None = None,
    saved_return_origin: str | None = None,
) -> str:
    es = language != "en"
    lines = ["Esto es lo que he entendido:" if es else "Here is what I understood:"]
    lines += _date_lines(pending, language, origin, saved_fields, saved_return_origin)
    lines += _limit_warnings(pending, language, saved_fields)
    if "travel_date" in {**(saved_fields or {}), **pending.fields} and not origin:
        lines.append(
            "• Aún no sé desde dónde sales: dime tu ciudad de origen."
            if es
            else "• I don't know where you're leaving from yet: tell me your city."
        )
    if pending.unclear_date is not None:
        shown = format_date(pending.unclear_date, language)
        town = get_content().wedding.base_town.short_name
        lines.append(
            f"• {shown}: ¿es el día en que *sales* de tu ciudad hacia {town}, tu *llegada* "
            f"a {town}, o tu *vuelta*?"
            if es
            else f"• {shown}: is this the day you *leave* your city for {town}, your *arrival* "
            f"in {town}, or your *return*?"
        )
        lines.append(
            "Contéstame «salida», «llegada» o «vuelta», o corrígeme."
            if es
            else 'Reply "departure", "arrival" or "return", or correct me.'
        )
    else:
        dates = get_content().wedding.dates
        eve = (dates.pre_wedding or dates.wedding) - timedelta(days=1)
        lines.append(
            "¿Es correcto? Responde «sí» para guardarlo, «no» para descartarlo, "
            f"o dime qué corregir (por ejemplo: «salgo el {day_and_month(eve, 'es')}»)."
            if es
            else 'Is this correct? Reply "yes" to save it, "no" to discard it, '
            f'or tell me what to fix (for example: "I leave on {day_and_month(eve, "en")}").'
        )
    return "\n".join(lines)


def saved_message(
    pending: PendingProfile,
    language: str,
    origin: str | None = None,
    saved_fields: dict[str, date] | None = None,
    saved_return_origin: str | None = None,
) -> str:
    es = language != "en"
    return "\n".join(
        [
            "✅ Confirmado:" if es else "✅ Confirmed:",
            *_date_lines(pending, language, origin, saved_fields, saved_return_origin),
        ]
    )


def wants_travel_options(pending: PendingProfile, has_origin: bool = True) -> bool:
    """Confirming when the guest leaves or arrives is a request to see how to get there.

    A return date alone also is, once the guest's city is known.
    """
    if "travel_date" in pending.fields or "arrival_date" in pending.fields:
        return True
    return "departure_date" in pending.fields and has_origin


def default_travel_question(language: str) -> str:
    """Worded so the intent router treats it as a travel question."""
    town = get_content().wedding.base_town.short_name
    return f"How do I get to {town}?" if language == "en" else f"¿Cómo llego a {town}?"


def search_intro(language: str) -> str:
    return (
        "Aquí tienes tus opciones de viaje:"
        if language != "en"
        else "Here are your travel options:"
    )


def discarded_message(language: str) -> str:
    return (
        "Vale, no he guardado esas fechas. Dime las correctas cuando quieras."
        if language != "en"
        else "OK, I haven't saved those dates. Tell me the right ones whenever you like."
    )


def reminder(pending: PendingProfile, language: str) -> str:
    es = language != "en"
    return (
        "(Sigo esperando que confirmes las fechas de arriba: «sí», «no» o una corrección.)"
        if es
        else '(I\'m still waiting for you to confirm the dates above: "yes", "no" or a correction.)'
    )
