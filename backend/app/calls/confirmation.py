"""The chat side of a call request: gather details, summarize, require an explicit yes (P3-02).

Nothing is dialled from here. This module only moves a request towards ``confirmed`` and
hands the id back so the app can place the call after the guest's reply has been sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from backend.app.calls.service import CallService, NotReadyError, RequestLockedError
from backend.app.content import get_content
from backend.app.content.formatting import day_and_month
from backend.app.domain.dates import _MONTH_PATTERN, _MONTHS, dated, find_dates
from backend.app.domain.profile_confirmation import format_date
from backend.app.domain.text import normalize_text
from backend.app.domain.travel_window import in_travel_window, window_label
from backend.app.models import Accommodation, CallRequest, Guest
from backend.app.repositories import AccommodationRepository

MAX_NIGHTS = 14
_WORDS = {
    "un": 1, "una": 1, "uno": 1, "one": 1, "dos": 2, "two": 2, "tres": 3, "three": 3,
    "cuatro": 4, "four": 4, "cinco": 5, "five": 5, "seis": 6, "six": 6, "siete": 7,
    "ocho": 8, "eight": 8,
}  # fmt: skip
_COUNT = r"(\d{1,2}|" + "|".join(_WORDS) + r")"

_CALL_PHRASES = (
    "llama al", "llama a ", "llamar al", "llamar a ", "llamales", "llamalos", "llamarles",
    "puedes llamar", "podrias llamar", "llamada al", "llamada a ", "llama por mi",
    "por telefono", "pregunta al hotel", "preguntale al", "preguntales", "consulta con el hotel",
    "call the hotel", "call hotel", "can you call", "phone the", "ring the", "ask the hotel",
    "call them",
)  # fmt: skip
_STOPWORDS = {"hotel", "de", "del", "la", "el", "los", "las", "y", "en", "casa", "casas"}

_FIELD_LABELS = {
    "es": {
        "accommodation_id": "el alojamiento",
        "check_in": "la fecha de entrada",
        "check_out": "la fecha de salida",
        "party_size": "cuántas personas son",
        "rooms": "cuántas habitaciones necesitáis",
    },
    "en": {
        "accommodation_id": "the accommodation",
        "check_in": "the check-in date",
        "check_out": "the check-out date",
        "party_size": "how many people",
        "rooms": "how many rooms",
    },
}


# Placing a call needs an unmistakable yes, so the whole message must be a yes (and nothing
# else), and "no sé" or "ok pero antes dime el precio" are neither a yes nor a no.
_YES = {
    "si", "ok", "okay", "vale", "adelante", "confirmo", "confirmado", "yes", "yep", "sure",
    "claro", "perfecto", "dale", "hazlo", "correcto", "exacto", "venga", "confirm", "acuerdo",
}  # fmt: skip
_YES_FILLER = {
    "por", "favor", "gracias", "thanks", "please", "llama", "llamalos", "llamales", "llamar",
    "go", "ahead", "es", "asi", "eso", "ya", "pues", "entonces", "de", "lo", "hazlo",
}  # fmt: skip
_NO = {"no", "cancelar", "cancela", "cancelalo", "cancel", "nope", "descartar", "descarta",
       "olvidalo", "nevermind", "dejalo"}  # fmt: skip
_NO_FILLER = {
    "gracias", "thanks", "thank", "you", "por", "favor", "please", "llames", "llamar", "mejor",
    "ya", "quiero", "que", "lo", "no",
}  # fmt: skip


def classify_call_reply(text: str) -> str:
    """'confirm', 'cancel' or 'other'. Anything not clearly a yes or a no is 'other'."""
    words = [w.strip(".,;:!¡¿?\"'()") for w in normalize_text(text).split()]
    words = [w for w in words if w]
    if not words or len(words) > 5:
        return "other"
    if any(w in _NO for w in words) and all(w in _NO | _NO_FILLER for w in words):
        return "cancel"
    if any(w in _YES for w in words) and all(w in _YES | _YES_FILLER for w in words):
        return "confirm"
    return "other"


@dataclass(frozen=True, slots=True)
class CallFlowReply:
    text: str
    dispatch_call_id: int | None = None  # set when the guest just confirmed: place the call now


def wants_call(text: str) -> bool:
    normalized = normalize_text(text)
    return any(phrase in normalized for phrase in _CALL_PHRASES)


# ── reading details from a message ──────────────────────────────────────────


def _month_day(day: str, month: str, year: str | None) -> date | None:
    try:
        return dated(int(day), _MONTHS[month], year)
    except (ValueError, KeyError):
        return None


def _dates_example(es: bool) -> str:
    """An example stay around the wedding, so the guest sees the expected wording."""
    dates = get_content().wedding.dates
    first = dates.pre_wedding or dates.wedding
    last = dates.wedding + timedelta(days=1)
    if es:
        start = day_and_month(first, "es") if first.month != last.month else str(first.day)
        return f"Por ejemplo: «del {start} al {day_and_month(last, 'es')}»."
    start = day_and_month(first, "en") if first.month != last.month else str(first.day)
    return f'For example: "from {start} to {day_and_month(last, "en")}".'


_RANGES = (
    # "del 3 al 5 de mayo", "3-5 de mayo", "from 3 to 5 May"
    re.compile(rf"\b(?:del\s+|from\s+)?(\d{{1,2}})\s*(?:-|a|al|to)\s*(\d{{1,2}})\s*(?:de\s+)?({_MONTH_PATTERN})\b(?:\s+(?:de\s+)?(20\d{{2}}))?"),
    # "may 3-5", "may 3 to 5"
    re.compile(rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}})\s*(?:-|to|through)\s*(\d{{1,2}})\b(?:\s*,?\s*(20\d{{2}}))?"),
)  # fmt: skip
_NIGHTS = re.compile(rf"\b{_COUNT}\s+(?:noches?|nights?)\b")


def find_stay_dates(text: str) -> tuple[date | None, date | None]:
    """Check-in and check-out from phrases like 'del 3 al 5 de mayo'."""
    normalized = normalize_text(text)
    if m := _RANGES[0].search(normalized):
        return (
            _month_day(m[1], m[3], m[4]),
            _month_day(m[2], m[3], m[4]),
        )
    if m := _RANGES[1].search(normalized):
        return _month_day(m[2], m[1], m[4]), _month_day(m[3], m[1], m[4])
    days = sorted({found.day for found in find_dates(text)})
    if not days:
        return None, None
    check_in = days[0]
    if len(days) >= 2:
        return check_in, days[1]
    if nights := _NIGHTS.search(normalized):
        count = _WORDS.get(nights[1]) or int(nights[1])
        return check_in, check_in + timedelta(days=count)
    return check_in, None


def _count(token: str) -> int | None:
    value = _WORDS.get(token) or (int(token) if token.isdigit() else None)
    return value if value and 0 < value < 20 else None


def find_party_size(text: str) -> int | None:
    normalized = normalize_text(text)
    patterns = (
        rf"\bsomos\s+{_COUNT}\b",
        rf"\b{_COUNT}\s+(?:personas|adultos|huespedes|invitados|people|guests|adults)\b",
        rf"\bpara\s+{_COUNT}\s+(?:personas|adultos|huespedes)\b",
    )
    for pattern in patterns:
        if m := re.search(pattern, normalized):
            return _count(m[1])
    return None


def find_rooms(text: str) -> int | None:
    m = re.search(
        rf"\b{_COUNT}\s+(?:habitaciones|habitacion|cuartos|rooms?)\b", normalize_text(text)
    )
    return _count(m[1]) if m else None


def match_accommodations(text: str, accommodations: list[Accommodation]) -> list[Accommodation]:
    """Accommodations the message names, best match first. Several means 'which one?'."""
    said = set(normalize_text(text).replace(",", " ").split())
    scored: list[tuple[float, Accommodation]] = []
    for accommodation in accommodations:
        tokens = [t for t in normalize_text(accommodation.name).split() if t not in _STOPWORDS]
        hits = [t for t in tokens if t in said]
        if hits and len(hits) / len(tokens) >= 0.5 and any(len(t) >= 4 for t in hits):
            scored.append((len(hits) / len(tokens), accommodation))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [a for score, a in scored if score == best]


# ── the flow ────────────────────────────────────────────────────────────────


class CallFlow:
    def __init__(self, session: Session, service: CallService) -> None:
        self.session = session
        self.service = service
        self.accommodations = AccommodationRepository(session)

    def handle(self, guest: Guest, text: str, language: str) -> CallFlowReply | None:
        """A reply when this message belongs to the call flow, else None."""
        request = self.service.open_request(guest)
        if request is None and not wants_call(text):
            return None
        es = language != "en"
        options = self.accommodations.list_active()
        named = match_accommodations(text, options)

        if request is None:
            if not self.service.calls_available():
                return CallFlowReply(self._contact_instead(named, options, es))
            if len(named) == 1 and not named[0].phone:
                return CallFlowReply(self._contact_instead(named, options, es))
            request = self.service.start_draft(guest, language)
            self.service.update_details(request, **self._defaults(guest))

        kind = classify_call_reply(text)
        details = self._read_details(text, named)
        if details:
            try:
                self.service.update_details(request, **details)
            except RequestLockedError:  # already on its way
                return CallFlowReply(self._locked(es))
        elif kind == "cancel":
            self.service.cancel(request, "guest cancelled")
            self.session.commit()
            return CallFlowReply(
                "Vale, no llamo. Si cambias de idea, dímelo." if es else "OK, I won't call."
            )
        elif kind == "other" and not wants_call(text):
            return None  # an unrelated question: answer it normally, keep the request open
        self._fill_rooms(request)

        if gaps := self.service.missing(request):
            self.session.commit()
            return CallFlowReply(self._ask(request, gaps, options, es))

        if (problem := self._invalid(request, es)) is not None:
            self.service.cancel(request, "invalid details")
            self.session.commit()
            return CallFlowReply(problem)
        if (reason := self.service.blocked_reason(request)) is not None:
            self.service.cancel(request, reason)
            self.session.commit()
            return CallFlowReply(self._blocked(reason, request, es))

        summary = self.summary(request, es)
        if kind == "confirm" and not details:
            try:
                fresh = self.service.confirm(request, text, summary)
            except NotReadyError:
                return CallFlowReply(self._ask(request, self.service.missing(request), options, es))
            self.session.commit()
            if not fresh:
                return CallFlowReply(
                    "Ya tengo tu confirmación: la llamada está en marcha."
                    if es
                    else "I already have your confirmation: the call is on its way."
                )
            return CallFlowReply(self._confirmed(request, es), dispatch_call_id=request.id)
        self.session.commit()
        return CallFlowReply(summary)

    # ── reading ─────────────────────────────────────────────────────────────

    @staticmethod
    def _defaults(guest: Guest) -> dict[str, object]:
        """What the profile already knows, so the guest is not asked twice."""
        defaults: dict[str, object] = {}
        if guest.arrival_date:
            defaults["check_in"] = guest.arrival_date
        if guest.departure_date and guest.arrival_date:
            defaults["check_out"] = guest.departure_date
        if guest.party_size:
            defaults["party_size"] = guest.party_size
        return defaults

    @staticmethod
    def _read_details(text: str, named: list[Accommodation]) -> dict[str, object]:
        details: dict[str, object] = {}
        if len(named) == 1:
            details["accommodation_id"] = named[0].id
        check_in, check_out = find_stay_dates(text)
        if check_in:
            details["check_in"] = check_in
        if check_out:
            details["check_out"] = check_out
        if size := find_party_size(text):
            details["party_size"] = size
        if rooms := find_rooms(text):
            details["rooms"] = rooms
        return details

    def _fill_rooms(self, request: CallRequest) -> None:
        if request.rooms is None and request.party_size is not None and request.party_size <= 2:
            self.service.update_details(request, rooms=1)  # one room is the obvious answer

    # ── checks ──────────────────────────────────────────────────────────────

    @staticmethod
    def _invalid(request: CallRequest, es: bool) -> str | None:
        if request.check_in is None or request.check_out is None:
            return None
        if request.check_out <= request.check_in:
            return (
                "La fecha de salida tiene que ser posterior a la de entrada. "
                "Dime las fechas de nuevo."
                if es
                else "Check-out must be after check-in. Tell me the dates again."
            )
        if (request.check_out - request.check_in).days > MAX_NIGHTS:
            return (
                f"Solo consulto estancias de hasta {MAX_NIGHTS} noches. Dime otras fechas."
                if es
                else f"I only ask about stays of up to {MAX_NIGHTS} nights."
            )
        if not (in_travel_window(request.check_in) and in_travel_window(request.check_out)):
            label = window_label("es" if es else "en")
            return (
                f"Solo consulto alojamiento para las fechas de la boda ({label}). "
                "Dime otras fechas."
                if es
                else f"I only ask about accommodation for the wedding dates ({label})."
            )
        return None

    def _blocked(self, reason: str, request: CallRequest, es: bool) -> str:
        s = self.service.settings
        hours = f"{s.calls_hours_start}:00–{s.calls_hours_end}:00"
        accommodation = self.session.get(Accommodation, request.accommodation_id)
        phone = f" Teléfono: {accommodation.phone}" if accommodation and accommodation.phone else ""
        if reason == "outside_hours":
            return (
                f"Ahora no es horario de llamadas ({hours}, hora local). Pídemelo entonces."
                if es
                else f"It isn't calling hours ({hours}, local time). Ask me again then."
            )
        if reason == "guest_limit":
            return (
                f"Hoy ya has usado tus {s.calls_per_guest_per_day} llamadas. "
                "Mañana podré hacer más."
                f"{phone}"
                if es
                else f"You've used today's {s.calls_per_guest_per_day} calls. Try again tomorrow."
            )
        return (
            "Ya hay una consulta reciente a ese alojamiento para esas fechas. Inténtalo más tarde"
            f" o llama tú directamente.{phone}"
            if es
            else f"There was a recent enquiry to that property for those dates.{phone}"
        )

    # ── messages ────────────────────────────────────────────────────────────

    def _ask(
        self, request: CallRequest, gaps: list[str], options: list[Accommodation], es: bool
    ) -> str:
        labels = _FIELD_LABELS["es" if es else "en"]
        lines = [
            "Para llamar necesito saber:" if es else "To call I need to know:",
            *[f"• {labels[name]}" for name in gaps],
        ]
        if "accommodation_id" in gaps:
            callable_ = [a.name for a in options if a.phone]
            lines.append(("Puedo llamar a: " if es else "I can call: ") + "; ".join(callable_))
        if "check_in" in gaps or "check_out" in gaps:
            lines.append(_dates_example(es))
        return "\n".join(lines)

    def summary(self, request: CallRequest, es: bool) -> str:
        accommodation = self.session.get(Accommodation, request.accommodation_id)
        lang = "es" if es else "en"
        lines = [
            "Esto es lo que voy a preguntar por teléfono:"
            if es
            else "This is what I will ask by phone:",
            f"• {'Alojamiento' if es else 'Accommodation'}: "
            f"{accommodation.name} ({accommodation.town})",
            f"• {'Entrada' if es else 'Check-in'}: {format_date(request.check_in, lang)}",
            f"• {'Salida' if es else 'Check-out'}: {format_date(request.check_out, lang)}",
            f"• {'Personas' if es else 'Guests'}: {request.party_size}",
            f"• {'Habitaciones' if es else 'Rooms'}: {request.rooms}",
            (
                "Llamaré como asistente automático de la boda, solo para preguntar disponibilidad, "
                "precios y condiciones. No reservaré nada ni daré datos de pago."
                if es
                else "I will call as the wedding's automated assistant, only to ask about "
                "availability, prices and conditions. I won't book anything or give "
                "payment details."
            ),
            "¿Quieres que llame? Responde «sí» para confirmar, «no» para cancelar, "
            "o dime qué cambiar."
            if es
            else 'Shall I call? Reply "yes" to confirm, "no" to cancel, or tell me what to change.',
        ]
        return "\n".join(lines)

    @staticmethod
    def _confirmed(request: CallRequest, es: bool) -> str:
        return (
            "✅ Perfecto, voy a llamar ahora. Te escribo aquí en cuanto tenga respuesta. "
            "Recuerda que solo pregunto: no se hará ninguna reserva."
            if es
            else "✅ Great, I'm calling now. I'll message you here as soon as I have an answer. "
            "I only ask questions: no reservation will be made."
        )

    @staticmethod
    def _locked(es: bool) -> str:
        return (
            "Esa llamada ya está en marcha y no puedo cambiarla. Cuando termine, pídeme otra."
            if es
            else "That call is already under way and can't be changed. "
            "Ask for another when it ends."
        )

    @staticmethod
    def _contact_instead(named: list[Accommodation], options: list[Accommodation], es: bool) -> str:
        """Calls are off (or the property has no phone): give the guest what they need to call."""
        targets = named or options
        listing = "\n".join(
            f"• {a.name}: {a.phone or a.website_url or ('sin teléfono' if es else 'no phone')}"
            for a in targets
        )
        head = (
            "Todavía no puedo hacer llamadas por ti. Puedes contactar directamente:"
            if es
            else "I can't make calls for you yet. You can contact them directly:"
        )
        return f"{head}\n{listing}"
