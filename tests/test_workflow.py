import pytest

from app.agents import job_search_agent
from app.database.connection import session_scope
from app.database.models import Application
from app.workflows import graph, nodes

YES = {k: True for k in ("share_personal_info", "resume_selected", "cover_letter_selected", "answers_reviewed")}


def statuses():
    with session_scope() as session:
        return [a.status for a in session.query(Application)]


def to_approval(job_id):
    run = graph.start(run_search=False)
    assert run["pending"]["type"] == "select_job"
    run = graph.resume(run["run_id"], {"job_id": job_id})
    assert run["pending"]["type"] == "review_materials"
    run = graph.resume(run["run_id"], {"approve": True})
    assert run["pending"]["type"] == "approve_application"
    return run


def test_full_run_pauses_at_every_human_checkpoint(ready):
    _, job_id = ready
    run = to_approval(job_id)
    graph.close_graphs()  # simulate a server restart: the run resumes from disk
    run = graph.resume(run["run_id"], {"approve": True, "confirmations": YES})
    assert run["pending"]["type"] == "confirm_submission" and statuses() == ["Ready to Apply"]
    run = graph.resume(run["run_id"], {"submitted": True})
    assert run["status"] == "completed" and run["state"]["outcome"] == "Applied"
    assert statuses() == ["Applied"] and "daily summary" in run["state"]["report"]
    assert "asha.test@example.com" not in str(run["state"])  # IDs only in checkpoints
    with pytest.raises(ValueError):
        graph.resume(run["run_id"], {"submitted": True})


def test_incomplete_approval_asks_again(ready):
    run = to_approval(ready[1])
    run = graph.resume(run["run_id"], {"approve": True, "confirmations": {"resume_selected": True}})
    assert run["pending"]["type"] == "approve_application" and "confirm" in run["pending"]["error"]
    assert statuses() == ["Shortlisted"]


@pytest.mark.parametrize("reply", [{"other": 1}, {"approve": "yes"}, {"approve": False}])
def test_only_an_explicit_true_approves(ready, reply):
    run = to_approval(ready[1])
    run = graph.resume(run["run_id"], reply)
    assert run["status"] == "completed" and statuses() == ["Shortlisted"]


def test_empty_decision_is_refused(ready):
    run = to_approval(ready[1])
    with pytest.raises(ValueError, match="empty"):
        graph.resume(run["run_id"], {})
    assert graph.status(run["run_id"])["status"] == "waiting"


def test_rejecting_documents_only_saves_the_job(ready):
    run = graph.start(run_search=False)
    run = graph.resume(run["run_id"], {"job_id": ready[1]})
    run = graph.resume(run["run_id"], {"approve": False})
    assert run["status"] == "completed" and statuses() == ["Saved"]


def test_low_matches_are_never_offered(ready, senior_job):
    with session_scope() as session:
        senior_id = job_search_agent.add_job(session, senior_job)[0].id
    run = graph.start(run_search=False)
    assert [o["job_id"] for o in run["pending"]["options"]] == [ready[1]]
    run = graph.resume(run["run_id"], {"job_id": senior_id})  # not an offered option
    assert run["status"] == "completed" and statuses() == []


def test_unconfirmed_resume_stops_with_message():
    run = graph.start(run_search=False)
    assert run["status"] == "error" and "resume" in run["error"].lower()


def test_failed_step_can_be_retried(ready, monkeypatch):
    original = nodes.matching_agent.match_jobs
    monkeypatch.setattr(nodes.matching_agent, "match_jobs", lambda *a: (_ for _ in ()).throw(OSError("secret path")))
    run = graph.start(run_search=False)
    assert run["status"] == "error" and run["next"] == ["match_jobs"] and "secret" not in run["error"]
    monkeypatch.setattr(nodes.matching_agent, "match_jobs", original)
    assert graph.retry(run["run_id"])["pending"]["type"] == "select_job"


def test_graph_diagram():
    assert "submission_approval" in graph.mermaid()
