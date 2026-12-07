"""What the guest is told when a call ends (P3-07). Always: no reservation was created."""

from __future__ import annotations

from backend.app.calls.schemas import Availability, CallResultData, Certainty, Fact
from backend.app.models import Accommodation, CallRequest

_NO_RESERVATION = {
    "es": "⚠️ Esto es información por teléfono: no se ha creado ninguna reserva.",
    "en": "⚠️ This is information from a phone call: no reservation has been created.",
}


def _stay(request: CallRequest, language: str) -> str:
    if not (request.check_in and request.check_out):
        return ""
    people = request.party_size or 0
    if language == "en":
        return f" ({request.check_in:%d %b} – {request.check_out:%d %b %Y}, {people} guest(s))"
    return f" ({request.check_in:%d/%m} – {request.check_out:%d/%m/%Y}, {people} persona(s))"


def _next_steps(accommodation: Accommodation, language: str) -> str:
    link = accommodation.booking_url or accommodation.website_url
    contacts = [c for c in (accommodation.phone, link) if c]
    if not contacts:
        return ""
    joined = " · ".join(contacts)
    return (
        f"Para reservar, contacta directamente: {joined}"
        if language != "en"
        else f"To book, contact them directly: {joined}"
    )


def _availability_line(fact: Fact, language: str) -> str:
    es = language != "en"
    clear = fact.certainty == Certainty.STATED
    if clear and fact.value == Availability.AVAILABLE:
        return "Dijeron que sí tienen disponibilidad." if es else "They said they have rooms."
    if clear and fact.value == Availability.UNAVAILABLE:
        return "Dijeron que no tienen disponibilidad." if es else "They said they have no rooms."
    if clear and fact.value == Availability.PARTIAL:
        return (
            "Dijeron que solo tienen disponibilidad parcial."
            if es
            else "They said availability is only partial."
        )
    return (
        "No quedó claro si hay disponibilidad."
        if es
        else "It wasn't clear whether there are rooms."
    )


def _detail_line(label: str, fact: Fact, language: str) -> str | None:
    if not fact.value:
        return None
    if fact.certainty == Certainty.STATED:
        return f"• {label}: {fact.value}"
    unsure = "no quedó claro" if language != "en" else "not clear"
    return f"• {label}: {fact.value} (⚠️ {unsure})"


def result_message(
    result: CallResultData,
    request: CallRequest,
    accommodation: Accommodation,
    language: str,
) -> str:
    es = language != "en"
    header = (
        f"📞 He hablado con {accommodation.name}{_stay(request, language)}:"
        if es
        else f"📞 I spoke with {accommodation.name}{_stay(request, language)}:"
    )
    labels = (
        ("room_types", "Habitaciones" if es else "Rooms"),
        ("price", "Precio" if es else "Price"),
        ("booking_conditions", "Condiciones de reserva" if es else "Booking conditions"),
        ("cancellation_conditions", "Cancelación" if es else "Cancellation"),
        ("how_to_book", "Cómo reservar" if es else "How to book"),
    )
    lines = [header, _availability_line(result.availability, language)]
    for key, label in labels:
        if line := _detail_line(label, getattr(result, key), language):
            lines.append(line)
    if result.notes:
        lines.append(f"• {result.notes}")
    if result.policy_flags:
        lines.append(
            "⚠️ Durante la llamada pasó algo inesperado: confirma estos datos con el alojamiento."
            if es
            else "⚠️ Something unexpected happened during the call: confirm these details."
        )
    lines.append(_NO_RESERVATION["es" if es else "en"])
    if step := _next_steps(accommodation, language):
        lines.append(step)
    return "\n".join(lines)


_FAILURES = {
    "no_answer": ("no contestaron", "they didn't answer"),
    "busy": ("la línea estaba ocupada", "the line was busy"),
    "failed": ("no se pudo completar la llamada", "the call couldn't be completed"),
    "no_transcript": ("la llamada no dejó nada claro", "the call left nothing clear"),
    "provider_error": ("no pude iniciar la llamada", "I couldn't start the call"),
    "outside_hours": (
        "ahora no es horario de llamadas",
        "it isn't calling hours right now",
    ),
}


def failure_message(reason: str, accommodation: Accommodation, language: str) -> str:
    """A failed call never says anything about availability."""
    es = language != "en"
    why = _FAILURES.get(reason, _FAILURES["failed"])[0 if es else 1]
    lines = [
        f"No he conseguido información de {accommodation.name}: {why}."
        if es
        else f"I couldn't get information from {accommodation.name}: {why}.",
        "No sé si tienen habitaciones disponibles."
        if es
        else "I don't know whether they have rooms.",
        _NO_RESERVATION["es" if es else "en"],
    ]
    if step := _next_steps(accommodation, language):
        lines.append(step)
    return "\n".join(lines)
