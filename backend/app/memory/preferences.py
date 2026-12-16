import re
import unicodedata
from typing import Literal

from pydantic import BaseModel


ARABIC = re.compile(r"[\u0620-\u064a\u066e-\u06d3]")
PREFERENCE = re.compile(r"\b(?:prefer|preference|favou?rite|usually|works best)\b|افضل|افضلي|احب|انسب|عادة|المفضل", re.IGNORECASE)
NEGATION = re.compile(r"\b(?:not|never|don't|avoid)\b|\b(?:لا|ما)\s+(?:افضل|احب|يناسبني)", re.IGNORECASE)
PERIODS = {
    "morning": re.compile(r"\bmorning(?:s)?\b|صباح|الصبح|بكير", re.IGNORECASE),
    "afternoon": re.compile(r"\b(?:afternoon|evening)(?:s)?\b|مساء|العصر|عصرا|بعد الظهر", re.IGNORECASE),
}


class PreferenceUpdate(BaseModel):
    language: Literal["ar", "en"] | None = None
    preference: Literal["morning", "afternoon"] | None = None


def normalize(text: str) -> str:
    plain = "".join(char for char in unicodedata.normalize("NFKC", text) if unicodedata.category(char) != "Mn")
    return plain.casefold().translate(str.maketrans("أإآٱىـ", "ااااي "))


def infer_language(text: str, selected: str = "auto") -> str:
    if selected in {"ar", "en"}:
        return selected
    return "ar" if ARABIC.search(text) else "en"


def derive_preferences(user_messages: list[str | dict], language: str = "auto") -> dict:
    """Extract only allowlisted preferences from explicit caller statements."""
    update = PreferenceUpdate()
    for item in user_messages:
        if isinstance(item, dict) and item.get("role") != "user":
            continue
        text = str(item.get("text", "") if isinstance(item, dict) else item)
        if not text:
            continue
        update.language = infer_language(text, language)
        normalized = normalize(text)
        if "?" in normalized or "؟" in normalized or NEGATION.search(normalized) or not PREFERENCE.search(normalized):
            continue
        matches = [name for name, pattern in PERIODS.items() if pattern.search(normalized)]
        if len(matches) == 1:
            update.preference = matches[0]
    return update.model_dump(exclude_none=True)
