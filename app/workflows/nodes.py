"""Workflow nodes. Each is a thin step that calls an agent.

Important LangGraph rule: when a run resumes after `interrupt()`, the whole node
runs again from the top. So in nodes with an interrupt, nothing before the
`interrupt()` call changes data.
"""
from __future__ import annotations

from langgraph.types import interrupt

from app.agents import (
    application_agent, cover_letter_agent, job_search_agent, matching_agent,
    resume_generator_agent, tracking_agent,
)
from app.backend.schemas import SUBMITTED_STATUSES, ApprovalRequest
from app.database import repositories as repo
from app.database.connection import session_scope
from app.database.models import Application, Job
from app.services import reporting
from app.workflows.state import JobPilotState


def parse_resume(state: JobPilotState) -> dict:
    """Load the parsed resume (parsing happens at upload) and check it was reviewed."""
    with session_scope() as session:
        resume = repo.resolve_resume(session, state.get("resume_id"))
        if not resume.confirmed:
            raise ValueError("Review and save your parsed resume on the My Resume page first.")
        return {"resume_id": resume.id, "logs": [f"Resume version {resume.id} loaded"]}


def collect_preferences(state: JobPilotState) -> dict:
    with session_scope() as session:
        query = job_search_agent.default_query(session, **state.get("query", {}))
    return {"query": query.model_dump(), "logs": [f"Preferences: {len(query.roles)} roles in {query.location}"]}


def search_jobs(state: JobPilotState) -> dict:
    if not state.get("run_search", True):
        return {"job_ids": [], "logs": ["Live search skipped: using saved jobs"]}
    with session_scope() as session:
        query = job_search_agent.default_query(session, **state["query"])
        result = job_search_agent.search(session, query)
    return {
        "job_ids": result["job_ids"], "errors": result["errors"],
        "logs": [f"Search: {result['found']} found, {result['new']} new, {result['duplicates']} duplicates"],
    }


def deduplicate_jobs(state: JobPilotState) -> dict:
    """Merge with saved jobs and drop dismissed or already applied ones."""
    with session_scope() as session:
        if state.get("run_search", True):
            candidates = [session.get(Job, i) for i in dict.fromkeys(state.get("job_ids", []))]
        else:
            candidates = session.query(Job).all()
        applied = {
            a.job_id for a in session.query(Application).filter(Application.status.in_(SUBMITTED_STATUSES))
        }
        ids = [j.id for j in candidates if j and j.status != "dismissed" and j.id not in applied]
    return {"job_ids": ids, "logs": [f"{len(ids)} unique open jobs to evaluate"]}


def analyze_jobs(state: JobPilotState) -> dict:
    with session_scope() as session:
        for job_id in state["job_ids"]:
            matching_agent.analyzer_agent.analyze(session, repo.get_or_404(session, Job, job_id))
    return {"logs": [f"Analysed {len(state['job_ids'])} job descriptions"]}


def match_jobs(state: JobPilotState) -> dict:
    with session_scope() as session:
        count = matching_agent.match_jobs(session, state["resume_id"], state["job_ids"])
    return {"logs": [f"Scored {count} jobs"]}


def rank_jobs(state: JobPilotState) -> dict:
    with session_scope() as session:
        ranked = [
            {"job_id": m.job_id, "score": m.score, "recommended": m.recommended}
            for m in matching_agent.rank(session, state["resume_id"], state["job_ids"])
        ]
    good = sum(r["recommended"] for r in ranked)
    return {"ranked": ranked[:50], "logs": [f"Ranked jobs: {good} recommended"]}


def select_job(state: JobPilotState) -> dict:
    """HUMAN CHECKPOINT: which recommended job should we prepare?"""
    recommended = [r for r in state["ranked"] if r["recommended"]][:10]
    with session_scope() as session:
        options = [
            {**r, "title": job.title, "company": job.company}
            for r in recommended if (job := session.get(Job, r["job_id"]))
        ]
    reply = interrupt({"type": "select_job", "options": options})
    allowed = {o["job_id"] for o in options}
    chosen = reply.get("job_id") if isinstance(reply, dict) else None
    if chosen not in allowed:
        return {"selected_job_id": None, "outcome": "No job selected", "logs": ["No job selected"]}
    return {"selected_job_id": chosen, "logs": [f"Selected job {chosen}"]}


