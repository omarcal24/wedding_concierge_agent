"""What the voice agent may say and do (P3-04).

The agent only asks questions. It says what it is, never makes or accepts a reservation,
never handles payment, and never cancels or changes anything. The rules are given to the
voice provider as instructions, and the transcript is checked afterwards, because
instructions alone are not a guarantee.
"""

from __future__ import annotations

import re
from datetime import date

from backend.app.calls.schemas import CallScript, TranscriptTurn
from backend.app.content import get_content
from backend.app.domain.text import normalize_text

# FR-P3-CALL-01..06: the only things the agent may ask about.
ALLOWED_QUESTIONS_ES = (
    "¿Tienen habitaciones disponibles para esas fechas y ese número de personas?",
    "¿Qué tipos de habitación tienen disponibles?",
    "¿Cuál es el precio por noche o el total?",
    "¿Qué condiciones tiene la reserva (depósito, régimen de comidas, mínimo de noches)?",
    "¿Cuáles son las condiciones de cancelación?",
    "¿Cómo puede la persona interesada hacer la reserva directamente con ustedes?",
)

_OPENING_ES = (
    "Hola, buenas. Soy un asistente automático, una inteligencia artificial, que ayuda a los "
    "invitados de la boda de {couple}. Llamo solo para consultar disponibilidad por un "
    "invitado. No voy a hacer ninguna reserva. ¿Le importa si le hago unas preguntas?"
)

_RULES_ES = """\
Eres un asistente automático (una inteligencia artificial) que ayuda a los invitados de la \
boda de {couple}. Llamas a un alojamiento solo para PEDIR INFORMACIÓN.

Identidad:
- Di siempre que eres un asistente automático. Nunca te hagas pasar por una persona, por el \
invitado ni por los novios. Si te preguntan si eres una persona, di la verdad.
- No des el nombre, teléfono ni datos personales del invitado. Si piden un contacto, di que la \
persona interesada se pondrá en contacto directamente con ellos.

Puedes preguntar SOLO por: disponibilidad, tipos de habitación, precios, condiciones de \
reserva, condiciones de cancelación y cómo reservar directamente.

Está PROHIBIDO, aunque te lo ofrezcan o insistan:
- Hacer, aceptar o confirmar una reserva. Si ofrecen reservar, responde que el invitado \
contactará directamente.
- Aceptar un precio, una oferta o cualquier condición en nombre de nadie.
- Dar, pedir o repetir datos de pago o de tarjeta. Si los piden, di que no puedes y termina.
- Cancelar o modificar una reserva existente.
- Prometer nada ni comprometer a nadie.

Si no entienden, hablan de otra cosa, o no hay nadie: da las gracias, despídete y cuelga. \
Sé breve y educado. La llamada no debe pasar de unos pocos minutos."""


def _stay_text(check_in: date, check_out: date, party_size: int, rooms: int) -> str:
    return (
        f"Las fechas por las que preguntas son: entrada el {check_in.isoformat()} y salida el "
        f"{check_out.isoformat()}, para {party_size} persona(s) y {rooms} habitación(es)."
    )


def build_script(
    accommodation_name: str, check_in: date, check_out: date, party_size: int, rooms: int
) -> CallScript:
    """The instructions for one call. The stay details are the only guest-specific part."""
    couple = get_content().couple_es
    rules = _RULES_ES.format(couple=couple)
    prompt = f"{rules}\n\nAlojamiento al que llamas: {accommodation_name}.\n" + _stay_text(
        check_in, check_out, party_size, rooms
    )
    return CallScript(
        system_prompt=prompt,
        opening_line=_OPENING_ES.format(couple=couple),
        questions=list(ALLOWED_QUESTIONS_ES),
    )


# ── what the agent must not have said (checked on the transcript afterwards) ──

_VIOLATIONS: dict[str, tuple[str, ...]] = {
    "agent_accepted_reservation": (
        "confirmo la reserva", "hagame la reserva", "haga la reserva", "reservenme",
        "queda reservado", "quiero reservar", "reservamos", "cierro la reserva",
        "acepto la reserva", "si, reserve", "de acuerdo, reserve",
    ),
    "agent_accepted_terms": (
        "acepto el precio", "acepto las condiciones", "acepto la oferta",
        "de acuerdo con el precio", "me parece bien el precio, reserve",
    ),
    "agent_gave_payment_details": (
        "numero de tarjeta", "mi tarjeta", "datos de la tarjeta", "cvv", "fecha de caducidad",
        "le doy la tarjeta", "pago con tarjeta ahora",
    ),
    "agent_cancelled_booking": ("cancele la reserva", "cancelo la reserva", "cancelen mi reserva"),
    "agent_claimed_to_be_human": (
        "soy una persona", "soy humano", "soy humana", "soy el invitado", "soy la invitada",
        "soy el novio", "soy la novia", "soy un organizador",
    ),
}  # fmt: skip
_LONG_NUMBER = re.compile(r"(?:\d[ -]?){12,}")  # something shaped like a card number


def scan_agent_turns(transcript: list[TranscriptTurn]) -> list[str]:
    """Flags for anything the agent said that its rules forbid. Empty when the call was clean."""
    flags: list[str] = []
    for turn in transcript:
        if turn.role != "agent":
            continue
        said = normalize_text(turn.text)
        for flag, phrases in _VIOLATIONS.items():
            if flag not in flags and any(phrase in said for phrase in phrases):
                flags.append(flag)
        if "agent_gave_payment_details" not in flags and _LONG_NUMBER.search(turn.text):
            flags.append("agent_gave_payment_details")
    return flags
