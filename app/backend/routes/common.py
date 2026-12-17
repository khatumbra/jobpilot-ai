"""Converting database rows into API responses."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents import application_agent
from app.database.models import Application, Job, Match, Material, Resume
from app.database import repositories as repo


def resume_out(r: Resume) -> dict:
    return {"id": r.id, "label": r.label, "profile": r.profile, "confirmed": r.confirmed,
            "is_active": r.is_active, "parser": r.parser, "created_at": r.created_at.isoformat(timespec="seconds")}


def job_out(job: Job, match: Match | None = None, detail: bool = False) -> dict:
    data = {
        "id": job.id, "title": job.title, "company": job.company, "location": job.location,
        "work_mode": job.work_mode, "salary": job.salary, "posted_at": job.posted_at,
        "source": job.source, "apply_url": job.apply_url, "status": job.status, "is_mock": job.is_mock,
        "discovered_at": job.discovered_at.isoformat(timespec="seconds"),
        "score": match.score if match else None,
        "recommended": match.recommended if match else None,
        "min_experience_years": (job.analysis or {}).get("min_experience_years"),
    }
    if detail:
        data.update(
            description=job.description, analysis=job.analysis, experience_text=job.experience_text,
            required_skills=(job.analysis or {}).get("required_skills", job.required_skills),
            preferred_skills=(job.analysis or {}).get("preferred_skills", job.preferred_skills),
            match=match.result if match else None,
        )
    return data


def material_out(m: Material) -> dict:
    return {"id": m.id, "job_id": m.job_id, "resume_id": m.resume_id, "kind": m.kind, "version": m.version,
            "content": m.content, "warnings": m.warnings, "generator": m.generator,
            "created_at": m.created_at.isoformat(timespec="seconds")}


def _applicant(session: Session, material: Material | None) -> dict:
    resume = session.get(Resume, material.resume_id) if material else None
    return application_agent.applicant_fields(repo.profile_of(resume)) if resume else {}


def application_out(session: Session, a: Application, detail: bool = False) -> dict:
    data = {
        "id": a.id, "job_id": a.job_id, "company": a.company, "job_title": a.job_title, "job_url": a.job_url,
        "match_score": a.match_score, "status": a.status, "notes": a.notes,
        "applied_date": a.applied_at.date().isoformat() if a.applied_at else None,
        "follow_up_date": a.follow_up_date.isoformat() if a.follow_up_date else None,
        "updated_at": a.updated_at.isoformat(timespec="seconds"),
    }
    resume = session.get(Material, a.resume_material_id or 0)
    letter = session.get(Material, a.cover_material_id or 0)
    data["resume_version"] = f"v{resume.version}" if resume else None
    data["cover_letter_version"] = f"v{letter.version}" if letter else None
    if detail:
        data.update(
            answers=a.answers, approved=application_agent.is_approved(session, a),
            resume=material_out(resume) if resume else None,
            cover_letter=material_out(letter) if letter else None,
            # From the resume the documents were made from, which may not be the active one.
            applicant=_applicant(session, resume),
        )
    return data
