"""Resume endpoints."""
from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.agents import resume_agent
from app.backend.routes.common import resume_out
from app.backend.schemas import ResumeProfile
from app.database import repositories as repo
from app.database.connection import session_scope
from app.database.models import Resume
from app.utils.config import get_config

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.get("")
def list_resumes():
    with session_scope() as session:
        return [resume_out(r) for r in session.scalars(select(Resume).order_by(Resume.id.desc()))]


@router.post("", status_code=201)
def upload_resume(file: UploadFile = File(...)):
    # Read one byte past the limit so oversized files are rejected without loading them fully.
    data = file.file.read(get_config().max_upload_mb * 1024 * 1024 + 1)
    with session_scope() as session:
        return resume_out(resume_agent.upload(session, file.filename or "resume", data))


@router.put("/{resume_id}/profile")
def save_profile(resume_id: int, profile: ResumeProfile):
    with session_scope() as session:
        return resume_out(resume_agent.save_profile(session, resume_id, profile))


@router.post("/{resume_id}/activate")
def activate(resume_id: int):
    with session_scope() as session:
        return resume_out(repo.set_active_resume(session, resume_id))


@router.get("/{resume_id}/file")
def original_file(resume_id: int):
    with session_scope() as session:
        resume = repo.get_or_404(session, Resume, resume_id)
        path = resume_agent.resume_file(resume)
        if not path.is_file():
            raise repo.NotFoundError("The original file is missing from the resumes folder. Upload it again.")
        return FileResponse(path, filename=resume.label)


@router.delete("/{resume_id}", status_code=204)
def delete_resume(resume_id: int):
    with session_scope() as session:
        resume_agent.delete_resume(session, resume_id)
