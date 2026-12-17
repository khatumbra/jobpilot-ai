import io
import json
import zipfile

import pytest

from app.services import llm, resume_parser as rp
from tests.conftest import RESUME_TEXT, FakeLLM, make_docx, make_pdf


@pytest.mark.parametrize("name,data", [
    ("cv.txt", b"hello"), ("cv.pdf", b""), ("cv.pdf", b"not a pdf"), ("cv.docx", b"not a zip"), ("noext", b"%PDF"),
])
def test_invalid_uploads_are_rejected(name, data):
    with pytest.raises(rp.ResumeError):
        rp.validate_upload(name, data)


def test_size_limit_and_fake_docx():
    with pytest.raises(rp.ResumeError, match="larger"):
        rp.validate_upload("cv.pdf", b"%PDF" + b"0" * (2 * 1024 * 1024), max_mb=1)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("other.txt", "x")
    with pytest.raises(rp.ResumeError):
        rp.validate_upload("cv.docx", buffer.getvalue())


@pytest.mark.parametrize("kind,maker", [("pdf", make_pdf), ("docx", make_docx)])
def test_extraction(kind, maker):
    data = maker()
    assert rp.validate_upload(f"cv.{kind}", data) == kind
    text = rp.extract_text(data, kind)
    assert "Asha Testwala" in text and "asha.test@example.com" in text and "LangChain" in text


def test_corrupt_pdf_gives_friendly_error():
    with pytest.raises(rp.ResumeError):
        rp.extract_text(b"%PDF-1.7 garbage", "pdf")


@pytest.mark.parametrize("text", [RESUME_TEXT, None, "pdf"])
def test_rule_parser(text):
    """The same facts are found from plain text, DOCX and PDF."""
    if text is None:
        text = rp.extract_text(make_docx(), "docx")
    elif text == "pdf":
        text = rp.extract_text(make_pdf(), "pdf")
    profile = rp.parse_rules(text)
    assert profile.name == "Asha Testwala"
    assert profile.email == "asha.test@example.com"
    assert profile.phone == "+91 90000 00000"
    assert profile.location.startswith("Ahmedabad")
    assert {"Python", "LangChain", "FastAPI", "Retrieval-Augmented Generation"} <= set(profile.skills)
    assert [p.name for p in profile.projects] == ["Document Q&A Bot", "Expense Tracker"]
    assert len(profile.projects[0].bullets) == 2
    assert profile.experience[0].title == "Python Intern"
    assert profile.experience[0].company == "Sample Software Pvt Ltd"
    assert profile.education[0].degree.startswith("B.E")
    assert profile.certifications and profile.total_experience_years == 0


def test_links_and_interests_are_not_counted_as_skills():
    skills = rp.parse_rules(RESUME_TEXT).skills
    assert "GitHub" not in skills and "Generative AI" not in skills


def test_llm_output_is_grounded_and_contact_details_are_not_sent():
    reply = json.dumps({
        "name": "Asha Testwala", "skills": ["Python", "Kubernetes"],
        "certifications": ["AWS Certified Architect"],
        "experience": [{"title": "Python Intern", "company": "Invented Corp", "duration": "", "bullets": []}],
    })
    fake = FakeLLM(reply)
    llm.set_model(fake)
    profile, parser = rp.parse_resume(RESUME_TEXT)
    sent = str(fake.calls)
    assert parser == "llm"
    assert "asha.test@example.com" not in sent and "90000 00000" not in sent
    assert "Kubernetes" not in profile.skills
    assert profile.certifications != ["AWS Certified Architect"]
    assert profile.experience[0].company == ""  # the invented employer was dropped


@pytest.mark.parametrize("reply", ["not json at all", RuntimeError("quota"), '{"education": "wrong shape"}'])
def test_bad_llm_reply_falls_back_to_rules(reply):
    llm.set_model(FakeLLM(reply))
    profile, _ = rp.parse_resume(RESUME_TEXT)
    assert profile.name == "Asha Testwala" and profile.education
