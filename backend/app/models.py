from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base, TimestampMixin

# Re-export Destination so seed.py and other modules can import it from here.
__all__ = [
    "Guest",
    "Venue",
    "Event",
    "TransportOption",
    "CuratedRoute",
    "Accommodation",
    "Attraction",
    "Destination",
    "FAQ",
    "Conversation",
    "Escalation",
    "AllowedUser",
    "CallRequest",
    "CallAttempt",
    "CallEvent",
    "CallResult",
]


class Guest(TimestampMixin, Base):
    __tablename__ = "guests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_user_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(255))
    preferred_language: Mapped[str | None] = mapped_column(String(8))
    origin: Mapped[str | None] = mapped_column(String(255))
    party_size: Mapped[int | None] = mapped_column(Integer)
    travel_date: Mapped[date | None] = mapped_column(Date)  # day the guest leaves their origin
    arrival_date: Mapped[date | None] = mapped_column(Date)
    departure_date: Mapped[date | None] = mapped_column(Date)  # day the return trip starts
    return_origin: Mapped[str | None] = mapped_column(
        String(255)
    )  # None: returns from the base town
    has_car: Mapped[bool | None] = mapped_column(Boolean)
    accommodation_status: Mapped[str | None] = mapped_column(String(64))
    accommodation_name: Mapped[str | None] = mapped_column(String(255))
    rsvp_status: Mapped[str | None] = mapped_column(String(64))
    # Proposed dates awaiting the guest's confirmation (JSON); never read as profile facts.
    pending_profile: Mapped[str | None] = mapped_column(Text)

    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="guest", cascade="all, delete-orphan"
    )
    escalations: Mapped[list[Escalation]] = relationship(
        back_populates="guest", cascade="all, delete-orphan"
    )


class Venue(TimestampMixin, Base):
    __tablename__ = "venues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str] = mapped_column(String(500), nullable=False)
    town: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    map_url: Mapped[str | None] = mapped_column(String(1000))
    parking_notes: Mapped[str | None] = mapped_column(Text)
    organizer_notes: Mapped[str | None] = mapped_column(Text)

    events: Mapped[list[Event]] = relationship(back_populates="venue")


class Event(TimestampMixin, Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("code", name="uq_events_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"))
    description: Mapped[str | None] = mapped_column(Text)
    dress_guidance: Mapped[str | None] = mapped_column(Text)
    organizer_notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(64), default="confirmed", nullable=False)

    venue: Mapped[Venue | None] = relationship(back_populates="events")
    transport_options: Mapped[list[TransportOption]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class TransportOption(TimestampMixin, Base):
    __tablename__ = "transport_options"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), nullable=False)
    transport_type: Mapped[str] = mapped_column(String(64), nullable=False)
    direction: Mapped[str] = mapped_column(String(64), nullable=False)
    pickup_name: Mapped[str] = mapped_column(String(255), nullable=False)
    pickup_address: Mapped[str | None] = mapped_column(String(500))
    pickup_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    destination_name: Mapped[str] = mapped_column(String(255), nullable=False)
    destination_address: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(64), default="confirmed", nullable=False)

    event: Mapped[Event] = relationship(back_populates="transport_options")


