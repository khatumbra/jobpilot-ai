"""Regression tests for bugs found in the Run 4 review. All data is fictional."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.backend.main import create_app
from app.frontend.components.api_client import ApiClient
from app.services import llm
from app.utils.config import get_config
from tests.conftest import FakeLLM, make_docx

FRONTEND = Path(__file__).resolve().parents[1] / "app" / "frontend"


@pytest.fixture
def api():
    with TestClient(create_app()) as client:
        yield ApiClient(client)


def render(view: str, api: ApiClient) -> AppTest:
    app = AppTest.from_file(str(FRONTEND / "views" / f"{view}.py"), default_timeout=60)
    app.session_state["api_client"] = api
    return app.run()


def test_resume_page_survives_missing_original_file(api, ready):
    for file in get_config().upload_dir.iterdir():
        file.unlink()
    page = render("resume", api)
    assert not page.exception, [e.value for e in page.exception]
    assert any("missing" in w.value for w in page.warning)
    assert any(b.label == "Save profile" for b in page.button)  # the rest of the page still works


def test_apply_page_shows_details_from_the_documents_resume(api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "shortlisted"})
    application = api.post("/applications/prepare", {"job_id": ready[1]})
    original_name = application["applicant"]["full_name"]
    # A different resume becomes active after the documents were prepared.
    other = api.post("/resumes", files={"file": ("other.docx", make_docx())})
    profile = {**other["profile"], "name": "Different Person"}
    api.put(f"/resumes/{other['id']}/profile", profile)

    detail = api.get(f"/applications/{application['id']}")
    assert detail["applicant"]["full_name"] == original_name
    shown = " ".join(m.value for m in render("apply", api).markdown)
    assert original_name in shown and "Different Person" not in shown


def test_tracker_moving_back_from_applied_clears_follow_up(api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "saved"})
    app_id = api.get("/applications")[0]["id"]
    api.patch(f"/applications/{app_id}", {"status": "Applied"})
    assert api.get(f"/applications/{app_id}")["follow_up_date"]

    page = render("tracker", api)
    next(s for s in page.selectbox if s.label == "Status ").set_value("Shortlisted")
    next(b for b in page.button if b.label == "Save").click()
    page.run()
    after = api.get(f"/applications/{app_id}")
    assert after["status"] == "Shortlisted" and after["follow_up_date"] is None


def test_tracker_still_saves_a_date_you_pick(api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "saved"})
    app_id = api.get("/applications")[0]["id"]
    page = render("tracker", api)
    page.date_input[0].set_value("2031-01-15")
    next(b for b in page.button if b.label == "Save").click()
    page.run()
    assert api.get(f"/applications/{app_id}")["follow_up_date"] == "2031-01-15"


def test_deleting_the_active_resume_activates_the_newest_remaining(api, ready):
    second = api.post("/resumes", files={"file": ("b.docx", make_docx())})
    api.delete(f"/resumes/{second['id']}")
    assert [(r["id"], r["is_active"]) for r in api.get("/resumes")] == [(ready[0], True)]


def test_deleting_an_inactive_resume_keeps_the_active_one(api, ready):
    second = api.post("/resumes", files={"file": ("b.docx", make_docx())})
    api.delete(f"/resumes/{ready[0]}")
    assert [(r["id"], r["is_active"]) for r in api.get("/resumes")] == [(second["id"], True)]


def test_settings_page_accepts_weights_above_one(api):
    prefs = api.get("/settings")["preferences"]
    prefs["weights"]["semantic"] = 2.0
    api.put("/settings/preferences", prefs)
    assert not render("settings", api).exception


def test_rate_limit_is_reported_and_pauses_calls(api):
    fake = FakeLLM(RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded"))
    llm.set_model(fake)
    assert llm.ask("system", "data") is None
    assert llm.ask("system", "data") is None
    assert len(fake.calls) == 1  # the second call was skipped during the cool-down
    status = api.get("/settings")["llm"]
    assert "quota" in status["last_error"] and status["paused_seconds"] > 0
    page = render("settings", api)
    assert any("quota" in w.value for w in page.warning)


def test_other_llm_failures_are_reported_but_not_paused():
    fake = FakeLLM(TimeoutError("deadline exceeded"))
    llm.set_model(fake)
    assert llm.ask("system", "data") is None and llm.ask("system", "data") is None
    assert len(fake.calls) == 2
    assert "too long" in llm.status()["last_error"] and llm.status()["paused_seconds"] == 0


def test_saving_keys_clears_the_ai_error(api, monkeypatch):
    monkeypatch.setattr("app.backend.routes.system.update_env", lambda values: None)
    llm.set_model(FakeLLM(RuntimeError("429 quota")))
    llm.ask("system", "data")
    assert api.get("/settings")["llm"]["last_error"]
    api.put("/settings/secrets", {"values": {}})
    assert not api.get("/settings")["llm"]["last_error"]


def test_dashboard_sidebar_shows_ai_problem(api):
    llm.set_model(FakeLLM(RuntimeError("429 quota")))
    llm.ask("system", "data")
    app = AppTest.from_file(str(FRONTEND / "dashboard.py"), default_timeout=60)
    app.session_state["api_client"] = api
    app.run()
    assert not app.exception
    assert any("quota" in w.value for w in app.sidebar.warning)


# --- smaller issues fixed in the same review ---------------------------------
def test_workflow_review_survives_a_deleted_document(api, ready, monkeypatch):
    from app.workflows import graph

    pending = {"type": "review_materials", "job_id": ready[1], "material_ids": {"resume": 999, "cover_letter": 998}}
    monkeypatch.setattr(graph, "status", lambda run_id, error="": {
        "run_id": run_id, "status": "waiting", "pending": pending, "next": [], "error": "",
        "state": {"logs": [], "errors": []}})
    app = AppTest.from_file(str(FRONTEND / "views" / "workflow.py"), default_timeout=60)
    app.session_state["api_client"] = api
    app.session_state["run_id"] = "fake-run"
    app.run()
    assert not app.exception, [e.value for e in app.exception]
    assert any("no longer exists" in w.value for w in app.warning)


def test_mock_jobs_do_not_count_on_the_dashboard(api, session):
    from datetime import date

    from app.agents import job_search_agent, tracking_agent
    from app.backend.schemas import JobPosting
    from app.database.models import Application

    job, _ = job_search_agent.add_job(session, JobPosting(title="MOCK AI Intern", company="Fake Co",
                                                           source="mock", is_mock=True))
    tracking_agent.set_job_status(session, job.id, "shortlisted")
    application = session.query(Application).one()
    application.follow_up_date, application.status = date(2020, 1, 1), "Ready to Apply"
    session.commit()
    stats = api.get("/reports/dashboard")
    daily = api.get("/reports/daily")
    assert (stats["jobs_shortlisted"], stats["follow_ups_due"], daily["pending"]) == (0, [], 0)


def test_url_import_refuses_a_redirect_to_a_blocked_site(monkeypatch):
    import httpx

    from app.services.job_sources import url_import
    from app.services.job_sources.base import SourceError

    monkeypatch.setattr(url_import.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("93.184.216.34", 0))])
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(302, headers={"location": "https://www.linkedin.com/jobs/view/1"})

    with pytest.raises(SourceError, match="does not permit"):
        url_import.import_from_url("https://short.example.com/job", httpx.Client(transport=httpx.MockTransport(handler)))
    assert "www.linkedin.com" not in seen  # never contacted


def test_added_question_is_drafted_from_the_applications_resume(api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "shortlisted"})
    application = api.post("/applications/prepare", {"job_id": ready[1]})
    other = api.post("/resumes", files={"file": ("other.docx", make_docx())})
    api.put(f"/resumes/{other['id']}/profile", {**other["profile"], "total_experience_years": 9})
    answers = application["answers"] + [{"question": "How many years of total experience do you have?"}]
    saved = api.put(f"/applications/{application['id']}/answers", answers)
    added = saved["answers"][-1]
    assert added["origin"] == "profile" and added["answer"] != "9"


def test_settings_blank_gemini_model_is_not_saved(api, monkeypatch):
    sent = {}
    monkeypatch.setattr("app.backend.routes.system.update_env", lambda values: sent.update(values))
    page = render("settings", api)
    next(t for t in page.text_input if t.label == "Gemini model").set_value("  ")
    next(b for b in page.button if b.label == "Save keys").click()
    page.run()
    assert not page.exception and "llm_provider" in sent and "gemini_model" not in sent
