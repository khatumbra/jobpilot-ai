"""Application Assistance Agent and the human approval gate.

The gate works on a *package*: the exact data that would be shared. Approval
stores a SHA-256 of that package. Before anything is filled or recorded, the
package is rebuilt and compared, so editing an answer, the resume, the cover
letter, the profile or the job link automatically cancels the approval.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app import prompts
from app.agents import cover_letter_agent, resume_generator_agent, tracking_agent
from app.backend.schemas import (
    MAX_ANSWER_CHARS, SUBMITTED_STATUSES, ApprovalRequest, ResumeProfile, ScreeningAnswer,
)
from app.database import repositories as repo
from app.database.models import Application, Job, Material
from app.services import browser_automation, document_generator, llm
from app.services.resume_parser import resume_text
from app.utils.config import get_config
from app.utils.helpers import safe_filename, stable_hash, utcnow


class ApprovalError(ValueError):
    pass


_SENSITIVE = {
    "salary": r"salary|ctc|compensation|pay expectation|stipend|notice period",
    "work_authorization": r"authori[sz]ed to work|work authori[sz]ation|visa|sponsorship|citizen|work permit",
    "legal": r"criminal|convict|legal|declare|declaration|non-?compete|bond|background (check|verification)",
    "relocation": r"relocat|willing to move|commute",
    "consent": r"consent|agree|privacy|terms|permission to",
    "demographic": r"gender|disab|veteran|race|ethnic|religion|caste|date of birth|\bage\b|marital",
}


def classify_question(question: str) -> tuple[str, bool]:
    for category, pattern in _SENSITIVE.items():
        if re.search(pattern, question, re.I):
            return category, True
    return "general", False


def draft_answer(question: str, profile: ResumeProfile, job: Job) -> ScreeningAnswer:
    """Fill factual answers from the profile. Sensitive questions are never drafted."""
    category, sensitive = classify_question(question)
    answer = ScreeningAnswer(question=question, category=category, sensitive=sensitive)
    if sensitive:
        return answer
    lowered = question.lower()
    if re.search(r"years of .*experience|how much experience", lowered):
        # Only the total is known; experience with a specific tool is for the user to state.
        if re.search(r"professional experience|total experience|work experience", lowered):
            answer.answer, answer.origin = f"{profile.total_experience_years:g}", "profile"
        return answer
    if re.search(r"highest (qualification|education|degree)", lowered) and profile.education:
        first = profile.education[0]
        answer.answer = ", ".join(p for p in (first.degree, first.institution, first.year) if p)
        answer.origin = "profile"
        return answer
    text = llm.ask(prompts.SCREENING_ANSWER, f"Question: {question}\nJob: {job.title} at {job.company}\n\n{resume_text(profile)}")
    if text and "UNKNOWN" not in text and not document_generator.check_claims(text, profile, repo.posting_of(job)):
        # Capped so the draft can be saved back unchanged from the Apply page.
        answer.answer, answer.origin = text[:MAX_ANSWER_CHARS], "draft"
        return answer
    if profile.projects and re.search(r"project|experience|highlight|why|interest|yourself", lowered):
        project = profile.projects[0]
        tech = f" using {', '.join(project.technologies[:4])}" if project.technologies else ""
        detail = f" {project.bullets[0].rstrip('.')}." if project.bullets else ""
        if re.search(r"why|interest", lowered):
            answer.answer = (f"The {job.title} role is close to the work I did in my project "
                             f"{project.name}{tech}, and I want to build on it.")
        else:
            answer.answer = f"My project {project.name}{tech}.{detail}"
        answer.origin = "draft"
    return answer


def default_answers(profile: ResumeProfile, job: Job) -> list[ScreeningAnswer]:
    answers = [
        draft_answer("Why are you interested in this role?", profile, job),
        draft_answer("Which project or experience would you like to highlight?", profile, job),
        draft_answer("How many years of professional experience do you have?", profile, job),
    ]
    # Optional: shared only if you type something.
    for question in ("What is your expected salary?",
                     "Are you legally authorised to work in the job's location?",
                     "Are you willing to relocate?"):
        item = draft_answer(question, profile, job)
        item.required = False
        answers.append(item)
    return answers


def applicant_fields(profile: ResumeProfile) -> dict[str, str]:
    parts = profile.name.split()
    link = lambda key: next((l for l in profile.links if key in l.lower()), "")  # noqa: E731
    other = next((l for l in profile.links if "linkedin" not in l.lower() and "github" not in l.lower()), "")
    fields = {
        "full_name": profile.name, "first_name": parts[0] if parts else "",
        "last_name": parts[-1] if len(parts) > 1 else "", "email": profile.email, "phone": profile.phone,
        "location": profile.location, "linkedin": link("linkedin"), "github": link("github"), "portfolio": other,
    }
    return {k: v for k, v in fields.items() if v}


def package(session: Session, application: Application) -> dict:
    """Everything that would leave your computer for this application."""
    resume_material = session.get(Material, application.resume_material_id or 0)
    cover_material = session.get(Material, application.cover_material_id or 0)
    if not resume_material or not cover_material:
        raise ApprovalError("Prepare the application first: a resume and cover letter must be selected.")
    job = repo.get_or_404(session, Job, application.job_id or 0)
    profile = repo.profile_of(repo.resolve_resume(session, resume_material.resume_id))
    return {
        "application_id": application.id,
        "apply_url": job.apply_url,
        "applicant": applicant_fields(profile),
        "answers": [{"question": a["question"], "answer": a["answer"]}
                    for a in application.answers if a["answer"].strip()],
        "resume": {"id": resume_material.id, "content": resume_material.content},
        "cover_letter": {"id": cover_material.id, "content": cover_material.content},
    }


def _reset_approval(application: Application) -> None:
    application.approval_hash, application.approved_at = "", None
    if application.status == "Ready to Apply":
        application.status = "Shortlisted"


def prepare(session: Session, job_id: int, resume_id: int | None = None,
            resume_material_id: int | None = None, cover_material_id: int | None = None) -> Application:
    """Select documents and draft answers. Nothing is sent anywhere."""
    job = repo.get_or_404(session, Job, job_id)
    resume = repo.resolve_resume(session, resume_id)
    if not resume.confirmed:
        raise ApprovalError("Review and save your parsed resume on the My Resume page first.")
    tracking_agent.check_not_already_applied(session, job)
    application = tracking_agent.ensure_application(session, job_id, "Shortlisted")
    if application.status in SUBMITTED_STATUSES:
        raise tracking_agent.DuplicateApplicationError("This application has already been submitted.")

    chosen = {}
    for kind, wanted, generator in (
        ("resume", resume_material_id, resume_generator_agent.generate),
        ("cover_letter", cover_material_id, cover_letter_agent.generate),
    ):
        material = (repo.get_or_404(session, Material, wanted) if wanted
                    else repo.latest_material(session, job_id, resume.id, kind)
                    or generator(session, job_id, resume.id))
        if (material.job_id, material.kind, material.resume_id) != (job_id, kind, resume.id):
            raise ApprovalError("That document belongs to a different job or resume.")
        chosen[kind] = material.id
    application.resume_material_id, application.cover_material_id = chosen["resume"], chosen["cover_letter"]
    if not application.answers:
        profile = repo.profile_of(resume)
        application.answers = [a.model_dump() for a in default_answers(profile, job)]
    match = repo.get_match(session, job_id, resume.id)
    application.match_score = match.score if match else application.match_score
    _reset_approval(application)
    return application


def set_answers(session: Session, application_id: int, answers: list[ScreeningAnswer]) -> Application:
    """Store the user's answers and added questions. Cancels any approval."""
    application = repo.get_or_404(session, Application, application_id)
    previous = {a["question"]: a for a in application.answers}
    job = repo.get_or_404(session, Job, application.job_id or 0)
    material = session.get(Material, application.resume_material_id or 0)
    resume_id = material.resume_id if material else None  # the resume these documents came from
    updated = []
    for item in answers:
        question = item.question.strip()
        if not question:
            continue
        old = previous.get(question)
        item.question = question
        item.category, item.sensitive = classify_question(question)  # never trust the caller
        if old is None and not item.answer:
            drafted = draft_answer(question, repo.profile_of(repo.resolve_resume(session, resume_id)), job)
            item.answer, item.origin = drafted.answer, drafted.origin
        elif old is None or old["answer"] != item.answer:
            item.origin = "user" if item.answer else "missing"
        else:
            item.origin, item.required = old["origin"], old["required"]
        updated.append(item.model_dump())
    application.answers = updated
    _reset_approval(application)
    return application


