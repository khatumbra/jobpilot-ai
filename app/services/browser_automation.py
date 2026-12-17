"""Playwright form assistance.

What it does: fills recognised text fields and file inputs with approved data.
What it never does: tick checkboxes or radio buttons (consent, legal
declarations), type passwords, log in, or work around a CAPTCHA.

Submission happens only when all of these hold: the caller asked for it (after
approval), the final page's domain is on the user's allow list, there is no
CAPTCHA or password field, no required field is left empty, and there is exactly
one submit button. Otherwise the browser stays open for you to finish.

It runs as a separate process (`python -m app.services.browser_automation`) so
the window can stay open after the API request has returned. The data arrives on
stdin, so no file containing personal information is written for it.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from urllib.parse import urlsplit

_FIELDS = [
    ("first_name", r"first[\s_-]*name|given[\s_-]*name|\bfname\b"),
    ("last_name", r"last[\s_-]*name|surname|family[\s_-]*name|\blname\b"),
    ("full_name", r"full[\s_-]*name|your name|^name\b|applicant name|candidate name"),
    ("email", r"e-?mail"),
    ("phone", r"phone|mobile|contact number|\btel\b"),
    ("linkedin", r"linked[\s_-]*in"),
    ("github", r"git[\s_-]*hub"),
    ("portfolio", r"portfolio|website|personal site"),
    ("location", r"current (location|city)|^location|^city\b"),
]
SUCCESS = re.compile(r"thank(s| you) for (applying|your application)|application (has been |was )?(received|submitted|sent)", re.I)


def classify_field(labels: list[str]) -> str | None:
    for text in (l.strip().lower().rstrip(" *:") for l in labels if l):
        for key, pattern in _FIELDS:
            if re.search(pattern, text):
                return key
    return None


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def best_answer(label: str, answers: list[dict]) -> str | None:
    """Match a form label to a reviewed answer; require a close match."""
    wanted = _words(label)
    for item in answers:
        words = _words(item["question"])
        if item.get("answer") and wanted and len(wanted & words) / len(wanted | words) >= 0.6:
            return item["answer"]
    return None


def domain_allowed(url: str, domains: list[str]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in (x.strip().lower() for x in domains) if d)


_DESCRIBE = """el => ({
  tag: el.tagName.toLowerCase(), type: (el.getAttribute('type') || '').toLowerCase(),
  label: el.labels && el.labels[0] ? el.labels[0].innerText : '',
  aria: el.getAttribute('aria-label') || '', placeholder: el.getAttribute('placeholder') || '',
  name: el.getAttribute('name') || '', id: el.id || ''
})"""


def fill_page(page, payload: dict) -> dict:
    """Fill the open page. Returns a report; never raises for a single bad field."""
    applicant, answers = payload["applicant"], payload.get("answers", [])
    report = {"filled": [], "skipped": [], "submitted": False, "blockers": [], "message": ""}

    if page.locator("input[type=password]").count():
        report["blockers"].append("The page asks you to log in.")
        report["message"] = "Log in and apply yourself; your materials are ready."
        return report
    if page.locator("iframe[src*='captcha'], iframe[src*='challenges.cloudflare'], .g-recaptcha, .h-captcha, .cf-turnstile").count():
        report["blockers"].append("The page has a CAPTCHA, which only you may complete.")

    for element in page.locator("input, textarea, select").all():
        info = element.evaluate(_DESCRIBE)
        if info["type"] in ("hidden", "submit", "button", "checkbox", "radio", "password", "reset", "search", "image"):
            continue
        labels = [info["label"], info["aria"], info["placeholder"], info["name"], info["id"]]
        title = next((l.strip() for l in labels if l.strip()), "unnamed field")
        joined = " ".join(labels).lower()
        try:
            if info["type"] == "file":
                if "cover" in joined and payload.get("cover_path"):
                    element.set_input_files(payload["cover_path"])
                elif re.search(r"resume|\bcv\b", joined) and payload.get("resume_path"):
                    element.set_input_files(payload["resume_path"])
                else:
                    report["skipped"].append(title)
                    continue
                report["filled"].append(title)
                continue
            if not element.is_visible() or not element.is_editable():
                continue
            if info["tag"] == "textarea" and "cover" in joined:
                value = payload.get("cover_text")
            else:
                key = classify_field(labels)
                value = applicant.get(key) if key else best_answer(info["label"] or info["aria"] or info["placeholder"], answers)
            if not value:
                report["skipped"].append(title)
                continue
            if info["tag"] == "select":
                element.select_option(label=value, timeout=2000)
            else:
                element.fill(value, timeout=5000)
            report["filled"].append(title)
        except Exception:  # noqa: BLE001 - one odd widget must not stop the rest
            report["skipped"].append(title)

    if not payload.get("submit"):
        report["message"] = "Fields filled. Review the page and press Submit yourself."
        return report

    if not domain_allowed(page.url, payload.get("allowed_domains", [])):
        report["blockers"].append("This website is not on your auto-submit list.")
    unfilled = page.evaluate(
        """() => [...document.querySelectorAll('input,textarea,select')]
               .filter(el => el.willValidate && !el.checkValidity()).length"""
    )
    if unfilled:
        report["blockers"].append(f"{unfilled} required field(s) still need you.")
    buttons = page.locator("button[type=submit], input[type=submit]")
    if buttons.count() != 1:
        report["blockers"].append("Could not identify a single submit button.")
    if report["blockers"]:
        report["message"] = "Not submitted. Finish the application in the browser."
        return report
    buttons.first.click()
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1000)
    report["submitted"] = bool(SUCCESS.search(page.inner_text("body")))
    report["message"] = (
        "The site confirmed your application." if report["submitted"]
        else "Submit was clicked but no confirmation was found. Check the page before marking it as applied."
    )
    return report


def run_session(payload: dict, timeout: int = 120) -> dict:
    """Start the browser process and wait for its fill report."""
    process = subprocess.Popen(
        [sys.executable, "-m", "app.services.browser_automation"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
    )
    process.stdin.write(json.dumps(payload))
    process.stdin.close()
    result: list[str] = []
    reader = threading.Thread(target=lambda: result.append(process.stdout.readline()), daemon=True)
    reader.start()
    reader.join(timeout)
    if not result or not result[0].strip():
        process.kill()
        return {"error": "The browser did not respond. Use manual mode."}
    return json.loads(result[0])


def main() -> None:
    payload = json.loads(sys.stdin.read())
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            headless = bool(payload.get("headless"))
            browser = playwright.chromium.launch(headless=headless)
            page = browser.new_page()
            page.goto(payload["url"], wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1500)
            report = fill_page(page, payload)
            print(json.dumps(report), flush=True)
            if not headless:
                page.wait_for_event("close", timeout=0)  # until you close the window
            browser.close()
    except Exception as error:  # noqa: BLE001
        print(json.dumps({"error": f"Browser automation failed ({type(error).__name__}). Use manual mode; "
                                   "check that 'playwright install chromium' has been run."}), flush=True)


if __name__ == "__main__":
    main()
