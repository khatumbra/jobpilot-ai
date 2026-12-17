"""Adapters are tested against recorded-shape responses, never the live internet.
The records below are fictional and exist only inside these tests."""
import json

import httpx
import pytest

from app.agents import job_search_agent
from app.backend.schemas import JobPosting, Preferences, SearchQuery
from app.database import repositories as repo
from app.services.job_sources import url_import
from app.services.job_sources.base import SourceError, title_matches
from app.services.job_sources.registry import SOURCES, search_links
from app.utils.config import get_config

QUERY = SearchQuery(roles=["Python Developer", "AI Engineer Intern"], location="Ahmedabad, Gujarat, India",
                    max_experience_years=0)
TITLE, PLACE, LINK = "Python Developer", "Ahmedabad, India", "https://jobs.example.com/1"
PAYLOADS = {
    "greenhouse": {"jobs": [{"id": 1, "title": TITLE, "absolute_url": LINK, "location": {"name": PLACE},
                             "content": "&lt;p&gt;Build APIs&lt;/p&gt;"}]},
    "lever": [{"id": "a", "text": TITLE, "hostedUrl": LINK, "categories": {"location": PLACE},
               "descriptionPlain": "Build APIs", "lists": [], "createdAt": 1760000000000}],
    "ashby": {"jobs": [{"id": "a", "title": TITLE, "jobUrl": LINK, "location": PLACE,
                        "descriptionPlain": "Build APIs"}]},
    "remotive": {"jobs": [{"id": 1, "title": TITLE, "url": LINK, "company_name": "Fictional",
                           "candidate_required_location": "Worldwide", "description": "<p>Build APIs</p>"}]},
    "arbeitnow": {"data": [{"slug": "a", "title": TITLE, "url": LINK, "company_name": "Fictional",
                            "location": "Berlin", "remote": True, "description": "Build APIs"}]},
    "adzuna": {"results": [{"id": "1", "title": TITLE, "redirect_url": LINK,
                            "company": {"display_name": "Fictional"}, "location": {"display_name": PLACE},
                            "description": "Build APIs"}]},
}
PREFS = Preferences(greenhouse_boards=["fictional"], lever_companies=["fictional"], ashby_boards=["fictional"])


def client_for(payload, status=200):
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload)))


