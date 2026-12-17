"""Settings, reports and workflow endpoints."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.backend.schemas import Preferences
from app.database import repositories as repo
from app.database.connection import session_scope
from app.services import llm, reporting
from app.utils.config import get_config, update_env
from app.workflows import graph

router = APIRouter()


class StartRequest(BaseModel):
    run_search: bool = True
    query: dict = {}


class DecisionRequest(BaseModel):
    value: dict


class SecretsRequest(BaseModel):
    values: dict[str, str]


def _settings(preferences: Preferences) -> dict:
    config = get_config()
    # Secrets are reported only as set / not set; their values never leave the server.
    return {
        "preferences": preferences.model_dump(),
        "llm": {
            "provider": config.llm_provider, "configured": config.llm_configured,
            "gemini_model": config.gemini_model, "gemini_key_set": bool(config.gemini_api_key),
            "openai_model": config.openai_model, "openai_base_url": config.openai_base_url,
            "openai_key_set": bool(config.openai_api_key),
            **llm.status(),
        },
        "adzuna": {"configured": bool(config.adzuna_app_id and config.adzuna_app_key),
                   "country": config.adzuna_country},
        "max_upload_mb": config.max_upload_mb,
    }


@router.get("/settings", tags=["settings"])
def get_settings():
    with session_scope() as session:
        return _settings(repo.load_preferences(session))


@router.put("/settings/preferences", tags=["settings"])
def put_preferences(preferences: Preferences):
    with session_scope() as session:
        return _settings(repo.save_preferences(session, preferences))


@router.put("/settings/secrets", tags=["settings"])
def put_secrets(request: SecretsRequest):
    update_env(request.values)
    llm.clear_status()  # new keys or model: give the provider a fresh chance
    return get_settings()


@router.get("/reports/dashboard", tags=["reports"])
def dashboard():
    with session_scope() as session:
        return reporting.dashboard_stats(session)


@router.get("/reports/daily", tags=["reports"])
def daily():
    with session_scope() as session:
        return reporting.daily_summary(session)


@router.post("/reports/purge", tags=["reports"])
def purge():
    with session_scope() as session:
        return reporting.purge_old_data(session)


@router.post("/workflow/start", tags=["workflow"])
def start(request: StartRequest):
    return graph.start(query=request.query, run_search=request.run_search)


@router.get("/workflow/{run_id}", tags=["workflow"])
def run_status(run_id: str):
    return graph.status(run_id)


@router.post("/workflow/{run_id}/resume", tags=["workflow"])
def resume(run_id: str, request: DecisionRequest):
    return graph.resume(run_id, request.value)


@router.post("/workflow/{run_id}/retry", tags=["workflow"])
def retry(run_id: str):
    return graph.retry(run_id)
