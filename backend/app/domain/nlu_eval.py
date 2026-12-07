"""Score a query reader against the wedding's nlu_cases.yaml."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from backend.app.content import get_content
from backend.app.domain.intents import DestinationRef, GuestQuery, Intent, PreviousTurn
from backend.app.domain.understanding import WeddingContext


def eval_destinations() -> list[DestinationRef]:
    """The wedding's destinations, so the evaluation does not need a database."""
    return [DestinationRef(d.slug, d.name) for d in get_content().places.destinations]


def eval_wedding() -> WeddingContext:
    """What the LLM reader is told about the venue, as the bot does."""
    venue = get_content().wedding.venue
    return WeddingContext(venue_name=venue.name, venue_town=venue.town)


Reader = Callable[[str, list[DestinationRef], PreviousTurn | None], GuestQuery]


@dataclass(frozen=True, slots=True)
class Case:
    """A message and its expected reading. `intents` and `topics` list every right answer."""

    text: str
    intents: tuple[Intent, ...]
    topics: tuple[str, ...] = ()
    destination: str | None = None
    aspect: str | None = None
    preference: str | None = None
    previous: PreviousTurn | None = None
    llm_only: bool = False


@dataclass(slots=True)
class Report:
    total: int = 0
    passed: int = 0
    failures: list[tuple[Case, list[str]]] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.passed / self.total if self.total else 1.0


def _many(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    return tuple(value) if isinstance(value, list) else (value,)


def load_cases(path: Path | None = None) -> list[Case]:
    path = path or get_content().directory / "nlu_cases.yaml"
    raw: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = []
    for item in raw:
        previous = None
        if prev := item.get("previous"):
            previous = PreviousTurn(
                text=prev["text"],
                intents=[Intent(prev["intent"])],
                destination=prev.get("destination"),
                aspect=prev.get("aspect", "all"),
            )
        cases.append(
            Case(
                text=item["text"],
                intents=tuple(Intent(i) for i in _many(item["intent"])),
                topics=_many(item.get("topic")),
                destination=item.get("destination"),
                aspect=item.get("aspect"),
                preference=item.get("preference"),
                previous=previous,
                llm_only=bool(item.get("llm_only", False)),
            )
        )
    return cases


def check(case: Case, query: GuestQuery) -> list[str]:
    """What the reading got wrong, as short messages; empty when it is right."""
    problems = []
    main = query.intents[0]
    if main not in case.intents:
        problems.append(f"intent {main} not in {[str(i) for i in case.intents]}")
    elif main == Intent.FAQ and case.topics and query.topic_id not in case.topics:
        problems.append(f"topic {query.topic_id} not in {list(case.topics)}")
    if case.destination is not None and query.destination != case.destination:
        problems.append(f"destination {query.destination} != {case.destination}")
    if case.aspect is not None and query.aspect != case.aspect:
        problems.append(f"aspect {query.aspect} != {case.aspect}")
    if case.preference is not None and query.preference != case.preference:
        problems.append(f"preference {query.preference} != {case.preference}")
    return problems


def evaluate(read: Reader, cases: list[Case]) -> Report:
    report = Report()
    destinations = eval_destinations()
    for case in cases:
        report.total += 1
        problems = check(case, read(case.text, destinations, case.previous))
        if problems:
            report.failures.append((case, problems))
        else:
            report.passed += 1
    return report
