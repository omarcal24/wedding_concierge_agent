from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy.orm import Session

from backend.app.calls.confirmation import CallFlow
from backend.app.content import get_content
from backend.app.core.config import Settings, get_settings
from backend.app.domain.accommodation import AccommodationService
from backend.app.domain.composer import ResponseComposer
from backend.app.domain.explorer import ExplorerService
from backend.app.domain.general import GeneralKnowledgeService
from backend.app.domain.intents import PreviousTurn
from backend.app.domain.language import detect_language
from backend.app.domain.live import LiveInfoService
from backend.app.domain.orchestrator import Intent, Orchestrator, OrchestratorResult
from backend.app.domain.profile import ProfileExtractor, ProfileUpdate
from backend.app.domain.profile_confirmation import (
    DATE_FIELDS,
    PendingProfile,
    classify_reply,
    confirmation_message,
    default_travel_question,
    discarded_message,
    reminder,
    saved_message,
    search_intro,
    wants_travel_options,
)
from backend.app.domain.text import normalize_text
from backend.app.domain.travel import TravelService
from backend.app.domain.understanding import QueryUnderstanding
from backend.app.domain.wedding import WeddingInfoService
from backend.app.integrations.llm import LLMClient
from backend.app.models import Conversation, Guest
from backend.app.repositories import (
    AccommodationRepository,
    AllowedUserRepository,
    ConversationRepository,
    DestinationRepository,
    EscalationRepository,
    ExplorerRepository,
    GuestRepository,
    TravelRepository,
    WeddingRepository,
)

GUIDE_HEADING = {
    "es": "🧭 Guía de los novios (orientación general, sin horarios ni precios):",
    "en": "🧭 The couple's guide (general guidance, no schedules or prices):",
}
ID_COMMANDS = {"/id", "/myid"}
ID_RESPONSE = {
    "es": (
        "Tu ID de Telegram es: {user_id}\n\n"
        "Envíaselo a los novios para que te den acceso al asistente."
    ),
    "en": (
        "Your Telegram ID is: {user_id}\n\n"
        "Send it to the couple so they can give you access to the assistant."
    ),
}
UNAUTHORIZED_RESPONSE_ES = (
    "Lo siento, este bot es exclusivo para los invitados de la boda. "
    "Si crees que deberías tener acceso, contacta con los novios "
    "y envíales tu ID, que puedes ver con /id."
)
UNAUTHORIZED_RESPONSE_EN = (
    "Sorry, this bot is exclusive to wedding guests. "
    "If you think you should have access, please contact the couple "
    "and send them your ID, which you can see with /id."
)


@dataclass(frozen=True, slots=True)
class ConversationReply:
    text: str
    language: str
    intents: list[Intent]
    escalated: bool = False
    answered_text: str | None = None  # the question actually answered, when not the message sent
    dispatch_call_id: int | None = None  # a call the guest just confirmed: place it now


