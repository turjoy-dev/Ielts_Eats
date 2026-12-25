"""The test suite must never write into the user's real study data."""
from __future__ import annotations

from app import config
from app.application.backup_service import get_backup_service
from app.infrastructure.content import vocab_bank
from app.infrastructure.db import engine
from app.infrastructure.question_bank_store import get_question_bank_store


def test_every_writable_path_is_outside_the_real_data_folder():
    writable = {
        "app database": engine.url.database,
        "question bank": get_question_bank_store().db_path,
        "vocab database": vocab_bank.VOCAB_DB_PATH,
        "backup data folder": get_backup_service().data_dir,
        "backups": config.BACKUP_DIR,
        "audio": config.AUDIO_DIR,
        "audio cache": config.AUDIO_CACHE_DIR,
        "AI settings": config.AI_SETTINGS_PATH,
    }
    real = config.DATA_DIR.resolve()

    leaks = {name: str(path) for name, path in writable.items() if real in (real / str(path)).resolve().parents}

    assert leaks == {}
