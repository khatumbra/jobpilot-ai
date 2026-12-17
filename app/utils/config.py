"""Application configuration, loaded from environment variables and `.env`.

There are two kinds of configuration in JobPilot:

* **Infrastructure and secrets** (this file): API keys, database URL, folders.
* **User preferences** (stored in the database): target roles, location, score
  weights... see `app.backend.schemas.Preferences`.

Keeping them apart means secrets never end up in the database or in API responses.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from dotenv import set_key
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env"


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # LLM provider: "gemini", "openai_compatible" (Groq, OpenRouter, Ollama...) or "none".
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    openai_api_key: str = ""
    openai_base_url: str = ""
    openai_model: str = ""

    # "auto" uses Sentence Transformers if it can be loaded, otherwise TF-IDF.
    embeddings_backend: str = "auto"
    embeddings_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"

    data_dir: Path = ROOT_DIR / "data"
    generated_dir: Path = ROOT_DIR / "generated"
    database_url: str = ""
    max_upload_mb: int = 5

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_url: str = "http://127.0.0.1:8000"
    # If set, every /api request must send it in the X-API-Token header.
    jobpilot_api_token: str = ""
    # Host names the API answers to ("api" is the Docker Compose service name).
    allowed_hosts: str = "localhost,127.0.0.1,testserver,api"

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'jobpilot.db').as_posix()}"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "resumes"

    def ensure_dirs(self) -> None:
        for folder in (self.data_dir, self.upload_dir, self.generated_dir):
            folder.mkdir(parents=True, exist_ok=True)

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key)
        if self.llm_provider == "openai_compatible":
            return bool(self.openai_model and (self.openai_api_key or self.openai_base_url))
        return False


@lru_cache
def get_config() -> Config:
    config = Config()
    config.ensure_dirs()
    return config


# Only these keys may be written from the Settings page.
WRITABLE_ENV_KEYS = {
    "llm_provider", "gemini_api_key", "gemini_model", "openai_api_key",
    "openai_base_url", "openai_model", "adzuna_app_id", "adzuna_app_key", "adzuna_country",
}


def update_env(values: dict[str, str], env_file: Path = ENV_FILE) -> None:
    """Persist allowed settings to `.env` and reload the cached config.

    All-or-nothing: every key and value is checked before the file is touched, so a
    rejected request never changes `.env` (not even its timestamp) or half-applies.
    """
    for key, value in values.items():
        if key not in WRITABLE_ENV_KEYS:
            raise ValueError(f"Setting '{key}' cannot be changed from the application")
        if "\n" in value or "\r" in value:
            raise ValueError("Setting values must be a single line")
    if not values:
        return
    env_file.touch(exist_ok=True)
    for key, value in values.items():
        set_key(str(env_file), key.upper(), value)
    get_config.cache_clear()
