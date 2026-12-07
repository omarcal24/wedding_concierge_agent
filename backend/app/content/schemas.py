"""The shape of every file in a wedding folder. Unknown keys are errors, to catch typos."""

from __future__ import annotations

import datetime as dt
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Language = Literal["es", "en"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Text(_Strict):
    """A guest-facing text in both languages."""

    es: str = Field(min_length=1)
    en: str = Field(min_length=1)

    def get(self, language: str) -> str:
        return self.en if language == "en" else self.es


# ── wedding.yaml ────────────────────────────────────────────────────────────


class Assistant(_Strict):
    name: str = Field(min_length=2)
    emoji: str = "💬"


class Dates(_Strict):
    wedding: dt.date
    pre_wedding: dt.date | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Dates:
        if self.pre_wedding and self.pre_wedding > self.wedding:
            raise ValueError("pre_wedding must not be after the wedding")
        return self


class Languages(_Strict):
    default: Language = "es"
    supported: list[Language] = Field(default=["es", "en"], min_length=1)

    @model_validator(mode="after")
    def _default_is_supported(self) -> Languages:
        if self.default not in self.supported:
            raise ValueError("the default language must be one of the supported languages")
        return self


class Venue(_Strict):
    name: str = Field(min_length=1)
    address: str = Field(min_length=1)
    town: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)  # other ways guests name the venue
    map_url: str | None = None
    parking_notes: str | None = None
    notes: str | None = None


class BaseTown(_Strict):
    """Where most guests stay and travel to."""

    name: str = Field(min_length=1)
    short_name: str = Field(min_length=1)
    aliases: list[str] = Field(min_length=1)  # how guests write it
    not_to_confuse_with: str | None = None


class Region(_Strict):
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)


class Bus(_Strict):
    """The couple's bus. Leave ``bus`` out of wedding.yaml if there is none."""

    pickup: str = Field(min_length=1)
    other_stops: list[str] = Field(default_factory=list)


class Rsvp(_Strict):
    opens_on: dt.date
    opens_label: Text  # "a principios de febrero" / "in early February"

    def is_open(self, today: dt.date | None = None) -> bool:
        return (today or dt.date.today()) >= self.opens_on


class Travel(_Strict):
    search_from: dt.date  # live searches are refused outside this window
    search_until: dt.date
    gateway_cities: list[str] = Field(min_length=1)  # airports guests fly into
    rail_station: str | None = None  # nearest Renfe station; None turns rail guidance off
    return_cities: list[str] = Field(min_length=1)  # where a return search may start
    return_area: Text  # how to describe those cities

    @model_validator(mode="after")
    def _ordered(self) -> Travel:
        if self.search_until < self.search_from:
            raise ValueError("search_until must not be before search_from")
        return self


class WeddingFile(_Strict):
    couple: list[str] = Field(min_length=2, max_length=2)
    assistant: Assistant
    dates: Dates
    languages: Languages = Field(default_factory=Languages)
    timezone: str = "Europe/Madrid"
    country: str = "Spain"
    country_code: str = Field(default="ES", min_length=2, max_length=2)
    emergency_number: str = "112"
    venue: Venue
    base_town: BaseTown
    region: Region
    bus: Bus | None = None
    rsvp: Rsvp
    travel: Travel
    key_facts: list[str] = Field(default_factory=list)  # told to the reply-wording model

    def rsvp_is_open(self) -> bool:
        """Judged by the date where the wedding is, not where the server runs."""
        return self.rsvp.is_open(dt.datetime.now(ZoneInfo(self.timezone)).date())

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
        return value

    @model_validator(mode="after")
    def _window_holds_the_wedding(self) -> WeddingFile:
        if not self.travel.search_from <= self.dates.wedding <= self.travel.search_until:
            raise ValueError("travel.search_from..search_until must include the wedding date")
        return self


# ── events.yaml ─────────────────────────────────────────────────────────────


class EventItem(_Strict):
    code: str
    name: str
    type: Literal["wedding", "pre_wedding", "other"]
    day: Literal["wedding", "pre_wedding"] | dt.date
    start_time: dt.time | None = None
    end_time: dt.time | None = None
    at_venue: bool = False
    description: str | None = None
    dress_guidance: str | None = None
    status: str = "confirmed"


class TransportItem(_Strict):
    type: str
    direction: str
    pickup_name: str
    pickup_address: str | None = None
    pickup_time: dt.datetime | None = None
    destination_name: str
    destination_address: str | None = None
    notes: str | None = None
    status: str = "confirmed"


