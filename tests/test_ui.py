"""Renders every Streamlit page against the real API, in process."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.backend.main import create_app
from app.frontend.components.api_client import ApiClient

FRONTEND = Path(__file__).resolve().parents[1] / "app" / "frontend"
VIEWS = sorted(p.stem for p in (FRONTEND / "views").glob("*.py") if p.stem != "__init__")


@pytest.fixture
def api():
    with TestClient(create_app()) as client:
        yield ApiClient(client)


def render(path: Path, api: ApiClient) -> AppTest:
    app = AppTest.from_file(str(path), default_timeout=60)
    app.session_state["api_client"] = api
    return app.run()


@pytest.mark.parametrize("view", VIEWS)
def test_page_renders_empty(view, api):
    app = render(FRONTEND / "views" / f"{view}.py", api)
    assert not app.exception, app.exception


@pytest.mark.parametrize("view", VIEWS)
def test_page_renders_with_data(view, api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "shortlisted"})
    api.post("/applications/prepare", {"job_id": ready[1]})
    app = render(FRONTEND / "views" / f"{view}.py", api)
    assert not app.exception, app.exception
    assert not app.error, [e.value for e in app.error]


def test_entry_point(api):
    assert not render(FRONTEND / "dashboard.py", api).exception


def test_approval_flow_in_the_ui(api, ready):
    api.post(f"/jobs/{ready[1]}/status", {"status": "shortlisted"})
    api.post("/applications/prepare", {"job_id": ready[1]})
    app = render(FRONTEND / "views" / "apply.py", api)
    button = next(b for b in app.button if b.label == "Approve application")
    assert button.disabled
    for box in [c for c in app.checkbox if c.key and c.key.startswith("ok_")]:
        box.check()
    app.run()
    next(b for b in app.button if b.label == "Approve application").click().run()
    assert not app.exception and api.get("/applications")[0]["status"] == "Ready to Apply"
