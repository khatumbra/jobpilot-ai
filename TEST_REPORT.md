# JobPilot AI — QA Test Report (Run 3)

**Date:** 2026-12-16 **Role:** Senior QA Engineer (Claude Code)
**Build under test:** the project folder (not a git repo at the time), Python 3.12.10 in `.venv`, Windows 10.
**Previous report:** the Run 2 report (with its three fix updates, which claimed 162/162 and 94/100) has since been removed. Run 3 re-tested everything from scratch rather than relying on it.

**Rules followed**
- No source code was changed, and none of your files or data were deleted.
- Every functional, API and UI test ran against **separate isolated server instances**, each with its own empty temporary database and folders, the LLM turned off and no API keys.
- Your real `data/jobpilot.db` and `data/checkpoints.db` were opened **read-only**. Your `.env` was hashed before and after: it is unchanged.
- Your Gemini key and quota were **not** used.
- Every number below comes from a test that actually ran. Tests that did not run are listed in §7.

---

## 0. Fix update (after Run 3): all four bugs fixed and re-tested

At your request, BUG-11 to BUG-14 have been fixed. **Open bugs now: 0.** Revised score: **94 / 100** (§10). Sections 1–9 below are the original Run 3 results, from before the fixes.

| Bug | Fix | Files |
|---|---|---|
| **BUG-11** (Medium) resume paths | New uploads store **only the file name**. A new `resume_agent.resume_file()` always looks up the file **inside the current upload folder**, using only the name, so older records holding a full path also work. Nothing outside the upload folder can be read or deleted. A missing original file now gives **404** with a clear message instead of a 500. **Your real resume record now works with no database change:** it resolves to the file in `data/resumes/` (checked read-only). | `app/agents/resume_agent.py`, `app/backend/routes/resumes.py` |
| **BUG-12** (Low) MOCK job "Applied" | The tracker refuses Applied, Assessment, Interview, Rejected and Offer for a MOCK job, returning **409** with an explanation (new `MockJobError`). Saved, Shortlisted, Ready to Apply, Withdrawn and notes still work. Dashboard and daily-summary counts now exclude MOCK jobs, including old records; applications whose job was deleted still count. | `app/agents/tracking_agent.py`, `app/backend/main.py`, `app/services/reporting.py` |
| **BUG-13** (Low) generic roles | A role made only of general words ("Engineer", "Senior Developer") now keeps titles that contain **all** of those words. Specific roles behave exactly as before, and the non-technical filter still applies. | `app/services/job_sources/base.py` |
| **BUG-14** (Low) unbounded inputs | Limits: notes 10,000 characters; question 500; answer 5,000; at most 50 questions per application. Larger values get a 422, which the UI shows as a readable message. LLM-drafted answers are capped at 5,000 characters, so they can always be saved back from the page. | `app/backend/schemas/__init__.py`, `app/backend/routes/applications.py`, `app/agents/application_agent.py` |

**Regression tests:** 22 new tests across `tests/test_tracking_and_approval.py`, `tests/test_api.py` and `tests/test_job_sources.py`. The existing resume-deletion test now finds the file through `resume_file()`.
- **Checked in both directions:** in a copy of the project with the fixes undone, **15 of the new tests fail**, covering all four bugs.

**Re-test results (after the fixes):**

| Suite | Result |
|---|---|
| pytest | **184 / 184 passed** (162 existing + 22 new); `compileall` OK |
| Live API (isolated server) | **151 / 151 passed**, 0 HTTP 500s. TRK-14 and TRK-15 now pass. TRK-17 and ROB-03 were tightened to require 422 and pass. The 2 invalid Run 3 tests (JOB-16, DOC-05) were corrected and pass |
| Moved data folder (new-style data) | **2 / 2**: download 200, delete removes the file |
| Old absolute-path data, original folder gone (same situation as your real DB) | **2 / 2**: download 200, delete removes the file |
| Browser UI (Playwright, isolated launcher) | **37 / 37**. New UI-21: the Tracker page refuses "Applied" for a MOCK job and shows the reason. UI-14 and UI-15 now select their option explicitly and wait for buttons (test fixes, not app changes) |
| Live Greenhouse (GitLab board) | Role "Engineer" → **54 jobs** (was 0); "Senior Developer" → 1; "Python Developer" unchanged |
| CLI (`daily`, `purge`) | Pass |

