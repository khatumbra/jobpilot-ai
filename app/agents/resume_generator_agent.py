"""Resume Customization Agent. Every generation or edit is a new version."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents import analyzer_agent
from app.database import repositories as repo
from app.database.models import Job, Material
from app.services import document_generator


def save_version(session: Session, job_id: int, resume_id: int, kind: str,
                 content: str, warnings: list[str], generator: str) -> Material:
    previous = repo.latest_material(session, job_id, resume_id, kind)
    material = Material(
        job_id=job_id, resume_id=resume_id, kind=kind, content=content, warnings=warnings,
        generator=generator, version=(previous.version + 1) if previous else 1,
    )
    session.add(material)
    session.flush()
    return material


def generate(session: Session, job_id: int, resume_id: int | None = None) -> Material:
    resume = repo.resolve_resume(session, resume_id)
    job = repo.get_or_404(session, Job, job_id)
    content, notes, generator = document_generator.build_resume(
        repo.profile_of(resume), repo.posting_of(job), analyzer_agent.analyze(session, job, use_llm=True)
    )
    repo.log_event(session, "material", f"Tailored resume for {job.title} at {job.company}")
    return save_version(session, job.id, resume.id, "resume", content, notes, generator)


def edit(session: Session, material_id: int, content: str) -> Material:
    """Save the user's edit and warn (not block) about unsupported claims."""
    material = repo.get_or_404(session, Material, material_id)
    job = repo.get_or_404(session, Job, material.job_id)
    resume = repo.resolve_resume(session, material.resume_id)
    warnings = [
        f"Please confirm: {w}"
        for w in document_generator.check_claims(content, repo.profile_of(resume), repo.posting_of(job))
    ]
    return save_version(session, job.id, resume.id, material.kind, content, warnings, "edited")
