"""Shared fixtures. Every test gets its own database and folders, with no network
or API keys. All people, companies and jobs here are fictional test data."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from docx import Document

from app.backend.schemas import JobPosting, ResumeProfile
from app.database import connection
from app.database.connection import init_db, session_scope
from app.services import llm
from app.services.document_generator import to_pdf
from app.utils.config import get_config
from app.workflows import graph

FIXTURES = Path(__file__).parent / "fixtures"
RESUME_TEXT = (FIXTURES / "synthetic_resume.txt").read_text(encoding="utf-8")


def job_text(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


class FakeLLM:
    """Returns queued replies and records what it was sent."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def invoke(self, messages):
        self.calls.append(messages)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    values = {
        "DATA_DIR": str(tmp_path / "data"), "GENERATED_DIR": str(tmp_path / "generated"),
        "DATABASE_URL": "", "EMBEDDINGS_BACKEND": "tfidf", "LLM_PROVIDER": "none",
        "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "ADZUNA_APP_ID": "", "ADZUNA_APP_KEY": "",
        "JOBPILOT_API_TOKEN": "",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_config.cache_clear()
    llm.set_model(None)
    init_db()
    yield tmp_path
    graph.close_graphs()
    connection.dispose_db()
    llm.reset_model()
    get_config.cache_clear()


@pytest.fixture
def session():
    with session_scope() as db:
        yield db


def make_docx(text: str = RESUME_TEXT) -> bytes:
    document = Document()
    for line in text.splitlines():
        if line.startswith("- "):
            document.add_paragraph(line[2:], style="List Bullet")
        else:
            document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pdf(text: str = RESUME_TEXT) -> bytes:
    return to_pdf(text)


@pytest.fixture
def profile() -> ResumeProfile:
    from app.services.resume_parser import parse_rules

    return parse_rules(RESUME_TEXT)


@pytest.fixture
def junior_job() -> JobPosting:
    return JobPosting(
        title="Junior Gen AI Developer", company="Fictional Labs", location="Ahmedabad, Gujarat, India",
        description=job_text("jd_junior_genai"), apply_url="https://careers.example.com/jobs/1", source="manual",
    )


@pytest.fixture
def senior_job() -> JobPosting:
    return JobPosting(
        title="Senior AI Engineer", company="Imaginary Systems", location="Bengaluru, India",
        description=job_text("jd_senior_ai"), apply_url="https://careers.example.com/jobs/2", source="manual",
    )


@pytest.fixture
def ready(junior_job):
    """A reviewed resume plus one matching job. Returns (resume_id, job_id)."""
    from app.agents import job_search_agent, matching_agent, resume_agent

    with session_scope() as db:
        resume = resume_agent.upload(db, "resume.docx", make_docx())
        resume_agent.save_profile(db, resume.id, ResumeProfile(**resume.profile))
        job, _ = job_search_agent.add_job(db, junior_job)
        matching_agent.match_job(db, job.id)
        return resume.id, job.id