**Real data:** `.env` hash unchanged, `data/jobpilot.db` unchanged (integrity `ok`), resume PDF untouched.

**Not re-run separately:** the token-mode server suite (C). Token handling did not change, and pytest's `test_api_token` passed.

---

## 1. Summary

| | |
|---|---|
| **Total test cases executed** | **377** |
| **Passed** | **368** |
| **Failed** | **9**: 6 are real failures (from 3 bugs); 3 were mistakes in my own tests, re-checked with corrected tests that pass (§3) |
| **Open bugs** | 0 Critical · 0 High · **1 Medium** · 3 Low · 4 informational |
| **Overall score** | **86 / 100** |

**Verdict:** the application runs, and its core workflows work from start to finish, both through the API and in the real browser UI: resume → search → match → documents → approval → tracker → agent workflow. Security controls held under every probe: Host and Origin checks, API token, SSRF guard, upload validation, CSV and XSS escaping, and the approval fingerprint.

**What lowers the score:**
- One **Medium** bug that **affects your real data today**: resume file paths are stored as absolute paths, and the project folder has moved (§4, BUG-11).
- A Run 2 fix (BUG-05) turned out to be incomplete (§4, BUG-12).

---

## 2. Project structure (inspected)

| Layer | Files | Notes |
|---|---|---|
| Frontend | `app/frontend/` (Streamlit, 9 pages, 3 components) | Talks to the API only, through `api_client.py` |
| Backend | `app/backend/main.py`, `routes/` (resumes, jobs, applications, system), `schemas/` | FastAPI, 41 endpoints under `/api` plus `/health` |
| Agents | `app/agents/` (8 agents) | resume, job_search, analyzer, matching, resume_generator, cover_letter, application, tracking |
| Workflow | `app/workflows/` | LangGraph with 4 human-in-the-loop interrupts, SQLite checkpoints |
| Services | `app/services/` | parser, JD analyser, matching engine, embeddings, LLM, documents, browser automation, 7 job sources |
| Database | `app/database/` | SQLAlchemy 2, SQLite, 7 tables, `create_all` (no migrations) |
| Tests | `tests/` (9 files, 162 tests) | pytest, isolated per test |
| Ops | `run.py`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `docs/` | |

Size: about 6,800 lines of Python (app plus tests).

---

## 3. Results by suite

| # | Suite | Type | Executed | Pass | Fail |
|---|---|---|---|---|---|
| A | pytest (existing automated suite) | Unit + integration | 162 | **162** | 0 |
| B | Live API on an isolated server | API, CRUD, functional, edge cases, security | 151 | 147 | 4 |
| B′ | Corrected re-checks for 2 invalid tests in B | API | 2 | 2 | 0 |
| C | API token mode (separate server with a token set) | Security | 4 | 4 | 0 |
| D | Moved data folder (copy of the data, original path removed) | Integration / data | 2 | 0 | **2** |
| E | Real browser (Playwright + Chromium) on the real dashboard | UI, functional, frontend–backend | 36 | 35 | 1 |
| E′ | Corrected re-check for 1 invalid test in E | UI | 1 | 1 | 0 |
| F | Launcher and CLI (`run.py`, `daily`, `purge`, invalid argument, clean shutdown) + `compileall` + `pip check` | Functional / build | 6 | 6 | 0 |
| G | Live public job sources (real network) | Integration | 6 | 5 | **1** |
| H | Secrets and data integrity (secret scan, ignore files, read-only DB checks) | Security / DB | 7 | 6 | **1** |
| | **Total** | | **377** | **368** | **9** |

### A. pytest: 162 / 162 passed (50 s)
`pytest -q`: 162 passed, 0 skipped. The browser tests ran because Chromium is installed.

### B. Live API: 147 / 151 passed
Coverage:
- infrastructure and security headers
- settings and secrets (only *rejected* writes were sent; see §7)
- resume CRUD and upload validation (8 kinds of bad file)
- job CRUD, validation, search, filters and deduplication
- SQL-injection and LIKE-wildcard probes
- 9 SSRF targets for URL import
- matching
- document generation, editing, versioning and PDF/DOCX export
- the full approval gate, including tampering after approval
- tracker CRUD, filters and sorts
- reports and purge
- the LangGraph workflow, walked through all 4 checkpoints
- malformed input

