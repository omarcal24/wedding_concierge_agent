from datetime import UTC, datetime

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload

from backend.app.content import get_content
from backend.app.domain.text import normalize_text
from backend.app.models import (
    FAQ,
    Accommodation,
    AllowedUser,
    Attraction,
    Conversation,
    CuratedRoute,
    Destination,
    Escalation,
    Event,
    Guest,
    TransportOption,
    Venue,
)


class GuestRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_telegram_user_id(self, telegram_user_id: str) -> Guest | None:
        return self.session.scalar(
            select(Guest).where(Guest.telegram_user_id == str(telegram_user_id))
        )

    def get_or_create(self, telegram_user_id: str, name: str | None = None) -> Guest:
        guest = self.get_by_telegram_user_id(telegram_user_id)
        if guest is None:
            guest = Guest(telegram_user_id=str(telegram_user_id), name=name)
            self.session.add(guest)
            self.session.flush()
            return guest

        if name and guest.name != name:
            guest.name = name
        return guest

    def apply_updates(self, guest: Guest, updates: dict[str, object | None]) -> bool:
        changed = False
        for field_name, value in updates.items():
            if value is None:
                continue
            if getattr(guest, field_name) != value:
                setattr(guest, field_name, value)
                changed = True
        return changed


class ConversationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_or_create_open(self, guest: Guest, telegram_chat_id: str) -> Conversation:
        conversation = self.session.scalar(
            select(Conversation).where(
                Conversation.guest_id == guest.id,
                Conversation.telegram_chat_id == str(telegram_chat_id),
                Conversation.status == "open",
            )
        )
        now = datetime.now(UTC)
        if conversation is None:
            conversation = Conversation(
                guest_id=guest.id,
                telegram_chat_id=str(telegram_chat_id),
                status="open",
                started_at=now,
                last_message_at=now,
            )
            self.session.add(conversation)
            self.session.flush()
        else:
            conversation.last_message_at = now
        return conversation


class EscalationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        guest: Guest,
        request_text: str,
        reason: str,
        conversation: Conversation | None = None,
    ) -> Escalation:
        escalation = Escalation(
            guest_id=guest.id,
            conversation_id=conversation.id if conversation else None,
            request_text=request_text,
            reason=reason,
            status="open",
            created_at=datetime.now(UTC),
        )
        self.session.add(escalation)
        self.session.flush()
        return escalation


class WeddingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_confirmed_wedding_event(self) -> Event | None:
        return self.session.scalar(
            self._confirmed_events()
            .where(Event.event_type == "wedding")
            .order_by(Event.date, Event.start_time)
            .limit(1)
        )

    def get_confirmed_pre_wedding_event(self) -> Event | None:
        return self.session.scalar(
            self._confirmed_events()
            .where(Event.event_type.in_(["pre_wedding"]))
            .order_by(Event.date, Event.start_time)
            .limit(1)
        )

    def get_event_by_code(self, code: str) -> Event | None:
        return self.session.scalar(
            self._confirmed_events().where(Event.code == code).order_by(Event.date).limit(1)
        )

    def list_confirmed_transport(self) -> list[TransportOption]:
        return list(
            self.session.scalars(
                select(TransportOption)
                .join(TransportOption.event)
                .options(joinedload(TransportOption.event))
                .where(TransportOption.status == "confirmed", Event.status == "confirmed")
                .order_by(TransportOption.pickup_time, TransportOption.direction)
            )
        )

    def search_faq(self, text: str, language: str) -> FAQ | None:
        normalized = normalize_text(text)
        faqs = self.session.scalars(select(FAQ).where(FAQ.status == "confirmed")).all()
        best: tuple[int, FAQ] | None = None
        for faq in faqs:
            haystack = normalize_text(
                " ".join(
                    value
                    for value in [
                        faq.category,
                        faq.question,
                        faq.answer_es if language == "es" else faq.answer_en,
                        faq.answer_en if language == "es" else faq.answer_es,
                    ]
                    if value
                )
            )
            score = sum(1 for token in normalized.split() if len(token) > 3 and token in haystack)
            if score and (best is None or score > best[0]):
                best = (score, faq)
        if best is None or best[0] < 2:
            return None
        return best[1]

    def _confirmed_events(self) -> Select[tuple[Event]]:
        return select(Event).options(joinedload(Event.venue)).where(Event.status == "confirmed")


class TravelRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_routes_for_origin(self, origin: str) -> list[CuratedRoute]:
        origin_norm = normalize_text(origin)
        for alias, label in get_content().routes.origin_aliases.items():
            origin_norm = origin_norm.replace(normalize_text(alias), normalize_text(label))
        if not origin_norm:
            return []

        routes = self.session.scalars(
            select(CuratedRoute)
            .where(CuratedRoute.active.is_(True))
            .order_by(CuratedRoute.recommendation_rank)
        ).all()
        matches: list[CuratedRoute] = []
        for route in routes:
            label_norm = normalize_text(route.origin_label)
            if label_norm in origin_norm or origin_norm in label_norm:
                matches.append(route)
        return matches


class AccommodationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_active(self) -> list[Accommodation]:
        accommodations = list(
            self.session.scalars(select(Accommodation).where(Accommodation.active.is_(True)))
        )
        return sorted(
            accommodations,
            key=lambda item: (
                item.organizer_priority is None,
                item.organizer_priority if item.organizer_priority is not None else 9999,
                normalize_text(item.name),
            ),
        )


class ExplorerRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_active(self) -> list[Attraction]:
        return list(
            self.session.scalars(
                select(Attraction)
                .where(Attraction.active.is_(True))
                .order_by(Attraction.town, Attraction.name)
            )
        )


class DestinationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_active(self) -> list[Destination]:
        return list(
            self.session.scalars(
                select(Destination)
                .where(Destination.active.is_(True))
                .order_by(Destination.display_order)
            )
        )

    def find_by_text(self, text: str) -> Destination | None:
        normalized = normalize_text(text)
        for dest in self.list_active():
            slug = normalize_text(dest.slug)
            name = normalize_text(dest.name)
            if slug in normalized or name in normalized:
                return dest
        return None


class VenueRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, venue_id: int) -> Venue | None:
        return self.session.get(Venue, venue_id)


class AllowedUserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def is_allowed(self, telegram_user_id: str) -> bool:
        return (
            self.session.scalar(
                select(AllowedUser).where(
                    AllowedUser.telegram_user_id == str(telegram_user_id),
                    AllowedUser.active.is_(True),
                )
            )
            is not None
        )
