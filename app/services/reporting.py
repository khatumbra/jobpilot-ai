"""Dashboard statistics, daily summary and data retention."""
from __future__ import annotations

import shutil
from datetime import date, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.backend.schemas import SUBMITTED_STATUSES
from app.database import repositories as repo
from app.database.models import Application, Event, Job, Match
from app.utils.config import get_config
from app.utils.helpers import utcnow

_CLOSED = ("Rejected", "Withdrawn", "Offer")


def _not_mock():
    """Applications for real jobs (or whose job was deleted): MOCK jobs never count as sent."""
    return or_(Application.job_id.is_(None), Application.job_id.not_in(select(Job.id).where(Job.is_mock.is_(True))))


def dashboard_stats(session: Session) -> dict:
    resume = repo.active_resume(session)
    jobs = session.scalar(select(func.count(Job.id)).where(Job.is_mock.is_(False)))
    mock_jobs = session.scalar(select(func.count(Job.id)).where(Job.is_mock.is_(True)))
    scores: list[int] = []
    matching = 0
    if resume:
        rows = session.execute(
            select(Match.score, Match.recommended).join(Job, Job.id == Match.job_id)
            .where(Match.resume_id == resume.id, Job.is_mock.is_(False))
        ).all()
        scores = [r.score for r in rows]
        matching = sum(r.recommended for r in rows)
    by_status = dict(session.execute(
        select(Application.status, func.count(Application.id)).where(_not_mock()).group_by(Application.status)
    ).all())
    return {
        "jobs_discovered": jobs, "mock_jobs": mock_jobs, "jobs_matching": matching,
        "jobs_shortlisted": session.scalar(
            select(func.count(Job.id)).where(Job.status == "shortlisted", Job.is_mock.is_(False))
        ),
        "applications_submitted": session.scalar(
            select(func.count(Application.id)).where(Application.applied_at.is_not(None), _not_mock())
        ),
        "interviews": by_status.get("Interview", 0), "offers": by_status.get("Offer", 0),
        "average_match_score": round(sum(scores) / len(scores), 1) if scores else None,
        "scores": scores, "by_status": by_status,
        "recent_activity": [
            {"when": e.created_at.isoformat(timespec="minutes"), "message": e.message}
            for e in session.scalars(select(Event).order_by(Event.id.desc()).limit(10))
        ],
        "follow_ups_due": follow_ups_due(session),
    }


def follow_ups_due(session: Session) -> list[dict]:
    rows = session.scalars(select(Application).where(
        Application.follow_up_date <= date.today(), Application.status.not_in(_CLOSED), _not_mock()
    ).order_by(Application.follow_up_date))
    return [{"id": a.id, "company": a.company, "job_title": a.job_title,
             "follow_up_date": a.follow_up_date.isoformat()} for a in rows]


def daily_summary(session: Session) -> dict:
    since = utcnow() - timedelta(days=1)
    resume = repo.active_resume(session)
    new_jobs = session.scalar(
        select(func.count(Job.id)).where(Job.discovered_at >= since, Job.is_mock.is_(False))
    )
    top = []
    if resume:
        rows = session.execute(
            select(Job.title, Job.company, Job.apply_url, Match.score).join(Match, Match.job_id == Job.id)
            .where(Match.resume_id == resume.id, Match.recommended, Job.discovered_at >= since,
                   Job.is_mock.is_(False))
            .order_by(Match.score.desc()).limit(5)
        ).all()
        top = [{"title": r.title, "company": r.company, "url": r.apply_url, "score": r.score} for r in rows]
    applied = session.scalar(
        select(func.count(Application.id)).where(Application.applied_at >= since, _not_mock())
    )
    pending = session.scalar(
        select(func.count(Application.id)).where(Application.status == "Ready to Apply", _not_mock())
    )
    due = follow_ups_due(session)

    lines = [f"JobPilot daily summary - {utcnow():%d %b %Y}",
             f"New jobs in the last 24 hours: {new_jobs}",
             f"Applications sent: {applied}", f"Approved and waiting to be sent: {pending}"]
    lines += ["", "Top new matches:"] + ([f"  {j['score']}  {j['title']} - {j['company']}" for j in top] or ["  none"])
    lines += ["", "Follow-ups due:"] + ([f"  {f['job_title']} - {f['company']}" for f in due] or ["  none"])
    return {"new_jobs": new_jobs, "top_matches": top, "applied": applied, "pending": pending,
            "follow_ups": due, "text": "\n".join(lines)}


def purge_old_data(session: Session) -> dict:
    """Delete untouched jobs and exported files older than the retention period."""
    days = repo.load_preferences(session).retention_days
    cutoff = utcnow() - timedelta(days=days)
    tracked = select(Application.job_id).where(Application.job_id.is_not(None))
    jobs = session.scalars(select(Job).where(
        Job.discovered_at < cutoff, Job.status.in_(("new", "dismissed")), Job.id.not_in(tracked)
    )).all()
    for job in jobs:
        session.delete(job)
    folders = 0
    for folder in get_config().generated_dir.glob("application_*"):
        if folder.is_dir() and folder.stat().st_mtime < (utcnow() - timedelta(days=days)).timestamp():
            shutil.rmtree(folder, ignore_errors=True)
            folders += 1
    repo.log_event(session, "retention", f"Removed {len(jobs)} old jobs and {folders} export folders")
    return {"jobs_removed": len(jobs), "export_folders_removed": folders, "retention_days": days}


__all__ = ["dashboard_stats", "daily_summary", "follow_ups_due", "purge_old_data", "SUBMITTED_STATUSES"]
