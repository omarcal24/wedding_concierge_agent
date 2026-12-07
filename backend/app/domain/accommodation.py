from collections import defaultdict

from backend.app.content import get_content
from backend.app.domain.results import CapabilityResult, unavailable_response
from backend.app.domain.text import normalize_text
from backend.app.models import Accommodation
from backend.app.repositories import AccommodationRepository


def _in_base_town(town: str) -> bool:
    normalized = normalize_text(town)
    return any(
        normalized == alias or normalized.startswith(f"{alias} ")
        for alias in get_content().base_aliases
    )


class AccommodationService:
    def __init__(self, repository: AccommodationRepository) -> None:
        self.repository = repository

    def answer(self, language: str) -> CapabilityResult:
        options = self.repository.list_active()
        if not options:
            return unavailable_response(language, "missing_accommodation_options")

        content = get_content()
        base = content.wedding.base_town.name
        texts = content.accommodations
        english = language == "en"
        base_options = [o for o in options if _in_base_town(o.town)]
        other_options = [o for o in options if not _in_base_town(o.town)]

        lines = ["🏨 Accommodation options\n" if english else "🏨 Opciones de alojamiento\n"]
        if base_options:
            lines.append(f"⭐ IDEAL: {base}")
            lines.append(f"{texts.base_town_intro.get(language)}\n")
            lines.extend(self._format_option(option, language) for option in base_options)
            lines.append("")

        if other_options:
            by_town: defaultdict[str, list[Accommodation]] = defaultdict(list)
            for option in other_options:
                by_town[option.town].append(option)
            lines.append(
                "📍 Other options (nearby towns)"
                if english
                else "📍 Otras opciones (pueblos cercanos)"
            )
            lines.append(f"{texts.elsewhere_note.get(language)}\n")
            for town, town_options in by_town.items():
                lines.append(f"📍 {town}")
                lines.extend(self._format_option(option, language) for option in town_options)
                lines.append("")

        lines.append(
            "⚠️ I don't have live availability. "
            "Contact the hotel directly to confirm before booking."
            if english
            else "⚠️ No tengo disponibilidad en tiempo real. "
            "Contacta directamente para confirmar antes de reservar."
        )
        return CapabilityResult("\n".join(lines))

    def _format_option(self, option: Accommodation, language: str) -> str:
        lines = [f"  • {option.name}"]
        if option.approximate_distance_note:
            lines.append(f"    {option.approximate_distance_note}")
        if option.phone:
            lines.append(f"    📞 {option.phone}")
        if option.website_url:
            lines.append(f"    🔗 {option.website_url}")
        if option.booking_url:
            label = "Book" if language == "en" else "Reservar"
            lines.append(f"    📋 {label}: {option.booking_url}")
        if option.organizer_notes:
            lines.append(f"    💡 {option.organizer_notes}")
        return "\n".join(lines)