def approve(session: Session, application_id: int, request: ApprovalRequest) -> Application:
    application = repo.get_or_404(session, Application, application_id)
    if application.status in SUBMITTED_STATUSES:
        raise tracking_agent.DuplicateApplicationError("This application has already been submitted.")
    unticked = [name.replace("_", " ") for name, value in request.model_dump().items() if not value]
    if unticked:
        raise ApprovalError("Please confirm: " + ", ".join(unticked) + ".")
    missing = [a["question"] for a in application.answers if a["required"] and not a["answer"].strip()]
    if missing:
        raise ApprovalError("Answer or remove these questions first: " + "; ".join(missing))
    application.approval_hash = stable_hash(package(session, application))
    application.approved_at = utcnow()
    tracking_agent.set_status(session, application, "Ready to Apply")
    return application


def is_approved(session: Session, application: Application) -> bool:
    if not application.approval_hash:
        return False
    try:
        return application.approval_hash == stable_hash(package(session, application))
    except (ApprovalError, LookupError):
        return False


def _require_approval(session: Session, application_id: int) -> tuple[Application, dict]:
    application = repo.get_or_404(session, Application, application_id)
    if application.status in SUBMITTED_STATUSES:
        raise tracking_agent.DuplicateApplicationError("This application has already been submitted.")
    if not is_approved(session, application):
        raise ApprovalError("Not approved, or something changed since you approved. Review and approve again.")
    return application, package(session, application)


