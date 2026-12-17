"""Small shared helpers."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

# Exact names only: a prefix match would also drop real IDs such as "referenceId" or "sourceId".
_TRACKING_PARAMS = {"gclid", "fbclid", "ref", "source", "src", "lever-source", "gh_src"}
_TRACKING_PREFIXES = ("utm_",)


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite does not store time zones)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def html_to_text(html: str) -> str:
    """Convert (possibly entity-escaped) HTML to readable plain text."""
    if not html:
        return ""
    if "&lt;" in html:
        html = unescape(html)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for item in soup.find_all("li"):
        item.insert(0, "\n- ")
    for block in soup.find_all(["p", "br", "div", "h1", "h2", "h3", "h4", "ul", "ol"]):
        block.append("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def normalize_url(url: str) -> str:
    """Remove tracking parameters so the same job is recognised twice."""
    if not url:
        return ""
    parts = urlsplit(url.strip())
    query = [
        (k, v) for k, v in parse_qsl(parts.query)
        if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith(_TRACKING_PREFIXES)
    ]
    # Single-page career sites put the job in the fragment ("#/job/123"); keep those.
    fragment = parts.fragment if parts.fragment.startswith(("/", "!/")) else ""
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), fragment)
    )


def stable_hash(data: object) -> str:
    """SHA-256 of a JSON-serialisable object, independent of key order."""
    payload = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def safe_filename(text: str, default: str = "document") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")
    return cleaned[:60] or default


# Spreadsheet apps run cells that start with these characters as formulas.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: object) -> object:
    """Make a value safe to put in a CSV that may be opened in Excel (CSV injection).

    Text that would be read as a formula gets a leading apostrophe, which spreadsheets
    show as plain text. Numbers and empty values are left alone.
    """
    if isinstance(value, str) and value.lstrip(" ").startswith(_FORMULA_START):
        return "'" + value
    return value


def like_contains(text: str) -> str:
    """A LIKE pattern for "contains `text`", with % _ and \\ matched literally.

    Use with `.ilike(pattern, escape="\\\\")`.
    """
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# Characters Word (XML 1.0) cannot store: C0 controls except tab, newline and carriage return,
# lone surrogates and the two non-characters.
_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def strip_control_chars(text: str) -> str:
    """Remove invisible control characters (often pasted from PDFs) that break DOCX files.

    Page breaks and vertical tabs become line breaks so the text on either side is not joined.
    """
    return _XML_INVALID.sub("", text.replace("\x0c", "\n").replace("\x0b", "\n"))
