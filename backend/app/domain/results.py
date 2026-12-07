from dataclasses import dataclass, field

from backend.app.content import get_content


@dataclass(frozen=True, slots=True)
class CapabilityResult:
    text: str
    handled: bool = True
    needs_escalation: bool = False
    escalation_reason: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


def unavailable_response(language: str, reason: str) -> CapabilityResult:
    # Nobody is notified of escalations, so the reply must not promise a follow-up.
    if language == "en":
        text = (
            "I don't have confirmed information about that yet. "
            "If it's urgent, type \"urgent\" and I'll tell you who to contact."
        )
    else:
        text = (
            "No tengo información confirmada sobre eso todavía. "
            "Si es urgente, escribe «urgencia» y te digo con quién contactar."
        )
    return CapabilityResult(text=text, needs_escalation=True, escalation_reason=reason)


def human_help_response(language: str, contact: str | None = None) -> CapabilityResult:
    emergency = get_content().wedding.emergency_number
    if language == "en":
        text = (
            f"📞 You can contact {contact}.\n\nIn a medical or safety emergency, call {emergency}."
            if contact
            else "I can't reach a person from here. Please contact the couple directly.\n\n"
            f"In a medical or safety emergency, call {emergency}."
        )
    else:
        text = (
            f"📞 Puedes contactar con {contact}.\n\n"
            f"Si es una emergencia médica o de seguridad, llama al {emergency}."
            if contact
            else "Desde aquí no puedo avisar a una persona. Contacta directamente con los "
            f"novios.\n\nSi es una emergencia médica o de seguridad, llama al {emergency}."
        )
    return CapabilityResult(text=text, needs_escalation=True, escalation_reason="human_requested")


def help_menu_response(language: str, contact: str | None = None) -> CapabilityResult:
    if language == "en":
        text = (
            "Here's what I can help with:\n\n"
            "/boda — Wedding schedule, venue, transport, dress code\n"
            "/viaje — Travel routes from your city\n"
            "/alojamiento — Hotels and rural houses nearby\n"
            "/explorar — Restaurants, day trips, local food\n"
            "/ayuda — Connect with a human organizer\n\n"
            "You can also ask me anything in natural language!"
        )
    else:
        text = (
            "Esto es lo que puedo hacer por ti:\n\n"
            "/boda — Horario, lugar, transporte, vestimenta\n"
            "/viaje — Rutas desde tu ciudad\n"
            "/alojamiento — Hoteles y casas rurales cercanas\n"
            "/explorar — Restaurantes, excursiones, gastronomía\n"
            "/ayuda — Contactar con un organizador\n\n"
            "¡También puedes preguntarme lo que quieras con tus propias palabras!"
        )
    if contact:
        label = "Urgent matters" if language == "en" else "Urgencias"
        text += f"\n\n📞 {label}: {contact}"
    return CapabilityResult(text=text)


def greeting_response(language: str, name: str | None = None) -> CapabilityResult:
    base = get_content().wedding.base_town.name
    if language == "en":
        text = (
            "Hey! How can I help you? I can assist with:\n"
            "- Wedding details (schedule, venue, transport)\n"
            f"- How to get to {base}\n"
            "- Accommodation options\n"
            "- Things to do and see in the area\n\n"
            "What would you like to know?"
        )
    else:
        text = (
            "¡Hola! ¿En qué puedo ayudarte? Puedo asistirte con:\n"
            "- Detalles de la boda (horario, lugar, transporte)\n"
            f"- Cómo llegar a {base}\n"
            "- Opciones de alojamiento\n"
            "- Qué ver y hacer en la zona"
        )
    return CapabilityResult(text=text)


def profile_ack_response(language: str) -> CapabilityResult:
    if language == "en":
        text = "Got it, I will remember that for future recommendations."
    else:
        text = "Perfecto, lo recordaré para próximas recomendaciones."
    return CapabilityResult(text=text)
