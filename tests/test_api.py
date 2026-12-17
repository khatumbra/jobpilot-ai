import pytest
from fastapi.testclient import TestClient

from app.backend.main import create_app
from app.backend.routes import system
from app.utils.config import get_config, update_env
from tests.conftest import make_docx, make_pdf


@pytest.fixture
def api():
    with TestClient(create_app()) as client:
        yield client


def test_end_to_end_over_http(api, junior_job):
    assert api.get("/health").json() == {"status": "ok"}
    resume = api.post("/api/resumes", files={"file": ("cv.pdf", make_pdf())})
    assert resume.status_code == 201
    resume = resume.json()
    assert api.put(f"/api/resumes/{resume['id']}/profile", json=resume["profile"]).json()["confirmed"]
    assert api.get(f"/api/resumes/{resume['id']}/file").content.startswith(b"%PDF")

    job = api.post("/api/jobs", json=junior_job.model_dump()).json()
    assert job["created"] and not api.post("/api/jobs", json=junior_job.model_dump()).json()["created"]
    assert api.post(f"/api/matches/{job['id']}").json()["recommended"]
    assert api.get("/api/jobs", params={"min_score": 50}).json()[0]["id"] == job["id"]
    assert api.get(f"/api/jobs/{job['id']}").json()["required_skills"]
    api.post(f"/api/jobs/{job['id']}/status", json={"status": "shortlisted"})

    for kind in ("resume", "cover_letter"):
        material = api.post(f"/api/materials/{job['id']}/{kind}").json()
        for fmt in ("pdf", "docx"):
            assert api.get(f"/api/materials/{material['id']}/export/{fmt}").status_code == 200

    application = api.post("/api/applications/prepare", json={"job_id": job["id"]}).json()
    app_id = application["id"]
    assert api.post(f"/api/applications/{app_id}/assist", json={}).status_code == 409
    yes = dict(share_personal_info=True, resume_selected=True, cover_letter_selected=True, answers_reviewed=True)
    assert api.post(f"/api/applications/{app_id}/approve", json=yes).json()["approved"]
    assert api.post(f"/api/applications/{app_id}/assist", json={}).json()["mode"] == "manual"
    assert api.post(f"/api/applications/{app_id}/confirm-submitted").json()["status"] == "Applied"
    assert api.post("/api/applications/prepare", json={"job_id": job["id"]}).status_code == 409
    assert api.patch(f"/api/applications/{app_id}", json={"notes": "sent"}).json()["notes"] == "sent"
    assert api.get(f"/api/applications/{app_id}").json()["history"]
    assert api.get("/api/reports/dashboard").json()["applications_submitted"] == 1


def test_search_with_mock_source_and_workflow(api):
    resume = api.post("/api/resumes", files={"file": ("cv.docx", make_docx())}).json()
    api.put(f"/api/resumes/{resume['id']}/profile", json=resume["profile"])
    result = api.post("/api/jobs/search", json={"sources": ["mock"]}).json()
    assert result["new"] > 0 and all(j["is_mock"] for j in api.get("/api/jobs").json())
    run = api.post("/api/workflow/start", json={"run_search": False}).json()
    assert run["status"] == "waiting" and api.get(f"/api/workflow/{run['run_id']}").json()["status"] == "waiting"


def test_errors_are_clean(api):
    assert api.get("/api/jobs/999").status_code == 404
    assert api.get("/api/workflow/nope").status_code == 404
    assert api.post("/api/resumes", files={"file": ("a.exe", b"MZ")}).status_code == 400
    assert api.post("/api/jobs/import-url", json={"url": "http://127.0.0.1/x"}).status_code == 400
    assert api.post("/api/materials/1/other").status_code == 422
    assert api.post("/api/matches/1").status_code == 404  # no resume yet


def test_cross_site_and_unknown_host_are_blocked(api):
    assert api.post("/api/reports/purge", headers={"Origin": "https://evil.example.com"}).status_code == 403
    assert api.post("/api/reports/purge", headers={"Origin": "http://localhost:8501"}).status_code == 200
    assert api.get("/api/settings", headers={"Host": "evil.example.com"}).status_code == 400


def test_api_token(monkeypatch):
    monkeypatch.setenv("JOBPILOT_API_TOKEN", "t0ken")
    get_config.cache_clear()
    with TestClient(create_app()) as api:
        assert api.get("/api/settings").status_code == 401
        assert api.get("/api/settings", headers={"X-API-Token": "t0ken"}).status_code == 200


def test_secrets_are_never_returned(api, monkeypatch, tmp_path):
    env = tmp_path / ".env"
    monkeypatch.setattr(system, "update_env", lambda values: update_env(values, env))
    monkeypatch.delenv("GEMINI_API_KEY")
    response = api.put("/api/settings/secrets", json={"values": {"gemini_api_key": "super-secret"}})
    assert response.status_code == 200 and "super-secret" not in response.text
    assert "super-secret" in env.read_text()
    assert api.put("/api/settings/secrets", json={"values": {"database_url": "x"}}).status_code == 400
    assert api.put("/api/settings/secrets", json={"values": {"gemini_model": "a\nX=1"}}).status_code == 400


