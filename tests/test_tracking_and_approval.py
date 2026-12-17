from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from app.agents import application_agent as apps, job_search_agent, resume_agent, tracking_agent
from app.backend.schemas import ApplicationUpdate, ApprovalRequest, ScreeningAnswer
from app.database import repositories as repo
from app.database.models import Application, Job, Resume
from app.services import reporting
from app.utils.config import get_config

ALL_YES = ApprovalRequest(share_personal_info=True, resume_selected=True,
                          cover_letter_selected=True, answers_reviewed=True)


@pytest.fixture
def prepared(ready, session):
    _, job_id = ready
    return apps.prepare(session, job_id)


def test_preparation_drafts_factual_answers_and_leaves_sensitive_ones_blank(prepared):
    answers = {a["question"]: a for a in prepared.answers}
    assert answers["How many years of professional experience do you have?"]["answer"] == "0"
    sensitive = [a for a in prepared.answers if a["sensitive"]]
    assert {a["category"] for a in sensitive} == {"salary", "work_authorization", "relocation"}
    assert all(a["answer"] == "" for a in sensitive)


@pytest.mark.parametrize("question,category", [
    ("Expected CTC?", "salary"), ("Do you need visa sponsorship?", "work_authorization"),
    ("Have you ever been convicted?", "legal"), ("Open to relocation?", "relocation"),
    ("I consent to data processing", "consent"), ("What is your gender?", "demographic"),
])
def test_sensitive_questions(question, category):
    assert apps.classify_question(question) == (category, True)


def test_nothing_proceeds_without_approval(prepared, session):
    for action in (lambda: apps.assist(session, prepared.id), lambda: apps.confirm_submitted(session, prepared.id)):
        with pytest.raises(apps.ApprovalError):
            action()
    with pytest.raises(apps.ApprovalError, match="cover letter"):
        apps.approve(session, prepared.id, ApprovalRequest(share_personal_info=True, resume_selected=True))


def test_unanswered_required_question_blocks_approval(prepared, session):
    answers = [ScreeningAnswer(**a) for a in prepared.answers]
    apps.set_answers(session, prepared.id, answers + [ScreeningAnswer(question="Expected salary in INR?")])
    with pytest.raises(apps.ApprovalError, match="Expected salary"):
        apps.approve(session, prepared.id, ALL_YES)


def test_approve_then_manual_assist_then_confirm(prepared, session):
    apps.approve(session, prepared.id, ALL_YES)
    assert prepared.status == "Ready to Apply" and apps.is_approved(session, prepared)
    result = apps.assist(session, prepared.id)
    assert result["mode"] == "manual" and not result["submitted"]
    assert result["apply_url"] == "https://careers.example.com/jobs/1"
    assert prepared.applied_at is None
    apps.confirm_submitted(session, prepared.id)
    assert prepared.status == "Applied" and prepared.follow_up_date == date.today() + timedelta(days=7)
    with pytest.raises(tracking_agent.DuplicateApplicationError):
        apps.confirm_submitted(session, prepared.id)
    with pytest.raises(tracking_agent.DuplicateApplicationError):
        apps.prepare(session, prepared.job_id)


@pytest.mark.parametrize("change", ["answers", "document", "profile", "link"])
def test_any_change_cancels_approval(prepared, session, change):
    apps.approve(session, prepared.id, ALL_YES)
    if change == "answers":
        answers = [ScreeningAnswer(**a) for a in prepared.answers]
        answers[0].answer = "Edited."
        apps.set_answers(session, prepared.id, answers)
    elif change == "document":
        from app.agents import resume_generator_agent

        edited = resume_generator_agent.edit(session, prepared.resume_material_id, "# Asha\nEdited")
        apps.prepare(session, prepared.job_id, resume_material_id=edited.id)
    elif change == "profile":
        resume = repo.active_resume(session)
        resume.profile = {**resume.profile, "phone": "+91 91111 11111"}
    else:
        session.get(Job, prepared.job_id).apply_url = "https://evil.example.com"
    assert not apps.is_approved(session, prepared)
    with pytest.raises(apps.ApprovalError):
        apps.assist(session, prepared.id)


def test_auto_submit_is_off_by_default(prepared, session):
    apps.approve(session, prepared.id, ALL_YES)
    with pytest.raises(apps.ApprovalError, match="turned off"):
        apps.assist(session, prepared.id, mode="browser", submit=True)


def test_edits_with_unsupported_claims_are_flagged(prepared, session):
    from app.agents import resume_generator_agent

    material = resume_generator_agent.edit(session, prepared.resume_material_id, "# Asha\nKubernetes expert")
    assert material.version == 2 and "Kubernetes" in material.warnings[0]


