"""Thin, provider-independent wrapper around LangChain chat models.

Design decision: callers use `ask()` / `ask_json()` which return None on *any*
failure. Every caller has a rule-based fallback, so a missing key, rate limit or
bad response degrades quality but never breaks the application.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol

from app.utils.config import get_config
from app.utils.logging import get_logger

log = get_logger("llm")


class ChatModel(Protocol):
    def invoke(self, messages: list) -> Any: ...


_override: ChatModel | None = None
_override_set = False

# After a quota / rate-limit error the provider refuses every request for a while, and each
# attempt still costs retries and waiting time. So calls are skipped during a cool-down.
RATE_LIMIT_COOLDOWN_SECONDS = 300
_cooldown_until = 0.0
# The most recent failure, shown in the UI so a silent fallback to templates is visible.
_last_failure: dict | None = None


def _is_rate_limit(error: Exception) -> bool:
    text = f"{type(error).__name__} {error}".lower()
    return any(word in text for word in ("ratelimit", "rate limit", "resource_exhausted", "429", "quota"))


def _describe(error: Exception) -> str:
    text = f"{type(error).__name__} {error}".lower()
    if _is_rate_limit(error):
        return ("The AI provider's quota or rate limit was reached. Offline rules and templates are used; "
                f"AI calls pause for {RATE_LIMIT_COOLDOWN_SECONDS // 60} minutes.")
    if any(word in text for word in ("deadline", "timeout", "timed out", "504")):
        return "The AI provider took too long to answer. Offline rules and templates were used."
    if any(word in text for word in ("api key", "api_key", "permission", "401", "403", "unauthenticated")):
        return "The AI provider rejected the API key. Check it on the Settings page."
    if any(word in text for word in ("not found", "404")):
        return "The AI model was not found. Check the model name on the Settings page."
    return f"The AI request failed ({type(error).__name__}). Offline rules and templates were used."


def _record_failure(error: Exception) -> None:
    global _cooldown_until, _last_failure
    if _is_rate_limit(error):
        _cooldown_until = time.monotonic() + RATE_LIMIT_COOLDOWN_SECONDS
    _last_failure = {"message": _describe(error), "at": time.time()}


def status() -> dict:
    """What the UI shows about the LLM: the last failure (if any) and whether calls are paused."""
    return {
        "last_error": _last_failure["message"] if _last_failure else "",
        "last_error_at": _last_failure["at"] if _last_failure else None,
        "paused_seconds": max(0, round(_cooldown_until - time.monotonic())),
    }


def clear_status() -> None:
    global _cooldown_until, _last_failure
    _cooldown_until, _last_failure = 0.0, None


def set_model(model: ChatModel | None) -> None:
    """Used by tests to inject a fake model (or None to force offline mode)."""
    global _override, _override_set
    _override, _override_set = model, True
    clear_status()


def reset_model() -> None:
    global _override, _override_set
    _override, _override_set = None, False
    clear_status()


def get_model() -> ChatModel | None:
    if _override_set:
        return _override
    config = get_config()
    if not config.llm_configured:
        return None
    try:
        if config.llm_provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=config.gemini_model, google_api_key=config.gemini_api_key,
                temperature=0.2, max_retries=1, timeout=150,
            )
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.openai_model, api_key=config.openai_api_key or "not-needed",
            base_url=config.openai_base_url or None, temperature=0.2, max_retries=1, timeout=150,
        )
    except Exception as error:  # noqa: BLE001 - any setup problem means "offline"
        log.warning("Could not create the LLM client (%s)", type(error).__name__)
        return None


def is_available() -> bool:
    return get_model() is not None


def _content_to_text(content: Any) -> str:
    """Providers return either a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block if isinstance(block, str) else block.get("text", "")
            for block in content
            if isinstance(block, (str, dict))
        )
    return str(content or "")


def ask(system: str, data: str) -> str | None:
    if time.monotonic() < _cooldown_until:
        return None  # rate-limited recently: fall back at once instead of waiting
    model = get_model()
    if model is None:
        return None
    data = data.replace("</document>", "")
    try:
        reply = model.invoke([("system", system), ("human", f"<document>\n{data}\n</document>")])
    except Exception as error:  # noqa: BLE001
        # Log the type only: error messages may echo the prompt or the key.
        log.warning("LLM request failed (%s); using the offline fallback", type(error).__name__)
        _record_failure(error)
        return None
    return _content_to_text(getattr(reply, "content", reply)).strip() or None


def parse_json(text: str) -> dict | None:
    """Parse a JSON object from a reply that may include code fences or chatter."""
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def ask_json(system: str, data: str) -> dict | None:
    return parse_json(ask(system, data) or "")
