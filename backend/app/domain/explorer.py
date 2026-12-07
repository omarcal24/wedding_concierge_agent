from backend.app.content import get_content
from backend.app.domain.intents import REGION, Aspect, detect_aspect
from backend.app.domain.results import CapabilityResult, unavailable_response
from backend.app.models import Attraction, Destination, Guest
from backend.app.repositories import DestinationRepository, ExplorerRepository


class ExplorerService:
    def __init__(
        self,
        repository: ExplorerRepository,
        destination_repository: DestinationRepository,
    ) -> None:
        self.repository = repository
        self.destination_repository = destination_repository

    def answer(
        self,
        text: str,
        guest: Guest,
        language: str,
        *,
        destination: str | None = None,
        aspect: Aspect | None = None,
    ) -> CapabilityResult:
        """A destination sheet, the food part of one, or the menu of destinations.

        `destination` is a slug, REGION or None, as read by the query understanding. Callers
        that pass no aspect get the place and aspect read from the text (older behaviour).
        """
        try:
            destinations = self.destination_repository.list_active()
        except Exception:
            destinations = []
        if not destinations:
            return self.answer_attractions(guest, language)

        if aspect is None:
            aspect = detect_aspect(text)
            found = self.destination_repository.find_by_text(text)
            if found is not None:
                return self._sheet(found, aspect, language)

        if destination == REGION:
            if aspect == "food":
                return self._region_food(destinations, language)
            return self._destination_menu(language)

        chosen = next((d for d in destinations if d.slug == destination), None)
        if destination is None or chosen is None:
            return self._destination_menu(language)
        return self._sheet(chosen, aspect, language)

    def _sheet(self, dest: Destination, aspect: Aspect, language: str) -> CapabilityResult:
        if aspect == "food":
            return self._destination_food(dest, language)
        return self._destination_detail(dest, language)

    def _region_food(self, destinations: list[Destination], language: str) -> CapabilityResult:
        """What to eat in the area: the base town's curated sheet, then where else to ask."""
        base, others = destinations[0], [d.name for d in destinations[1:]]
        if language == "en":
            lines = [
                f"🍽️ What to eat in the area (from the {base.name} guide)\n",
                f"{base.gastronomy_en}\n",
                f"📋 Where to eat in {base.name}:\n{base.restaurants_en}\n",
            ]
            if others:
                lines.append(f"I also have food tips for: {', '.join(others)}. Just ask!")
        else:
            lines = [
                f"🍽️ Qué comer en la zona (de la guía de {base.name})\n",
                f"{base.gastronomy_es}\n",
                f"📋 Dónde comer en {base.name}:\n{base.restaurants_es}\n",
            ]
            if others:
                lines.append(
                    f"También tengo recomendaciones de comida en: {', '.join(others)}. "
                    "¡Pregúntame por cualquiera!"
                )
        return CapabilityResult("\n".join(lines))

    def _destination_menu(self, language: str) -> CapabilityResult:
        destinations = self.destination_repository.list_active()
        if not destinations:
            return unavailable_response(language, "missing_local_recommendations")

        if language == "en":
            lines = ["🗺️ Places to explore near the wedding\n"]
        else:
            lines = ["🗺️ Sitios que explorar cerca de la boda\n"]

        for dest in destinations:
            summary = dest.summary_en if language == "en" else dest.summary_es
            lines.append(f"📍 {dest.name} — {dest.distance_note}\n{summary}\n")

        if language == "en":
            lines.append(
                "👆 Which places interest you? Tell me and I'll give you the full details "
                "(what to see, where to eat, local specialties)."
            )
        else:
            lines.append(
                "👆 ¿Qué sitios te interesa explorar? Dime cuál y te doy toda la info "
                "(qué ver, dónde comer, gastronomía local)."
            )
        return CapabilityResult("\n".join(lines))

    def _destination_food(self, dest: Destination, language: str) -> CapabilityResult:
        if language == "en":
            lines = [
                f"📍 {dest.name}\n",
                f"🍽️ What to eat:\n{dest.gastronomy_en}\n",
                f"📋 Where to eat:\n{dest.restaurants_en}\n",
                "These are curated recommendations, not live opening hours or "
                "real-time availability.",
            ]
        else:
            lines = [
                f"📍 {dest.name}\n",
                f"🍽️ Qué probar:\n{dest.gastronomy_es}\n",
                f"📋 Dónde comer:\n{dest.restaurants_es}\n",
                "Son recomendaciones curadas, no horarios ni disponibilidad en vivo.",
            ]
        return CapabilityResult("\n".join(lines))

    def _destination_detail(self, dest: Destination, language: str) -> CapabilityResult:
        if language == "en":
            lines = [
                f"📍 {dest.name}\n",
                f"{dest.summary_en}\n",
                f"🚗 Distance: {dest.distance_note}",
                f"⏱️ Duration: {dest.duration_note_en}",
                f"🚙 {dest.car_note_en}\n",
                f"🏛️ What to see:\n{dest.highlights_en}\n",
                f"🍽️ What to eat:\n{dest.gastronomy_en}\n",
                f"📋 Where to eat:\n{dest.restaurants_en}\n",
                "These are curated recommendations, not live opening hours or "
                "real-time availability.",
            ]
        else:
            lines = [
                f"📍 {dest.name}\n",
                f"{dest.summary_es}\n",
                f"🚗 Distancia: {dest.distance_note}",
                f"⏱️ Duración recomendada: {dest.duration_note_es}",
                f"🚙 {dest.car_note_es}\n",
                f"🏛️ Qué ver:\n{dest.highlights_es}\n",
                f"🍽️ Qué probar:\n{dest.gastronomy_es}\n",
                f"📋 Dónde comer:\n{dest.restaurants_es}\n",
                "Son recomendaciones curadas, no horarios ni disponibilidad en vivo.",
            ]
        return CapabilityResult("\n".join(lines))

    # Keep the old attractions-based answer for backward compatibility with live info.
    def answer_attractions(self, guest: Guest, language: str) -> CapabilityResult:
        attractions = self.repository.list_active()
        if not attractions:
            return unavailable_response(language, "missing_local_recommendations")

        sorted_attractions = self._rank_for_guest(attractions, guest)
        base = get_content().wedding.base_town.name

        if language == "en":
            lines = [f"Curated ideas around {base}:"]
            if guest.has_car is True:
                lines.append("Since you have a car, I am including nearby-town and day-trip ideas.")
            elif guest.has_car is False:
                lines.append(
                    "Since you do not have a car, I am putting walkable/no-car ideas first."
                )
        else:
            lines = [f"Ideas curadas cerca de {base}:"]
            if guest.has_car is True:
                lines.append("Como tenéis coche, incluyo ideas en pueblos cercanos y excursiones.")
            elif guest.has_car is False:
                lines.append("Como no tenéis coche, pongo primero opciones caminables o sin coche.")

        for attraction in sorted_attractions[:5]:
            lines.append(self._format_attraction(attraction, language))

        if language == "en":
            lines.append(
                "These are curated ideas, not live opening hours, weather, or operating status."
            )
        else:
            lines.append(
                "Son ideas curadas, no horarios, tiempo meteorológico ni estado operativo en vivo."
            )
        return CapabilityResult("\n".join(lines))

    def _rank_for_guest(self, attractions: list[Attraction], guest: Guest) -> list[Attraction]:
        base = get_content().wedding.base_town.name
        if guest.has_car is False:
            return sorted(
                attractions,
                key=lambda item: (
                    item.suitable_without_car is not True,
                    item.town != base,
                    item.name,
                ),
            )
        if guest.has_car is True:
            return sorted(
                attractions,
                key=lambda item: (
                    item.town == base and item.suitable_without_car is True,
                    item.town,
                    item.name,
                ),
            )
        return attractions

    def _format_attraction(self, attraction: Attraction, language: str) -> str:
        duration = ""
        if attraction.suggested_duration_minutes:
            if language == "en":
                duration = f"; around {attraction.suggested_duration_minutes} min"
            else:
                duration = f"; unos {attraction.suggested_duration_minutes} min"
        car_note = ""
        if attraction.suitable_without_car is True:
            car_note = "; works without a car" if language == "en" else "; viable sin coche"
        elif attraction.suitable_without_car is False:
            car_note = "; car recommended" if language == "en" else "; coche recomendado"
        return (
            f"- {attraction.name} ({attraction.town}): {attraction.description}{duration}{car_note}"
        )
