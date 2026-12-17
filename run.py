"""Launcher.

    python run.py          API + dashboard
    python run.py api      API only
    python run.py ui       dashboard only
    python run.py daily    search, score and print the daily summary
    python run.py purge    apply the data retention policy
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def switch_to_project_python() -> None:
    """If packages are missing, re-run with the project's virtual environment.

    This makes a plain `python run.py` work without activating anything first.
    """
    needed = ("streamlit", "uvicorn", "fastapi", "pydantic_settings", "sqlalchemy", "langgraph", "sklearn", "pymupdf")
    missing = [name for name in needed if importlib.util.find_spec(name) is None]
    if not missing:
        return
    executable = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    for folder in (ROOT / ".venv", Path.home() / ".venvs" / "jobpilot"):
        python = folder / executable
        if python.exists() and folder.resolve() != Path(sys.prefix).resolve():
            print(f"Using the virtual environment in {folder}")
            try:
                raise SystemExit(subprocess.call([str(python), str(ROOT / "run.py"), *sys.argv[1:]]))
            except KeyboardInterrupt:
                raise SystemExit(0) from None
    raise SystemExit(f"Missing packages: {', '.join(missing)}. Run: pip install -r requirements.txt")


def api_command() -> list[str]:
    from app.utils.config import get_config

    config = get_config()
    return [sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", config.api_host,
            "--port", str(config.api_port)]


def ui_command() -> list[str]:
    return [sys.executable, "-m", "streamlit", "run", str(ROOT / "app" / "frontend" / "dashboard.py")]


def daily() -> None:
    """Run from Task Scheduler / cron for a daily digest. Never applies to anything."""
    from app.agents import job_search_agent, matching_agent
    from app.database import repositories as repo
    from app.database.connection import init_db, session_scope
    from app.services import reporting

    init_db()
    with session_scope() as session:
        result = job_search_agent.search(session, job_search_agent.default_query(session))
        if repo.active_resume(session):
            matching_agent.match_jobs(session, job_ids=result["job_ids"])
        for message in result["errors"]:
            print(f"Source problem: {message}")
        text = reporting.daily_summary(session)["text"]
    print(text)


def purge() -> None:
    from app.database.connection import init_db, session_scope
    from app.services import reporting

    init_db()
    with session_scope() as session:
        print(reporting.purge_old_data(session))


def main() -> int:
    parser = argparse.ArgumentParser(description="JobPilot AI")
    parser.add_argument("command", nargs="?", default="all", choices=["all", "api", "ui", "daily", "purge"])
    command = parser.parse_args().command
    switch_to_project_python()
    if command == "daily":
        daily()
    elif command == "purge":
        purge()
    elif command == "api":
        return subprocess.call(api_command(), cwd=ROOT)
    elif command == "ui":
        return subprocess.call(ui_command(), cwd=ROOT)
    else:
        processes = [subprocess.Popen(api_command(), cwd=ROOT)]
        try:
            processes.append(subprocess.Popen(ui_command(), cwd=ROOT))
            while all(p.poll() is None for p in processes):
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            for process in processes:
                process.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
