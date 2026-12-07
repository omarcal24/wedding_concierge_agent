from backend.app.domain.text import normalize_text

SPANISH_HINTS = {
    "a que",
    "boda",
    "coche",
    "como",
    "donde",
    "habitacion",
    "hotel",
    "llego",
    "necesito ayuda",
    "puedo",
    "que hago",
    "quedarme",
    "tenemos",
}

ENGLISH_HINTS = {
    "accommodation",
    "arrival",
    "can you",
    "could you",
    "call the",
    "car",
    "drive",
    "help",
    "hotel",
    "human",
    "organizer",
    "stay",
    "sunday",
    "talk to",
    "travel",
    "wedding",
    "what can",
    "where can",
}


def detect_language(text: str, fallback: str = "es") -> str:
    normalized = normalize_text(text)
    spanish_score = sum(1 for hint in SPANISH_HINTS if hint in normalized)
    english_score = sum(1 for hint in ENGLISH_HINTS if hint in normalized)

    if "¿" in text or "¡" in text:
        spanish_score += 2

    if spanish_score > english_score:
        return "es"
    if english_score > spanish_score:
        return "en"
    return fallback if fallback in {"es", "en"} else "es"
