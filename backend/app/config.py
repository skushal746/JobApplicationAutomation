"""Runtime configuration, read from environment variables."""

import os
from dataclasses import dataclass
from urllib.parse import quote_plus


@dataclass(frozen=True)
class Settings:
    database_url: str
    cors_origins: list[str]
    google_api_key: str
    gemini_model: str
    run_seeds: bool
    groq_api_key: str
    groq_model: str
    ollama_url: str
    ollama_model: str  # empty disables the Ollama fallback


def _database_url() -> str:
    # DATABASE_URL wins if set (used by the test suite to point at SQLite).
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit

    user = os.getenv("MYSQL_USER", "app")
    password = quote_plus(os.getenv("MYSQL_PASSWORD", "apppassword"))
    host = os.getenv("MYSQL_HOST", "localhost")
    port = os.getenv("MYSQL_PORT", "3306")
    database = os.getenv("MYSQL_DATABASE", "application_manager")
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"


def _cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


settings = Settings(
    database_url=_database_url(),
    cors_origins=_cors_origins(),
    google_api_key=os.getenv("GOOGLE_API_KEY", "").strip(),
    gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash",
    run_seeds=os.getenv("RUN_SEEDS", "1").strip().lower() not in {"0", "false", "no"},
    groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
    groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
    ollama_url=(os.getenv("OLLAMA_URL") or "http://localhost:11434").strip().rstrip("/"),
    ollama_model=os.getenv("OLLAMA_MODEL", "Qwen3-Coder:latest").strip(),  # set to empty to turn Ollama off
)
