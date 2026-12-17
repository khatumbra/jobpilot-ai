import pytest

from app.backend.schemas import JobPosting, MatchWeights, Preferences
from app.services import llm, matching_engine
from app.services.jd_analyzer import analyze_job, min_experience
from app.services.skills import extract_skills
from tests.conftest import FakeLLM


def run_match(profile, job, **preferences):
    return matching_engine.match(profile, job, analyze_job(job), Preferences(**preferences))


def test_skill_extraction_uses_aliases_and_word_boundaries():
    assert extract_skills("Gen AI, k8s, RAG and C++") == ["Generative AI", "Kubernetes",
                                                          "Retrieval-Augmented Generation", "C++"]
    assert extract_skills("We value storage, javanese culture and rapid pace") == []


@pytest.mark.parametrize("text,years", [
    ("3+ years of experience", 3), ("2-4 yrs experience", 2), ("Freshers welcome", 0),
    ("We have been in business for 20 years", None), ("0-1 years of experience", 0),
])
def test_minimum_experience(text, years):
    assert min_experience(text) == years


def test_required_and_preferred_skills_are_separated(junior_job):
    analysis = analyze_job(junior_job)
    assert {"Python", "LangChain", "FastAPI"} <= set(analysis.required_skills)
    assert set(analysis.preferred_skills) == {"Kubernetes", "Production Monitoring"}
    assert analysis.min_experience_years == 0


def test_good_match_is_explained_and_recommended(profile, junior_job):
    result = run_match(profile, junior_job)
    assert result.recommended and result.eligible and result.score >= 75
    assert {"Python", "LangChain", "FastAPI"} <= set(result.matched_skills)
    assert result.missing_preferred == ["Kubernetes", "Production Monitoring"]
    assert result.missing_required == []
    assert all(c.reason for c in result.components)
    assert sum(c.weight for c in result.components) == pytest.approx(1, abs=0.01)
    total = sum(c.score * c.weight for c in result.components) * 100
    assert result.score == pytest.approx(total, abs=1)


def test_senior_job_is_flagged_and_never_recommended(profile, senior_job):
    result = run_match(profile, senior_job, match_threshold=0)
    assert not result.eligible and not result.recommended
    assert "Kubernetes" in result.missing_required
    assert any("6 years" in w for w in result.warnings)
    assert any("master" in w for w in result.warnings)


def test_threshold_and_weights_are_configurable(profile, junior_job):
    assert not run_match(profile, junior_job, match_threshold=100).recommended
    only_location = MatchWeights(semantic=0, required_skills=0, skills=0, experience=0,
                                 education=0, location=1, title=0)
    assert run_match(profile, junior_job, weights=only_location).score == 100


def test_foreign_remote_job_warns(profile):
    job = JobPosting(title="Python Developer", location="Remote - USA only", work_mode="remote",
                     description="Python")
    result = run_match(profile, job)
    assert not result.eligible and any("eligible" in w for w in result.warnings)


def test_title_relevance_ignores_generic_words():
    assert matching_engine.title_relevance("GenAI Developer", ["Gen AI Developer"])[0] == 1
    assert matching_engine.title_relevance("Civil Engineer", ["AI Engineer Intern"])[0] < 0.2


def test_llm_cannot_add_skills_absent_from_description(junior_job):
    llm.set_model(FakeLLM('{"required_skills": ["Rust", "LangChain"], "min_experience_years": 9}'))
    analysis = analyze_job(junior_job)
    assert "Rust" not in analysis.required_skills and analysis.analyzer == "llm"
    assert analysis.min_experience_years == 0  # rules already knew it


def test_llm_json_parsing():
    assert llm.parse_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.parse_json("[1, 2]") is None and llm.parse_json("{broken") is None
    llm.set_model(FakeLLM(RuntimeError("rate limit")))
    assert llm.ask("system", "data") is None
