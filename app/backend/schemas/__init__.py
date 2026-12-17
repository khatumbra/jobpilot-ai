"""Pydantic models shared by services, agents and the API."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

WorkMode = Literal["remote", "hybrid", "onsite", "unknown"]

APPLICATION_STATUSES = [
    "Saved", "Shortlisted", "Ready to Apply", "Applied", "Assessment",
    "Interview", "Rejected", "Offer", "Withdrawn",
]
# Statuses that mean an application has already been sent.
SUBMITTED_STATUSES = {"Applied", "Assessment", "Interview", "Rejected", "Offer"}


class Education(BaseModel):
    degree: str = ""
    institution: str = ""
    year: str = ""
    details: str = ""


class Project(BaseModel):
    name: str = ""
    technologies: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    link: str = ""


class Experience(BaseModel):
    title: str = ""
    company: str = ""
    duration: str = ""
    bullets: list[str] = Field(default_factory=list)


class ResumeProfile(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    links: list[str] = Field(default_factory=list)
    summary: str = ""
    skills: list[str] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    # Years of professional (non-internship) experience. The user confirms this.
    total_experience_years: float = Field(default=0.0, ge=0, le=60)


class JobPosting(BaseModel):
    """A job as returned by any `JobSource`."""

    external_id: str = ""
    title: str
    company: str = "Unknown company"
    location: str = ""
    work_mode: WorkMode = "unknown"
    experience_text: str = ""
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    description: str = ""
    salary: str = ""
    posted_at: str = ""
    source: str = "manual"
    apply_url: str = ""
    is_mock: bool = False

    @field_validator("title")
    @classmethod
    def _title_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A job title is required")
        return value

    @field_validator("company")
    @classmethod
    def _company_or_unknown(cls, value: str) -> str:
        # Some job boards omit the company; that is allowed, but never as a blank name.
        return value.strip() or "Unknown company"

    @field_validator("apply_url")
    @classmethod
    def _only_web_links(cls, value: str) -> str:
        value = value.strip()
        if value and not value.lower().startswith(("http://", "https://")):
            raise ValueError("apply_url must start with http:// or https://")
        return value


class JobAnalysis(BaseModel):
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_experience_years: float | None = None
    education_level: str = ""  # "", "bachelor", "master", "phd"
    seniority: str = ""  # "intern", "entry", "mid", "senior"
    flags: list[str] = Field(default_factory=list)
    analyzer: str = "rules"


class ScoreComponent(BaseModel):
    name: str
    score: float  # 0..1
    weight: float  # normalised, all weights add up to 1
    reason: str


class MatchResult(BaseModel):
    score: int
    components: list[ScoreComponent]
    matched_skills: list[str] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    missing_preferred: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    eligible: bool = True
    recommended: bool = False
    explanation: str = ""
    recommendations: list[str] = Field(default_factory=list)
    llm_commentary: str = ""
    similarity_backend: str = ""


class MatchWeights(BaseModel):
    semantic: float = Field(0.20, ge=0)
    required_skills: float = Field(0.30, ge=0)
    skills: float = Field(0.10, ge=0)
    experience: float = Field(0.15, ge=0)
    education: float = Field(0.05, ge=0)
    location: float = Field(0.10, ge=0)
    title: float = Field(0.10, ge=0)


DEFAULT_ROLES = [
    "Gen AI Developer", "AI/ML Engineer", "Machine Learning Engineer", "Python Developer",
    "Junior AI Engineer", "AI Engineer Intern", "Generative AI Intern", "RAG Developer",
    "NLP Engineer",
]


class Preferences(BaseModel):
    target_roles: list[str] = Field(default_factory=lambda: list(DEFAULT_ROLES))
    location: str = "Ahmedabad, Gujarat, India"
    experience_level: Literal["fresher", "junior", "mid", "senior"] = "fresher"
    include_internships: bool = True
    include_remote: bool = True
    willing_to_relocate: bool = False
    match_threshold: int = Field(65, ge=0, le=100)
    daily_job_limit: int = Field(100, ge=1, le=1000)
    weights: MatchWeights = Field(default_factory=MatchWeights)
    enabled_sources: list[str] = Field(
        default_factory=lambda: ["remotive", "arbeitnow", "greenhouse", "lever", "ashby", "adzuna"]
    )
    # Company career boards: the short name in the company's careers page URL.
    greenhouse_boards: list[str] = Field(default_factory=list)
    lever_companies: list[str] = Field(default_factory=list)
    ashby_boards: list[str] = Field(default_factory=list)
    retention_days: int = Field(90, ge=1, le=3650)
    # Automatic form submission is opt-in, and only for domains listed here.
    allow_auto_submit: bool = False
    auto_submit_domains: list[str] = Field(default_factory=list)


class SearchQuery(BaseModel):
    roles: list[str] = Field(default_factory=list)
    location: str = ""
    include_remote: bool = True
    include_internships: bool = True
    max_experience_years: float | None = None
    sources: list[str] = Field(default_factory=list)


# Input limits: generous for real use, but stop accidental or abusive giant payloads.
MAX_QUESTION_CHARS = 500
MAX_ANSWER_CHARS = 5_000
MAX_QUESTIONS = 50
MAX_NOTES_CHARS = 10_000


class ScreeningAnswer(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    answer: str = Field(default="", max_length=MAX_ANSWER_CHARS)
    category: str = "general"
    sensitive: bool = False
    required: bool = True
    # "profile", "draft", "user" or "missing"
    origin: str = "missing"


class ApprovalRequest(BaseModel):
    """Every box must be ticked by the user before an application can proceed."""

    share_personal_info: bool = False
    resume_selected: bool = False
    cover_letter_selected: bool = False
    answers_reviewed: bool = False


class ApplicationUpdate(BaseModel):
    status: str | None = None
    notes: str | None = Field(default=None, max_length=MAX_NOTES_CHARS)
    follow_up_date: date | None = None
    clear_follow_up: bool = False
