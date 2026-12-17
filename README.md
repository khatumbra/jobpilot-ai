# JobPilot AI — Agentic Job Search & Application Assistant

Finds relevant jobs, explains how well your resume matches them, writes tailored documents
from **your real information only**, helps fill application forms, and tracks the result.
**Nothing is sent without your explicit approval.**

## Features
* PDF / DOCX resume parsing with an editable profile and versions
* Job discovery from official public APIs, URL import and manual paste, with deduplication
* Explainable 0–100 match score, missing skills and eligibility warnings
* Tailored resume and cover letter, editable, exported to PDF and DOCX
* Application assistant with screening answers and an approval gate
* Tracker with statuses, notes, filters, follow-ups and duplicate prevention
* LangGraph workflow with human checkpoints that survive restarts
* Works **without any API key** (offline rules and templates); an LLM is optional

## Architecture
```mermaid
flowchart LR
    UI[Streamlit] --> API[FastAPI] --> AG[Agents] --> SV[Services]
    API --> WF[LangGraph] --> AG
    AG --> DB[(SQLite)]
    SV --> EXT[Job APIs / LLM / Browser]
```
Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Agent workflow
```mermaid
flowchart LR
    A[Resume] --> B[Search] --> C[Dedupe] --> D[Analyse] --> E[Match] --> F[Rank]
    F --> G{{You choose}} --> H[Documents] --> I{{You review}} --> J{{You approve}}
    J --> K[Assist] --> L{{You confirm}} --> M[Track + report]
```
Details: [docs/WORKFLOW.md](docs/WORKFLOW.md)

## Tech stack
Python 3.12 · FastAPI · Pydantic · SQLAlchemy · SQLite · Streamlit · LangChain model
integrations · LangGraph · Gemini or any OpenAI-compatible LLM · Sentence Transformers ·
scikit-learn · PyMuPDF · python-docx · Playwright · BeautifulSoup · pytest · Docker

## Folder structure
```
app/
  frontend/    dashboard.py, views/ (pages), components/
  backend/     main.py, routes/, schemas/
  agents/      resume, job_search, analyzer, matching, resume_generator,
               cover_letter, application, tracking
  workflows/   graph.py, state.py, nodes.py
  services/    resume_parser, jd_analyzer, matching_engine, embeddings, llm, skills,
               document_generator, browser_automation, reporting, job_sources/
  database/    models.py, connection.py, repositories.py
  prompts/     all LLM prompts
  utils/       config, logging, helpers
tests/         docs/        data/ and generated/ (private, git-ignored)
```

## Installation (Windows PowerShell)
```powershell
cd path\to\project
py -3.12 -m venv $HOME\.venvs\jobpilot
& $HOME\.venvs\jobpilot\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium    # only for browser form filling
```
macOS / Linux: `python3.12 -m venv .venv && source .venv/bin/activate`, then the same
`pip` commands. The download is large because of PyTorch. The first match also downloads
a ~90 MB embedding model.

## Environment setup and API configuration
```powershell
Copy-Item .env.example .env
```
Everything is optional. Keys can also be entered on the **Settings** page.

| What | Variable | Where to get it |
|---|---|---|
| Better parsing and writing | `GEMINI_API_KEY`, `GEMINI_MODEL` | https://aistudio.google.com/apikey |
| Other LLM (Groq, OpenRouter, Ollama) | `LLM_PROVIDER=openai_compatible`, `OPENAI_*` | your provider |
| More jobs in India | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com |
| Company careers pages | none; add board names in Settings | the careers page URL |

Model names change often: if LLM text never appears, check `GEMINI_MODEL`.

## How to run
```powershell
python run.py          # dashboard http://localhost:8501, API http://127.0.0.1:8000
python run.py daily    # search, score, print the daily summary
python run.py purge    # delete old data
```

### First use
1. **My Resume**: upload, check every field, **Save profile**.
2. **Settings**: set roles, location and company boards.
3. **Job Search**: search, import a URL or paste a description.
4. **AI Job Match**: read the score and its reasons.
5. **Shortlist** a job, then use **Apply Assistant** (or **Agent Workflow** for everything).

## How to test
```powershell
pytest
```
Tests need no API key and no internet. All people and jobs in them are fictional. Browser
tests are skipped if Chromium is not installed.

## How to add a job source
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
Only add sources whose terms allow automated access. The `mock` source (off by default)
produces clearly labelled fake data for trying the app.

## How human approval works
1. **Prepare** selects a resume and cover letter and drafts answers. Salary, legal, work
   authorisation, relocation, consent and demographic questions are left blank for you.
2. You review and tick four confirmations.
3. Approval stores a fingerprint of the link, personal details, answers and documents.
   Changing any of them cancels it.
4. **Manual mode** gives you the link, documents and answers. **Browser mode** fills the
   form in a visible window; you press Submit. It never ticks boxes, types passwords or
   touches CAPTCHAs.
5. Automatic Submit is off by default. To allow it you must enable it and list the website.

## Screenshots
Synthetic sample data.

| Dashboard | Job match |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Match](docs/screenshots/job-match.png) |
| ![Resume](docs/screenshots/resume.png) | ![Apply](docs/screenshots/apply-assistant.png) |

## Deployment
See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). API reference: [docs/API_GUIDE.md](docs/API_GUIDE.md).

## Security and privacy
* Keys only in `.env` (git-ignored), never returned by the API.
* Uploads checked for type, size and real content; stored under random names.
* Logs record IDs and counts; e-mails, phones and keys are redacted.
* API on `127.0.0.1`, with host and origin checks and an optional token.
* URL import blocks private network addresses and respects robots.txt.
* **If you use an LLM**, resume text (without e-mail and phone) and job text are sent to
  that provider. Your name and other details in the text are included. Check its data
  policy, or set `LLM_PROVIDER=none`.
* **If this folder is synced** (OneDrive, Dropbox), `data/` is uploaded to that cloud. Set
  `DATA_DIR` and `GENERATED_DIR` to a folder that is not synced.
* Files and database are not encrypted at rest.

## Limitations
* Single user, no login.
* Scanned (image) resumes are not read. Unusual layouts, such as two columns, may parse
  badly, so always review the profile.
* Skills come from a fixed vocabulary (`services/skills.py`) tuned for software and AI.
* The score is a heuristic, not a prediction of getting hired.
* The claim checker catches unsupported skills, figures and degrees, not every
  exaggeration. Read each document before sending it.
* Fresher roles in India are thin on the free feeds. Add company boards and Adzuna, and
  paste jobs you find yourself.
* Browser filling handles ordinary fields; custom widgets and multi-page forms are left to you.
* LinkedIn, Naukri and Indeed are never scraped.
* No database migrations.

## Future improvements
Alembic migrations, e-mail or desktop notifications, login and multi-user support, OCR,
a larger skill taxonomy, interview preparation, and tracking replies from e-mail.

## License
MIT. See [LICENSE](LICENSE).
