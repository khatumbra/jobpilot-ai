"""The list of available sources, plus manual search links."""
from __future__ import annotations

from urllib.parse import quote_plus

from app.services.job_sources.base import JobSource
from app.services.job_sources.mock import MockSource
from app.services.job_sources.public_apis import (
    AdzunaSource, ArbeitnowSource, AshbySource, GreenhouseSource, LeverSource, RemotiveSource,
)

SOURCES: dict[str, type[JobSource]] = {
    cls.name: cls
    for cls in (
        RemotiveSource, ArbeitnowSource, GreenhouseSource, LeverSource, AshbySource,
        AdzunaSource, MockSource,
    )
}


def search_links(role: str, location: str) -> dict[str, str]:
    """Search pages for you to open yourself. JobPilot never scrapes these."""
    query, place = quote_plus(role), quote_plus(location)
    return {
        "Google Jobs": f"https://www.google.com/search?q={query}+jobs+in+{place}&udm=8",
        "LinkedIn": f"https://www.linkedin.com/jobs/search/?keywords={query}&location={place}",
        "Naukri": f"https://www.naukri.com/jobs-in-india?k={query}&l={place}",
        "Indeed": f"https://in.indeed.com/jobs?q={query}&l={place}",
    }
