<div align="center">

# 🧭 JobPilot AI

**An agentic job search and application assistant that keeps you in control.**

Finds relevant jobs, explains how well your resume matches each one, writes tailored documents
from **your real information only**, helps fill application forms and tracks every result.
**Nothing is sent without your explicit approval.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B?logo=streamlit&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-1C3C3C)
![Tests](https://img.shields.io/badge/tests-200%20passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

![JobPilot AI dashboard](docs/screenshots/dashboard.png)

</div>

---

## Contents
- [Why JobPilot?](#why-jobpilot)
- [Features](#features)
- [Screenshots](#screenshots)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Using the app](#using-the-app)
- [Human approval and safety](#human-approval-and-safety)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Adding a job source](#adding-a-job-source)
- [Privacy and security](#privacy-and-security)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [License](#license)

## Why JobPilot?
Most "auto-apply" tools spray applications and invent experience. JobPilot does the opposite:

- ✅ **Truthful by design.** Tailored documents only reorder and select from your profile. AI text that
  mentions a skill, number or degree you don't have is rejected in code, not just in a prompt.
- ✅ **Explainable.** Every match score is broken into seven parts, each with a written reason.
- ✅ **You approve everything.** Applications are locked to exactly what you approved. Change one word
  and the approval is cancelled.
- ✅ **Works offline.** No API key needed: rules and templates are built in. An LLM is optional.
- ✅ **Respectful of job sites.** Only official public APIs and pages that allow it. LinkedIn, Naukri
  and Indeed are never scraped.

## Features

| Area | What you get |
|---|---|
| 📄 **Resume** | PDF / DOCX parsing, an editable profile, multiple versions |
| 🔎 **Job discovery** | Greenhouse, Lever, Ashby, Remotive, Arbeitnow and Adzuna APIs, URL import and manual paste, with deduplication and a daily limit |
| 🎯 **Matching** | A 0–100 score from skills, meaning similarity, experience, education, location and title, plus missing skills and eligibility warnings |
| 📝 **Documents** | Tailored resume and cover letter, editable with version history, exported to PDF and DOCX |
| ✅ **Apply assistant** | Screening answers drafted from your profile, an approval gate, and manual or browser-assisted form filling |
| 🗂️ **Tracker** | Statuses, notes, filters, follow-up reminders, CSV export and duplicate prevention |
| 🔁 **Agent workflow** | A LangGraph pipeline with human checkpoints that survive restarts |
| 📊 **Dashboard** | Stats, charts, recent activity and a daily summary |

## Screenshots
*All screenshots use fictional sample data.*

| Job search | Job match |
|---|---|
| ![Job search](docs/screenshots/job-search.png) | ![Job match](docs/screenshots/job-match.png) |
| **My resume** | **Application materials** |
| ![Resume](docs/screenshots/resume.png) | ![Materials](docs/screenshots/materials.png) |
| **Apply assistant** | **Application tracker** |
| ![Apply assistant](docs/screenshots/apply-assistant.png) | ![Tracker](docs/screenshots/tracker.png) |
| **Agent workflow** | **Settings** |
| ![Workflow](docs/screenshots/workflow.png) | ![Settings](docs/screenshots/settings.png) |

## How it works

### Architecture
```mermaid
flowchart LR
    UI[Streamlit dashboard] --> API[FastAPI]
    API --> AG[Agents]
    API --> WF[LangGraph workflow] --> AG
    AG --> SV[Services]
    AG --> DB[(SQLite)]
    SV --> EXT[Job APIs / LLM / Browser]
```

### Agent workflow
```mermaid
flowchart LR
    A[Resume] --> B[Search] --> C[Dedupe] --> D[Analyse] --> E[Match] --> F[Rank]
    F --> G{{You choose}} --> H[Documents] --> I{{You review}} --> J{{You approve}}
    J --> K[Assist] --> L{{You confirm}} --> M[Track + report]
```
The hexagons are human checkpoints: the workflow pauses there until you decide. More detail is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/WORKFLOW.md](docs/WORKFLOW.md).

### Tech stack
Python 3.12 · FastAPI · Pydantic · SQLAlchemy · SQLite · Streamlit · LangChain · LangGraph ·
Gemini or any OpenAI-compatible LLM · Sentence Transformers · scikit-learn · PyMuPDF ·
python-docx · Playwright · BeautifulSoup · pytest · Docker

## Quick start

### 1. Install
**Windows (PowerShell)**
```powershell
git clone https://github.com/khatumbra/jobpilot-ai.git
cd jobpilot-ai
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium    # optional: only for browser form filling
```

**macOS / Linux**
```bash
git clone https://github.com/khatumbra/jobpilot-ai.git
cd jobpilot-ai
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium    # optional
```
> The download is large because of PyTorch. The first match also downloads a ~90 MB embedding model.

### 2. Configure (optional)
```bash
cp .env.example .env        # Windows: Copy-Item .env.example .env
```
Everything is optional. Keys can also be entered later on the **Settings** page.

### 3. Run
```bash
python run.py
```
Open the dashboard at **http://localhost:8501**. The API runs at http://127.0.0.1:8000, with
interactive docs at http://127.0.0.1:8000/docs.

| Command | What it does |
|---|---|
| `python run.py` | API and dashboard |
| `python run.py api` / `ui` | Only one of them |
| `python run.py daily` | Search, score and print the daily summary (good for Task Scheduler or cron) |
| `python run.py purge` | Delete data older than your retention period |

### Docker
```bash
cp .env.example .env
docker compose up --build
```
Ports are bound to `127.0.0.1` only. Browser assistance is not available in containers. See
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Configuration

| What | Variable | Where to get it |
|---|---|---|
| Better parsing and writing | `GEMINI_API_KEY`, `GEMINI_MODEL` | https://aistudio.google.com/apikey |
| Other LLM (Groq, OpenRouter, Ollama) | `LLM_PROVIDER=openai_compatible`, `OPENAI_*` | your provider |
| No LLM at all | `LLM_PROVIDER=none` | — |
| More jobs in India | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com |
| Company careers pages | none: add board names in Settings | the careers page URL |
| Keep data out of a synced folder | `DATA_DIR`, `GENERATED_DIR` | any local folder |

If the AI provider fails (quota reached, timeout, wrong key or model), the app keeps working with
its offline rules and shows the reason in the sidebar. After a quota error, AI calls pause for
5 minutes.

## Using the app
1. **My Resume**: upload your resume, check every field and click **Save profile**.
2. **Settings**: set target roles, location and company career boards.
3. **Job Search**: search the sources, import a job URL or paste a description.
4. **AI Job Match**: score your jobs and read the reasons behind each score.
5. **Shortlist** a job, then use the **Apply Assistant** (or **Agent Workflow** to do it all step by step).
6. **Application Tracker**: update statuses and follow-ups as you hear back.

## Human approval and safety
1. **Prepare** selects a resume and cover letter and drafts answers. Salary, legal, work
   authorisation, relocation, consent and demographic questions are always left for you.
2. You review everything and tick four confirmations.
3. Approval stores a fingerprint of the link, your personal details, the answers and the documents.
   **Changing any of them cancels the approval.**
4. **Manual mode** gives you the link, documents and answers. **Browser mode** fills the form in a
   visible window and you press Submit. It never ticks boxes, types passwords or touches CAPTCHAs.
5. Automatic Submit is **off by default**. To allow it, you must enable it and list each website.

## Project structure
```
app/
  frontend/    Streamlit: dashboard.py, views/ (pages), components/
  backend/     FastAPI: main.py, routes/, schemas/
  agents/      resume, job_search, analyzer, matching, resume_generator,
               cover_letter, application, tracking
  workflows/   LangGraph: graph.py, state.py, nodes.py
  services/    resume_parser, jd_analyzer, matching_engine, embeddings, llm, skills,
               document_generator, browser_automation, reporting, job_sources/
  database/    models.py, connection.py, repositories.py
  prompts/     all LLM prompts
  utils/       config, logging, helpers
tests/         200 tests with fictional data
docs/          architecture, workflow, API guide, deployment, screenshots
data/, generated/   your private files (git-ignored)
```

## Testing
```bash
pytest
```
The tests need no API key and no internet, and every person and job in them is fictional. Browser
tests are skipped if Chromium is not installed. The suite covers parsing, matching, documents, job
sources, the approval gate, the tracker, the API, the workflow and every dashboard page.

## Adding a job source
1. Subclass `JobSource` in `app/services/job_sources/`.
2. Implement `fetch(client, query) -> list[JobPosting]`.
3. Add the class to `SOURCES` in `registry.py` and its name to the enabled sources.

```python
class MySource(JobSource):
    name, label = "mysource", "My Source"

    def fetch(self, client, query):
        data = get_json(client, "https://api.example.com/jobs")
        return [JobPosting(title=j["title"], company=j["company"], apply_url=j["url"],
                           description=j["text"], source=self.name) for j in data]
```
Only add sources whose terms allow automated access. The `mock` source (off by default) produces
clearly labelled fake data for trying the app.

## Privacy and security
- 🔑 API keys live only in `.env` (git-ignored) and are never returned by the API.
- 📁 Uploads are checked for type, size and real content, and stored under random names.
- 🧾 Logs record IDs and counts; e-mails, phone numbers and keys are redacted.
- 🛡️ The API listens on `127.0.0.1`, with host and origin checks and an optional token.
- 🌐 URL import blocks private network addresses, re-checks redirects and respects robots.txt.
- 🤖 **If you use an LLM**, resume text (without e-mail and phone) and job text are sent to that
  provider. Check its data policy, or set `LLM_PROVIDER=none`.
- ☁️ **If this folder is synced** (OneDrive, Dropbox), `data/` is uploaded to that cloud. Set
  `DATA_DIR` and `GENERATED_DIR` to a folder that is not synced.
- Files and the database are not encrypted at rest.

## Limitations
- Single user, no login. Don't expose the dashboard to the internet without authentication.
- Scanned (image) resumes are not read, and unusual layouts such as two columns may parse badly,
  so always review your profile.
- Skills come from a fixed vocabulary (`services/skills.py`) tuned for software and AI roles.
- The score is a heuristic, not a prediction of getting hired.
- The claim checker catches unsupported skills, figures and degrees, not every exaggeration.
  Read each document before sending it.
- Fresher roles in India are thin on the free feeds: add company boards and Adzuna, and paste jobs
  you find yourself.
- Browser filling handles ordinary fields; custom widgets and multi-page forms are left to you.
- No database migrations yet.

## Roadmap
- [ ] Alembic database migrations
- [ ] E-mail or desktop notifications
- [ ] Login and multi-user support
- [ ] OCR for scanned resumes
- [ ] A larger skill taxonomy
- [ ] Interview preparation
- [ ] Tracking replies from e-mail

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Workflow](docs/WORKFLOW.md)
- [API guide](docs/API_GUIDE.md)
- [Deployment](docs/DEPLOYMENT.md)

## License
Released under the [MIT License](LICENSE).

> **Disclaimer:** JobPilot is an assistant, not an agent that applies on your behalf. You are
> responsible for what you send. Always read your documents and follow each job site's terms.
