"""Load the wedding folder (``WEDDING_DIR``) into the database.

Run after the migrations, and again whenever the wedding files change:

    python -m backend.app.db.seed

Only curated content is replaced. Guests, conversations, call history and the list of
allowed users are never deleted; manage access with ``backend.app.db.whitelist_cli``.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.content import WeddingContent, get_content
from backend.app.content.schemas import AccommodationItem, EventItem
from backend.app.db.session import get_session_factory
from backend.app.models import (
    FAQ,
    Accommodation,
    Attraction,
    CuratedRoute,
    Destination,
    Event,
    TransportOption,
    Venue,
)


def _event_date(item: EventItem, content: WeddingContent) -> date:
    dates = content.wedding.dates
    if item.day == "wedding":
        return dates.wedding
    if item.day == "pre_wedding":
        assert dates.pre_wedding is not None  # checked when the content is loaded
        return dates.pre_wedding
    return item.day


def _seed_events(session: Session, content: WeddingContent) -> None:
    source = content.wedding.venue
    venue = Venue(
        name=source.name,
        address=source.address,
        town=source.town,
        map_url=source.map_url,
        parking_notes=source.parking_notes,
        organizer_notes=source.notes,
    )
    session.add(venue)
    wedding_event: Event | None = None
    for item in content.events.events:
        event = Event(
            code=item.code,
            name=item.name,
            event_type=item.type,
            date=_event_date(item, content),
            start_time=item.start_time,
            end_time=item.end_time,
            venue=venue if item.at_venue else None,
            description=item.description,
            dress_guidance=item.dress_guidance,
            status=item.status,
        )
        session.add(event)
        if item.type == "wedding":
            wedding_event = event
    assert wedding_event is not None  # exactly one, checked when the content is loaded
    for option in content.events.transport:
        session.add(
            TransportOption(
                event=wedding_event,
                transport_type=option.type,
                direction=option.direction,
                pickup_name=option.pickup_name,
                pickup_address=option.pickup_address,
                pickup_time=option.pickup_time,
                destination_name=option.destination_name,
                destination_address=option.destination_address,
                notes=option.notes,
                status=option.status,
            )
        )


def _accommodation_values(item: AccommodationItem) -> dict[str, object]:
    return {
        "name": item.name,
        "town": item.town,
        "address": item.address,
        "phone": item.phone,
        "website_url": item.website_url,
        "booking_url": item.booking_url,
        "approximate_distance_note": item.distance_note,
        "organizer_priority": item.priority,
        "organizer_notes": item.notes,
        "active": True,
    }


def _seed_accommodations(session: Session, content: WeddingContent) -> None:
    """Update in place: past call requests point at these rows, so none are deleted."""
    existing = {(a.name, a.town): a for a in session.scalars(select(Accommodation))}
    wanted = set()
    for item in content.accommodations.options:
        key = (item.name, item.town)
        wanted.add(key)
        values = _accommodation_values(item)
        if row := existing.get(key):
            for name, value in values.items():
                setattr(row, name, value)
        else:
            session.add(Accommodation(**values))
    for key, row in existing.items():
        if key not in wanted:
            row.active = False


def seed_all(session: Session, content: WeddingContent | None = None) -> None:
    content = content or get_content()
    for model in (TransportOption, Event, Venue, CuratedRoute, Attraction, Destination, FAQ):
        session.execute(delete(model))
    session.flush()

    _seed_events(session, content)
    _seed_accommodations(session, content)

    base = content.wedding.base_town.name
    for route in content.routes.routes:
        session.add(
            CuratedRoute(
                origin_label=route.origin,
                destination_label=base,
                title=route.title,
                transport_mode=route.mode,
                recommendation_rank=route.rank,
                summary=route.summary,
                steps=list(route.steps),
                tradeoffs=route.tradeoffs,
                suitable_for=route.suitable_for,
                active=True,
            )
        )
    for attraction in content.places.attractions:
        session.add(Attraction(**attraction.model_dump(), active=True))
    for order, destination in enumerate(content.places.destinations, 1):
        session.add(Destination(**destination.model_dump(), display_order=order, active=True))
    for faq in content.faqs.faqs:
        session.add(FAQ(**faq.model_dump(), status="confirmed"))
    session.commit()


def main() -> None:
    content = get_content()
    with get_session_factory()() as session:
        seed_all(session, content)
    print(f"Wedding content loaded from {content.directory}")


if __name__ == "__main__":
    main()
