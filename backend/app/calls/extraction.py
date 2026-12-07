"""Turn a call transcript into structured facts without inventing any (P3-06).

An extractor (a language model in production) proposes values with a quote from the property
as evidence. ``validate_extraction`` is plain code: a fact only counts as clearly stated when
its quote really appears in what the property said; anything else stays uncertain.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Protocol

from backend.app.calls.policy import scan_agent_turns
from backend.app.calls.schemas import (
    Availability,
    CallResultData,
    Certainty,
    Fact,
    TranscriptTurn,
)
from backend.app.domain.text import normalize_text
from backend.app.integrations.llm import LLMClient

FACT_KEYS = (
    "availability",
    "room_types",
    "price",
    "booking_conditions",
    "cancellation_conditions",
    "how_to_book",
)

_AVAILABLE = {"available", "yes", "si", "disponible", "hay disponibilidad"}
_UNAVAILABLE = {"unavailable", "no", "completo", "no disponible", "no hay disponibilidad"}
_PARTIAL = {"partial", "parcial"}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# A property that hedges has not given a clear answer, whatever a quote says on its own.
_HEDGES = (
    "quiza", "quizas", "tal vez", "creo que", "supongo", "no estoy seguro", "no estoy segura",
    "no se", "puede que", "depende", "mejor llame", "mejor llamen", "aproximadamente",
    "mas o menos", "no te puedo asegurar", "no le puedo asegurar", "habria que ver",
    "tendria que consultar", "maybe", "i think", "not sure", "probably",
)  # fmt: skip


class ResultExtractor(Protocol):
    name: str

    async def extract(self, transcript: list[TranscriptTurn], language: str) -> dict[str, Any]: ...


def _property_text(transcript: list[TranscriptTurn]) -> str:
    return normalize_text(" ".join(t.text for t in transcript if t.role == "property"))


def _clean_number(token: str) -> str:
    if "." not in token and "," not in token:
        return token
    return token.replace(",", ".").rstrip("0").rstrip(".")


def _numbers(text: str) -> set[str]:
    return {_clean_number(n) for n in _NUMBER.findall(text)}


def _hedged(evidence: str, turns: list[str]) -> bool:
    """True if the turn that holds the quote, or the quote itself, hedges."""
    wanted = normalize_text(evidence)
    holders = [t for t in turns if wanted in t] or [wanted]
    return any(h in turn for turn in holders for h in _HEDGES)


def _fact(raw: Any, said: str, *, numeric: bool = False, turns: list[str] | None = None) -> Fact:
    if not isinstance(raw, dict):
        return Fact()
    value = str(raw.get("value") or "").strip()
    if not value:
        return Fact()
    evidence = str(raw.get("evidence") or "").strip()
    quoted = bool(evidence) and normalize_text(evidence) in said
    clear = raw.get("certainty") == Certainty.STATED.value and quoted
    if clear and _hedged(evidence, turns or []):
        clear = False
    if clear and numeric and not _numbers(value) <= _numbers(said):
        clear = False  # a price that was never spoken is not a stated price
    return Fact(
        value=value,
        certainty=Certainty.STATED if clear else Certainty.UNCERTAIN,
        evidence=evidence if quoted else None,
    )


def _availability(raw: Any, said: str, turns: list[str]) -> Fact:
    fact = _fact(raw, said, turns=turns)
    if fact.value is None:
        return fact
    label = normalize_text(fact.value)
    if label in _AVAILABLE:
        value = Availability.AVAILABLE
    elif label in _UNAVAILABLE:
        value = Availability.UNAVAILABLE
    elif label in _PARTIAL:
        value = Availability.PARTIAL
    else:
        return Fact(value=Availability.UNCLEAR.value, certainty=Certainty.UNCERTAIN)
    return Fact(value=value.value, certainty=fact.certainty, evidence=fact.evidence)


def validate_extraction(
    raw: dict[str, Any], transcript: list[TranscriptTurn], extractor: str
) -> CallResultData:
    """The only place a result is built. Unsupported claims are downgraded, never kept clear."""
    said = _property_text(transcript)
    spoken = [normalize_text(t.text) for t in transcript if t.role == "property"]
    flags = scan_agent_turns(transcript)
    if not said:  # nobody on the other side said anything we can rely on
        return CallResultData(extractor=extractor, policy_flags=flags)
    facts: dict[str, Fact] = {
        key: _fact(raw.get(key), said, numeric=(key == "price"), turns=spoken)
        for key in FACT_KEYS
        if key != "availability"
    }
    return CallResultData(
        availability=_availability(raw.get("availability"), said, spoken),
        **facts,
        notes=str(raw["notes"]).strip() or None if raw.get("notes") else None,
        policy_flags=flags,
        extractor=extractor,
    )


_SYSTEM = """\
Eres un analista. Recibes la transcripción de una llamada de un asistente automático a un \
alojamiento. Extrae SOLO lo que el ALOJAMIENTO dijo. Nunca inventes ni completes datos.

Devuelve únicamente un JSON con estas claves: availability, room_types, price, \
booking_conditions, cancellation_conditions, how_to_book, notes. Cada una (menos notes) es \
{"value": texto o null, "certainty": "stated"|"uncertain"|"unknown", "evidence": cita LITERAL \
de lo que dijo el alojamiento}. En availability, value es "available", "unavailable", \
"partial" o "unclear". Usa "stated" solo si lo dijeron con claridad; si dudan, es parcial o no \
estás seguro, usa "uncertain". Si no se habló de ello, value null y certainty "unknown"."""


class LLMResultExtractor:
    name = "llm"

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm = llm_client

    async def extract(self, transcript: list[TranscriptTurn], language: str) -> dict[str, Any]:
        lines = [
            f"{'ALOJAMIENTO' if t.role == 'property' else 'ASISTENTE'}: {t.text}"
            for t in transcript
        ]
        answer = await asyncio.to_thread(self._llm.compose, _SYSTEM, "\n".join(lines))
        if not answer:
            return {}
        match = re.search(r"\{.*\}", answer, flags=re.DOTALL)  # tolerate code fences
        try:
            parsed = json.loads(match.group(0)) if match else {}
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