class EventsFile(_Strict):
    events: list[EventItem] = Field(min_length=1)
    transport: list[TransportItem] = Field(default_factory=list)
    pending_times_note: Text  # shown while a bus has no pickup time

    @model_validator(mode="after")
    def _consistent(self) -> EventsFile:
        codes = [event.code for event in self.events]
        if len(codes) != len(set(codes)):
            raise ValueError("event codes must be unique")
        if sum(event.type == "wedding" for event in self.events) != 1:
            raise ValueError("exactly one event must have type 'wedding'")
        return self


# ── routes.yaml ─────────────────────────────────────────────────────────────


class RouteItem(_Strict):
    origin: str
    title: str
    mode: Literal["avión+coche", "coche", "bus", "tren+coche", "avión", "tren"]
    rank: int = Field(ge=1)
    summary: str
    steps: list[str] = Field(default_factory=list)
    tradeoffs: str | None = None
    suitable_for: str | None = None


class RoutesFile(_Strict):
    origin_aliases: dict[str, str] = Field(default_factory=dict)  # "london": "Londres"
    no_route: Text  # may use {origin}
    routes: list[RouteItem] = Field(default_factory=list)


# ── accommodations.yaml ─────────────────────────────────────────────────────


class AccommodationItem(_Strict):
    name: str
    town: str
    address: str | None = None
    phone: str | None = None
    website_url: str | None = None
    booking_url: str | None = None
    distance_note: str | None = None
    priority: int | None = None
    notes: str | None = None


class AccommodationsFile(_Strict):
    base_town_intro: Text
    elsewhere_note: Text
    options: list[AccommodationItem] = Field(default_factory=list)


# ── places.yaml ─────────────────────────────────────────────────────────────


class DestinationItem(_Strict):
    slug: str = Field(pattern=r"^[a-z0-9-]+$")
    name: str
    distance_note: str
    summary_es: str
    summary_en: str
    car_note_es: str
    car_note_en: str
    highlights_es: str
    highlights_en: str
    gastronomy_es: str
    gastronomy_en: str
    restaurants_es: str
    restaurants_en: str
    duration_note_es: str
    duration_note_en: str


class AttractionItem(_Strict):
    name: str
    category: str
    town: str
    description: str
    suitable_without_car: bool | None = None
    suggested_duration_minutes: int | None = None


class PlacesFile(_Strict):
    destinations: list[DestinationItem] = Field(default_factory=list)  # base town first
    attractions: list[AttractionItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _slugs(self) -> PlacesFile:
        slugs = [item.slug for item in self.destinations]
        if len(slugs) != len(set(slugs)):
            raise ValueError("destination slugs must be unique")
        if "region" in slugs:
            raise ValueError("'region' is reserved and cannot be a destination slug")
        return self


# ── faqs.yaml ───────────────────────────────────────────────────────────────


class FaqItem(_Strict):
    category: str
    question: str
    answer_es: str
    answer_en: str


class FaqsFile(_Strict):
    faqs: list[FaqItem] = Field(default_factory=list)


# ── topics.yaml ─────────────────────────────────────────────────────────────

ReplyName = Literal[
    "boda",
    "preboda",
    "horario",
    "ubicacion",
    "menu",
    "transporte",
    "otros",
    "rsvp_closed",
    "rsvp_open",
]


class Replies(_Strict):
    """Fixed answers to the bot commands."""

    boda: Text
    preboda: Text
    horario: Text
    ubicacion: Text
    menu: Text
    transporte: Text
    otros: Text
    rsvp_closed: Text
    rsvp_open: Text


class TopicItem(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    description: str  # what the model is told this topic covers
    pattern: str  # regular expression over lowercase text without accents
    answer: Text | None = None
    reply: ReplyName | None = None  # reuse a command reply instead of an answer
    answer_after_rsvp_opens: Text | None = None

    @model_validator(mode="after")
    def _one_source(self) -> TopicItem:
        if (self.answer is None) == (self.reply is None):
            raise ValueError(f"topic {self.id!r} needs exactly one of 'answer' or 'reply'")
        return self


class TopicsFile(_Strict):
    replies: Replies
    topics: list[TopicItem] = Field(default_factory=list)  # the first match wins

    @model_validator(mode="after")
    def _unique(self) -> TopicsFile:
        ids = [topic.id for topic in self.topics]
        if len(ids) != len(set(ids)):
            raise ValueError("topic ids must be unique")
        return self