class CuratedRoute(TimestampMixin, Base):
    __tablename__ = "curated_routes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    origin_label: Mapped[str] = mapped_column(String(255), nullable=False)
    destination_label: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    transport_mode: Mapped[str] = mapped_column(String(64), nullable=False)
    recommendation_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    steps: Mapped[list[str] | dict[str, Any] | None] = mapped_column(JSON)
    tradeoffs: Mapped[str | None] = mapped_column(Text)
    suitable_for: Mapped[str | None] = mapped_column(Text)
    booking_links: Mapped[dict[str, Any] | list[dict[str, Any]] | None] = mapped_column(JSON)
    last_reviewed_at: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Accommodation(TimestampMixin, Base):
    __tablename__ = "accommodations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    town: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(String(500))
    phone: Mapped[str | None] = mapped_column(String(64))
    website_url: Mapped[str | None] = mapped_column(String(1000))
    booking_url: Mapped[str | None] = mapped_column(String(1000))
    approximate_distance_note: Mapped[str | None] = mapped_column(String(500))
    organizer_priority: Mapped[int | None] = mapped_column(Integer)
    organizer_notes: Mapped[str | None] = mapped_column(Text)
    last_verified_at: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Attraction(TimestampMixin, Base):
    __tablename__ = "attractions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    town: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    suitable_without_car: Mapped[bool | None] = mapped_column(Boolean)
    suggested_duration_minutes: Mapped[int | None] = mapped_column(Integer)
    organizer_notes: Mapped[str | None] = mapped_column(Text)
    website_url: Mapped[str | None] = mapped_column(String(1000))
    last_reviewed_at: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Destination(TimestampMixin, Base):
    __tablename__ = "destinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    summary_es: Mapped[str] = mapped_column(Text, nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    distance_note: Mapped[str] = mapped_column(String(500), nullable=False)
    car_note_es: Mapped[str] = mapped_column(Text, nullable=False)
    car_note_en: Mapped[str] = mapped_column(Text, nullable=False)
    highlights_es: Mapped[str] = mapped_column(Text, nullable=False)
    highlights_en: Mapped[str] = mapped_column(Text, nullable=False)
    gastronomy_es: Mapped[str] = mapped_column(Text, nullable=False)
    gastronomy_en: Mapped[str] = mapped_column(Text, nullable=False)
    restaurants_es: Mapped[str] = mapped_column(Text, nullable=False)
    restaurants_en: Mapped[str] = mapped_column(Text, nullable=False)
    duration_note_es: Mapped[str] = mapped_column(String(500), nullable=False)
    duration_note_en: Mapped[str] = mapped_column(String(500), nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FAQ(TimestampMixin, Base):
    __tablename__ = "faqs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer_es: Mapped[str | None] = mapped_column(Text)
    answer_en: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(64), default="confirmed", nullable=False)


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), nullable=False)
    telegram_chat_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(64), default="open", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # How the last question was read (JSON PreviousTurn), so follow-ups can be understood.
    last_query: Mapped[str | None] = mapped_column(Text)

    guest: Mapped[Guest] = relationship(back_populates="conversations")
    escalations: Mapped[list[Escalation]] = relationship(back_populates="conversation")


class Escalation(Base):
    __tablename__ = "escalations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"))
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="open", nullable=False)
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    guest: Mapped[Guest] = relationship(back_populates="escalations")
    conversation: Mapped[Conversation | None] = relationship(back_populates="escalations")


class AllowedUser(TimestampMixin, Base):
    __tablename__ = "allowed_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_user_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    label: Mapped[str | None] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CallRequest(TimestampMixin, Base):
    """One request to phone an accommodation and ask about availability (Phase 3).

    The row is the audit anchor: what the guest asked for, the summary they confirmed, and
    the exact words that confirmed it. Nothing is dialled until ``status`` is ``confirmed``.
    """

    __tablename__ = "call_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), nullable=False, index=True)
    accommodation_id: Mapped[int | None] = mapped_column(ForeignKey("accommodations.id"))
    status: Mapped[str] = mapped_column(
        String(32), default="pending_confirmation", nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(8), default="es", nullable=False)
    check_in: Mapped[date | None] = mapped_column(Date)
    check_out: Mapped[date | None] = mapped_column(Date)
    party_size: Mapped[int | None] = mapped_column(Integer)
    rooms: Mapped[int | None] = mapped_column(Integer)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmation_text: Mapped[str | None] = mapped_column(Text)  # the guest's own words
    confirmation_summary: Mapped[str | None] = mapped_column(Text)  # what they agreed to
    confirmed_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    closed_reason: Mapped[str | None] = mapped_column(String(255))

    attempts: Mapped[list[CallAttempt]] = relationship(
        back_populates="request", cascade="all, delete-orphan"
    )
    events: Mapped[list[CallEvent]] = relationship(
        back_populates="request", cascade="all, delete-orphan", order_by="CallEvent.id"
    )
    result: Mapped[CallResult | None] = relationship(
        back_populates="request", cascade="all, delete-orphan", uselist=False
    )


class CallAttempt(TimestampMixin, Base):
    __tablename__ = "call_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_request_id: Mapped[int] = mapped_column(
        ForeignKey("call_requests.id"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_call_id: Mapped[str | None] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(32), default="started", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_reason: Mapped[str | None] = mapped_column(String(128))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)

    request: Mapped[CallRequest] = relationship(back_populates="attempts")


class CallEvent(Base):
    """Append-only audit trail: confirmations, transitions, attempts and results."""

    __tablename__ = "call_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_request_id: Mapped[int] = mapped_column(
        ForeignKey("call_requests.id"), nullable=False, index=True
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    request: Mapped[CallRequest] = relationship(back_populates="events")


class CallResult(TimestampMixin, Base):
    """What the call established, kept apart from the raw transcript (which expires)."""

    __tablename__ = "call_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    call_request_id: Mapped[int] = mapped_column(
        ForeignKey("call_requests.id"), nullable=False, unique=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    transcript_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    request: Mapped[CallRequest] = relationship(back_populates="result")
