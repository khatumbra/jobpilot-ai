"""Resume validation, text extraction and structured parsing.

Two parsers are combined:
1. A rule-based parser (always runs; needs no API key).
2. An optional LLM parser. Its output is *grounded*: any value that does not
   appear in the resume text is thrown away, so the model cannot invent facts.
The user reviews and edits the result before it is used.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile

import pymupdf
from docx import Document

from app import prompts
from app.backend.schemas import Education, Experience, Project, ResumeProfile
from app.services import llm
from app.services.skills import canonical, extract_skills, normalise
from app.utils.helpers import squash


class ResumeError(ValueError):
    """A problem with the uploaded file that is safe to show to the user."""


MAX_PAGES = 15
MAX_DOCX_UNCOMPRESSED = 30 * 1024 * 1024


def validate_upload(filename: str, data: bytes, max_mb: int = 5) -> str:
    """Check extension, size and real file type. Returns "pdf" or "docx"."""
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if extension not in {"pdf", "docx"}:
        raise ResumeError("Only PDF and DOCX files are supported.")
    if not data:
        raise ResumeError("The file is empty.")
    if len(data) > max_mb * 1024 * 1024:
        raise ResumeError(f"The file is larger than {max_mb} MB.")
    if extension == "pdf":
        if not data.startswith(b"%PDF"):
            raise ResumeError("This file is not a real PDF.")
        return "pdf"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if "word/document.xml" not in names:
                raise ResumeError("This file is not a real DOCX document.")
            if sum(i.file_size for i in archive.infolist()) > MAX_DOCX_UNCOMPRESSED:
                raise ResumeError("This DOCX expands to an unreasonable size.")
    except zipfile.BadZipFile as error:
        raise ResumeError("This file is not a real DOCX document.") from error
    return "docx"


def extract_text(data: bytes, kind: str) -> str:
    try:
        text = _pdf_text(data) if kind == "pdf" else _docx_text(data)
    except ResumeError:
        raise
    except Exception as error:  # noqa: BLE001 - corrupted or encrypted file
        raise ResumeError("The file could not be read. Is it corrupted or password protected?") from error
    # PDFs often store "fi" or "fl" as one ligature character: "Certi\ufb01cations".
    text = unicodedata.normalize("NFKC", text)
    if len(text.strip()) < 50:
        raise ResumeError(
            "Almost no text was found. Scanned (image only) resumes are not supported; "
            "export your resume as a text PDF or DOCX."
        )
    return text


def _pdf_text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass:
            raise ResumeError("The PDF is password protected.")
        if document.page_count > MAX_PAGES:
            raise ResumeError(f"The PDF has more than {MAX_PAGES} pages.")
        return "\n".join(page.get_text("text", sort=True) for page in document)


def _docx_text(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    lines = []
    for paragraph in document.paragraphs:
        # Keep list formatting visible to the section parser.
        bullet = "- " if "list" in (paragraph.style.name or "").lower() else ""
        lines.append(f"{bullet}{paragraph.text}" if paragraph.text.strip() else "")
    for table in document.tables:
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if cell.text.strip() and cell.text not in cells:  # merged cells repeat
                    cells.append(cell.text)
            lines.append(" | ".join(cells))
    return "\n".join(lines)


# --- rule-based parsing ----------------------------------------------------
_HEADINGS = {
    "summary": r"(professional |career )?(summary|objective|profile)|about me",
    "skills": r"(technical |key |core )?skills( and tools| & tools)?|technologies|tech stack",
    "education": r"education(al)?( background| qualifications?)?|academics?",
    "projects": r"(academic |personal |key |selected )?projects?",
    "experience": r"(work |professional |relevant )?experience|internships?|employment( history)?",
    "certifications": r"certifications?|certificates|courses( and certifications)?|licenses",
    "other": r"achievements|awards|languages|hobbies|interests|extra[- ]?curricular.*|declaration|activities",
}
_BULLET = re.compile(r"^\s*(?:[-•●▪◦‣*–]|\d+[.)])\s+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
_PHONE = re.compile(r"(?<![\w/])\+?\d[\d ()-]{8,}\d(?![\w/])")
_LINK = re.compile(r"(?:https?://|www\.)[^\s|,;]+|(?:linkedin\.com|github\.com)/[^\s|,;]+", re.I)
_YEAR_RANGE = re.compile(
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?(?:19|20)\d{2}"
    r"(?:\s*(?:-|–|—|to)\s*(?:(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?"
    r"(?:19|20)\d{2}|present|current))?", re.I,
)
_DEGREE = re.compile(
    r"\b(b\.?\s?tech|b\.?\s?e\.?|b\.?\s?sc|bca|bachelor|m\.?\s?tech|m\.?\s?sc|mca|master|mba|ph\.?d|"
    r"diploma|higher secondary|hsc|ssc|12th|10th)\b", re.I,
)
_CITIES = (
    "Ahmedabad", "Gandhinagar", "Surat", "Vadodara", "Rajkot", "Mumbai", "Pune", "Bengaluru",
    "Bangalore", "Hyderabad", "Chennai", "Delhi", "Noida", "Gurugram", "Gurgaon", "Kolkata",
    "Jaipur", "Indore",
)


def _heading_of(line: str) -> str | None:
    cleaned = line.strip().strip(":").strip().lower()
    if not cleaned or len(cleaned) > 45:
        return None
    for section, pattern in _HEADINGS.items():
        if re.fullmatch(pattern, cleaned):
            return section
    return None


def split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in text.splitlines():
        # "Skills: Python, SQL" is a heading and content on one line.
        head, separator, rest = line.partition(":")
        section = _heading_of(line)
        if section is None and separator and rest.strip() and _heading_of(head) and current == "header":
            section, line = _heading_of(head), rest
            sections.setdefault(section, []).append(line.strip())
            current = section
            continue
        if section:
            current = section
            sections.setdefault(current, [])
        elif line.strip():
            sections.setdefault(current, []).append(line.rstrip())
    return sections


def _clean_bullet(line: str) -> str:
    return squash(_BULLET.sub("", line))


def _blocks(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Group a section into (title line, bullet lines)."""
    blocks: list[tuple[str, list[str]]] = []
    for line in lines:
        if _BULLET.match(line):
            if not blocks:
                blocks.append(("", []))
            blocks[-1][1].append(_clean_bullet(line))
        elif blocks and blocks[-1][1] and line[:1].islower():
            blocks[-1][1][-1] += " " + squash(line)  # wrapped bullet
        else:
            blocks.append((squash(line), []))
    return blocks


