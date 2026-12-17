"""Logging with automatic redaction of personal data and secrets.

Code should log IDs and counts, never resume text. The filter below is a safety
net in case an e-mail, phone number or API key slips into a message anyway.
"""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?<![\w-])(?:\+?\d[\d ()-]{8,}\d)(?![\w-])"), "[phone]"),
    (re.compile(r"(?i)((?:api[_-]?key|app_key|app_id|token)=)[^&\s]+"), r"\1[secret]"),
    (re.compile(r"AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{16,}|gsk_[0-9A-Za-z]{16,}"),
     "[secret]"),
]
_SECRET_FIELDS = ("gemini_api_key", "openai_api_key", "adzuna_app_key", "adzuna_app_id", "jobpilot_api_token")


def _configured_secrets() -> list[str]:
    """The actual key values in use, so any future key format is redacted too."""
    try:
        from app.utils.config import get_config  # late import: config may log while loading

        config = get_config()
    except Exception:  # noqa: BLE001 - redaction must never break logging
        return []
    values = (getattr(config, name, "") or "" for name in _SECRET_FIELDS)
    return sorted({v for v in values if len(v) >= 8}, key=len, reverse=True)


def redact(text: str) -> str:
    for secret in _configured_secrets():
        text = text.replace(secret, "[secret]")
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def get_logger(name: str) -> logging.Logger:
    root = logging.getLogger("jobpilot")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler.addFilter(RedactingFilter())
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        root.propagate = False
        # httpx logs full URLs (which can contain API keys) at INFO level.
        logging.getLogger("httpx").setLevel(logging.WARNING)
    return root.getChild(name)