@pytest.mark.parametrize("name", list(PAYLOADS))
def test_adapter(name, monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    get_config.cache_clear()
    source = SOURCES[name](PREFS, client_for(PAYLOADS[name]))
    assert source.is_configured()
    job = source.search(QUERY)[0]
    assert (job.title, job.apply_url, job.source) == (TITLE, LINK, name)
    assert "Build APIs" in job.description and "<" not in job.description
    assert not job.is_mock


def test_unconfigured_sources_say_so():
    for name in ("greenhouse", "lever", "ashby", "adzuna"):
        assert not SOURCES[name](Preferences()).is_configured()


def test_filters_remove_irrelevant_and_senior_jobs():
    assert title_matches("Machine Learning Intern", ["Machine Learning Engineer"])
    assert not title_matches("Sales Engineer", ["Machine Learning Engineer", "AI Engineer"])
    assert not title_matches("Strategic Account Executive - AI", ["AI Engineer"])
    assert title_matches("AI Marketing Analyst", ["AI Marketing Analyst"])
    records = [{"id": i, "title": t, "absolute_url": f"{LINK}{i}", "location": {"name": l}, "content": c}
               for i, (t, l, c) in enumerate([
                   ("Senior Python Developer", PLACE, ""), ("Python Developer", "London, UK", ""),
                   ("Python Developer", PLACE, "5+ years of experience"), ("Accountant", PLACE, ""),
               ])]
    assert SOURCES["greenhouse"](PREFS, client_for({"jobs": records})).search(QUERY) == []


def test_one_broken_source_does_not_stop_the_search(session):
    repo.save_preferences(session, PREFS)

    def handler(request):
        if "greenhouse" in request.url.host:
            return httpx.Response(500)
        return httpx.Response(200, json=PAYLOADS["lever"])

    result = job_search_agent.search(
        session, QUERY.model_copy(update={"sources": ["greenhouse", "lever", "adzuna"]}),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert result["new"] == 1 and "HTTP 500" in result["errors"][0] and "Adzuna" in result["skipped"][0]


def test_deduplication(session):
    first = JobPosting(title="Python Developer", company="Fictional", location="Pune",
                       apply_url="https://jobs.example.com/9?utm_source=a")
    same_url = first.model_copy(update={"title": "Python Dev", "apply_url": "https://JOBS.example.com/9/"})
    same_job = first.model_copy(update={"company": " fictional ", "apply_url": "https://other.example.com/x"})
    job, created = repo.add_job(session, first)
    assert created
    for duplicate in (same_url, same_job):
        assert repo.add_job(session, duplicate) == (job, False)


def test_daily_limit_and_mock_labels(session):
    records = [{"id": i, "text": "Python Developer", "hostedUrl": f"{LINK}{i}",
                "categories": {"location": f"Ahmedabad office {i}"}} for i in range(3)]
    repo.save_preferences(session, PREFS.model_copy(update={"daily_job_limit": 1}))
    result = job_search_agent.search(session, QUERY.model_copy(update={"sources": ["lever"]}), client_for(records))
    assert (result["new"], result["over_limit"]) == (1, 2)
    mock = SOURCES["mock"](Preferences()).search(SearchQuery(roles=["Junior Gen AI Developer"]))
    assert mock and all(j.is_mock and j.apply_url == "" and "MOCK" in j.company for j in mock)


def test_only_web_links_are_accepted():
    with pytest.raises(ValueError):
        JobPosting(title="x", apply_url="javascript:alert(1)")
    assert all(u.startswith("https://") for u in search_links("AI Engineer", "India").values())


# --- URL import -------------------------------------------------------------
@pytest.fixture
def public_dns(monkeypatch):
    monkeypatch.setattr(url_import.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("93.184.216.34", 0))])


def web(page: str, robots: str = "User-agent: *\nAllow: /"):
    def handler(request):
        return httpx.Response(200, text=robots if request.url.path == "/robots.txt" else page)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_import_reads_structured_job_data(public_dns):
    data = {"@type": "JobPosting", "title": "AI Intern", "description": "<p>Python</p>",
            "hiringOrganization": {"name": "Fictional"},
            "jobLocation": {"address": {"addressLocality": "Surat", "addressCountry": "IN"}}}
    page = f'<script type="application/ld+json">{json.dumps(data)}</script>'
    job = url_import.import_from_url("https://careers.example.com/1", web(page))
    assert (job.title, job.company, job.location, job.description) == ("AI Intern", "Fictional", "Surat, IN", "Python")


def test_import_respects_robots_and_manual_only_sites(public_dns):
    with pytest.raises(SourceError, match="robots"):
        url_import.import_from_url("https://careers.example.com/1", web("x", "User-agent: *\nDisallow: /"))
    with pytest.raises(SourceError, match="paste"):
        url_import.import_from_url("https://www.linkedin.com/jobs/view/1", web("x"))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/admin", "http://localhost:8000", "http://169.254.169.254/latest", "http://10.0.0.5",
    "file:///etc/passwd", "ftp://example.com", "http://user:pw@example.com",
])
def test_import_blocks_internal_addresses(url):
    with pytest.raises(SourceError):
        url_import.check_public_url(url)


@pytest.mark.parametrize("first,second", [
    ("https://jobs.example.com/#/job/111", "https://jobs.example.com/#/job/222"),
    ("https://jobs.example.com/apply?referenceId=5", "https://jobs.example.com/apply?referenceId=6"),
    ("https://jobs.example.com/apply?sourceId=5", "https://jobs.example.com/apply?sourceId=6"),
])
def test_different_jobs_are_not_merged_by_url(session, first, second):
    one = JobPosting(title="AI Engineer", company="Fictional", location="Pune", apply_url=first)
    two = one.model_copy(update={"location": "Remote", "apply_url": second})
    assert repo.add_job(session, one)[1] and repo.add_job(session, two)[1]


