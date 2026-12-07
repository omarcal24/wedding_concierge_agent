"""Read and validate a wedding folder.

Texts may use placeholders such as ``{venue_name}`` or ``{wedding_date}``, filled from
wedding.yaml, so each fact is written once. Only ``{lowercase_names}`` are placeholders, so
regular expression quantifiers like ``{0,2}`` are left alone. A mistake anywhere raises
``WeddingContentError`` naming the file and the field.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from backend.app.content.formatting import long_date
from backend.app.content.schemas import (
    AccommodationsFile,
    EventsFile,
    FaqsFile,
    PlacesFile,
    Replies,
    RoutesFile,
    Text,
    TopicItem,
    TopicsFile,
    WeddingFile,
)
from backend.app.core.config import get_settings
from backend.app.domain.airports import airport_codes
from backend.app.domain.text import normalize_text

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_RUNTIME = {"origin"}  # filled when the reply is written, not when the file is read


class WeddingContentError(ValueError):
    """The wedding folder is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Topic:
    id: str
    description: str  # what the model is told this topic covers
    pattern: re.Pattern[str]  # matched against normalized (lowercase, unaccented) text
    text: Text
    text_after_rsvp_opens: Text | None
    wedding: WeddingFile

    def answer(self, language: str) -> str:
        if self.text_after_rsvp_opens and self.wedding.rsvp_is_open():
            return self.text_after_rsvp_opens.get(language)
        return self.text.get(language)


@dataclass(frozen=True)
class WeddingContent:
    directory: Path
    wedding: WeddingFile
    events: EventsFile
    routes: RoutesFile
    accommodations: AccommodationsFile
    places: PlacesFile
    faqs: FaqsFile
    topics_file: TopicsFile
    topics: tuple[Topic, ...]

    @property
    def couple_es(self) -> str:
        return " y ".join(self.wedding.couple)

    @property
    def couple_en(self) -> str:
        return " and ".join(self.wedding.couple)

    @property
    def base_aliases(self) -> tuple[str, ...]:
        base = self.wedding.base_town
        names = [*base.aliases, base.name, base.short_name]
        return tuple(dict.fromkeys(normalize_text(name) for name in names))

    @property
    def base_pattern(self) -> str:
        """A regex group matching any way of writing the base town (normalized text)."""
        return _alternation(self.base_aliases)

    @property
    def venue_aliases(self) -> tuple[str, ...]:
        names = [*self.wedding.venue.aliases, self.wedding.venue.name]
        return tuple(dict.fromkeys(normalize_text(name) for name in names))

    def topic(self, topic_id: str) -> Topic | None:
        return next((topic for topic in self.topics if topic.id == topic_id), None)


def _alternation(names: tuple[str, ...]) -> str:
    ordered = sorted(names, key=len, reverse=True)  # longest first, so it wins
    return "(?:" + "|".join(re.escape(name) for name in ordered) + ")"


def _values(wedding: WeddingFile, language: str) -> dict[str, str]:
    english = language == "en"
    values = {
        "couple": (" and " if english else " y ").join(wedding.couple),
        "assistant": wedding.assistant.name,
        "assistant_emoji": wedding.assistant.emoji,
        "wedding_date": long_date(wedding.dates.wedding, language),
        "venue_name": wedding.venue.name,
        "venue_address": wedding.venue.address,
        "venue_town": wedding.venue.town,
        "base_town": wedding.base_town.name,
        "base_town_short": wedding.base_town.short_name,
        "region": wedding.region.name,
        "rsvp_opens": wedding.rsvp.opens_label.get(language),
        "emergency_number": wedding.emergency_number,
    }
    if wedding.dates.pre_wedding:
        values["prewedding_date"] = long_date(wedding.dates.pre_wedding, language)
    if wedding.bus:
        values["bus_pickup"] = wedding.bus.pickup
        values["bus_stops"] = ", ".join(wedding.bus.other_stops)
    return values