def test_preferences_are_validated(api):
    prefs = api.get("/api/settings").json()["preferences"]
    assert prefs["location"] == "Ahmedabad, Gujarat, India" and prefs["experience_level"] == "fresher"
    assert api.put("/api/settings/preferences", json={**prefs, "match_threshold": 200}).status_code == 422
    saved = api.put("/api/settings/preferences", json={**prefs, "match_threshold": 80}).json()
    assert saved["preferences"]["match_threshold"] == 80


@pytest.mark.parametrize("body", [{"title": ""}, {"title": "   "}])
def test_job_title_is_required(api, body):
    assert api.post("/api/jobs", json={**body, "company": "Fictional"}).status_code == 422


def test_blank_company_becomes_unknown(api):
    response = api.post("/api/jobs", json={"title": "AI Intern", "company": "  "})
    assert response.status_code == 201 and response.json()["company"] == "Unknown company"


def test_search_treats_wildcards_literally(api):
    for title in ("AI Intern", "100% Remote AI Engineer", "ML_Ops Engineer"):
        api.post("/api/jobs", json={"title": title, "company": "Fictional"})
    titles = lambda q: [j["title"] for j in api.get("/api/jobs", params={"q": q}).json()]  # noqa: E731
    assert titles("%") == ["100% Remote AI Engineer"]
    assert titles("_") == ["ML_Ops Engineer"]
    assert len(titles("ai")) == 2


def test_control_characters_never_break_docx_export(api, ready):
    _, job_id = ready
    material = api.post(f"/api/materials/{job_id}/resume").json()
    edited = api.put(f"/api/materials/{material['id']}", json={"content": "# Me\nctrl \x00\x01 text\x0cnext"}).json()
    assert "\x00" not in edited["content"] and "next" in edited["content"]
    assert api.get(f"/api/materials/{edited['id']}/export/docx").status_code == 200
    assert api.put(f"/api/materials/{material['id']}", json={"content": "\x00\x01"}).status_code == 422


@pytest.mark.parametrize("values", [
    {"database_url": "sqlite:///x"},                       # key not allowed
    {"gemini_model": "a\nX=1"},                            # multi-line value
    {"gemini_model": "ok-model", "database_url": "x"},     # valid key first, then a bad one
])
def test_rejected_settings_leave_env_file_untouched(tmp_path, values):
    env = tmp_path / ".env"
    env.write_text("GEMINI_MODEL='old'\n", encoding="utf-8")
    import os

    os.utime(env, (1_000_000_000, 1_000_000_000))
    with pytest.raises(ValueError):
        update_env(values, env)
    assert env.read_text(encoding="utf-8") == "GEMINI_MODEL='old'\n"  # no partial write
    assert env.stat().st_mtime == 1_000_000_000                          # not even touched


def test_rejected_settings_do_not_create_env_file(tmp_path):
    env = tmp_path / ".env"
    with pytest.raises(ValueError):
        update_env({"database_url": "x"}, env)
    assert not env.exists()


def test_missing_original_file_is_404_not_500(api):
    from app.utils.config import get_config

    resume = api.post("/api/resumes", files={"file": ("cv.docx", make_docx())}).json()
    stored = next(get_config().upload_dir.iterdir())
    stored.rename(stored.with_name("moved_away.bin"))
    response = api.get(f"/api/resumes/{resume['id']}/file")
    assert response.status_code == 404 and "missing" in response.json()["detail"]
    assert api.delete(f"/api/resumes/{resume['id']}").status_code == 204


def test_mock_job_cannot_be_marked_applied_from_the_tracker(api):
    api.post("/api/jobs/search", json={"sources": ["mock"]})
    job = api.get("/api/jobs").json()[0]
    api.post(f"/api/jobs/{job['id']}/status", json={"status": "shortlisted"})
    app_id = api.get("/api/applications").json()[0]["id"]
    response = api.patch(f"/api/applications/{app_id}", json={"status": "Applied"})
    assert response.status_code == 409 and "MOCK" in response.json()["detail"]
    assert api.get(f"/api/applications/{app_id}").json()["status"] == "Shortlisted"
    assert api.get("/api/reports/dashboard").json()["applications_submitted"] == 0


def test_input_size_limits(api):
    api.post("/api/jobs/search", json={"sources": ["mock"]})
    job = api.get("/api/jobs").json()[0]
    api.post(f"/api/jobs/{job['id']}/status", json={"status": "saved"})
    app_id = api.get("/api/applications").json()[0]["id"]
    patch = lambda notes: api.patch(f"/api/applications/{app_id}", json={"notes": notes}).status_code  # noqa: E731
    assert (patch("n" * 10_000), patch("n" * 10_001)) == (200, 422)
    answers = lambda items: api.put(f"/api/applications/{app_id}/answers", json=items).status_code  # noqa: E731
    assert answers([{"question": f"Q{i}?", "answer": "a"} for i in range(51)]) == 422
    assert answers([{"question": "Q" * 501, "answer": "a"}]) == 422
    assert answers([{"question": "Why?", "answer": "a" * 5_001}]) == 422
    assert answers([{"question": "Q" * 500, "answer": "a" * 5_000}]) == 200
    assert answers([{"question": f"Q{i}?", "answer": "a"} for i in range(50)]) == 200
