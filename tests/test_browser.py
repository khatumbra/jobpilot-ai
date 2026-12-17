"""Real Chromium against a fake local form. Nothing is sent to any real website:
every request is intercepted. Skipped if Chromium is not installed."""
import pytest

from app.services import browser_automation as ba

URL = "https://jobs.example.test/apply"
FORM = """<html><body><form action="/done" method="get">
<label>First Name <input name="fn" required></label>
<label>Last Name <input name="ln"></label>
<label>Email <input type="email" name="em" required></label>
<label>Company name <input name="current_company"></label>
<label>Resume <input type="file" name="resume"></label>
<label>Cover Letter <textarea name="cl"></textarea></label>
<label>Why are you interested in this role? <textarea name="why"></textarea></label>
<label><input type="checkbox" name="agree"> I agree to the terms</label>
EXTRA
<button type="submit">Submit application</button></form></body></html>"""


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch()
        except Exception:
            pytest.skip("Chromium not installed: run 'playwright install chromium'")
        yield instance
        instance.close()


@pytest.fixture
def open_form(browser):
    pages = []

    def make(extra=""):
        page = browser.new_page()
        pages.append(page)
        page.route("**/*", lambda route: route.fulfill(
            content_type="text/html",
            body="<h1>Thank you for applying</h1>" if "/done" in route.request.url else FORM.replace("EXTRA", extra),
        ))
        page.goto(URL)
        return page

    yield make
    for page in pages:
        page.close()


@pytest.fixture
def payload(tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    return {
        "applicant": {"first_name": "Asha", "last_name": "Testwala", "email": "asha.test@example.com",
                      "full_name": "Asha Testwala"},
        "answers": [{"question": "Why are you interested in this role?", "answer": "I like it."}],
        "resume_path": str(resume), "cover_text": "Dear team", "submit": False,
        "allowed_domains": ["example.test"],
    }


def test_fills_known_fields_and_leaves_consent_alone(open_form, payload):
    page = open_form()
    report = ba.fill_page(page, payload)
    assert page.input_value("[name=fn]") == "Asha" and page.input_value("[name=ln]") == "Testwala"
    assert page.input_value("[name=cl]") == "Dear team" and page.input_value("[name=why]") == "I like it."
    assert page.input_value("[name=current_company]") == ""
    assert page.eval_on_selector("[name=resume]", "e => e.files[0].name") == "resume.pdf"
    assert not page.is_checked("[name=agree]") and not report["submitted"]


def test_submits_only_when_allowed(open_form, payload):
    report = ba.fill_page(open_form(), {**payload, "submit": True})
    assert report["submitted"], report


@pytest.mark.parametrize("extra,domains,reason", [
    ("", ["other.com"], "auto-submit list"),
    ('<div class="g-recaptcha"></div>', ["example.test"], "CAPTCHA"),
    ('<label>Salary <input required></label>', ["example.test"], "required field"),
    ('<label><input type="checkbox" required> Declaration</label>', ["example.test"], "required field"),
])
def test_blockers_prevent_submission(open_form, payload, extra, domains, reason):
    page = open_form(extra)
    report = ba.fill_page(page, {**payload, "submit": True, "allowed_domains": domains})
    assert not report["submitted"] and page.url == URL
    assert any(reason in b for b in report["blockers"]), report


def test_login_page_is_left_to_the_user(open_form, payload):
    page = open_form('<input type="password">')
    report = ba.fill_page(page, {**payload, "submit": True})
    assert report["filled"] == [] and page.url == URL


def test_domain_matching():
    assert ba.domain_allowed("https://boards.example.test/x", ["example.test"])
    assert not ba.domain_allowed("https://badexample.test/x", ["example.test"])


def test_subprocess_session(tmp_path, payload, browser):
    """The real helper process launches, reports back and exits (no network needed)."""
    page = tmp_path / "form.html"
    page.write_text(FORM.replace("EXTRA", ""), encoding="utf-8")
    report = ba.run_session({**payload, "url": page.as_uri(), "headless": True})
    assert "First Name" in " ".join(report.get("filled", [])), report