def test_tracking_parameters_are_still_removed():
    from app.utils.helpers import normalize_url

    assert normalize_url("https://x.com/j/1?utm_medium=a&ref=b&gh_src=c&id=7#apply") == "https://x.com/j/1?id=7"


# --- URL import: connection guard (real sockets on a local test server) ---------
@pytest.fixture
def local_site():
    """A tiny HTTP server on 127.0.0.1: one normal page, one 4 MB page, and robots.txt."""
    import http.server
    import threading

    big = b"x" * (url_import.MAX_BYTES + 1024 * 1024)
    hits, sent = [], []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/endless":  # 100 MB with no Content-Length: only a streaming cap stops early
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Connection", "close")
                self.end_headers()
                total, chunk = 0, b"x" * 65536
                try:
                    while total < 100 * 1024 * 1024:
                        self.wfile.write(chunk)
                        total += len(chunk)
                except OSError:
                    pass  # the client hung up
                sent.append(total)
                return
            body = (b"User-agent: *\nAllow: /" if self.path == "/robots.txt" else big if self.path == "/big"
                    else b"<html><head><title>T</title></head><body><main><h1>Local AI Intern</h1>"
                         + b"<p>" + b"Python and LLM work. " * 20 + b"</p></main></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://local-test.example:{server.server_address[1]}"
    yield type("Site", (str,), {"hits": hits, "sent": sent})(url)
    server.shutdown()


def test_guarded_client_refuses_private_addresses_at_connect_time(local_site):
    # The real resolver: local-test.example does not exist, 127.0.0.1 is private.
    with url_import.guarded_client() as client, pytest.raises(SourceError):
        client.get(local_site.replace("local-test.example", "127.0.0.1") + "/")


def test_dns_rebinding_is_blocked(local_site, monkeypatch):
    """Public during the check, loopback when connecting: the connection must be refused."""
    import socket

    calls = []

    def resolver(host, port, *rest):
        calls.append(host)
        address = "93.184.216.34" if len(calls) <= 2 else "127.0.0.1"  # the two up-front checks see public
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, int(port)))]

    # Patched for the whole process, so an unguarded client would reach the local server.
    monkeypatch.setattr(url_import.socket, "getaddrinfo", resolver)
    with pytest.raises(SourceError):
        url_import.import_from_url(local_site + "/job")
    assert local_site.hits == []  # nothing ever reached the private address


@pytest.fixture
def trust_local(monkeypatch):
    """Treat the local test server as public, so the full guarded path can be exercised."""
    monkeypatch.setattr(url_import, "check_public_url", lambda url: "local-test.example")
    monkeypatch.setattr(url_import, "_public_addresses", lambda host, port: ["127.0.0.1"])


def test_guarded_client_imports_through_the_checked_address(local_site, trust_local):
    job = url_import.import_from_url(local_site + "/job")
    assert job.title == "Local AI Intern" and "LLM" in job.description


def test_oversized_page_is_stopped_while_downloading(local_site, trust_local):
    with pytest.raises(SourceError, match="too large"):
        url_import.import_from_url(local_site + "/big")
    with pytest.raises(SourceError, match="too large"):
        url_import.import_from_url(local_site + "/endless")
    import time

    for _ in range(50):  # wait for the server thread to notice the hang-up
        if local_site.sent:
            break
        time.sleep(0.1)
    assert local_site.sent and local_site.sent[0] < 30 * 1024 * 1024  # stopped near 3 MB, not 100 MB


# --- BUG-13: roles made only of general words ----------------------------------
@pytest.mark.parametrize("role, title, expected", [
    ("Engineer", "Senior Backend Engineer", True),
    ("Developer", "Python Developer", True),
    ("Senior Developer", "Senior Java Developer", True),
    ("Senior Developer", "Junior Java Developer", False),
    ("Engineer", "Python Developer", False),
    ("Engineer", "Sales Engineer", False),  # non-technical filter still applies
    ("Python Developer", "Java Developer", False),  # distinctive roles unchanged
])
def test_general_roles_match_titles_with_those_words(role, title, expected):
    assert title_matches(title, [role]) is expected
