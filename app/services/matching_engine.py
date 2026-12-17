"""Explainable resume-to-job scoring.

The score is a weighted average of seven deterministic or embedding-based
components, each with a written reason. The LLM never sets the score.

Separately from the score, *eligibility* checks (experience, seniority,
education, location restrictions) can block a recommendation, because a high
skill overlap does not help if the job requires five years of experience.
"""
from __future__ import annotations

import re

from app.backend.schemas import (
    JobAnalysis, JobPosting, MatchResult, Preferences, ResumeProfile, ScoreComponent,
)
from app.services import embeddings
from app.services.resume_parser import resume_text
from app.services.skills import expand_with_implied

_LEVEL_YEARS = {"fresher": 0.0, "junior": 1.0, "mid": 3.0, "senior": 6.0}
_DEGREE_RANK = {"": 0, "bachelor": 1, "master": 2, "phd": 3}
_SYNONYMS = {
    "genai": "generative ai", "gen ai": "generative ai", "ml": "machine learning",
    "developer": "engineer", "internship": "intern", "jr": "junior",
}


def candidate_years(profile: ResumeProfile, preferences: Preferences) -> float:
    return max(profile.total_experience_years, _LEVEL_YEARS[preferences.experience_level])


def _degree_level(profile: ResumeProfile) -> int:
    text = " ".join(e.degree for e in profile.education).lower()
    if re.search(r"ph\.?d", text):
        return 3
    if re.search(r"m\.?\s?tech|m\.?\s?sc|mca|master|mba", text):
        return 2
    if re.search(r"b\.?\s?tech|b\.?\s?e\b|b\.?\s?sc|bca|bachelor", text):
        return 1
    return 0


def _title_tokens(title: str) -> set[str]:
    text = re.sub(r"[^a-z0-9+ ]", " ", title.lower())
    for short, long in _SYNONYMS.items():
        text = re.sub(rf"\b{short}\b", long, text)
    return {t for t in text.split() if t not in {"and", "or", "the", "of", "i", "ii"}}


def title_relevance(title: str, roles: list[str]) -> tuple[float, str]:
    tokens = _title_tokens(title)
    best, best_role = 0.0, ""
    for role in roles:
        wanted = _title_tokens(role)
        if not wanted:
            continue
        overlap = len(tokens & wanted) / len(wanted)
        # Sharing only a generic word such as "engineer" means very little.
        if not (tokens & wanted) - {"engineer", "intern", "junior"}:
            overlap *= 0.3
        if overlap > best:
            best, best_role = overlap, role
    reason = f"Closest target role: {best_role}" if best_role else "Title does not resemble any target role"
    return best, reason


def location_fit(job: JobPosting, preferences: Preferences) -> tuple[float, str, str]:
    """Return (score, reason, warning)."""
    job_location = job.location.lower()
    parts = [p.strip().lower() for p in preferences.location.split(",") if p.strip()]
    city, country = (parts[0], parts[-1]) if parts else ("", "")
    if city and city in job_location:
        return 1.0, f"Located in your preferred city ({job.location})", ""
    if job.work_mode == "remote" or "remote" in job_location:
        if not preferences.include_remote:
            return 0.3, "Remote job, but you excluded remote work", ""
        rest = re.sub(r"remote|[^a-z ]", " ", job_location).strip()
        open_words = ("worldwide", "anywhere", "global", "asia", "apac", country)
        if not rest or any(word and word in rest for word in open_words):
            return 1.0, "Remote and open to your region", ""
        return 0.2, f"Remote but restricted to: {job.location}", \
            f"Remote work appears limited to '{job.location}'. Check you are eligible."
    if not job_location:
        return 0.5, "Location not stated", ""
    if preferences.willing_to_relocate and country and country in job_location:
        return 0.7, f"In {job.location}; you are willing to relocate", ""
    if country and country in job_location:
        return 0.4, f"In {job.location}, not your preferred city", \
            f"The job is in {job.location}; it would require relocating."
    return 0.1, f"Located in {job.location}", f"The job is in {job.location}, outside your preferred area."


