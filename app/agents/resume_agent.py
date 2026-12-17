"""Resume Parser Agent: upload, parse, review, version and delete resumes."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.backend.schemas import ResumeProfile
from app.database import repositories as repo
from app.database.models import Application, Match, Material, Resume
from app.services import resume_parser
from app.utils.config import get_config
from app.utils.logging import get_logger

log = get_logger("resume_agent")


def resume_file(resume: Resume) -> Path:
    """Where the uploaded file is now: always inside the current upload folder.

    Older records hold a full path (for example from before the project was moved);
    only its file name is used, so they keep working and nothing outside the upload
    folder can ever be read or deleted.
    """
    name = Path(resume.stored_path.replace("\\", "/")).name
    return get_config().upload_dir / name


def upload(session: Session, filename: str, data: bytes) -> Resume:
    config = get_config()
    kind = resume_parser.validate_upload(filename, data, config.max_upload_mb)
    text = resume_parser.extract_text(data, kind)
    profile, parser = resume_parser.parse_resume(text)

    # A random name: the user's file name is never used as a path.
    # Only the file name is stored, so moving the project or DATA_DIR keeps the link valid.
    name = f"{uuid.uuid4().hex}.{kind}"
    (config.upload_dir / name).write_bytes(data)
    label = Path(filename.replace("\\", "/")).name[:200]
    resume = Resume(label=label, stored_path=name, profile=profile.model_dump(), parser=parser)
    session.add(resume)
    session.flush()
    repo.set_active_resume(session, resume.id)
    repo.log_event(session, "resume", f"Resume version {resume.id} uploaded and parsed")
    log.info("Parsed resume id=%s parser=%s skills=%d", resume.id, parser, len(profile.skills))
    return resume


def save_profile(session: Session, resume_id: int, profile: ResumeProfile) -> Resume:
    """Store the user's reviewed version. Old match scores are now stale."""
    resume = repo.get_or_404(session, Resume, resume_id)
    resume.profile = profile.model_dump()
    resume.confirmed = True
    session.execute(delete(Match).where(Match.resume_id == resume_id))
    return resume


def delete_resume(session: Session, resume_id: int) -> None:
    """Remove the file, the profile and everything derived from it."""
    resume = repo.get_or_404(session, Resume, resume_id)
    material_ids = list(session.scalars(select(Material.id).where(Material.resume_id == resume_id)))
    if material_ids:
        affected = session.scalars(select(Application).where(
            Application.resume_material_id.in_(material_ids) | Application.cover_material_id.in_(material_ids)
        )).all()
        for application in affected:
            application.answers = []  # may quote the resume
            application.approval_hash = ""
            shutil.rmtree(get_config().generated_dir / f"application_{application.id}", ignore_errors=True)
        session.execute(update(Application).where(Application.resume_material_id.in_(material_ids))
                        .values(resume_material_id=None))
        session.execute(update(Application).where(Application.cover_material_id.in_(material_ids))
                        .values(cover_material_id=None))
    was_active = resume.is_active
    resume_file(resume).unlink(missing_ok=True)
    session.delete(resume)
    session.flush()
    if was_active:
        newest = session.scalar(select(Resume).order_by(Resume.id.desc()).limit(1))
        if newest is not None:
            repo.set_active_resume(session, newest.id)
    repo.log_event(session, "resume", f"Resume version {resume_id} deleted")