**0 HTTP 500 responses** in the server log.

| Failed test | Real? | Explanation |
|---|---|---|
| TRK-14: MOCK job can be set to "Applied" via `PATCH /applications/{id}` | **Yes**: BUG-12 | Returned 200, status Applied |
| TRK-15: dashboard "applications submitted" counts only real applications | **Yes**: BUG-12 | Counted 2 instead of 1 (the mock one is included) |
| JOB-16: job detail has an analysis | No: test mistake | A job is analysed the first time it is matched. After matching, the analysis and required skills are present (re-check passed) |
| DOC-05: generated resume has no warnings | No: test mistake | The warning is *informational* ("Not added: Kubernetes…"). The generated text does **not** contain Kubernetes (re-check passed), so the claim checker is doing its job |

### C. API token: 4 / 4
- No token → 401
- Wrong token → 401
- Correct token → 200
- `/health` stays open without a token

### D. Moved data folder: 0 / 2 → BUG-11
A real copy of a test data folder was served from a new location, with the original path gone:

| Test | Result |
|---|---|
| MOV-01: download the original resume | **HTTP 500**, `RuntimeError: File at path …\iso\data\resumes\… does not exist` |
| MOV-02: delete the resume | Returns **204 (success)** and removes the DB row, but **the resume file stays on disk** |

### E. Browser UI: 35 / 36 passed (+1 corrected re-check)

| Area | Checks |
|---|---|
| Page rendering | All 9 pages render with no Streamlit exception, both with an empty DB and with data (including XSS and CSV payloads) |
| UI actions | Upload and parse resume, Save profile, Add job (manual form), Search (mock), Score all saved jobs, Prepare application, tick confirmations + Approve, "I submitted it", Export CSV, Start workflow run, Save preferences |
| Security | **No script ran** from a job titled `<img src=x onerror=alert()>`. CSV cells starting with `=HYPERLINK(` are neutralised. No uncaught JavaScript errors |

UI-14 failed only because my test looked for the button before Streamlit had drawn it. Re-run with a proper wait: "Scored 4 jobs", score 77 → pass.

### F. Launcher / CLI: 6 / 6
- `python run.py` started the API and dashboard together, and stopping it shut down both child processes.
- `run.py daily` printed a correct summary. `run.py purge` returned a correct result. An invalid command gave a clear argparse error.
- `compileall`: OK. `pip check`: no broken requirements.

### G. Live job sources: 5 / 6
- Remotive, Arbeitnow and Greenhouse (`gitlab` board) are reachable.
- One search stored **64 real jobs**: Arbeitnow 29, Greenhouse 35. All had valid `http(s)` apply links, and all were scored.
- Repeating the search added 0 new jobs (64 duplicates detected).
- Adzuna without keys is reported clearly as "skipped".
- Importing a page with no job on it (`example.com`) gives a clean 400 with a helpful message.
- **Failed:** the role "Engineer" returned 0 of 236 GitLab jobs, with no warning (BUG-13).

### H. Secrets and data integrity: 6 / 7
- No API-key patterns (Google, OpenAI, Groq, GitHub, private keys) in any project file outside `.env`.
- The real secret value from `.env` appears in **no** other file (docs, logs, reports, databases).
- `.env` is listed in both `.gitignore` and `.dockerignore`.
- `PRAGMA integrity_check` is `ok`, with 0 foreign-key violations, on both real databases.
- **Failed:** in your real DB, resume #1 points to an absolute path in the project's previous location. That folder no longer exists. The file itself is in the current `data/resumes/` folder (BUG-11).

---

## 4. Bugs

| ID | Severity | Title | Status |
|---|---|---|---|
| BUG-11 | **Medium** | Resume paths stored as absolute paths: they break when the project or `DATA_DIR` moves (download fails with HTTP 500, delete leaves personal data on disk). **Affected your real data.** | **Fixed** (§0) |
| BUG-12 | Low | A MOCK job can be marked "Applied" from the Tracker and is counted on the dashboard (the Run 2 BUG-05 fix missed this path) | **Fixed** (§0) |
| BUG-13 | Low | A target role made only of generic words ("Engineer", "Developer", "Senior Developer") silently matches no jobs | **Fixed** (§0) |
| BUG-14 | Low | No size limits on tracker notes or on the number of screening questions | **Fixed** (§0) |

