"""Cover Letter Generation Agent."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents import analyzer_agent
from app.agents.resume_generator_agent import save_version
from app.database import repositories as repo
from app.database.models import Job, Material
from app.services import document_generator


def generate(session: Session, job_id: int, resume_id: int | None = None) -> Material:
    resume = repo.resolve_resume(session, resume_id)
    job = repo.get_or_404(session, Job, job_id)
    content, notes, generator = document_generator.build_cover_letter(
        repo.profile_of(resume), repo.posting_of(job), analyzer_agent.analyze(session, job, use_llm=True)
    )
    repo.log_event(session, "material", f"Cover letter for {job.title} at {job.company}")
    return save_version(session, job.id, resume.id, "cover_letter", content, notes, generator)
