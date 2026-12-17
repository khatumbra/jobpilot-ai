"""The `JobSource` interface and helpers shared by all adapters.

To add a source: subclass `JobSource`, implement `fetch`, and add the class to
`registry.SOURCES`. Filtering, deduplication and storage are already handled.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

import httpx

from app.backend.schemas import JobPosting, Preferences, SearchQuery
from app.services.jd_analyzer import min_experience

USER_AGENT = "JobPilot/1.0 (personal job search assistant)"
_GENERIC = {"engineer", "developer", "intern", "internship", "junior", "senior", "associate", "trainee"}
_EXPANSIONS = {
    "gen ai": "generative ai", "genai": "generative ai", "ai/ml": "ai machine learning",
    "ml": "machine learning", "nlp": "natural language processing nlp",
}
# "Account Executive - AI" mentions AI but is not an engineering job.
_NON_TECHNICAL = re.compile(
    r"\b(sales|account (executive|manager|director)|marketing|recruit\w*|counsel|customer success)\b", re.I
)
INDIA_HINTS = (
    "india", "ahmedabad", "gandhinagar", "bengaluru", "bangalore", "mumbai", "pune",
    "hyderabad", "chennai", "delhi", "noida", "gurugram", "gurgaon", "surat", "vadodara",
)


class SourceError(RuntimeError):
    """A source failed; the message is safe to show to the user."""


def make_client() -> httpx.Client:
    return httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def get_json(client: httpx.Client, url: str, params: dict | None = None):
    try:
        response = client.get(url, params=params)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        # Never include the URL: some APIs take keys as query parameters.
        raise SourceError(f"The source answered HTTP {error.response.status_code}") from error
    except (httpx.HTTPError, ValueError) as error:
        raise SourceError(f"Could not read the source ({type(error).__name__})") from error


def _keywords(role: str) -> set[str]:
    text = role.lower()
    for short, long in _EXPANSIONS.items():
        text = re.sub(rf"(?<![a-z]){re.escape(short)}(?![a-z])", long, text)
    return {w for w in re.findall(r"[a-z+#]+", text) if w not in _GENERIC}


def title_matches(title: str, roles: list[str]) -> bool:
    """Loose pre-filter: keep a title sharing a distinctive word with any role."""
    if not roles:
        return True
    if _NON_TECHNICAL.search(title) and not any(_NON_TECHNICAL.search(r) for r in roles):
        return False
    words = _keywords(title)
    all_words = set(re.findall(r"[a-z+#]+", title.lower()))
    for role in roles:
        wanted = _keywords(role)
        if not wanted:
            # Only general words ("Engineer", "Senior Developer"): keep titles that contain all of them.
            general = set(re.findall(r"[a-z+#]+", role.lower()))
            if general and general <= all_words:
                return True
            continue
        # "ai" or "python" or "machine"+"learning" must appear in the title.
        if wanted & {"machine", "learning"} and {"machine", "learning"} <= words:
            return True
        if (wanted - {"machine", "learning"}) & words:
            return True
    return False


def location_matches(job: JobPosting, query: SearchQuery) -> bool:
    wanted = query.location.lower()
    if not wanted:
        return True
    location = job.location.lower()
    if job.work_mode == "remote" or "remote" in location:
        return query.include_remote
    if not location:
        return True
    parts = [p.strip() for p in wanted.split(",") if p.strip()]
    if any(part in location for part in parts):
        return True
    # Keep jobs elsewhere in India; the matching engine scores the distance.
    return "india" in wanted and any(hint in location for hint in INDIA_HINTS)


def experience_matches(job: JobPosting, query: SearchQuery) -> bool:
    title = job.title.lower()
    if not query.include_internships and re.search(r"\bintern(ship)?\b", title):
        return False
    limit = query.max_experience_years
    if limit is None:
        return True
    if limit < 3 and re.search(r"\b(senior|sr|lead|principal|staff|head|manager|director|architect)\b", title):
        return False
    years = min_experience(f"{job.experience_text}\n{job.description}")
    return years is None or years <= limit + 1


class JobSource(ABC):
    name: str = ""
    label: str = ""
    needs: str = ""  # human-readable configuration requirement

    def __init__(self, preferences: Preferences, client: httpx.Client | None = None):
        self.preferences = preferences
        self.client = client
        self.errors: list[str] = []

    def is_configured(self) -> bool:
        return True

    @abstractmethod
    def fetch(self, client: httpx.Client, query: SearchQuery) -> list[JobPosting]:
        """Return raw postings from the source."""

    def search(self, query: SearchQuery) -> list[JobPosting]:
        if self.client is not None:
            jobs = self.fetch(self.client, query)
        else:
            with make_client() as client:
                jobs = self.fetch(client, query)
        return [
            job for job in jobs
            if title_matches(job.title, query.roles)
            and location_matches(job, query)
            and experience_matches(job, query)
        ]
