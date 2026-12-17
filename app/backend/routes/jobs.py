"""Job discovery and matching endpoints."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import or_, select

from app.agents import job_search_agent, matching_agent, tracking_agent
from app.backend.routes.common import job_out
from app.backend.schemas import JobPosting, SearchQuery
from app.database import repositories as repo
from app.database.connection import session_scope
from app.database.models import Job, Match
from app.services.job_sources.registry import SOURCES, search_links
from app.utils.helpers import like_contains

router = APIRouter(tags=["jobs"])


class SearchRequest(BaseModel):
    roles: list[str] | None = None
    location: str | None = None
    include_remote: bool | None = None
    include_internships: bool | None = None
    max_experience_years: float | None = None
    sources: list[str] | None = None


class UrlRequest(BaseModel):
    url: str


class StatusRequest(BaseModel):
    status: str


@router.get("/jobs")
def list_jobs(q: str = "", location: str = "", work_mode: str = "", status: str = "", source: str = "",
              max_experience: float | None = None, min_score: int = 0, include_mock: bool = True,
              limit: int = 200):
    with session_scope() as session:
        resume = repo.active_resume(session)
        query = select(Job, Match).outerjoin(
            Match, (Match.job_id == Job.id) & (Match.resume_id == (resume.id if resume else -1))
        )
        if q:
            pattern = like_contains(q)  # "%" and "_" are searched for literally
            query = query.where(or_(Job.title.ilike(pattern, escape="\\"), Job.company.ilike(pattern, escape="\\")))
        if location:
            query = query.where(Job.location.ilike(like_contains(location), escape="\\"))
        if work_mode:
            query = query.where(Job.work_mode == work_mode)
        query = query.where(Job.status == status) if status else query.where(Job.status != "dismissed")
        if source:
            query = query.where(Job.source == source)
        if not include_mock:
            query = query.where(Job.is_mock.is_(False))
        if min_score:
            query = query.where(Match.score >= min_score)
        query = query.order_by(Match.score.desc().nullslast(), Job.id.desc())
        rows = [job_out(job, match) for job, match in session.execute(query)]
        if max_experience is not None:
            rows = [r for r in rows if r["min_experience_years"] is None or r["min_experience_years"] <= max_experience]
        return rows[: max(1, min(limit, 1000))]


@router.get("/jobs/{job_id}")
def get_job(job_id: int):
    with session_scope() as session:
        job = repo.get_or_404(session, Job, job_id)
        resume = repo.active_resume(session)
        return job_out(job, repo.get_match(session, job_id, resume.id) if resume else None, detail=True)


@router.post("/jobs", status_code=201)
def add_job(posting: JobPosting):
    posting.source, posting.is_mock = "manual", False
    with session_scope() as session:
        job, created = job_search_agent.add_job(session, posting)
        return {**job_out(job), "created": created}


@router.post("/jobs/import-url", status_code=201)
def import_url(request: UrlRequest):
    with session_scope() as session:
        job, created = job_search_agent.add_from_url(session, request.url)
        return {**job_out(job), "created": created}


@router.post("/jobs/search")
def search(request: SearchRequest):
    with session_scope() as session:
        query: SearchQuery = job_search_agent.default_query(session, **request.model_dump())
        result = job_search_agent.search(session, query)
        if repo.active_resume(session):
            matching_agent.match_jobs(session, job_ids=result["job_ids"])
        return result


@router.post("/jobs/{job_id}/status")
def set_status(job_id: int, request: StatusRequest):
    with session_scope() as session:
        return job_out(tracking_agent.set_job_status(session, job_id, request.status))


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: int):
    with session_scope() as session:
        session.delete(repo.get_or_404(session, Job, job_id))


@router.get("/sources")
def sources():
    with session_scope() as session:
        prefs = repo.load_preferences(session)
    return [
        {"name": name, "label": cls.label, "configured": cls(prefs).is_configured(), "needs": cls.needs,
         "enabled": name in prefs.enabled_sources}
        for name, cls in SOURCES.items()
    ]


@router.get("/search-links")
def links(role: str, location: str = ""):
    return search_links(role, location)


@router.post("/matches")
def match_all():
    with session_scope() as session:
        return {"matched": matching_agent.match_jobs(session)}


@router.post("/matches/{job_id}")
def match_one(job_id: int, detailed: bool = True):
    with session_scope() as session:
        return matching_agent.match_job(session, job_id, detailed=detailed)
