import re
import unicodedata


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", without_accents.casefold()).strip()


def includes_any(text: str, terms: set[str]) -> bool:
    normalized = normalize_text(text)
    return any(term in normalized for term in terms)
