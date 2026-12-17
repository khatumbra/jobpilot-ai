"""Tailored resumes and cover letters, plus PDF / DOCX export.

Truthfulness is enforced in code, not just in prompts:
* The tailored resume is built only from the profile. Tailoring means
  *reordering and selecting*, never adding.
* LLM-written text is checked by `check_claims` and discarded if it mentions a
  skill, number or degree that is not in the profile.

Documents are stored as a small Markdown subset (#, ##, ###, "- ") so they are
easy to edit in the UI and render identically to PDF and DOCX.
"""
from __future__ import annotations

import io
import re
from html import escape

import pymupdf
from docx import Document
from docx.shared import Inches, Pt, RGBColor

from app import prompts
from app.backend.schemas import JobAnalysis, JobPosting, ResumeProfile
from app.services import llm
from app.services.resume_parser import resume_text
from app.services.skills import expand_with_implied, extract_skills, normalise
from app.utils.helpers import strip_control_chars

_DEGREES = {
    "PhD": r"\bph\.?d\b", "Master's": r"\b(master'?s|m\.?\s?tech|m\.?sc|mba|mca)\b",
    "Bachelor's": r"\b(bachelor'?s?|b\.?\s?tech|b\.?sc|bca)\b",
}
_CLAIM_NUMBERS = re.compile(r"\d+(?:\.\d+)?\s*(?:\+\s*)?(?:years?|yrs?|months?|%|percent|x\b|users|clients|projects)", re.I)


def check_claims(text: str, profile: ResumeProfile, job: JobPosting) -> list[str]:
    """List statements in `text` that the profile does not support."""
    for context in (job.title, job.company):
        if context:
            text = re.sub(re.escape(context), " ", text, flags=re.I)
    # A profile link such as github.com/name is not a skill claim.
    text = re.sub(r"\S+@\S+|(?:https?://|www\.)\S+|\S+\.(?:com|io|dev|in)/\S*", " ", text)
    facts = "\n".join([resume_text(profile), profile.location, *profile.skills])
    allowed = expand_with_implied(profile.skills + extract_skills(facts))
    warnings = [
        f"Mentions '{skill}', which is not in your resume."
        for skill in extract_skills(text) if skill.lower() not in allowed
    ]
    squashed = re.sub(r"\s+", "", facts.lower())
    for match in _CLAIM_NUMBERS.finditer(text):
        if re.sub(r"\s+", "", match.group(0).lower()) not in squashed:
            warnings.append(f"Contains the figure '{match.group(0)}', which is not in your resume.")
    for label, pattern in _DEGREES.items():
        if re.search(pattern, text, re.I) and not re.search(pattern, facts, re.I):
            warnings.append(f"Mentions a {label} degree that is not in your resume.")
    return list(dict.fromkeys(warnings))


def _relevance(text: str, wanted: set[str]) -> int:
    return len({s.lower() for s in extract_skills(text)} & wanted)


def _ordered_skills(profile: ResumeProfile, wanted: set[str]) -> list[str]:
    skills = list(normalise(profile.skills).values())
    return sorted(skills, key=lambda s: s.lower() not in wanted)  # stable sort


def _profile_brief(profile: ResumeProfile, job: JobPosting) -> str:
    return f"Job: {job.title} at {job.company}\n\nCandidate profile:\nName: {profile.name}\n{resume_text(profile)}"


def _template_summary(profile: ResumeProfile, job: JobPosting, wanted: set[str]) -> str:
    skills = _ordered_skills(profile, wanted)[:6]
    degree = next((e.degree for e in profile.education if e.degree), "")
    opening = f"{degree} candidate" if degree else "Candidate"
    parts = [f"{opening} applying for the {job.title} role."]
    if skills:
        parts.append(f"Skills include {', '.join(skills)}.")
    if profile.projects:
        names = ", ".join(p.name for p in profile.projects[:2])
        parts.append(f"Project work includes {names}.")
    return " ".join(parts)


def _llm_text(system: str, profile: ResumeProfile, job: JobPosting) -> tuple[str | None, list[str]]:
    """Ask the LLM, and reject any answer containing unsupported claims."""
    text = llm.ask(system, _profile_brief(profile, job))
    if not text:
        return None, []
    problems = check_claims(text, profile, job)
    if problems:
        return None, ["The AI draft was rejected because it contained unsupported claims; "
                      "a factual template was used instead."]
    return text, []