def _render(node: Any, wedding: WeddingFile, language: str, where: str) -> Any:
    """Fill placeholders in every string; keys ``en`` / ``*_en`` are filled in English."""
    if isinstance(node, dict):
        rendered = {}
        for key, value in node.items():
            lang = language
            if key == "en" or str(key).endswith("_en"):
                lang = "en"
            elif key == "es" or str(key).endswith("_es"):
                lang = "es"
            if key == "pattern":
                rendered[key] = value  # filled separately, with escaping
            else:
                rendered[key] = _render(value, wedding, lang, f"{where}.{key}")
        return rendered
    if isinstance(node, list):
        return [_render(v, wedding, language, f"{where}[{i}]") for i, v in enumerate(node)]
    if not isinstance(node, str):
        return node
    values = _values(wedding, language)

    def fill(match: re.Match[str]) -> str:
        name = match[1]
        if name in _RUNTIME:
            return match[0]
        if name not in values:
            raise WeddingContentError(f"{where}: unknown placeholder {match[0]}")
        return values[name]

    return _PLACEHOLDER.sub(fill, node)


def _read(directory: Path, name: str) -> dict[str, Any]:
    path = directory / name
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise WeddingContentError(f"{path}: cannot be read ({exc.strerror})") from exc
    except yaml.YAMLError as exc:
        raise WeddingContentError(f"{path}: not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise WeddingContentError(f"{path}: must be a mapping of keys to values")
    return data


def _validate[Model: BaseModel](model: type[Model], data: dict[str, Any], path: Path) -> Model:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = "\n".join(
            f"  {'.'.join(str(p) for p in error['loc']) or '(file)'}: {error['msg']}"
            for error in exc.errors()
        )
        raise WeddingContentError(f"{path} is invalid:\n{problems}") from exc


def _compile(
    item: TopicItem, parts: dict[str, str], replies: Replies, wedding: WeddingFile, path: Path
) -> Topic:
    def fill(match: re.Match[str]) -> str:
        if match[1] not in parts:
            raise WeddingContentError(
                f"{path}: topic {item.id!r}: unknown placeholder {match[0]} in pattern"
            )
        return parts[match[1]]

    try:
        pattern = re.compile(_PLACEHOLDER.sub(fill, item.pattern))
    except re.error as exc:
        raise WeddingContentError(f"{path}: topic {item.id!r}: bad pattern: {exc}") from exc
    text = item.answer or getattr(replies, item.reply or "")
    return Topic(item.id, item.description, pattern, text, item.answer_after_rsvp_opens, wedding)


def resolve_directory(directory: str | Path) -> Path:
    """Relative paths are read from the working directory, then from the repository root."""
    path = Path(directory)
    if path.is_absolute() or path.is_dir():
        return path.resolve()
    return Path(__file__).resolve().parents[3] / path


def load_content(directory: str | Path) -> WeddingContent:
    folder = resolve_directory(directory)
    if not folder.is_dir():
        raise WeddingContentError(f"WEDDING_DIR {str(directory)!r} is not a folder")
    wedding = _validate(WeddingFile, _read(folder, "wedding.yaml"), folder / "wedding.yaml")
    for city in wedding.travel.return_cities:
        if airport_codes(city) is None:
            raise WeddingContentError(
                f"{folder / 'wedding.yaml'}: travel.return_cities: no airport is known for {city!r}"
            )

    def load[Model: BaseModel](model: type[Model], name: str) -> Model:
        data = _render(_read(folder, name), wedding, wedding.languages.default, name)
        return _validate(model, data, folder / name)

    events = load(EventsFile, "events.yaml")
    if any(e.day == "pre_wedding" for e in events.events) and not wedding.dates.pre_wedding:
        raise WeddingContentError("events.yaml uses day: pre_wedding, but dates has none")
    topics_file = load(TopicsFile, "topics.yaml")

    base = wedding.base_town
    venue = wedding.venue
    parts = {
        "assistant": re.escape(normalize_text(wedding.assistant.name)),
        "base": _alternation(
            tuple({normalize_text(n) for n in [*base.aliases, base.name, base.short_name]})
        ),
        "venue": _alternation(tuple({normalize_text(n) for n in [*venue.aliases, venue.name]})),
    }
    topics = tuple(
        _compile(t, parts, topics_file.replies, wedding, folder / "topics.yaml")
        for t in topics_file.topics
    )

    return WeddingContent(
        directory=folder,
        wedding=wedding,
        events=events,
        routes=load(RoutesFile, "routes.yaml"),
        accommodations=load(AccommodationsFile, "accommodations.yaml"),
        places=load(PlacesFile, "places.yaml"),
        faqs=load(FaqsFile, "faqs.yaml"),
        topics_file=topics_file,
        topics=topics,
    )


@lru_cache(maxsize=4)
def _cached(directory: str) -> WeddingContent:
    return load_content(directory)


def get_content() -> WeddingContent:
    """The configured wedding, read once per process."""
    return _cached(get_settings().wedding_dir)