def match(
    profile: ResumeProfile, job: JobPosting, analysis: JobAnalysis, preferences: Preferences,
) -> MatchResult:
    have = expand_with_implied(profile.skills)
    required, preferred = analysis.required_skills, analysis.preferred_skills
    matched = [s for s in required + preferred if s.lower() in have]
    missing_required = [s for s in required if s.lower() not in have]
    missing_preferred = [s for s in preferred if s.lower() not in have]
    warnings: list[str] = list(analysis.flags)
    blockers: list[str] = []
    parts: dict[str, tuple[float, str]] = {}

    value, backend = embeddings.similarity(
        resume_text(profile), f"{job.title}\n{job.description}"
    )
    parts["semantic"] = (value, f"Meaning similarity between resume and description ({backend})")

    if required:
        covered = len(required) - len(missing_required)
        parts["required_skills"] = (covered / len(required), f"You have {covered} of {len(required)} required skills")
    else:
        parts["required_skills"] = (0.5, "No required skills could be identified (neutral)")
    everything = required + preferred
    if everything:
        parts["skills"] = (len(matched) / len(everything), f"You have {len(matched)} of {len(everything)} listed skills")
    else:
        parts["skills"] = (0.5, "No skills listed (neutral)")

    years, needed = candidate_years(profile, preferences), analysis.min_experience_years
    if needed is None and analysis.seniority == "senior":
        needed = 4.0
    if needed is None:
        parts["experience"] = (0.7, "Experience requirement not stated")
    elif years >= needed:
        parts["experience"] = (1.0, f"You meet the requirement ({needed:g}+ years)")
    else:
        gap = needed - years
        parts["experience"] = (max(0.0, 1 - gap / 3), f"Needs {needed:g}+ years; you have {years:g}")
        message = f"Requires about {needed:g} years of experience; your profile shows {years:g}."
        warnings.append(message)
        if gap > 1:
            blockers.append(message)
    if analysis.seniority == "senior" and years < 3:
        blockers.append("This is a senior-level role.")
    if analysis.seniority == "intern" and not preferences.include_internships:
        blockers.append("This is an internship and you excluded internships.")

    need_degree = _DEGREE_RANK[analysis.education_level]
    if need_degree == 0:
        parts["education"] = (1.0, "No specific degree required")
    elif _degree_level(profile) >= need_degree:
        parts["education"] = (1.0, f"Your education covers the {analysis.education_level} requirement")
    else:
        parts["education"] = (0.2, f"Asks for a {analysis.education_level} degree")
        message = f"Asks for a {analysis.education_level} degree that is not on your resume."
        warnings.append(message)
        if need_degree >= 2:
            blockers.append(message)

    score, reason, warning = location_fit(job, preferences)
    parts["location"] = (score, reason)
    if warning:
        warnings.append(warning)
        if score <= 0.2 and not preferences.willing_to_relocate:
            blockers.append(warning)
    parts["title"] = title_relevance(job.title, preferences.target_roles)

    weights = preferences.weights.model_dump()
    total_weight = sum(weights.values()) or 1.0
    components = [
        ScoreComponent(name=name, score=round(value, 3), weight=round(weights[name] / total_weight, 3), reason=why)
        for name, (value, why) in parts.items()
    ]
    total = round(100 * sum(value * weights[name] for name, (value, _) in parts.items()) / total_weight)
    eligible = not blockers
    recommended = eligible and total >= preferences.match_threshold

    recommendations = []
    if missing_required:
        recommendations.append("Learn or honestly address: " + ", ".join(missing_required[:5]))
    if missing_preferred:
        recommendations.append("Good to learn next: " + ", ".join(missing_preferred[:5]))
    relevant = [p.name for p in profile.projects if {s.lower() for s in p.technologies} & {s.lower() for s in matched}]
    if relevant:
        recommendations.append("Highlight these projects: " + ", ".join(relevant[:3]))

    if recommended:
        verdict = f"Recommended: score {total} meets your threshold of {preferences.match_threshold}."
    elif blockers:
        verdict = "Not recommended: " + " ".join(dict.fromkeys(blockers))
    else:
        verdict = f"Not recommended: score {total} is below your threshold of {preferences.match_threshold}."
    strengths = f" Strongest overlap: {', '.join(matched[:5])}." if matched else " No listed skills overlap."

    return MatchResult(
        score=total, components=components, matched_skills=matched,
        missing_required=missing_required, missing_preferred=missing_preferred,
        warnings=list(dict.fromkeys(warnings)), eligible=eligible, recommended=recommended,
        explanation=verdict + strengths, recommendations=recommendations, similarity_backend=backend,
    )
