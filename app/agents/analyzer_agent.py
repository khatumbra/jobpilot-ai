"""Job Description Analyzer Agent (results are cached on the job)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.backend.schemas import JobAnalysis
from app.database import repositories as repo
from app.database.models import Job
from app.services import llm
from app.services.jd_analyzer import analyze_job


def analyze(session: Session, job: Job, use_llm: bool = False) -> JobAnalysis:
    """`use_llm` is off for bulk runs so free-tier rate limits are not exhausted."""
    cached = job.analysis
    if cached and (cached.get("analyzer") == "llm" or not (use_llm and llm.is_available())):
        return JobAnalysis(**cached)
    analysis = analyze_job(repo.posting_of(job), use_llm=use_llm)
    job.analysis = analysis.model_dump()
    return analysis
