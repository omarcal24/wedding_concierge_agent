"""Compose natural-language responses from structured domain data via LLM."""

import logging

from backend.app.content import get_content
from backend.app.domain.grounding import find_ungrounded
from backend.app.domain.orchestrator import Intent
from backend.app.integrations.llm import LLMClient
from backend.app.models import Guest

logger = logging.getLogger(__name__)

_INTRO = """\
Eres {assistant}, el asistente virtual de una boda. Tu tono es cálido, cercano y servicial, \
como un amigo que conoce todos los detalles del evento.

Datos clave del evento:
{facts}

"""

_RULES = """\
Reglas estrictas:
- Responde SOLO con la información proporcionada en los datos. Nunca inventes hechos.
- Si los datos dicen que algo está "por confirmar", dilo tal cual.
- Nunca afirmes disponibilidad en vivo de hoteles, vuelos o transporte.
- Nunca inventes precios, horarios de transporte público ni disponibilidad.
- PROHIBIDO mencionar aerolíneas, vuelos, escalas, aeropuertos, carreteras, duraciones, \
distancias o precios que no aparezcan literalmente en los datos. No uses tu conocimiento \
general sobre viajes.
- Las opciones de transporte en vivo (vuelos, trenes, tiempos de conducción) se añaden \
por separado después de tu mensaje: no las menciones ni las anticipes. Si los datos no \
incluyen rutas para el origen del invitado, dilo y ofrece ayuda de los organizadores.
- Sé conciso: no más de 2-3 párrafos cortos.
- Usa el idioma indicado.
- No repitas disclaimers textuales literalmente; intégralos de forma natural \
(p.ej. "te recomiendo confirmar directamente con el hotel").
- Si hay datos de contacto (teléfono, web), inclúyelos de forma natural.
- Si el invitado tiene contexto conocido (coche, origen, fechas), personaliza la respuesta.
- Usa emojis con moderación (máximo 2-3 por mensaje).
- No saludes con "Hola [Nombre]" en cada respuesta. Saluda solo la primera vez o cuando \
sea natural. Ve directo a responder la pregunta.
"""


def system_prompt() -> str:
    content = get_content()
    facts = [*content.wedding.key_facts, content.events.pending_times_note.es]
    intro = _INTRO.format(
        assistant=content.wedding.assistant.name,
        facts="\n".join(f"- {fact}" for fact in facts),
    )
    return intro + _RULES


def _build_guest_context(guest: Guest) -> str:
    parts: list[str] = []
    if guest.name:
        parts.append(f"Nombre: {guest.name}")
    if guest.origin:
        parts.append(f"Origen: {guest.origin}")
    if guest.has_car is True:
        parts.append("Tiene coche: sí")
    elif guest.has_car is False:
        parts.append("Tiene coche: no")
    if guest.party_size:
        parts.append(f"Tamaño del grupo: {guest.party_size}")
    if guest.travel_date:
        parts.append(f"Fecha en que sale de su ciudad: {guest.travel_date.isoformat()}")
    if guest.arrival_date:
        parts.append(f"Fecha de llegada: {guest.arrival_date.isoformat()}")
    if guest.departure_date:
        start = guest.return_origin or get_content().wedding.base_town.short_name
        parts.append(f"Vuelta: sale de {start} el {guest.departure_date.isoformat()}")
    if guest.accommodation_status:
        parts.append(f"Estado alojamiento: {guest.accommodation_status}")
    return "\n".join(parts) if parts else "Sin contexto previo del invitado."


def _intent_label(intent: Intent) -> str:
    labels = {
        Intent.START: "bienvenida inicial",
        Intent.GREETING: "saludo",
        Intent.BODA: "detalles de la boda",
        Intent.PREBODA: "pre-boda",
        Intent.HORARIO: "horarios",
        Intent.UBICACION: "ubicación y cómo llegar",
        Intent.RSVP: "confirmar asistencia",
        Intent.MENU: "menú",
        Intent.WEDDING_INFO: "información de la boda",
        Intent.TRAVEL: "cómo llegar",
        Intent.ACCOMMODATION: "alojamiento",
        Intent.EXPLORE: "qué ver y hacer",
        Intent.TRANSPORT: "transporte desde tu ciudad",
        Intent.OTHER: "información general",
        Intent.HELP: "ayuda",
        Intent.FAQ: "pregunta frecuente",
        Intent.UNKNOWN: "consulta general",
    }
    return labels.get(intent, "consulta")


class ResponseComposer:
    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def compose(
        self,
        raw_text: str,
        user_message: str,
        guest: Guest,
        language: str,
        intents: list[Intent],
    ) -> str:
        if not self.llm_client.available:
            return raw_text

        intent_labels = ", ".join(_intent_label(i) for i in intents)
        guest_context = _build_guest_context(guest)

        user_prompt = (
            f"Idioma de respuesta: {'español' if language == 'es' else 'inglés'}\n"
            f"Intención detectada: {intent_labels}\n\n"
            f"Contexto del invitado:\n{guest_context}\n\n"
            f"Mensaje del invitado: {user_message}\n\n"
            f"Datos estructurados para la respuesta:\n{raw_text}\n\n"
            "Compón una respuesta natural y cálida usando SOLO estos datos."
        )

        composed = self.llm_client.compose(system_prompt(), user_prompt)
        if not composed:
            return raw_text
        # The model may reword the data but not add facts of its own.
        problems = find_ungrounded(composed, raw_text, user_message, guest_context)
        if problems:
            logger.warning("composer_ungrounded_reply_rejected", extra={"problems": problems})
            return raw_text
        return composed
