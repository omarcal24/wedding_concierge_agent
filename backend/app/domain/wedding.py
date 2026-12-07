from datetime import date, datetime, time

from backend.app.content import get_content
from backend.app.content.formatting import WEEKDAYS
from backend.app.domain.results import CapabilityResult, unavailable_response
from backend.app.domain.text import includes_any
from backend.app.models import FAQ, Event, TransportOption
from backend.app.repositories import WeddingRepository

TRANSPORT_TERMS = {
    "bus",
    "autobus",
    "autobús",
    "shuttle",
    "transporte",
    "pickup",
    "recogida",
    "como se va",
    "como ir",
    "como llego",
    "como llegar",
    "how to get",
    "how do i get",
    "how can i get",
    "ir a la boda",
    "ir al recinto",
    "llegar a la boda",
    "llegar al recinto",
    "get to the venue",
    "get to the wedding",
}
VENUE_TERMS = {"venue", "address", "where is", "lugar", "direccion", "dirección", "donde es"}
PRE_WEDDING_TERMS = {"pre-wedding", "pre wedding", "preboda", "pre boda"}
GENERAL_WEDDING_TERMS = {
    "como es la boda",
    "como sera la boda",
    "como va a ser",
    "informacion de la boda",
    "detalles de la boda",
    "info de la boda",
    "wedding details",
    "wedding info",
    "about the wedding",
    "tell me about the wedding",
    "cuentame de la boda",
}
SCHEDULE_TERMS = {
    "a que hora",
    "at what time",
    "cuando",
    "cuándo",
    "empieza",
    "start",
    "starts",
    "time",
    "schedule",
    "hora",
    "dia",
    "día",
    "fecha",
    "date",
    "when",
    "que dia",
    "qué día",
}


def _transport_terms() -> set[str]:
    from_base = {
        f"{word} {name}" for name in get_content().base_aliases for word in ("de", "desde")
    }
    return TRANSPORT_TERMS | from_base


def _pre_wedding_terms() -> set[str]:
    day = get_content().wedding.dates.pre_wedding
    if day is None:
        return PRE_WEDDING_TERMS
    return PRE_WEDDING_TERMS | {WEEKDAYS[lang][day.weekday()].lower() for lang in ("es", "en")}


class WeddingInfoService:
    def __init__(self, repository: WeddingRepository) -> None:
        self.repository = repository

    def answer_venue(self, language: str) -> CapabilityResult:
        event = self.repository.get_confirmed_wedding_event()
        if event is None or event.venue is None:
            return unavailable_response(language, "missing_venue")

        venue = event.venue
        parts = [
            f"📍 {venue.name}",
            f"📌 {venue.address}, {venue.town}",
        ]
        if venue.parking_notes:
            parts.append(f"🅿️ {venue.parking_notes}")
        if venue.map_url:
            parts.append(f"🗺️ {venue.map_url}")
        if venue.organizer_notes:
            parts.append(venue.organizer_notes)

        return CapabilityResult("\n".join(parts))

    def answer(self, text: str, language: str) -> CapabilityResult:
        if includes_any(text, _transport_terms()):
            return self._answer_transport(language)

        if includes_any(text, _pre_wedding_terms()):
            event = self.repository.get_confirmed_pre_wedding_event()
            if event is None:
                return unavailable_response(language, "missing_pre_wedding_event")
            return CapabilityResult(self._format_event(event, language))

        if includes_any(text, VENUE_TERMS):
            event = self.repository.get_confirmed_wedding_event()
            if event is None or event.venue is None:
                return unavailable_response(language, "missing_venue")
            return CapabilityResult(self._format_venue(event, language))

        if includes_any(text, SCHEDULE_TERMS):
            event = self.repository.get_confirmed_wedding_event()
            if event is None:
                return unavailable_response(language, "missing_wedding_event")
            return CapabilityResult(self._format_event(event, language))

        faq = self.repository.search_faq(text, language)
        if faq:
            return CapabilityResult(self._format_faq(faq, language))

        if includes_any(text, GENERAL_WEDDING_TERMS):
            event = self.repository.get_confirmed_wedding_event()
            if event is not None:
                return CapabilityResult(self._format_event(event, language))

        return unavailable_response(language, "unknown_wedding_info")

    def _answer_transport(self, language: str) -> CapabilityResult:
        options = self.repository.list_confirmed_transport()
        if not options:
            return unavailable_response(language, "missing_transport")

        if language == "en":
            lines = ["🚌 The couple will provide a bus service for guests:"]
        else:
            lines = ["🚌 Los novios pondrán un servicio de autobús para los invitados:"]

        lines.extend(self._format_transport_option(option, language) for option in options[:5])

        if any(option.pickup_time is None for option in options):
            lines.append(f"\n⏳ {get_content().events.pending_times_note.get(language)}")
        return CapabilityResult("\n".join(lines))

    def _format_event(self, event: Event, language: str) -> str:
        english = language == "en"
        event_date = _format_date(event.date)
        start = _format_time(event.start_time)
        venue = event.venue

        sentence = f"{event.name} {'is on' if english else 'es el'} {event_date}"
        if start:
            sentence += f" {'and starts at' if english else 'y empieza a las'} {start}"
        if venue and english:
            sentence += f" at {venue.name} in {venue.town}"
        elif venue:
            sentence += f" en {venue.name}, {venue.town}"
        parts = [sentence]
        if event.description:
            parts.append(event.description.rstrip("."))
        return ". ".join(parts) + "."

    def _format_venue(self, event: Event, language: str) -> str:
        venue = event.venue
        if venue is None:
            return unavailable_response(language, "missing_venue").text

        details = [venue.name, venue.address, venue.town]
        if venue.parking_notes:
            details.append(venue.parking_notes)
        if venue.map_url:
            details.append(venue.map_url)

        if language == "en":
            return "The confirmed wedding venue is " + ". ".join(details) + "."
        return "El lugar confirmado de la boda es " + ". ".join(details) + "."

    def _format_transport_option(self, option: TransportOption, language: str) -> str:
        pickup_time = _format_datetime(option.pickup_time)
        if language == "en":
            pieces = [
                f"- {option.transport_type} {option.direction}",
                f"from {option.pickup_name}",
                f"to {option.destination_name}",
            ]
            if pickup_time:
                pieces.append(f"at {pickup_time}")
            if option.notes:
                pieces.append(option.notes)
            return "; ".join(pieces)

        pieces = [
            f"- {option.transport_type} {option.direction}",
            f"desde {option.pickup_name}",
            f"hasta {option.destination_name}",
        ]
        if pickup_time:
            pieces.append(f"a las {pickup_time}")
        if option.notes:
            pieces.append(option.notes)
        return "; ".join(pieces)

    def _format_faq(self, faq: FAQ, language: str) -> str:
        if language == "en" and faq.answer_en:
            return faq.answer_en
        if language == "es" and faq.answer_es:
            return faq.answer_es
        return faq.answer_en or faq.answer_es or ""


def _format_date(value: date) -> str:
    return value.isoformat()


def _format_time(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value else None


def _format_datetime(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%d %H:%M") if value else None