def generate_materials(state: JobPilotState) -> dict:
    with session_scope() as session:
        job_id, resume_id = state["selected_job_id"], state["resume_id"]
        resume = resume_generator_agent.generate(session, job_id, resume_id)
        letter = cover_letter_agent.generate(session, job_id, resume_id)
        ids = {"resume": resume.id, "cover_letter": letter.id}
    return {"material_ids": ids, "logs": ["Generated tailored resume and cover letter"]}


def human_review(state: JobPilotState) -> dict:
    """HUMAN CHECKPOINT: are these documents acceptable?"""
    reply = interrupt({"type": "review_materials", "job_id": state["selected_job_id"],
                       "material_ids": state["material_ids"]})
    approved = bool(isinstance(reply, dict) and reply.get("approve") is True)
    return {
        "materials_approved": approved,
        "outcome": "" if approved else "Documents not approved; job kept as saved",
        "logs": ["Documents approved" if approved else "Documents rejected"],
    }


def application_assistance(state: JobPilotState) -> dict:
    """Prepare the application with the newest document versions (including edits)."""
    with session_scope() as session:
        application = application_agent.prepare(session, state["selected_job_id"], state["resume_id"])
        application_id = application.id
    return {"application_id": application_id, "logs": [f"Application {application_id} prepared for review"]}


def submission_approval(state: JobPilotState) -> dict:
    """HUMAN CHECKPOINT: explicit approval of everything that would be shared."""
    reply = interrupt({"type": "approve_application", "application_id": state["application_id"],
                       "error": state.get("approval_error", "")})
    reply = reply if isinstance(reply, dict) else {}
    if reply.get("approve") is not True:
        return {"submission_approved": False, "approval_error": "",
                "outcome": "Application not approved", "logs": ["Application not approved"]}
    try:
        with session_scope() as session:
            application_agent.approve(
                session, state["application_id"], ApprovalRequest(**reply.get("confirmations", {}))
            )
    except ValueError as error:  # ask again, explaining why
        return {"submission_approved": False, "approval_error": str(error), "logs": ["Approval incomplete"]}
    return {"submission_approved": True, "approval_error": "",
            "assist_mode": "browser" if reply.get("mode") == "browser" else "manual",
            "logs": ["Application approved by user"]}


def apply_to_job(state: JobPilotState) -> dict:
    with session_scope() as session:
        # submit=False: the workflow fills the form; you press Submit.
        result = application_agent.assist(session, state["application_id"], mode=state.get("assist_mode", "manual"))
    keep = {k: result.get(k) for k in ("mode", "message", "apply_url", "submitted")}
    return {"assist_result": keep, "submitted": bool(result["submitted"]), "logs": [result["message"]]}


def confirm_submission(state: JobPilotState) -> dict:
    """HUMAN CHECKPOINT: did you actually submit it?"""
    reply = interrupt({"type": "confirm_submission", "application_id": state["application_id"],
                       **state["assist_result"]})
    if not (isinstance(reply, dict) and reply.get("submitted") is True):
        return {"submitted": False, "outcome": "Approved and ready to apply", "logs": ["Not submitted yet"]}
    try:
        with session_scope() as session:
            application_agent.confirm_submitted(session, state["application_id"])
    except ValueError as error:
        return {"submitted": False, "outcome": str(error), "errors": [str(error)]}
    return {"submitted": True, "logs": ["User confirmed submission"]}


def track(state: JobPilotState) -> dict:
    with session_scope() as session:
        if not state.get("materials_approved"):
            tracking_agent.ensure_application(session, state["selected_job_id"], "Saved")
        application_id = state.get("application_id")
        application = session.get(Application, application_id) if application_id else None
        status = application.status if application else "Saved"
    outcome = "Applied" if state.get("submitted") else state.get("outcome") or f"Tracked as {status}"
    return {"outcome": outcome, "logs": [f"Tracker status: {status}"]}


def report(state: JobPilotState) -> dict:
    with session_scope() as session:
        text = reporting.daily_summary(session)["text"]
    outcome = state.get("outcome") or "No job met your match threshold"
    return {"report": text, "outcome": outcome, "logs": ["Report ready"]}
