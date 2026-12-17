"""Application Tracking Agent."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.backend.schemas import APPLICATION_STATUSES, SUBMITTED_STATUSES, ApplicationUpdate
from app.database import repositories as repo
from app.database.models import Application, Job
from app.utils.helpers import like_contains, utcnow

FOLLOW_UP_DAYS = 7
_JOB_STATUS = {"saved": "Saved", "shortlisted": "Shortlisted"}
_NOT_YET_SENT = {"Saved", "Shortlisted", "Ready to Apply"}


class DuplicateApplicationError(ValueError):
    pass


class MockJobError(ValueError):
    """A MOCK (fake) job cannot be recorded as sent."""


def check_not_already_applied(session: Session, job: Job) -> None:
    """Also catches the same role listed twice (for example with another location)."""
    _check_no_submitted(session, job.company, job.title)


def _check_no_submitted(session: Session, company: str, title: str, exclude_id: int | None = None) -> None:
    query = select(Application).where(
        func.lower(Application.company) == company.lower(),
        func.lower(Application.job_title) == title.lower(),
        Application.status.in_(SUBMITTED_STATUSES),
    )
    if exclude_id is not None:
        query = query.where(Application.id != exclude_id)
    existing = session.scalar(query.limit(1))
    if existing:
        raise DuplicateApplicationError(
            f"You already applied to '{existing.job_title}' at {existing.company} "
            f"(application #{existing.id}, status {existing.status})."
        )


def ensure_application(session: Session, job_id: int, status: str = "Saved") -> Application:
    """Return the job's application record, creating it if needed (never two)."""
    application = session.scalar(select(Application).where(Application.job_id == job_id))
    if application:
        return application
    job = repo.get_or_404(session, Job, job_id)
    resume = repo.active_resume(session)
    match = repo.get_match(session, job_id, resume.id) if resume else None
    application = Application(
        job_id=job.id, company=job.company, job_title=job.title, job_url=job.apply_url,
        match_score=match.score if match else None, status=status,
    )
    session.add(application)
    session.flush()
    repo.log_event(session, "application", f"{status}: {job.title} at {job.company}", application.id)
    return application


def set_job_status(session: Session, job_id: int, status: str) -> Job:
    """Save, shortlist or dismiss a job; saved and shortlisted ones are tracked."""
    if status not in ("new", "saved", "shortlisted", "dismissed"):
        raise ValueError("Unknown job status")
    job = repo.get_or_404(session, Job, job_id)
    job.status = status
    if status in _JOB_STATUS:
        application = ensure_application(session, job_id, _JOB_STATUS[status])
        if application.status == "Saved":
            application.status = _JOB_STATUS[status]
    return job


def update(session: Session, application_id: int, change: ApplicationUpdate) -> Application:
    application = repo.get_or_404(session, Application, application_id)
    if change.status and change.status != application.status:
        if change.status not in APPLICATION_STATUSES:
            raise ValueError("Unknown application status")
        job = session.get(Job, application.job_id) if application.job_id else None
        if change.status in SUBMITTED_STATUSES and job is not None and job.is_mock:
            # Same rule as confirm_submitted: fake jobs never count as sent applications.
            raise MockJobError("This is a MOCK job: it cannot be marked as "
                               f"'{change.status}' because nothing was sent.")
        if change.status in SUBMITTED_STATUSES and application.status not in SUBMITTED_STATUSES:
            # Same guard as the apply path: never record two submissions for one role.
            _check_no_submitted(session, application.company, application.job_title, exclude_id=application.id)
        set_status(session, application, change.status)
    if change.notes is not None:
        application.notes = change.notes
    if change.clear_follow_up:
        application.follow_up_date = None
    elif change.follow_up_date is not None:
        application.follow_up_date = change.follow_up_date
    return application


def set_status(session: Session, application: Application, status: str) -> None:
    previous, application.status = application.status, status
    if status == "Applied" and application.applied_at is None:
        application.applied_at = utcnow()
        application.follow_up_date = date.today() + timedelta(days=FOLLOW_UP_DAYS)  # your local date
    if status in ("Rejected", "Withdrawn"):
        application.follow_up_date = None
    if status in _NOT_YET_SENT and previous in SUBMITTED_STATUSES:
        # Moved back (e.g. "Applied" set by mistake): it was not sent, so no applied date or reminder.
        # "Withdrawn" keeps its applied date: that application really was sent.
        application.applied_at = None
        application.follow_up_date = None
    repo.log_event(session, "status", f"{application.job_title} at {application.company}: {previous} -> {status}",
                   application.id)


def list_applications(session: Session, status: str = "", search: str = "", sort: str = "updated") -> list[Application]:
    query = select(Application)
    if status:
        query = query.where(Application.status == status)
    if search:
        like = like_contains(search)  # "%" and "_" are searched for literally
        query = query.where(or_(
            Application.company.ilike(like, escape="\\"), Application.job_title.ilike(like, escape="\\"),
            Application.notes.ilike(like, escape="\\"),
        ))
    order = {
        "updated": Application.updated_at.desc(), "score": Application.match_score.desc().nullslast(),
        "applied": Application.applied_at.desc().nullslast(), "company": Application.company.asc(),
        "follow_up": Application.follow_up_date.asc().nullslast(),
    }.get(sort, Application.updated_at.desc())
    return list(session.scalars(query.order_by(order, Application.id.desc())))
