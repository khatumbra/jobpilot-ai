"""Resume-Job Matching Agent: score, store and rank."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import prompts
from app.agents import analyzer_agent
from app.backend.schemas import MatchResult
from app.database import repositories as repo
from app.database.models import Job, Match
from app.services import llm, matching_engine


def match_job(session: Session, job_id: int, resume_id: int | None = None, detailed: bool = False) -> MatchResult:
    """`detailed` also uses the LLM for job analysis and short career advice."""
    resume = repo.resolve_resume(session, resume_id)
    job = repo.get_or_404(session, Job, job_id)
    profile = repo.profile_of(resume)
    analysis = analyzer_agent.analyze(session, job, use_llm=detailed)
    result = matching_engine.match(profile, repo.posting_of(job), analysis, repo.load_preferences(session))
    if detailed:
        report = (
            f"Job: {job.title}\nScore: {result.score}\nMatched: {result.matched_skills}\n"
            f"Missing required: {result.missing_required}\nMissing preferred: {result.missing_preferred}\n"
            f"Candidate projects: {[p.name for p in profile.projects]}"
        )
        result.llm_commentary = llm.ask(prompts.MATCH_COMMENTARY, report) or ""
    row = repo.get_match(session, job.id, resume.id)
    if row is None:
        row = Match(job_id=job.id, resume_id=resume.id)
        session.add(row)
    elif not detailed:
        result.llm_commentary = row.result.get("llm_commentary", "")
    row.score, row.recommended, row.result = result.score, result.recommended, result.model_dump()
    session.flush()
    return result


def match_jobs(session: Session, resume_id: int | None = None, job_ids: list[int] | None = None) -> int:
    """Score the given jobs, or every job that is not dismissed."""
    resume = repo.resolve_resume(session, resume_id)
    query = select(Job.id).where(Job.status != "dismissed")
    if job_ids is not None:
        query = query.where(Job.id.in_(job_ids))
    ids = list(session.scalars(query))
    for job_id in ids:
        match_job(session, job_id, resume.id)
    return len(ids)


def rank(session: Session, resume_id: int, job_ids: list[int] | None = None, recommended_only: bool = False) -> list[Match]:
    query = select(Match).where(Match.resume_id == resume_id).order_by(
        Match.recommended.desc(), Match.score.desc(), Match.job_id
    )
    if job_ids is not None:
        query = query.where(Match.job_id.in_(job_ids))
    if recommended_only:
        query = query.where(Match.recommended)
    return list(session.scalars(query))