def build_resume(profile: ResumeProfile, job: JobPosting, analysis: JobAnalysis) -> tuple[str, list[str], str]:
    """Return (markdown, notes for the user, generator)."""
    wanted = {s.lower() for s in analysis.required_skills + analysis.preferred_skills}
    summary, notes = _llm_text(prompts.SUMMARY, profile, job)
    generator = "llm" if summary else "template"
    summary = summary or _template_summary(profile, job, wanted)

    lines = [f"# {profile.name or 'Your Name'}"]
    lines.append(" | ".join(p for p in [profile.email, profile.phone, profile.location, *profile.links] if p))
    lines += ["", "## Professional Summary", summary]
    if profile.skills:
        lines += ["", "## Skills", ", ".join(_ordered_skills(profile, wanted))]
    if profile.projects:
        lines += ["", "## Projects"]
        ranked = sorted(
            profile.projects,
            key=lambda p: -_relevance(" ".join([p.name, *p.technologies, *p.bullets]), wanted),
        )
        for project in ranked:
            tech = f" | {', '.join(project.technologies)}" if project.technologies else ""
            lines.append(f"### {project.name}{tech}")
            lines += [f"- {b}" for b in sorted(project.bullets, key=lambda b: -_relevance(b, wanted))]
            if project.link:
                lines.append(project.link)
    if profile.experience:
        lines += ["", "## Experience"]
        for item in profile.experience:  # keep chronological order
            lines.append("### " + " | ".join(p for p in [item.title, item.company, item.duration] if p))
            lines += [f"- {b}" for b in sorted(item.bullets, key=lambda b: -_relevance(b, wanted))]
    if profile.education:
        lines += ["", "## Education"]
        for item in profile.education:
            lines.append("- " + " | ".join(p for p in [item.degree, item.institution, item.year, item.details] if p))
    if profile.certifications:
        lines += ["", "## Certifications"] + [f"- {c}" for c in profile.certifications]

    have = expand_with_implied(profile.skills)
    missing = [s for s in analysis.required_skills + analysis.preferred_skills if s.lower() not in have]
    if missing:
        notes.append(
            "Not added (not on your resume): " + ", ".join(missing)
            + ". If you really have any of these, add them on the My Resume page and regenerate."
        )
    return "\n".join(lines).strip() + "\n", notes, generator


def build_cover_letter(profile: ResumeProfile, job: JobPosting, analysis: JobAnalysis) -> tuple[str, list[str], str]:
    body, notes = _llm_text(prompts.COVER_LETTER, profile, job)
    if body:
        return body.strip() + "\n", notes, "llm"
    wanted = {s.lower() for s in analysis.required_skills + analysis.preferred_skills}
    matched = [s for s in _ordered_skills(profile, wanted) if s.lower() in wanted][:5]
    paragraphs = [
        "Dear Hiring Team,",
        f"I am writing to apply for the {job.title} position at {job.company}.",
    ]
    if matched:
        paragraphs.append(f"Your description asks for {', '.join(matched)}, which are part of my skill set.")
    elif profile.skills:
        paragraphs.append(f"My skills include {', '.join(profile.skills[:5])}.")
    ranked = sorted(profile.projects, key=lambda p: -_relevance(" ".join(p.technologies + p.bullets), wanted))
    for project in ranked[:2]:
        detail = project.bullets[0].rstrip(".") if project.bullets else ""
        tech = f" using {', '.join(project.technologies[:4])}" if project.technologies else ""
        sentence = f"In my project {project.name}{tech}, "
        sentence += f"my work included the following: {detail}." if detail else "I gained hands-on practice."
        paragraphs.append(sentence)
    paragraphs.append("I would welcome the chance to discuss how I can contribute to your team. "
                      "Thank you for your time and consideration.")
    paragraphs.append("Sincerely,\n" + (profile.name or "Your Name"))
    return "\n\n".join(paragraphs) + "\n", notes, "template"


# --- export ----------------------------------------------------------------
def _blocks(markdown: str):
    # Safety net for text from any source (parsed PDFs, older saved versions): Word rejects control characters.
    for raw in strip_control_chars(markdown).splitlines():
        line = raw.strip()
        for prefix, kind in (("### ", "h3"), ("## ", "h2"), ("# ", "h1"), ("- ", "li")):
            if line.startswith(prefix):
                yield kind, line[len(prefix):].replace("**", "")
                break
        else:
            yield ("p" if line else "blank"), line.replace("**", "")


def to_docx(markdown: str) -> bytes:
    """Single column, standard headings and fonts: readable by ATS software."""
    document = Document()
    for section in document.sections:
        section.left_margin = section.right_margin = Inches(0.7)
        section.top_margin = section.bottom_margin = Inches(0.6)
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(10.5)
    normal.paragraph_format.space_after = Pt(3)
    for name, size in (("Heading 1", 18), ("Heading 2", 12), ("Heading 3", 11)):
        style = document.styles[name]
        style.font.name, style.font.size = "Calibri", Pt(size)
        style.font.color.rgb = RGBColor(0x1F, 0x2A, 0x44)
    for kind, text in _blocks(markdown):
        if kind.startswith("h"):
            document.add_heading(text, level=int(kind[1]))
        elif kind == "li":
            document.add_paragraph(text, style="List Bullet")
        elif kind == "p":
            document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


_CSS = """body{font-family:sans-serif;font-size:10pt;line-height:1.3}
h1{font-size:17pt;margin:0 0 2pt 0} h2{font-size:11.5pt;margin:9pt 0 3pt 0;border-bottom:1px solid #888}
h3{font-size:10.5pt;margin:5pt 0 1pt 0} p{margin:0 0 3pt 0} ul{margin:0} li{margin:0 0 1pt 0}"""


def to_pdf(markdown: str) -> bytes:
    html, in_list = [], False
    for kind, text in _blocks(markdown):
        if in_list and kind != "li":
            html.append("</ul>")
            in_list = False
        if kind == "li":
            if not in_list:
                html.append("<ul>")
                in_list = True
            html.append(f"<li>{escape(text)}</li>")
        elif kind != "blank":
            html.append(f"<{kind}>{escape(text)}</{kind}>")
        else:
            html.append("<p>&#160;</p>" if not markdown.startswith("#") else "")
    if in_list:
        html.append("</ul>")
    story = pymupdf.Story("".join(html), user_css=_CSS)
    page = pymupdf.paper_rect("a4")
    area = page + (42, 40, -42, -40)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
    writer.close()
    return buffer.getvalue()
