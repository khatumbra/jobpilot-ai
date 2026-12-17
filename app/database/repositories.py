"""Reusable database queries. All SQL goes through the ORM (parameterised)."""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.backend.schemas import JobPosting, Preferences, ResumeProfile
from app.database.models import AppSetting, Event, Job, Match, Material, Resume
from app.utils.helpers import normalize_url, squash, stable_hash


class NotFoundError(LookupError):
    pass


def get_or_404(session: Session, model: type, key: int):
    row = session.get(model, key)
    if row is None:
        raise NotFoundError(f"{model.__name__} {key} was not found")
    return row


def log_event(session: Session, kind: str, message: str, application_id: int | None = None) -> None:
    session.add(Event(kind=kind, message=message[:500], application_id=application_id))


# --- preferences -----------------------------------------------------------
def load_preferences(session: Session) -> Preferences:
    row = session.get(AppSetting, "preferences")
    return Preferences(**row.value) if row else Preferences()


def save_preferences(session: Session, preferences: Preferences) -> Preferences:
    session.merge(AppSetting(key="preferences", value=preferences.model_dump()))
    session.flush()  # so a later read in this session sees it
    return preferences


# --- resumes ---------------------------------------------------------------
def active_resume(session: Session) -> Resume | None:
    return session.scalar(select(Resume).where(Resume.is_active).limit(1))


def resolve_resume(session: Session, resume_id: int | None = None) -> Resume:
    if resume_id:
        return get_or_404(session, Resume, resume_id)
    resume = active_resume(session)
    if resume is None:
        raise NotFoundError("No resume uploaded yet. Upload one on the My Resume page.")
    return resume


def set_active_resume(session: Session, resume_id: int) -> Resume:
    resume = get_or_404(session, Resume, resume_id)
    session.execute(update(Resume).values(is_active=False))
    resume.is_active = True
    return resume


def profile_of(resume: Resume) -> ResumeProfile:
    return ResumeProfile(**resume.profile)


# --- jobs ------------------------------------------------------------------
def job_fingerprint(posting: JobPosting) -> str:
    """Same company + title + location = same job, even from two sources."""
    key = [squash(v).lower() for v in (posting.company, posting.title, posting.location)]
    return stable_hash(key)


def find_duplicate(session: Session, posting: JobPosting) -> Job | None:
    url_key = normalize_url(posting.apply_url)
    if url_key:
        existing = session.scalar(select(Job).where(Job.url_key == url_key).limit(1))
        if existing:
            return existing
    return session.scalar(select(Job).where(Job.fingerprint == job_fingerprint(posting)))


def add_job(session: Session, posting: JobPosting) -> tuple[Job, bool]:
    """Insert a job unless it is a duplicate. Returns (job, was_created)."""
    existing = find_duplicate(session, posting)
    if existing:
        return existing, False
    data = posting.model_dump()
    for column in ("title", "company", "location", "external_id", "salary", "experience_text"):
        data[column] = data[column][: Job.__table__.c[column].type.length]
    job = Job(
        **data,
        fingerprint=job_fingerprint(posting),
        url_key=normalize_url(posting.apply_url)[:1000],
    )
    session.add(job)
    session.flush()
    return job, True


def posting_of(job: Job) -> JobPosting:
    return JobPosting(**{name: getattr(job, name) for name in JobPosting.model_fields})


# --- matches and materials -------------------------------------------------
def get_match(session: Session, job_id: int, resume_id: int) -> Match | None:
    return session.scalar(
        select(Match).where(Match.job_id == job_id, Match.resume_id == resume_id)
    )


def latest_material(session: Session, job_id: int, resume_id: int, kind: str) -> Material | None:
    return session.scalar(
        select(Material)
        .where(Material.job_id == job_id, Material.resume_id == resume_id, Material.kind == kind)
        .order_by(Material.version.desc())
        .limit(1)
    )
