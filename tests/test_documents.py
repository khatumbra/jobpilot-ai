from app.services import llm
from app.services.document_generator import build_cover_letter, build_resume, check_claims, to_docx, to_pdf
from app.services.jd_analyzer import analyze_job
from app.services.resume_parser import extract_text
from app.utils.logging import redact
from tests.conftest import FakeLLM


def test_resume_is_tailored_without_inventing(profile, junior_job):
    text, notes, generator = build_resume(profile, junior_job, analyze_job(junior_job))
    assert generator == "template"
    assert "Kubernetes" not in text and "Monitoring" not in text
    assert any("Kubernetes" in n for n in notes)  # flagged for the user instead
    assert profile.name in text and profile.email in text and profile.phone in text
    assert text.index("Document Q&A Bot") < text.index("Expense Tracker")
    assert check_claims(text, profile, junior_job) == []


def test_claim_checker(profile, junior_job):
    problems = " ".join(check_claims(
        "I have 3 years of experience with Kubernetes and hold a Master's degree.", profile, junior_job
    ))
    assert "Kubernetes" in problems and "3 years" in problems and "Master" in problems
    assert check_claims("I built a RAG pipeline with LangChain and SQL.", profile, junior_job) == []


def test_cover_letter_template_is_factual(profile, junior_job):
    text, _, _ = build_cover_letter(profile, junior_job, analyze_job(junior_job))
    assert text.startswith("Dear") and junior_job.company in text and profile.name in text
    assert "Kubernetes" not in text and check_claims(text, profile, junior_job) == []


def test_dishonest_llm_letter_is_rejected(profile, junior_job):
    llm.set_model(FakeLLM("Dear team, I have 5 years of Kubernetes experience."))
    text, notes, generator = build_cover_letter(profile, junior_job, analyze_job(junior_job))
    assert generator == "template" and "Kubernetes" not in text and "rejected" in notes[0]


def test_honest_llm_letter_is_kept(profile, junior_job):
    llm.set_model(FakeLLM("Dear Hiring Team, I build LangChain applications in Python."))
    text, notes, generator = build_cover_letter(profile, junior_job, analyze_job(junior_job))
    assert generator == "llm" and "LangChain" in text and notes == []


def test_exports_are_readable(profile, junior_job):
    markdown, _, _ = build_resume(profile, junior_job, analyze_job(junior_job))
    for kind, data in (("pdf", to_pdf(markdown)), ("docx", to_docx(markdown))):
        text = extract_text(data, kind)
        for expected in (profile.name, "Professional Summary", "Document Q&A Bot", "LangChain"):
            assert expected in text, (kind, expected)


def test_long_document_spans_pages_and_html_is_escaped():
    import pymupdf

    data = to_pdf("# <b>A & B</b>\n" + "\n".join(f"- line {i}" for i in range(200)))
    with pymupdf.open(stream=data, filetype="pdf") as document:
        assert document.page_count > 1 and "<b>A & B</b>" in document[0].get_text()


def test_log_redaction():
    cleaned = redact("mail a@b.com phone +91 90000 00000 url ?app_key=abc123 key AIza" + "x" * 30)
    assert "a@b.com" not in cleaned and "90000" not in cleaned and "abc123" not in cleaned and "AIza" not in cleaned


def test_log_redaction_of_current_and_configured_keys(monkeypatch):
    from app.utils.config import get_config

    assert "AQ.Ab8" not in redact("key AQ.Ab8RN6" + "x" * 30)
    monkeypatch.setenv("OPENAI_API_KEY", "custom-format-key-1234567890")
    get_config.cache_clear()
    assert "custom-format-key" not in redact("failed with custom-format-key-1234567890")