### BUG-11 (Medium): absolute resume paths
- **Where:** `app/agents/resume_agent.py` (`upload` stores `str(path)`, an absolute path; `delete_resume` only unlinks if `path.resolve().parent == upload_dir`), and `app/backend/routes/resumes.py::original_file`.
- **Reproduced:** suite D, and in your real DB (suite H).
- **Effect for you today:**
  - **My Resume → original file** download fails with HTTP 500.
  - **Deleting** the resume reports success but leaves the resume file in `data/resumes/`, a file with personal data, behind with no DB record pointing to it.
  - The README itself recommends changing `DATA_DIR` (to keep data out of OneDrive), which triggers the same problem.
- **Fix:**
  1. Store only the file name (`f"{uuid}.{kind}"`) and resolve it against `config.upload_dir` when reading or deleting.
  2. Add a one-time startup fix-up: when a stored path doesn't exist, use `upload_dir / Path(stored_path).name` if that file exists.
  3. Return 404 ("original file missing") instead of 500.
  4. Add a regression test that moves `DATA_DIR`.

### BUG-12 (Low): MOCK job recorded as Applied via the Tracker
- **Where:** `tracking_agent.update()` → `set_status()`. Only `application_agent.confirm_submitted()` checks `job.is_mock`. The Tracker page's "Status" dropdown calls the same `PATCH` endpoint.
- **Effect:** a fake job gets an applied date and a follow-up reminder. `reporting.dashboard_stats` / `daily_summary` count `applied_at` without excluding mock jobs.
- **Fix:**
  - In `update()`, reject a move to any `SUBMITTED_STATUSES` value when the linked job `is_mock` (409).
  - Exclude mock jobs in the applied counts (join `Job`, `is_mock = false`).
  - Add a regression test.

### BUG-13 (Low): generic-only role matches nothing
- **Where:** `job_sources/base.py`: `_keywords()` removes all `_GENERIC` words, so `title_matches()` gets an empty keyword set and returns False for every title.
- **Fix:** if a role has no distinctive keywords, match on the generic words instead (or keep every title). Otherwise show "This role is too general; add a skill or field (e.g. 'Python Developer')".

### BUG-14 (Low): unbounded inputs
- **Evidence:** a 1 MB `notes` value and a 5,000-question answer list were both accepted (200).
- **Where:** `ApplicationUpdate.notes` and `ScreeningAnswer` fields, and the `answers` list.
- **Fix:** `Field(max_length=…)` (e.g. notes 10,000, question 500, answer 5,000) and a limit of about 50 answers.
- Low because the API is local and single-user.

### Informational

| ID | Note |
|---|---|
| INFO-02 | `.env` is always at the project root (`config.ENV_FILE`); it does not follow `DATA_DIR`. In Docker, the image has no `.env` (`.dockerignore`), so keys saved on the **Settings** page go to `/app/.env` inside the container and are lost on rebuild (code review; Docker not available here). Suggest: document this, or allow an `ENV_FILE` override. |
| INFO-03 | A job added by hand is not scored until you press "Score all saved jobs" or "Analyse this job". Auto-scoring on add would be friendlier. |
| INFO-04 | Unhandled errors put full file paths in the server log (seen with BUG-11). This is local-only, but worth knowing if logs are shared. |
| INFO-05 | Your `GEMINI_API_KEY` is 53 characters and does not start with `AIza` (classic Google key format). I did not call Google to check it. If LLM text never appears in the app, check this key first. |

---

## 5. Previous fixes re-verified (Run 2 → Run 3)

| Earlier bug | Run 3 result |
|---|---|
| BUG-04 blank titles | Pass (JOB-03, JOB-04) |
| BUG-05 mock job "Applied" | **Partly**: blocked in Apply and in the workflow (WF-08, WF-05), **not** in the Tracker (BUG-12) |
| BUG-06 LIKE wildcards | Pass (JOB-12, TRK-08) |
| BUG-07 control characters | Pass (DOC-07, DOC-12) |
| BUG-08 URL import SSRF | Pass (SEC-04.1–9: loopback, metadata IP, IPv6, private, hex IP, file:, ftp:) |
| BUG-09 un-applying | Pass (TRK-16) |
| BUG-10 CSV injection | Pass on the real page (UI-18) |
| INFO-01 `.env` untouched on rejected writes | Pass (SET-06: mtime, size and hash unchanged) |

