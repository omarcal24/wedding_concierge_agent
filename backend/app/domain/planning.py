"""Deterministic comparison and formatting of travel alternatives (FR-P2-PLAN-02/03/04).

Pure functions: no I/O, no LLM. Live values arrive already normalized and carry
their provenance so the response can say where and when they were retrieved.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Alternative:
    label: str
    duration_minutes: int
    needs_car: bool
    sources: tuple[str, ...]
    fetched_at: datetime
    transfers: int | None = None
    price: Decimal | None = None
    currency: str | None = None
    from_cache: bool = False
    stops_detail: str | None = None  # "1 escala en Madrid (2h 30min)"; replaces the bare count
    tag: str | None = None  # "la más rápida" / "la más barata" when one route shows two options


def rank(alternatives: list[Alternative], has_car: bool | None) -> list[Alternative]:
    """Order by suitability: options needing a car sink if the guest has none."""
    return sorted(
        alternatives,
        key=lambda a: (a.needs_car and has_car is False, a.duration_minutes, a.label),
    )


def format_duration(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins:02d}min"
    return f"{hours}h" if hours else f"{mins}min"


def tradeoffs(ranked: list[Alternative], has_car: bool | None, language: str) -> list[str]:
    """Explain meaningful differences between alternatives; empty for a single option."""
    if len(ranked) < 2:
        return []
    es = language != "en"
    lines: list[str] = []
    # One route can appear twice (its fastest and its cheapest option): then the tag says which.
    repeated = {a.label for a in ranked if sum(b.label == a.label for b in ranked) > 1}

    def name(alt: Alternative) -> str:
        return f"{alt.label} ({alt.tag})" if alt.tag and alt.label in repeated else alt.label

    fastest = min(ranked, key=lambda a: a.duration_minutes)
    others = [a for a in ranked if a.label != fastest.label]  # never compare a route with itself
    slowest = max(others, key=lambda a: a.duration_minutes) if others else fastest
    if fastest.duration_minutes != slowest.duration_minutes:
        diff = format_duration(slowest.duration_minutes - fastest.duration_minutes)
        lines.append(
            f"Más rápida: {name(fastest)} (unos {diff} menos que {name(slowest)})."
            if es
            else f"Fastest: {name(fastest)} (about {diff} less than {name(slowest)})."
        )

    priced = [a for a in ranked if a.price is not None]
    if len(priced) >= 2:
        cheapest = min(priced, key=lambda a: a.price or Decimal(0))
        lines.append(
            f"Más barata según el proveedor: {name(cheapest)}."
            if es
            else f"Cheapest according to the provider: {name(cheapest)}."
        )

    with_transfers = [a for a in ranked if a.transfers is not None]
    if len(with_transfers) >= 2:
        fewest = min(with_transfers, key=lambda a: a.transfers or 0)
        most = max(with_transfers, key=lambda a: a.transfers or 0)
        if fewest.transfers != most.transfers:
            lines.append(
                f"Menos escalas o trasbordos: {name(fewest)}."
                if es
                else f"Fewest stops or transfers: {name(fewest)}."
            )

    if has_car is False and any(a.needs_car for a in ranked):
        lines.append(
            "Las opciones que requieren coche implican alquilar uno."
            if es
            else "Options that need a car mean renting one."
        )
    elif has_car is True and any(a.needs_car for a in ranked):
        lines.append(
            "Tener coche te da flexibilidad en el último tramo."
            if es
            else "Having a car gives you flexibility for the last leg."
        )
    return lines


def _stops_text(stops: int, language: str) -> str:
    if language == "en":
        return "direct" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
    return "directo" if stops == 0 else f"{stops} escala{'s' if stops > 1 else ''}"


def format_alternative(alt: Alternative, language: str) -> str:
    title = f"{alt.label} ({alt.tag})" if alt.tag else alt.label
    parts = [f"{title}: ~{format_duration(alt.duration_minutes)}"]
    if alt.stops_detail:
        parts.append(alt.stops_detail)
    elif alt.transfers is not None:
        parts.append(_stops_text(alt.transfers, language))
    if alt.price is not None and alt.currency:
        parts.append(f"{alt.price} {alt.currency}")
    return "- " + ", ".join(parts)


def format_provenance(
    sources: list[str], fetched_at: datetime, from_cache: bool, language: str
) -> str:
    stamp = fetched_at.strftime("%Y-%m-%d %H:%M UTC")
    names = ", ".join(sorted(set(sources)))
    if language == "en":
        cached = " (cached)" if from_cache else ""
        return f"Live data from {names}, retrieved {stamp}{cached}."
    cached = " (en caché)" if from_cache else ""
    return f"Datos en vivo de {names}, consultados {stamp}{cached}."
