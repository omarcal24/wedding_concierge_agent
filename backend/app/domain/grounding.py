"""Deterministic check that model-written text only states facts that were supplied.

The composer may reword structured data, but it must not add numbers, flights or
airlines of its own (the model is never a factual source). Anything it adds that is
absent from the sources is reported here so the caller can fall back to the verified text.
"""

from __future__ import annotations

import re

from backend.app.domain.text import normalize_text

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")

# Travel facts a model tends to make up. Flagged only when the sources do not contain them.
_TRAVEL_CLAIMS = (
    "vuelo directo", "vuelos directos", "sin escala", "con escala", "escala en", "escalas",
    "direct flight", "non-stop", "nonstop", "layover", "connecting flight", "stopover",
    "iberia", "vueling", "ryanair", "air europa", "easyjet", "lufthansa", "klm", "air france",
    "british airways", "tap portugal", "latam", "avianca", "american airlines",
    "delta", "united airlines", "emirates", "turkish airlines", "binter",
    "barajas", "el prat", "heathrow", "charles de gaulle", "fiumicino",
)  # fmt: skip

_WEDDING_CLAIMS = (
    "formal de boda",
    "vestimenta formal",
    "traje",
    "corbata",
    "etiqueta",
    "vestido largo",
    "vestido cocktail",
    "vestido coctel",
    "cocktail",
    "elegante",
    "formal attire",
    "black tie",
    "semi-formal",
    "dress code formal",
    "codigo de vestimenta formal",
    "formal wedding",
    "smart casual",
)

_IATA_IN_PARENS = re.compile(r"\(([A-Z]{3})\)")


def _canonical_number(token: str) -> str:
    token = token.replace(",", ".")
    if "." in token:
        whole, _, fraction = token.partition(".")
        fraction = fraction.rstrip("0")
        return f"{int(whole)}.{fraction}" if fraction else str(int(whole))
    return str(int(token))


def _numbers(text: str) -> set[str]:
    return {_canonical_number(m) for m in _NUMBER.findall(text)}


def find_ungrounded(composed: str, *sources: str) -> list[str]:
    """Numbers and travel claims in ``composed`` that none of ``sources`` contain."""
    source_text = " ".join(sources)
    problems: list[str] = []

    known_numbers = _numbers(source_text)
    for number in sorted(_numbers(composed) - known_numbers):
        problems.append(f"number:{number}")

    composed_norm, source_norm = normalize_text(composed), normalize_text(source_text)
    for claim in _TRAVEL_CLAIMS:
        if claim in composed_norm and claim not in source_norm:
            problems.append(f"claim:{claim}")

    for claim in _WEDDING_CLAIMS:
        if claim in composed_norm and claim not in source_norm:
            problems.append(f"wedding:{claim}")

    for code in _IATA_IN_PARENS.findall(composed):
        if code not in source_text:
            problems.append(f"airport:{code}")
    return problems