---

## 6. Security review

| Check | Result |
|---|---|
| Exposed API keys | None outside `.env`. `.env` is git- and docker-ignored. `GET /settings` returns only "key set: yes/no" |
| Host-header / DNS rebinding | Blocked (400) |
| Cross-site POST | Blocked (403) |
| Optional API token | Works (401/200) |
| SQL injection | Parameterised ORM everywhere. Probes harmless |
| SSRF (URL import) | 9/9 internal targets refused |
| Upload validation | Wrong type, empty, fake magic bytes, fake DOCX, oversize, corrupted and scanned files are all rejected (no 500s). Random stored names; path-traversal file name stripped |
| XSS in the UI | Not executed |
| CSV formula injection | Neutralised |
| Approval gate | Unticked boxes, missing answers, a client trying to mark a sensitive question as non-sensitive, and edits made after approval (answer or profile) all block or cancel approval. Auto-submit is refused while turned off |
| Data at rest | Not encrypted (documented). Orphaned resume file possible (BUG-11) |
| Docker exposure | Ports published on `127.0.0.1` only |

---

## 7. Not executed (and why)

| Item | Reason |
|---|---|
| Real LLM (Gemini / OpenAI-compatible) | Would use your key and quota and send data to a provider. The offline fallback path was tested; pytest covers LLM handling with a fake model |
| A *successful* `PUT /settings/secrets` and "Save keys" on the UI | Always writes your real `.env` (INFO-02). Only rejected writes were tested |
| Adzuna, Lever and Ashby live calls | No Adzuna key; no Lever or Ashby boards configured |
| Browser form filling on a real employer site | It would act on a third-party site. Covered by pytest against local pages |
| Docker build and run | Docker is not installed on this machine |
| Coverage, lint, type check, dependency CVE audit | `pytest-cov`, ruff/flake8, mypy and pip-audit are not installed |
| Load and concurrency testing | Out of scope for a single-user local app |

---

## 8. Missing features / gaps

- No database migrations (Alembic): schema changes need manual work.
- Not a git repository, and no CI. Tests only run when someone remembers to.
- No lint, type-check or coverage tooling in `requirements.txt`.
- Resume storage is not portable (BUG-11). There's no "repair or relink files" tool.
- Single user, no login (documented). Scanned resumes need OCR (documented).
- No notifications for follow-ups (documented future work).

## 9. Recommended fixes (priority order)

1. **BUG-11**: store relative resume paths, plus a startup fix-up and a 404 instead of a 500. This immediately repairs your real resume record.
2. **BUG-12**: block submitted statuses for mock jobs in the tracker, and exclude mock jobs from applied counts.
3. **BUG-13**: handle generic-only roles, or warn about them.
4. **BUG-14**: add length and count limits to notes and answers.
5. INFO-02 / INFO-03: an `ENV_FILE` option or Docker note; auto-score manually added jobs.
6. Process: `git init`, a CI job running `pytest`, then add ruff, pytest-cov and pip-audit.

## 10. Score: 86 / 100 (before fixes) → **94 / 100 after the fixes**

After the fixes:
- Functionality 29 (INFO-03 remains)
- Reliability 19
- Security 19 (no encryption at rest; INFO-02)
- Test automation 14 (still no coverage measurement)
- Data integrity 10
- Process 3 (no git, CI, migrations or lint)

The table below is the original Run 3 scoring.

| Area | Weight | Score | Reason |
|---|---|---|---|
| Functionality and workflows | 30 | 28 | Everything works end to end; mock/tracker gap; generic-role edge case |
| Reliability and error handling | 20 | 16 | No 500s in normal use, but a 500 and silent data left behind after a folder move |
| Security and privacy | 20 | 18 | Strong controls; orphaned personal file (BUG-11); unbounded inputs |
| Test automation | 15 | 14 | 162 good tests, all passing; no coverage measurement; BUG-11 and BUG-12 were not caught |
| Data integrity | 10 | 7 | DBs consistent, but the real resume record is broken now |
| Maintainability / process | 5 | 3 | No git, CI, migrations or lint |
| **Total** | **100** | **86** | |

---

*Test scripts and raw results for this run were kept in a temporary local folder and are not part of this repository.*
