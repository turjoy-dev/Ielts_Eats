from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT_DIR / "data"
AUDIO_DIR = DATA_DIR / "audio"
AUDIO_CACHE_DIR = DATA_DIR / "audio_cache"
BACKUP_DIR = DATA_DIR / "backups"
AI_SETTINGS_PATH = DATA_DIR / "ai_settings.json"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "IELTS Eats API"
    database_url: str = f"sqlite:///{(DATA_DIR / 'ielts_prep.db').as_posix()}"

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


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