def _parse_projects(lines: list[str]) -> list[Project]:
    projects = []
    for title, bullets in _blocks(lines):
        stack = re.match(r"(?i)^(technologies|tech stack|tools)\b", title)
        if stack and projects:
            projects[-1].technologies = extract_skills(title)
            continue
        link = _LINK.search(title)
        name = re.split(r"\s*[|(–—]\s*|\s+-\s+|:\s", _LINK.sub("", title))[0]
        if not name and not bullets:
            continue
        projects.append(Project(
            name=name or "Project", bullets=bullets, link=link.group(0) if link else "",
            technologies=extract_skills(" ".join([title, *bullets])),
        ))
    return projects


def _parse_experience(lines: list[str]) -> list[Experience]:
    entries: list[Experience] = []
    for title, bullets in _blocks(lines):
        dates = _YEAR_RANGE.search(title)
        rest = squash(_YEAR_RANGE.sub("", title)).strip(" |,-–—()")
        # A line holding only dates or a company name belongs to the entry above it.
        if entries and not entries[-1].bullets and not bullets:
            previous = entries[-1]
            previous.duration = previous.duration or (dates.group(0) if dates else "")
            previous.company = previous.company or rest
            continue
        parts = [p for p in re.split(r"\s*(?:\||,| at | – | — | - )\s*", rest) if p]
        entries.append(Experience(
            title=parts[0] if parts else "", company=parts[1] if len(parts) > 1 else "",
            duration=dates.group(0) if dates else "", bullets=bullets,
        ))
    return entries


def _parse_education(lines: list[str]) -> list[Education]:
    entries: list[Education] = []
    for line in (_clean_bullet(l) for l in lines):
        year = _YEAR_RANGE.search(line)
        rest = squash(_YEAR_RANGE.sub("", line)).strip(" |,-–—()")
        if _DEGREE.search(line):
            parts = [p for p in re.split(r"\s*(?:\||,| – | — | - | from )\s*", rest) if p]
            entries.append(Education(
                degree=parts[0] if parts else rest,
                institution=parts[1] if len(parts) > 1 else "",
                year=year.group(0) if year else "",
                details=", ".join(parts[2:]),
            ))
        elif entries:
            last = entries[-1]
            if year and not last.year:
                last.year = year.group(0)
            if not rest:
                continue
            if not last.institution:
                last.institution = rest
            else:
                last.details = squash(f"{last.details} {rest}")
    return entries


# A profile link is not a skill, and wanting to learn something is not knowing it.
_ASPIRATION = re.compile(r"(?i)\b(interested in|aspir\w+|want(s|ing)? to|looking to|seeking|keen to|eager to|currently learning)\b[^.\n]*")


