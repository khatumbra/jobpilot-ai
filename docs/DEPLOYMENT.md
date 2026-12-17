# Deployment

> JobPilot is a **single-user** app that stores your resume. The dashboard has **no login**.
> Never put it on a public address without authentication in front of it.

The Docker and hosting instructions below have **not been run or tested** (Docker was not
available on the development machine). Local execution has been tested.

## Local (recommended)
See the README. Everything stays on your computer, and browser assistance works.

## Docker Compose
```bash
cp .env.example .env      # optional: add keys
docker compose up --build
```
Open http://localhost:8501. Data is kept in named volumes. Ports are bound to
`127.0.0.1`. In containers: no browser assistance (no display), and set keys in `.env`
rather than on the Settings page, because the container's own `.env` is lost on rebuild.

## FastAPI on a server
```bash
pip install -r requirements.txt
uvicorn app.backend.main:app --host 127.0.0.1 --port 8000
```
Keep it on `127.0.0.1` behind a reverse proxy (nginx, Caddy) that provides HTTPS and
authentication. Set:

* `JOBPILOT_API_TOKEN` to a long random value
* `ALLOWED_HOSTS` to include your domain
* `DATA_DIR` to a private, backed-up folder
* `DATABASE_URL` for PostgreSQL (`pip install "psycopg[binary]"`). The PostgreSQL path is
  designed for but untested. Workflow checkpoints stay in a SQLite file.

Run **one** worker process: workflow checkpoints use SQLite.

## Streamlit
```bash
API_URL=http://127.0.0.1:8000 JOBPILOT_API_TOKEN=... \
  streamlit run app/frontend/dashboard.py --server.address 127.0.0.1
```
Put the same authenticating proxy in front of port 8501.

**Streamlit Community Cloud** is not recommended: apps are shared infrastructure, local
storage is temporary, and you would also need to host the API elsewhere.

## Daily summary
Windows Task Scheduler (adjust the paths):
```powershell
schtasks /Create /SC DAILY /ST 09:00 /TN JobPilotDaily /TR "cmd /c cd /d C:\path\to\project && C:\path\to\venv\Scripts\python.exe run.py daily > daily.txt"
```
cron: `0 9 * * * cd /path/to/project && .venv/bin/python run.py daily >> daily.log`
