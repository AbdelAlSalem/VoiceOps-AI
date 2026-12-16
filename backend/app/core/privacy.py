import re
from typing import Any

PII = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|(?<!\d)(?:[+＋]?[9٩۹][6٦۶][6٦۶]|[0٠۰]{2}[9٩۹][6٦۶][6٦۶]|[0٠۰])"
    r"[\s-]*[5٥۵](?:[\s-]*\d){8}(?!\d)"
    r"|\b(?:MRN|DEMO-ID|PATIENT)[- :#]+[A-Z0-9-]{4,24}\b",
    re.IGNORECASE,
)


def mask(text: str) -> str:
    return PII.sub("[REDACTED]", text)


def safe(value: Any) -> Any:
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [safe(item) for item in value]
    if isinstance(value, dict):
        return {key: safe(item) for key, item in value.items()
                if key.lower() not in {"secret", "token", "token_digest", "thinking", "reasoning", "password"}}
    return value
