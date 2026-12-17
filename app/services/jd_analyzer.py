"""Turn a job description into structured requirements (rules, optionally + LLM)."""
from __future__ import annotations

import re

from app import prompts
from app.backend.schemas import JobAnalysis, JobPosting
from app.services import llm
from app.services.skills import extract_skills, normalise

_PREFERRED_HEADING = re.compile(r"(?i)\b(preferred|nice[- ]to[- ]have|good[- ]to[- ]have|bonus|plus points?|desirable|would be a plus|is a plus|an advantage)\b")
_REQUIRED_HEADING = re.compile(r"(?i)\b(requirements?|required|must[- ]have|qualifications|what you.ll need|what we.re looking for|you have|responsibilities)\b")
_YEARS = re.compile(r"(?i)(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b")


def split_skills(description: str) -> tuple[list[str], list[str]]:
    """Separate required from preferred skills using headings and phrases."""
    required, preferred = [], []
    in_preferred = False
    for line in re.split(r"\n|(?<=[.;])\s+", description):
        is_heading = len(line) < 60 and not extract_skills(line)
        if is_heading and _PREFERRED_HEADING.search(line):
            in_preferred = True
        elif is_heading and _REQUIRED_HEADING.search(line):
            in_preferred = False
        bucket = preferred if in_preferred or _PREFERRED_HEADING.search(line) else required
        bucket.extend(extract_skills(line))
    required_map = normalise(required)
    preferred_map = {k: v for k, v in normalise(preferred).items() if k not in required_map}
    return list(required_map.values()), list(preferred_map.values())


def min_experience(text: str) -> float | None:
    """Smallest "N years" that is clearly about the applicant's experience."""
    values = []
    for match in _YEARS.finditer(text):
        window = text[max(0, match.start() - 80) : match.end() + 80].lower()
        if re.search(r"experience|exp\b|working|hands[- ]on|industry", window) and int(match.group(1)) <= 25:
            values.append(int(match.group(1)))
    if values:
        return float(max(values))
    if re.search(r"(?i)\b(freshers?|no (prior )?experience|0\s*-\s*\d\s*(years?|yrs?))\b", text):
        return 0.0
    return None


def analyze_rules(job: JobPosting) -> JobAnalysis:
    text = f"{job.experience_text}\n{job.description}"
    required, preferred = split_skills(job.description)
    required = list(normalise(job.required_skills + required).values())
    preferred = [s for s in normalise(job.preferred_skills + preferred).values() if s not in required]
    title = job.title.lower()
    if re.search(r"\bintern(ship)?\b", title):
        seniority = "intern"
    elif re.search(r"\b(senior|sr\.?|lead|principal|staff|head|manager|architect|director)\b", title):
        seniority = "senior"
    elif re.search(r"\b(junior|jr\.?|fresher|trainee|graduate|entry|associate)\b", title):
        seniority = "entry"
    else:
        seniority = ""
    years = min_experience(text)
    if years is None and seniority == "intern":
        years = 0.0
    education = ""
    if re.search(r"(?i)\bph\.?d\b.{0,40}\b(required|must)", text):
        education = "phd"
    elif re.search(r"(?i)\b(master'?s|m\.?tech|msc)\b.{0,40}\b(required|must)", text):
        education = "master"
    elif re.search(r"(?i)\b(bachelor|b\.?tech|b\.e\.|bca|degree in)", text):
        education = "bachelor"
    flags = []
    for pattern, note in (
        (r"(?i)\b(service agreement|bond)\b", "Mentions a bond or service agreement."),
        (r"(?i)\b(work authori[sz]ation|visa sponsorship|citizens? only|security clearance)\b",
         "Mentions work authorisation, citizenship or clearance."),
        (r"(?i)\b(night shift|rotational shift|us shift)\b", "Mentions non-standard shift timings."),
        (r"(?i)\b(unpaid|training fee|registration fee|security deposit)\b",
         "Mentions unpaid work or a fee. Be careful: genuine employers do not charge applicants."),
    ):
        if re.search(pattern, text):
            flags.append(note)
    return JobAnalysis(
        required_skills=required, preferred_skills=preferred, min_experience_years=years,
        education_level=education, seniority=seniority, flags=flags,
    )


def analyze_job(job: JobPosting, use_llm: bool = True) -> JobAnalysis:
    """Rules first; the LLM may add skills, but only ones named in the description."""
    analysis = analyze_rules(job)
    if not use_llm or not llm.is_available():
        return analysis
    data = llm.ask_json(prompts.JOB_ANALYSIS, f"{job.title}\n{job.description[:12000]}")
    if not data:
        return analysis
    haystack = job.description.lower()

    def named(key: str) -> list[str]:
        values = data.get(key) or []
        return [s for s in values if isinstance(s, str) and 1 < len(s) <= 40 and s.lower() in haystack]

    required = normalise(analysis.required_skills + named("required_skills"))
    preferred = normalise(analysis.preferred_skills + named("preferred_skills"))
    analysis.required_skills = list(required.values())
    analysis.preferred_skills = [v for k, v in preferred.items() if k not in required]
    years = data.get("min_experience_years")
    if analysis.min_experience_years is None and isinstance(years, (int, float)) and 0 <= years <= 25:
        analysis.min_experience_years = float(years)
    if not analysis.seniority and data.get("seniority") in ("intern", "entry", "mid", "senior"):
        analysis.seniority = data["seniority"]
    analysis.flags += [f for f in (data.get("flags") or []) if isinstance(f, str)][:3]
    analysis.analyzer = "llm"
    return analysis
