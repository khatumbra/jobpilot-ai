"""Adapters for official, public job APIs.

* Greenhouse, Lever, Ashby: the public job-board APIs companies use for their own
  careers pages. You list the companies you care about in Settings.
* Remotive, Arbeitnow: public feeds of remote / European jobs. Their terms ask
  you to link back to the original listing (we always keep their URL) and not to
  poll aggressively.
* Adzuna: official search API with India coverage; needs a free API key.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from app.backend.schemas import JobPosting, SearchQuery
from app.services.job_sources.base import JobSource, SourceError, get_json
from app.utils.config import get_config
from app.utils.helpers import html_to_text, squash


def _mode(text: str, remote: bool = False) -> str:
    lowered = (text or "").lower()
    if "hybrid" in lowered:
        return "hybrid"
    if remote or "remote" in lowered:
        return "remote"
    if lowered in ("onsite", "on-site"):
        return "onsite"
    return "unknown"


def _date(value) -> str:
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10**11 else value
        return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()
    return str(value or "")[:10]


def _postings(records: list, build) -> list[JobPosting]:
    """Build postings, skipping any record that is malformed."""
    jobs = []
    for record in records:
        try:
            job = build(record)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if job.title:
            jobs.append(job)
    return jobs


class _CompanyBoardSource(JobSource):
    """Base for sources queried once per configured company."""

    preference_field = ""
    needs = "Add company board names in Settings"

    def companies(self) -> list[str]:
        return [c.strip() for c in getattr(self.preferences, self.preference_field) if c.strip()]

    def is_configured(self) -> bool:
        return bool(self.companies())

    def fetch(self, client: httpx.Client, query: SearchQuery) -> list[JobPosting]:
        jobs: list[JobPosting] = []
        for company in self.companies():
            if not company.replace("-", "").replace("_", "").replace(".", "").isalnum():
                self.errors.append(f"{self.label}: '{company}' is not a valid board name")
                continue
            try:
                jobs.extend(self.fetch_company(client, company))
            except SourceError as error:
                self.errors.append(f"{self.label} board '{company}': {error}")
        return jobs

    def fetch_company(self, client: httpx.Client, company: str) -> list[JobPosting]:
        raise NotImplementedError


class GreenhouseSource(_CompanyBoardSource):
    name, label, preference_field = "greenhouse", "Greenhouse", "greenhouse_boards"

    def fetch_company(self, client, company):
        data = get_json(client, f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs", {"content": "true"})
        return _postings(data.get("jobs", []), lambda j: JobPosting(
            external_id=str(j["id"]), title=squash(j["title"]),
            company=j.get("company_name") or company.replace("-", " ").title(),
            location=(j.get("location") or {}).get("name", ""),
            work_mode=_mode((j.get("location") or {}).get("name", "")),
            description=html_to_text(j.get("content", "")),
            posted_at=_date(j.get("first_published") or j.get("updated_at")),
            source=self.name, apply_url=j["absolute_url"],
        ))


class LeverSource(_CompanyBoardSource):
    name, label, preference_field = "lever", "Lever", "lever_companies"

    def fetch_company(self, client, company):
        data = get_json(client, f"https://api.lever.co/v0/postings/{company}", {"mode": "json"})

        def build(j):
            sections = [j.get("descriptionPlain", "")]
            sections += [f"{l.get('text', '')}\n{html_to_text(l.get('content', ''))}" for l in j.get("lists", [])]
            sections.append(j.get("additionalPlain", ""))
            categories = j.get("categories") or {}
            location = categories.get("location", "")
            return JobPosting(
                external_id=str(j["id"]), title=squash(j["text"]), company=company.replace("-", " ").title(),
                location=location, work_mode=_mode(j.get("workplaceType") or location),
                description="\n\n".join(s for s in sections if s).strip(),
                posted_at=_date(j.get("createdAt")), source=self.name, apply_url=j["hostedUrl"],
            )

        return _postings(data if isinstance(data, list) else [], build)


class AshbySource(_CompanyBoardSource):
    name, label, preference_field = "ashby", "Ashby", "ashby_boards"

    def fetch_company(self, client, company):
        data = get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{company}")
        return _postings(data.get("jobs", []), lambda j: JobPosting(
            external_id=str(j["id"]), title=squash(j["title"]), company=company.replace("-", " ").title(),
            location=j.get("location", ""),
            work_mode=_mode(j.get("workplaceType") or "", bool(j.get("isRemote"))),
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", "")),
            posted_at=_date(j.get("publishedAt")), source=self.name,
            apply_url=j.get("jobUrl") or j.get("applyUrl", ""),
        ))


class RemotiveSource(JobSource):
    name, label = "remotive", "Remotive (remote jobs)"

    def fetch(self, client, query):
        if not query.include_remote:
            return []
        data = get_json(client, "https://remotive.com/api/remote-jobs", {"category": "software-dev"})
        records = data.get("jobs", [])
        try:  # AI/ML roles are often listed under the data category.
            records += get_json(client, "https://remotive.com/api/remote-jobs", {"category": "data"}).get("jobs", [])
        except SourceError as error:
            self.errors.append(f"{self.label}: {error}")
        return _postings(records, lambda j: JobPosting(
            external_id=str(j["id"]), title=squash(j["title"]), company=j.get("company_name", ""),
            location=f"Remote - {j.get('candidate_required_location') or 'Worldwide'}", work_mode="remote",
            description=html_to_text(j.get("description", "")), salary=j.get("salary") or "",
            posted_at=_date(j.get("publication_date")), source=self.name, apply_url=j["url"],
        ))


class ArbeitnowSource(JobSource):
    name, label = "arbeitnow", "Arbeitnow (mostly Europe)"

    def fetch(self, client, query):
        data = get_json(client, "https://www.arbeitnow.com/api/job-board-api")
        return _postings(data.get("data", []), lambda j: JobPosting(
            external_id=str(j["slug"]), title=squash(j["title"]), company=j.get("company_name", ""),
            location=j.get("location", ""), work_mode="remote" if j.get("remote") else "unknown",
            description=html_to_text(j.get("description", "")), posted_at=_date(j.get("created_at")),
            source=self.name, apply_url=j["url"],
        ))


class AdzunaSource(JobSource):
    name, label, needs = "adzuna", "Adzuna (India and more)", "ADZUNA_APP_ID and ADZUNA_APP_KEY"

    def is_configured(self) -> bool:
        config = get_config()
        return bool(config.adzuna_app_id and config.adzuna_app_key)

    def fetch(self, client, query):
        config = get_config()
        city = query.location.split(",")[0].strip()
        jobs: list[JobPosting] = []
        for role in query.roles[:5]:  # respect the free tier rate limit
            params = {
                "app_id": config.adzuna_app_id, "app_key": config.adzuna_app_key,
                "what": role, "results_per_page": 20, "content-type": "application/json",
            }
            if city and city.lower() != "india":
                params["where"] = city
            data = get_json(client, f"https://api.adzuna.com/v1/api/jobs/{config.adzuna_country}/search/1", params)

            def build(j):
                low, high = j.get("salary_min"), j.get("salary_max")
                return JobPosting(
                    external_id=str(j["id"]), title=squash(html_to_text(j["title"])),
                    company=(j.get("company") or {}).get("display_name", ""),
                    location=(j.get("location") or {}).get("display_name", ""),
                    # Adzuna returns a shortened description.
                    description=html_to_text(j.get("description", "")),
                    salary=f"{low:,.0f} - {high:,.0f}" if low and high else "",
                    posted_at=_date(j.get("created")), source=self.name, apply_url=j["redirect_url"],
                )

            jobs.extend(_postings(data.get("results", []), build))
        return jobs
