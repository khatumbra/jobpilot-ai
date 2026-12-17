"""Job Search Agent: query sources, deduplicate and store."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backend.schemas import JobPosting, SearchQuery
from app.database import repositories as repo
from app.database.models import Job
from app.services.job_sources.base import SourceError
from app.services.job_sources.registry import SOURCES
from app.services.job_sources.url_import import import_from_url
from app.services.matching_engine import _LEVEL_YEARS
from app.utils.helpers import utcnow
from app.utils.logging import get_logger

log = get_logger("job_search")


def default_query(session: Session, **overrides) -> SearchQuery:
    prefs = repo.load_preferences(session)
    values = dict(
        roles=prefs.target_roles, location=prefs.location, include_remote=prefs.include_remote,
        include_internships=prefs.include_internships,
        max_experience_years=_LEVEL_YEARS[prefs.experience_level], sources=prefs.enabled_sources,
    )
    values.update({k: v for k, v in overrides.items() if v is not None})
    return SearchQuery(**values)


def search(session: Session, query: SearchQuery, client=None) -> dict:
    prefs = repo.load_preferences(session)
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    used = session.scalar(select(func.count(Job.id)).where(Job.discovered_at >= today, Job.is_mock.is_(False)))
    remaining = max(prefs.daily_job_limit - used, 0)
    result = {"found": 0, "new": 0, "duplicates": 0, "over_limit": 0, "job_ids": [], "errors": [], "skipped": []}

    for name in query.sources or prefs.enabled_sources:
        source_class = SOURCES.get(name)
        if source_class is None:
            result["errors"].append(f"Unknown source '{name}'")
            continue
        source = source_class(prefs, client)
        if not source.is_configured():
            result["skipped"].append(f"{source.label}: {source.needs}")
            continue
        try:
            postings = source.search(query)
        except Exception as error:  # noqa: BLE001 - one broken source must not stop the others
            message = str(error) if isinstance(error, SourceError) else f"unexpected {type(error).__name__}"
            result["errors"].append(f"{source.label}: {message}")
            log.warning("Source %s failed: %s", name, type(error).__name__)
            continue
        result["errors"].extend(source.errors)
        for posting in postings:
            result["found"] += 1
            existing = repo.find_duplicate(session, posting)
            if existing:
                result["duplicates"] += 1
                job = existing
            elif remaining <= 0 and not posting.is_mock:
                result["over_limit"] += 1
                continue
            else:
                job, _ = repo.add_job(session, posting)
                result["new"] += 1
                remaining -= 0 if posting.is_mock else 1
            if job.id not in result["job_ids"]:
                result["job_ids"].append(job.id)
    repo.log_event(session, "search", f"Job search: {result['new']} new, {result['duplicates']} already known")
    return result


def add_job(session: Session, posting: JobPosting) -> tuple[Job, bool]:
    """Manually pasted job."""
    job, created = repo.add_job(session, posting)
    if created:
        repo.log_event(session, "job", f"Added job: {job.title} at {job.company}")
    return job, created


def add_from_url(session: Session, url: str, client=None) -> tuple[Job, bool]:
    return add_job(session, import_from_url(url, client))