class ConversationService:
    def __init__(
        self,
        session: Session,
        settings: Settings | None = None,
        llm_client: LLMClient | None = None,
        live_info: LiveInfoService | None = None,
        call_flow: CallFlow | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.profile_extractor = ProfileExtractor()
        self.guest_repository = GuestRepository(session)
        self.conversation_repository = ConversationRepository(session)
        self.escalation_repository = EscalationRepository(session)
        self.allowed_user_repository = AllowedUserRepository(session)
        llm = llm_client or LLMClient(self.settings)
        self.orchestrator = Orchestrator(
            wedding_service=WeddingInfoService(WeddingRepository(session)),
            travel_service=TravelService(TravelRepository(session)),
            accommodation_service=AccommodationService(AccommodationRepository(session)),
            explorer_service=ExplorerService(
                ExplorerRepository(session),
                DestinationRepository(session),
            ),
            contact=self.settings.organizer_contact,
            general_service=GeneralKnowledgeService(llm),
        )
        self.composer = ResponseComposer(llm)
        self.understanding = QueryUnderstanding(
            llm, self.orchestrator.router, timeout=self.settings.nlu_timeout_seconds
        )
        self.live_info = live_info
        self.call_flow = call_flow

    async def handle_telegram_text_live(
        self,
        telegram_user_id: str,
        telegram_chat_id: str,
        text: str,
        name: str | None = None,
    ) -> ConversationReply:
        """Curated reply plus read-only live facts appended after composition.

        Live text is appended verbatim so the LLM composer can never rewrite it.
        """
        # The sync part (DB + blocking LLM call) runs in a worker thread so the event loop
        # stays free to keep the typing indicator alive. The session is used sequentially.
        reply = await asyncio.to_thread(
            self.handle_telegram_text, telegram_user_id, telegram_chat_id, text, name
        )
        if self.live_info is None or not reply.intents:
            return reply
        guest = self.guest_repository.get_by_telegram_user_id(telegram_user_id)
        if guest is None:
            return reply
        section = await self.live_info.enrich(
            reply.intents, guest, reply.language, reply.answered_text or text
        )
        if section is None:
            return reply
        # A reply that already followed a confirmation has its guide heading in the right place.
        curated = reply.text if reply.answered_text else self._with_guide_heading(reply)
        return replace(reply, text=f"{curated}\n\n{section.text}")

    @staticmethod
    def _with_guide_heading(reply: ConversationReply) -> str:
        """Both travel blocks answer the same question: say which is the couple's general guide
        and which was retrieved just now, so a guide line is never mistaken for a live fact."""
        if Intent.TRAVEL not in reply.intents:
            return reply.text
        heading = GUIDE_HEADING.get(reply.language, GUIDE_HEADING["es"])
        return f"{heading}\n{reply.text}"

    @staticmethod
    def _language(text: str, preferred: str | None = None) -> str:
        """The language of the message, limited to the ones this wedding answers in."""
        languages = get_content().wedding.languages
        detected = detect_language(text, fallback=preferred or languages.default)
        return detected if detected in languages.supported else languages.default

    def handle_telegram_text(
        self,
        telegram_user_id: str,
        telegram_chat_id: str,
        text: str,
        name: str | None = None,
    ) -> ConversationReply:
        # Answered before the whitelist check, so a guest who is not yet allowed can still
        # read their own ID and send it to the couple. It is the sender's own ID, nothing else.
        command = text.strip().lower().split("@", 1)[0]
        if command in ID_COMMANDS:
            language = self._language(text)
            template = ID_RESPONSE.get(language, ID_RESPONSE["es"])
            return ConversationReply(
                text=template.format(user_id=telegram_user_id),
                language=language,
                intents=[],
            )

        if not self.allowed_user_repository.is_allowed(telegram_user_id):
            language = self._language(text)
            return ConversationReply(
                text=UNAUTHORIZED_RESPONSE_EN if language == "en" else UNAUTHORIZED_RESPONSE_ES,
                language=language,
                intents=[],
                escalated=False,
            )

        guest = self.guest_repository.get_or_create(telegram_user_id, name)
        language = self._language(text, guest.preferred_language)

        if self.call_flow is not None:
            # A phone-call request (or the answer to one) is its own conversation: dates in it
            # are a stay at a hotel, not the guest's travel dates, so the profile flow stays out.
            call_reply = self.call_flow.handle(guest, text, language)
            if call_reply is not None:
                self.conversation_repository.get_or_create_open(guest, telegram_chat_id)
                self.session.commit()
                return ConversationReply(
                    text=call_reply.text,
                    language=language,
                    intents=[],
                    dispatch_call_id=call_reply.dispatch_call_id,
                )

        extracted = self.profile_extractor.extract(text, language)
        previous_origin = guest.origin
        # Dates are proposals until the guest confirms them; everything else saves as before.
        immediate = replace(
            extracted,
            travel_date=None,
            arrival_date=None,
            departure_date=None,
            ambiguous_date=None,
        )
        self.guest_repository.apply_updates(guest, immediate.as_dict())
        conversation = self.conversation_repository.get_or_create_open(guest, telegram_chat_id)

        pending = PendingProfile.from_json(guest.pending_profile)
        origin_changed = bool(
            extracted.origin
            and previous_origin
            and normalize_text(extracted.origin) != normalize_text(previous_origin)
        )
        confirmation = self._confirmation_turn(
            guest, conversation, pending, extracted, text, language, origin_changed
        )
        if isinstance(confirmation, ConversationReply):
            self.session.commit()
            return confirmation

        reply = self._answer(
            guest,
            conversation,
            text,
            language,
            profile_was_updated=immediate.has_guest_context_change(),
        )
        if confirmation == "remind" and pending is not None:
            reply = replace(reply, text=f"{reply.text}\n\n{reminder(pending, language)}")
        self.session.commit()
        return reply

    def _answer(
        self,
        guest: Guest,
        conversation: Conversation,
        text: str,
        language: str,
        *,
        profile_was_updated: bool,
    ) -> ConversationReply:
        previous = PreviousTurn.from_json(conversation.last_query)
        query = self.understanding.understand(
            text,
            self.orchestrator.destinations(),
            previous,
            wedding=self.orchestrator.wedding_context(),
        )
        conversation.last_query = PreviousTurn.from_query(text, query).to_json()
        result = self.orchestrator.handle(
            text=text,
            guest=guest,
            language=language,
            profile_was_updated=profile_was_updated,
            query=query,
        )
        if result.needs_escalation:
            self.escalation_repository.create(
                guest=guest,
                conversation=conversation,
                request_text=text,
                reason=result.escalation_reason or "unknown",
            )
        return self._reply_from_result(result, text, guest, language)

    def _confirmation_turn(
        self,
        guest: Guest,
        conversation: Conversation,
        pending: PendingProfile | None,
        extracted: ProfileUpdate,
        text: str,
        language: str,
        origin_changed: bool = False,
    ) -> ConversationReply | str | None:
        """Ask, repeat or settle a date confirmation.

        Returns a reply when this turn is fully handled here, 'remind' when the guest is
        asking something else while a confirmation is open, or None when nothing applies.
        """
        has_dates = (
            any(getattr(extracted, name) for name in DATE_FIELDS)
            or bool(extracted.ambiguous_date)
            or bool(extracted.return_origin)
            or extracted.one_way
        )

        if pending is None:
            if not has_dates:
                return None
            proposal = PendingProfile.from_update(
                extracted, self._question_to_keep(text, has_dates=True)
            )
            proposal.fresh_trip = origin_changed
            proposal.fields = {
                name: value
                for name, value in proposal.fields.items()
                if getattr(guest, name) != value
            }
            if proposal.is_empty():
                return None  # the guest repeated what is already saved
            return self._ask(guest, proposal, language)

        pending.merge(extracted)
        pending.fresh_trip = pending.fresh_trip or origin_changed
        if has_dates or pending.resolve_unclear(text):
            return self._ask(guest, pending, language)

        kind = classify_reply(text)
        if kind == "cancel":
            guest.pending_profile = None
            return ConversationReply(discarded_message(language), language, [])
        if kind == "confirm":
            if pending.unclear_date is not None or pending.is_empty():
                return self._ask(guest, pending, language)
            for name, value in pending.fields.items():
                setattr(guest, name, value)
            if pending.one_way or (pending.fresh_trip and "departure_date" not in pending.fields):
                guest.departure_date = guest.return_origin = None
            elif "departure_date" in pending.fields or pending.return_origin:
                guest.return_origin = pending.return_origin
            guest.pending_profile = None
            saved = saved_message(
                pending, language, guest.origin, *self._saved_trip(guest, pending)
            )
            question = pending.question
            intro = None
            if not question and wants_travel_options(pending, bool(guest.origin)):
                question, intro = default_travel_question(language), search_intro(language)
            if not question:
                return ConversationReply(saved, language, [])
            answer = self._answer(
                guest, conversation, question, language, profile_was_updated=False
            )
            lead = f"{saved}\n\n{intro}\n\n" if intro else f"{saved}\n\n"
            body = self._with_guide_heading(answer)
            return replace(answer, text=f"{lead}{body}", answered_text=question)
        return "remind"

    def _ask(self, guest: Guest, pending: PendingProfile, language: str) -> ConversationReply:
        guest.pending_profile = pending.to_json()
        return ConversationReply(
            confirmation_message(
                pending, language, guest.origin, *self._saved_trip(guest, pending)
            ),
            language,
            [],
        )

    @staticmethod
    def _saved_trip(guest: Guest, pending: PendingProfile) -> tuple[dict[str, date], str | None]:
        """Dates already on the profile that this proposal leaves alone, and the return city."""
        saved = {
            name: value
            for name in DATE_FIELDS
            if name not in pending.fields and (value := getattr(guest, name)) is not None
        }
        if pending.fresh_trip:  # a new origin: the old return belonged to another trip
            saved.pop("departure_date", None)
            return saved, None
        return saved, guest.return_origin

    def _question_to_keep(self, text: str, *, has_dates: bool = False) -> str | None:
        """Keep the guest's question so it can be answered once the dates are confirmed."""
        router = self.orchestrator.router
        # Without a question mark, a place or weekday next to a date is part of the statement.
        ignore = router.date_statement_terms() if has_dates and "?" not in text else None
        intents = router.classify(text, ignore=ignore)
        if intents[0] in {Intent.UNKNOWN, Intent.GREETING, Intent.START}:
            return None
        if has_dates and intents == [Intent.TRAVEL]:
            # "Llego el 3, ¿qué tal Girona?": the date is travel, the question may not be.
            asked = re.findall(r"[^,.;!¡¿]*\?", text)
            if not asked:
                return None
            reading = router.understand(asked[-1], self.orchestrator.destinations())
            if reading.intents[0] in {Intent.UNKNOWN, Intent.GREETING, Intent.TRAVEL}:
                return None
        return text

    def _reply_from_result(
        self,
        result: OrchestratorResult,
        user_message: str,
        guest: Guest,
        language: str,
    ) -> ConversationReply:
        if result.deterministic:
            final_text = result.text
        else:
            final_text = self.composer.compose(
                raw_text=result.text,
                user_message=user_message,
                guest=guest,
                language=language,
                intents=result.intents,
            )
        return ConversationReply(
            text=final_text,
            language=language,
            intents=result.intents,
            escalated=result.needs_escalation,
        )