def _parse_skills(section: list[str], full_text: str) -> list[str]:
    evidence = _ASPIRATION.sub(" ", _LINK.sub(" ", _EMAIL.sub(" ", full_text)))
    skills = extract_skills(evidence)
    # Also keep skills the vocabulary does not know, if listed in the skills section.
    for line in section:
        line = _clean_bullet(line)
        line = line.partition(":")[2] or line
        for item in re.split(r"[,|;•·]|\s/\s", line):
            item = item.strip(" .")
            if 1 < len(item) <= 30 and len(item.split()) <= 3 and not extract_skills(item):
                skills.append(item)
    return list(normalise(skills).values())


def parse_rules(text: str) -> ResumeProfile:
    sections = split_sections(text)
    header = sections.get("header", [])
    profile = ResumeProfile()
    email = _EMAIL.search(text)
    profile.email = email.group(0) if email else ""
    for match in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 10 <= len(digits) <= 13 and not _YEAR_RANGE.fullmatch(match.group(0).strip()):
            profile.phone = match.group(0).strip()
            break
    profile.links = list(dict.fromkeys(m.group(0).rstrip(".") for m in _LINK.finditer(text)))
    for line in header[:6]:
        candidate = squash(line.split("|")[0])
        words = candidate.split()
        if 1 <= len(words) <= 5 and re.fullmatch(r"[A-Za-z .'-]+", candidate) and \
                candidate.lower() not in {"resume", "curriculum vitae", "cv"}:
            profile.name = candidate.title() if candidate.isupper() else candidate
            break
    head_text = "\n".join(header)
    labelled = re.search(r"(?im)(?:location|address)\s*:\s*([^|\n]+)", head_text)
    city = next((c for c in _CITIES if re.search(rf"\b{c}\b", head_text, re.I)), "")
    if labelled:
        profile.location = squash(labelled.group(1))
    elif city:
        profile.location = f"{city}, Gujarat, India" if city in _CITIES[:5] else f"{city}, India"
    profile.summary = squash(" ".join(sections.get("summary", [])))
    profile.skills = _parse_skills(sections.get("skills", []), text)
    profile.education = _parse_education(sections.get("education", []))
    profile.projects = _parse_projects(sections.get("projects", []))
    profile.experience = _parse_experience(sections.get("experience", []))
    profile.certifications = [
        c for c in (_clean_bullet(l) for l in sections.get("certifications", [])) if c
    ]
    return profile


# --- LLM parsing with grounding --------------------------------------------
def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _grounded(value, source: str):
    """Recursively drop strings that are not present in the resume text."""
    if isinstance(value, str):
        return value if _alnum(value) in source else ""
    if isinstance(value, list):
        return [item for item in (_grounded(v, source) for v in value) if item]
    if isinstance(value, dict):
        cleaned = {k: _grounded(v, source) for k, v in value.items()}
        return cleaned if any(cleaned.values()) else {}
    return ""


def parse_resume(text: str) -> tuple[ResumeProfile, str]:
    """Return (profile, parser used)."""
    profile = parse_rules(text)
    if not llm.is_available():
        return profile, "rules"
    # E-mail and phone are found by regex, so they are never sent to the LLM.
    redacted = _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))
    data = llm.ask_json(prompts.RESUME_PARSE, redacted[:20000])
    if not data:
        return profile, "rules"
    source = _alnum(text)
    merged = profile.model_dump()
    for field in ("name", "location", "summary", "education", "projects", "experience", "certifications"):
        value = _grounded(data.get(field), source)
        if value:
            candidate = {**merged, field: value}
            try:
                merged = ResumeProfile(**candidate).model_dump()
            except ValueError:
                continue  # wrong shape: keep the rule-based value
    extra = [s for s in data.get("skills", []) if isinstance(s, str) and _alnum(canonical(s)) and _alnum(s) in source]
    merged["skills"] = list(normalise(merged["skills"] + extra).values())
    return ResumeProfile(**merged), "llm"


def resume_text(profile: ResumeProfile) -> str:
    """Flatten a profile for similarity comparison. Contains no contact details."""
    parts = [profile.summary, "Skills: " + ", ".join(profile.skills)]
    for project in profile.projects:
        parts.append(f"Project {project.name}. {' '.join(project.technologies)}. {' '.join(project.bullets)}")
    for job in profile.experience:
        parts.append(f"{job.title}. {' '.join(job.bullets)}")
    parts += [f"{e.degree} {e.details}" for e in profile.education] + profile.certifications
    return "\n".join(p for p in parts if p.strip())
