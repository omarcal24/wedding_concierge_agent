from backend.app.content import get_content
from backend.app.domain.intents import Preference
from backend.app.domain.profile import ProfileExtractor
from backend.app.domain.results import CapabilityResult
from backend.app.models import CuratedRoute, Guest
from backend.app.repositories import TravelRepository

MODE_EMOJI = {
    "avión+coche": "✈️🚗",
    "coche": "🚗",
    "bus": "🚌",
    "tren+coche": "🚆🚗",
    "avión": "✈️",
    "tren": "🚆",
}

# The curated routes are not ranked by price or time: say so rather than pick one.
PREFERENCE_NOTE = {
    "es": {
        "cheapest": "💶 Sobre la opción más barata: esta guía no compara precios. Si abajo "
        "aparecen opciones en vivo, ahí verás los precios reales.",
        "fastest": "⏱️ Sobre la opción más rápida: esta guía no compara tiempos. Si abajo "
        "aparecen opciones en vivo, ahí verás las duraciones reales.",
    },
    "en": {
        "cheapest": "💶 On the cheapest option: this guide doesn't compare prices. If live "
        "options appear below, they show real prices.",
        "fastest": "⏱️ On the fastest option: this guide doesn't compare times. If live "
        "options appear below, they show real durations.",
    },
}


class TravelService:
    def __init__(self, repository: TravelRepository) -> None:
        self.repository = repository
        self.profile_extractor = ProfileExtractor()

    def answer(
        self,
        text: str,
        guest: Guest,
        language: str,
        preference: Preference | None = None,
    ) -> CapabilityResult:
        origin = self.profile_extractor.extract(text, language).origin or guest.origin
        if not origin:
            return self._ask_for_origin(language)

        routes = self.repository.list_routes_for_origin(origin)
        if not routes:
            return self._no_curated_route(origin, language)

        if language == "en":
            lines = [f"🗺️ Travel options from {origin}\n"]
            if guest.has_car is True:
                lines.append("🚗 You told me you have a car — I'll highlight driving options.\n")
            elif guest.has_car is False:
                lines.append("🚌 You don't have a car — I'll prioritize public transport.\n")
        else:
            lines = [f"🗺️ Opciones de viaje desde {origin}\n"]
            if guest.has_car is True:
                lines.append("🚗 Como tenéis coche, destaco las opciones en coche.\n")
            elif guest.has_car is False:
                lines.append("🚌 Como no tenéis coche, priorizo transporte público.\n")

        for i, route in enumerate(routes[:3], 1):
            lines.append(self._format_route(route, language, i))

        if preference:
            lines.append(PREFERENCE_NOTE[language if language == "en" else "es"][preference])
        if language == "en":
            lines.append("⚠️ This is curated guidance, not live prices or availability.")
        else:
            lines.append("⚠️ Orientación curada, no precios ni disponibilidad en vivo.")
        return CapabilityResult("\n".join(lines))

    def _ask_for_origin(self, language: str) -> CapabilityResult:
        content = get_content()
        base = content.wedding.base_town.name
        cities = list(dict.fromkeys(route.origin for route in content.routes.routes))[:2]
        cities = cities or content.wedding.travel.gateway_cities[:2]
        if language == "en":
            examples = ", ".join(f'"From {city}"' for city in cities)
            text = (
                f"🗺️ I have travel routes to {base}!\n\n"
                f"Where will you be travelling from?\nFor example: {examples}..."
            )
        else:
            examples = ", ".join(f'"Desde {city}"' for city in cities)
            text = (
                f"🗺️ ¡Tengo rutas preparadas para llegar a {base}!\n\n"
                f"¿Desde dónde viajarás?\nPor ejemplo: {examples}..."
            )
        return CapabilityResult(text=text)

    def _no_curated_route(self, origin: str, language: str) -> CapabilityResult:
        template = get_content().routes.no_route.get(language)
        return CapabilityResult(text=template.replace("{origin}", origin))

    def _format_route(self, route: CuratedRoute, language: str, number: int) -> str:
        emoji = MODE_EMOJI.get(route.transport_mode, "🔹")
        lines = [f"{emoji} Opción {number}: {route.title}"]
        lines.append(f"   {route.summary}")

        steps = route.steps if isinstance(route.steps, list) else None
        if steps:
            step_str = " → ".join(str(step) for step in steps)
            lines.append(f"   📍 {step_str}")

        if route.tradeoffs:
            lines.append(f"   💡 {route.tradeoffs}")

        if route.suitable_for:
            label = "Good for" if language == "en" else "Ideal para"
            lines.append(f"   👥 {label}: {route.suitable_for}")

        lines.append("")
        return "\n".join(lines)
