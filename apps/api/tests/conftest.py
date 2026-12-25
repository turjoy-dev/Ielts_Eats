"""Point every writable path at a throwaway folder before any `app` module is imported."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

_STATE_DIR = Path(tempfile.mkdtemp(prefix="ielts-eats-tests-")).resolve()
os.environ["IELTS_STATE_DIR"] = str(_STATE_DIR)
os.environ["DATABASE_URL"] = f"sqlite:///{(_STATE_DIR / 'ielts_prep.db').as_posix()}"
os.environ["ALLOWED_HOSTS"] = '["127.0.0.1", "localhost", "::1", "testserver"]'  # TestClient's default host

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from validate_vocab_db import validate_and_compile  # noqa: E402

with TestClient(app):  # normal startup: creates and seeds the throwaway databases
    pass
validate_and_compile()  # builds vocab.db from the committed shards, as a fresh install would


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_STATE_DIR, ignore_errors=True)