def test_unconfirmed_resume_cannot_be_used(ready, session):
    _, job_id = ready
    repo.active_resume(session).confirmed = False
    with pytest.raises(apps.ApprovalError, match="Review"):
        apps.prepare(session, job_id)


def test_one_application_per_job(ready, session):
    _, job_id = ready
    first = tracking_agent.ensure_application(session, job_id)
    assert tracking_agent.ensure_application(session, job_id) is first
    session.add(Application(job_id=job_id, company="x", job_title="y"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_same_role_listed_twice_is_not_applied_twice(ready, session, junior_job):
    _, job_id = ready
    tracking_agent.update(session, tracking_agent.ensure_application(session, job_id).id,
                          ApplicationUpdate(status="Applied"))
    other, created = job_search_agent.add_job(session, junior_job.model_copy(
        update={"location": "Remote", "apply_url": "https://careers.example.com/jobs/99"}))
    assert created
    with pytest.raises(tracking_agent.DuplicateApplicationError):
        apps.prepare(session, other.id)


def test_status_notes_filters_reports(ready, session):
    _, job_id = ready
    tracking_agent.set_job_status(session, job_id, "shortlisted")
    application = tracking_agent.ensure_application(session, job_id)
    assert application.status == "Shortlisted"
    tracking_agent.update(session, application.id, ApplicationUpdate(
        status="Interview", notes="call on Monday", follow_up_date=date.today()))
    assert tracking_agent.list_applications(session, status="Interview", search="monday") == [application]
    assert tracking_agent.list_applications(session, status="Offer") == []
    with pytest.raises(ValueError):
        tracking_agent.update(session, application.id, ApplicationUpdate(status="Hired"))
    stats = reporting.dashboard_stats(session)
    assert (stats["jobs_discovered"], stats["interviews"], stats["jobs_shortlisted"]) == (1, 1, 1)
    assert stats["follow_ups_due"] and stats["average_match_score"] > 0
    assert "Follow-ups due" in reporting.daily_summary(session)["text"]


def test_deleting_a_resume_removes_personal_data(prepared, session):
    resume = repo.active_resume(session)
    path, resume_id, app_id = resume_agent.resume_file(resume), resume.id, prepared.id
    assert path.exists()
    resume_agent.delete_resume(session, resume_id)
    session.commit()
    session.expire_all()
    application = session.get(Application, app_id)
    assert not path.exists() and session.get(Resume, resume_id) is None
    assert application.answers == [] and application.resume_material_id is None


def test_retention_keeps_tracked_jobs(ready, session, senior_job):
    _, job_id = ready
    tracked = tracking_agent.ensure_application(session, job_id)
    old, _ = job_search_agent.add_job(session, senior_job)
    for job in (old, session.get(Job, job_id)):
        job.discovered_at -= timedelta(days=400)
    session.flush()
    assert reporting.purge_old_data(session)["jobs_removed"] == 1
    assert session.get(Job, tracked.job_id)


def test_tracker_cannot_mark_a_second_listing_of_the_same_role_applied(prepared, session, junior_job):
    apps.approve(session, prepared.id, ALL_YES)
    apps.confirm_submitted(session, prepared.id)
    other, _ = job_search_agent.add_job(session, junior_job.model_copy(
        update={"location": "Remote", "apply_url": "https://careers.example.com/jobs/1b"}))
    tracking_agent.set_job_status(session, other.id, "saved")
    duplicate = tracking_agent.ensure_application(session, other.id)
    with pytest.raises(tracking_agent.DuplicateApplicationError):
        tracking_agent.update(session, duplicate.id, ApplicationUpdate(status="Applied"))
    # Moving the real application along the pipeline still works.
    tracking_agent.update(session, prepared.id, ApplicationUpdate(status="Interview"))
    assert prepared.status == "Interview"


@pytest.mark.parametrize("value,expected", [
    ('=HYPERLINK("http://x.example","x")', '\'=HYPERLINK("http://x.example","x")'),
    ("+1+1", "'+1+1"), ("-2+3", "'-2+3"), ("@SUM(A1)", "'@SUM(A1)"), ("\t=1", "'\t=1"), ("  =1", "'  =1"),
    ("Fictional Labs", "Fictional Labs"), ("C++ Developer", "C++ Developer"), (75, 75), (None, None),
])
def test_csv_export_cells_cannot_become_formulas(value, expected):
    from app.utils.helpers import csv_safe

    assert csv_safe(value) == expected


def test_moving_back_from_applied_clears_the_applied_date(prepared, session):
    tracking_agent.update(session, prepared.id, ApplicationUpdate(status="Applied"))
    assert prepared.applied_at and prepared.follow_up_date
    tracking_agent.update(session, prepared.id, ApplicationUpdate(status="Shortlisted"))
    assert prepared.applied_at is None and prepared.follow_up_date is None


def test_withdrawn_keeps_the_applied_date(prepared, session):
    tracking_agent.update(session, prepared.id, ApplicationUpdate(status="Applied"))
    tracking_agent.update(session, prepared.id, ApplicationUpdate(status="Withdrawn"))
    assert prepared.applied_at is not None and prepared.follow_up_date is None


def test_mock_job_cannot_be_recorded_as_applied(prepared, session):
    session.get(Job, prepared.job_id).is_mock = True
    apps.approve(session, prepared.id, ALL_YES)
    with pytest.raises(apps.ApprovalError, match="MOCK"):
        apps.confirm_submitted(session, prepared.id)
    assert prepared.status == "Ready to Apply"


def test_tracker_search_treats_wildcards_literally(prepared, session):
    tracking_agent.update(session, prepared.id, ApplicationUpdate(notes="Spoke to HR"))
    assert tracking_agent.list_applications(session, search="HR")
    assert tracking_agent.list_applications(session, search="%") == []
    assert tracking_agent.list_applications(session, search="_") == []


# --- BUG-12: the tracker must not record a MOCK job as sent -------------------
@pytest.mark.parametrize("status", ["Applied", "Assessment", "Interview", "Rejected", "Offer"])
def test_tracker_cannot_mark_a_mock_job_as_sent(prepared, session, status):
    session.get(Job, prepared.job_id).is_mock = True
    with pytest.raises(tracking_agent.MockJobError, match="MOCK"):
        tracking_agent.update(session, prepared.id, ApplicationUpdate(status=status))
    assert prepared.status == "Shortlisted" and prepared.applied_at is None


def test_tracker_still_allows_unsent_statuses_and_notes_on_mock_jobs(prepared, session):
    session.get(Job, prepared.job_id).is_mock = True
    for status in ("Saved", "Ready to Apply", "Withdrawn"):
        tracking_agent.update(session, prepared.id, ApplicationUpdate(status=status, notes="test"))
        assert prepared.status == status


def test_reports_never_count_mock_applications_as_sent(prepared, session):
    # An old record made before the fix: a mock job already marked Applied.
    session.get(Job, prepared.job_id).is_mock = True
    tracking_agent.set_status(session, prepared, "Applied")
    session.flush()
    assert reporting.dashboard_stats(session)["applications_submitted"] == 0
    assert reporting.dashboard_stats(session)["by_status"] == {}
    assert reporting.daily_summary(session)["applied"] == 0


def test_reports_still_count_real_and_orphaned_applications(prepared, session):
    apps.approve(session, prepared.id, ALL_YES)
    apps.confirm_submitted(session, prepared.id)
    session.flush()
    assert reporting.dashboard_stats(session)["applications_submitted"] == 1
    prepared.job_id = None  # job deleted later: the history still counts
    session.flush()
    assert reporting.dashboard_stats(session)["applications_submitted"] == 1
    assert reporting.daily_summary(session)["applied"] == 1


# --- BUG-11: resume files must survive moving the project or DATA_DIR ---------
def test_new_uploads_store_only_the_file_name(ready, session):
    resume = repo.active_resume(session)
    assert "/" not in resume.stored_path and "\\" not in resume.stored_path
    assert resume_agent.resume_file(resume).is_file()


@pytest.mark.parametrize("old_folder", [
    "C:\\Users\\someone\\OneDrive\\Desktop\\AI_job_appling\\data\\resumes", "/home/someone/old/data/resumes",
])
def test_old_absolute_paths_still_find_and_delete_the_file(ready, session, old_folder):
    resume = repo.active_resume(session)
    real = resume_agent.resume_file(resume)
    sep = "\\" if "\\" in old_folder else "/"
    resume.stored_path = f"{old_folder}{sep}{real.name}"  # a record written before the project moved
    assert resume_agent.resume_file(resume) == real and real.is_file()
    resume_agent.delete_resume(session, resume.id)
    assert not real.exists()


def test_stored_path_can_never_point_outside_the_upload_folder(ready, session, isolated):
    outside = isolated / "data" / "keep_me.txt"
    outside.write_text("not a resume")
    resume = repo.active_resume(session)
    resume.stored_path = "..\\keep_me.txt"
    assert resume_agent.resume_file(resume).parent == get_config().upload_dir
    resume_agent.delete_resume(session, resume.id)
    assert outside.exists()
