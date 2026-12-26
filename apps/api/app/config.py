from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT_DIR / "data"
# Everything the app writes (databases, audio, backups, AI settings). Tests point this elsewhere.
STATE_DIR = Path(os.environ.get("IELTS_STATE_DIR") or DATA_DIR).resolve()
AUDIO_DIR = STATE_DIR / "audio"
AUDIO_CACHE_DIR = STATE_DIR / "audio_cache"
BACKUP_DIR = STATE_DIR / "backups"
AI_SETTINGS_PATH = STATE_DIR / "ai_settings.json"
LOG_PATH = STATE_DIR / "logs" / "api.log"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "IELTS Eats API"
    database_url: str = f"sqlite:///{(STATE_DIR / 'ielts_prep.db').as_posix()}"

    # Multi-provider AI defaults (overridden at runtime by data/ai_settings.json)
    ai_provider: str = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    default_ollama_model: str = "gemma4:e4b"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    openrouter_api_key: str = ""
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"

    whisper_model_size: str = "base.en"
    cors_origins: list[str] = [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ]
    # Host names the API answers to. Add your machine's name or IP only to reach it from another device.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "::1"]


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