def _write_upload_files(application_id: int, data: dict, company: str) -> tuple[str, str]:
    folder = get_config().generated_dir / f"application_{application_id}"
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_filename(data["applicant"].get("full_name", ""), "Applicant")
    suffix = safe_filename(company, "company")
    resume_path = folder / f"{name}_Resume_{suffix}.pdf"
    cover_path = folder / f"{name}_CoverLetter_{suffix}.pdf"
    resume_path.write_bytes(document_generator.to_pdf(data["resume"]["content"]))
    cover_path.write_bytes(document_generator.to_pdf(data["cover_letter"]["content"]))
    return str(resume_path), str(cover_path)


def assist(session: Session, application_id: int, mode: str = "manual", submit: bool = False,
           headless: bool = False) -> dict:
    application, data = _require_approval(session, application_id)
    job = repo.get_or_404(session, Job, application.job_id)
    manual = {
        "mode": "manual", "apply_url": data["apply_url"], "applicant": data["applicant"],
        "answers": data["answers"], "submitted": False,
        "message": "Open the official page, attach the downloaded documents and copy your answers. "
                   "Then press 'I submitted it'.",
    }
    if job.is_mock:
        manual["message"] = "This is a MOCK job: there is nothing to apply to."
        return manual
    if not data["apply_url"]:
        manual["message"] = "This job has no application link. Apply through the channel where you found it."
        return manual
    if mode == "manual":
        return manual

    prefs = repo.load_preferences(session)
    if submit and not prefs.allow_auto_submit:
        raise ApprovalError("Automatic submission is turned off in Settings.")
    resume_path, cover_path = _write_upload_files(application.id, data, job.company)
    report = browser_automation.run_session({
        "url": data["apply_url"], "applicant": data["applicant"], "answers": data["answers"],
        "resume_path": resume_path, "cover_path": cover_path,
        "cover_text": data["cover_letter"]["content"], "submit": submit, "headless": headless,
        "allowed_domains": prefs.auto_submit_domains,
    })
    if "error" in report:
        return {**manual, "message": report["error"]}
    repo.log_event(session, "assist", f"Browser assistance used ({len(report['filled'])} fields filled)",
                   application.id)
    if report["submitted"]:
        tracking_agent.set_status(session, application, "Applied")
    return {**manual, **report, "mode": "browser"}


def confirm_submitted(session: Session, application_id: int) -> Application:
    """The user states they submitted the approved application."""
    application, _ = _require_approval(session, application_id)
    job = repo.get_or_404(session, Job, application.job_id)
    if job.is_mock:
        # Every path (Apply page, workflow, API) ends here, so fake jobs never reach "Applied".
        raise ApprovalError("This is a MOCK job: there is nothing to submit, so it cannot be recorded as Applied.")
    tracking_agent.set_status(session, application, "Applied")
    return application
