"""Import one job from a URL the user provides.

Safety rules:
* Only public http(s) addresses. Without this check the server could be tricked
  into reading internal network addresses (SSRF). Redirects are re-checked.
* robots.txt is respected.
* Sites that forbid automated access or require a login are never fetched; the
  user is asked to paste the description instead.
* No CAPTCHA or anti-bot circumvention of any kind.
"""
from __future__ import annotations

import ipaddress
import json
import socket
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from bs4 import BeautifulSoup

from app.backend.schemas import JobPosting
from app.services.job_sources.base import USER_AGENT, SourceError
from app.utils.helpers import html_to_text, squash

MANUAL_ONLY_DOMAINS = ("linkedin.com", "naukri.com", "indeed.com", "glassdoor.com", "glassdoor.co.in", "wellfound.com")
MAX_BYTES = 3 * 1024 * 1024
PASTE_HINT = "Open the page yourself and use 'Add job manually' to paste the description."


def check_public_url(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SourceError("Enter a full http:// or https:// address.")
    if parts.username or parts.password:
        raise SourceError("Addresses containing a username or password are not allowed.")
    _public_addresses(parts.hostname, parts.port or 443)
    return parts.hostname.lower()


def _public_addresses(host: str, port: int) -> list[str]:
    """Resolve `host`; refuse if *any* of its addresses is private, local or reserved."""
    try:
        infos = socket.getaddrinfo(host, port)
    except OSError as error:
        raise SourceError("That host name could not be resolved.") from error
    addresses = []
    for info in infos:
        try:
            address = ipaddress.ip_address(str(info[4][0]).split("%")[0])  # drop an IPv6 zone id
        except ValueError as error:
            raise SourceError("That host name could not be resolved.") from error
        if not address.is_global:
            raise SourceError("Private or local network addresses are not allowed.")
        addresses.append(str(address))
    if not addresses:
        raise SourceError("That host name could not be resolved.")
    return addresses


class _PublicOnlyBackend(httpcore.SyncBackend):
    """Checks the address when the connection is opened, then connects to exactly that address.

    Without this, a host name could resolve to a public address during the check and to
    a private one a moment later when the request is made (DNS rebinding). TLS still
    verifies the certificate against the original host name.
    """

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        address = _public_addresses(host, port)[0]
        return super().connect_tcp(address, port, timeout, local_address, socket_options)


def guarded_client() -> httpx.Client:
    """An HTTP client that can only open connections to public internet addresses."""
    transport = httpx.HTTPTransport()
    pool = getattr(transport, "_pool", None)
    if pool is None or not hasattr(pool, "_network_backend"):  # fail closed if httpx internals change
        raise SourceError("URL import is unavailable with this httpx version. " + PASTE_HINT)
    pool._network_backend = _PublicOnlyBackend()
    # trust_env=False: an environment proxy would bypass the address check.
    return httpx.Client(transport=transport, trust_env=False, timeout=30, headers={"User-Agent": USER_AGENT})


def _domain_in(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _get(client: httpx.Client, url: str) -> httpx.Response:
    for _ in range(4):
        host = check_public_url(url)
        if _domain_in(host, MANUAL_ONLY_DOMAINS):  # also after a redirect
            raise SourceError(f"{host} does not permit automated reading. {PASTE_HINT}")
        with client.stream("GET", url, follow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            # Read at most MAX_BYTES (after decompression), so a huge page never fills memory.
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise SourceError("The page is too large to import.")
            # The body is already decoded, so drop the headers that describe the wire format.
            headers = [(k, v) for k, v in response.headers.multi_items()
                       if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
            return httpx.Response(response.status_code, headers=headers, content=bytes(body), request=response.request)
    raise SourceError("Too many redirects.")


def robots_allows(client: httpx.Client, url: str) -> bool:
    parts = urlsplit(url)
    try:
        response = _get(client, f"{parts.scheme}://{parts.netloc}/robots.txt")
    except (httpx.HTTPError, SourceError):
        return False  # cannot tell, so do not fetch
    if 400 <= response.status_code < 500 and response.status_code != 429:
        return True  # no robots file
    if response.status_code != 200:
        return False
    parser = RobotFileParser()
    parser.parse(response.text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def _find_job_posting(node):
    if isinstance(node, list):
        return next((found for found in map(_find_job_posting, node) if found), None)
    if isinstance(node, dict):
        kind = node.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return node
        return _find_job_posting(node.get("@graph"))
    return None


def parse_job_page(html: str, url: str) -> JobPosting:
    """Prefer the schema.org JobPosting block; otherwise use visible page text."""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = _find_job_posting(json.loads(script.string or ""))
        except json.JSONDecodeError:
            continue
        if not data:
            continue
        organisation = data.get("hiringOrganization") or {}
        places = data.get("jobLocation") or []
        places = places if isinstance(places, list) else [places]
        names = []
        for place in places:
            address = (place or {}).get("address") or {}
            if isinstance(address, str):
                names.append(address)
                continue
            country = address.get("addressCountry")
            country = country.get("name", "") if isinstance(country, dict) else country
            names.append(", ".join(p for p in (address.get("addressLocality"), address.get("addressRegion"), country) if p))
        remote = data.get("jobLocationType") == "TELECOMMUTE"
        return JobPosting(
            title=squash(html_to_text(data.get("title", ""))) or "Untitled job",
            company=squash(organisation.get("name", "") if isinstance(organisation, dict) else str(organisation)) or "Unknown company",
            location="; ".join(n for n in names if n) or ("Remote" if remote else ""),
            work_mode="remote" if remote else "unknown",
            description=html_to_text(data.get("description", "")),
            posted_at=str(data.get("datePosted", ""))[:10],
            source="url", apply_url=url,
        )
    heading = soup.find("h1")
    title = squash(heading.get_text()) if heading else squash(soup.title.get_text() if soup.title else "")
    for tag in soup(["script", "style", "nav", "header", "footer", "form", "noscript"]):
        tag.decompose()
    body = soup.find("main") or soup.find("article") or soup.body or soup
    description = html_to_text(str(body))
    if not title or len(description) < 200:
        raise SourceError(f"No job description could be read from that page. {PASTE_HINT}")
    host = urlsplit(url).hostname or ""
    return JobPosting(title=title[:300], company=host.removeprefix("www."), description=description[:20000],
                      source="url", apply_url=url)


def import_from_url(url: str, client: httpx.Client | None = None) -> JobPosting:
    host = check_public_url(url)
    if _domain_in(host, MANUAL_ONLY_DOMAINS):
        raise SourceError(f"{host} does not permit automated reading. {PASTE_HINT}")
    owned = client is None
    client = client or guarded_client()
    try:
        if not robots_allows(client, url):
            raise SourceError(f"The site's robots.txt does not allow this page to be fetched. {PASTE_HINT}")
        response = _get(client, url)
        if response.status_code != 200:
            raise SourceError(f"The page answered HTTP {response.status_code}. {PASTE_HINT}")
        return parse_job_page(response.text, url)
    except httpx.HTTPError as error:
        raise SourceError(f"Could not fetch the page ({type(error).__name__}).") from error
    finally:
        if owned:
            client.close()
