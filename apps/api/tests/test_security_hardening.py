"""Dedicated security & API hardening test suite for IELTS Eats."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.vocab_course_service import VocabCourseService
from app.infrastructure.content.vocab_bank import VOCAB_DB_PATH
from app.infrastructure.db import Base, get_db
from app.infrastructure.gemini_adapter import _scrub_secret as scrub_gemini
from app.infrastructure.llm_factory import AISettingsStore
from app.infrastructure.local_file_parser import MAX_IMPORT_FILE_BYTES
from app.infrastructure.openai_compat_adapter import _scrub_secret as scrub_openai
from app.infrastructure.seed_data import seed_database
from app.main import app, unhandled_exception_handler
from app.presentation.routers.api import MAX_AUDIO_UPLOAD_BYTES, get_ai_store
from app.presentation.routers.vocab_course import (
    get_vocab_course_grader,
    get_vocab_course_service,
)


def _isolated_app_db(tmp_path: Path):
    db_file = tmp_path / "sec_hardening.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    SessionMaker = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with SessionMaker() as s:
        seed_database(s)
    return eng, SessionMaker


def test_oversized_uploads_return_http_413_and_bad_extensions_return_400(tmp_path: Path):
    eng, SessionMaker = _isolated_app_db(tmp_path)

    def override_get_db():
        db = SessionMaker()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        # 1. /api/factory/import-file > 5 MB -> HTTP 413
        oversized_import = b"x" * (MAX_IMPORT_FILE_BYTES + 1)
        resp_import_413 = client.post(
            "/api/factory/import-file",
            data={"module": "reading"},
            files={"file": ("huge.txt", oversized_import, "text/plain")},
        )
        assert resp_import_413.status_code == 413

        # 2. /api/factory/import-file disallowed extension -> HTTP 400
        resp_import_400 = client.post(
            "/api/factory/import-file",
            data={"module": "reading"},
            files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        )
        assert resp_import_400.status_code == 400

        # 3. Create a speaking session for audio upload checks
        topics = client.get("/api/speaking/topics").json()
        session = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
        sid = session["id"]

        # 4. Audio upload > 15 MB -> HTTP 413
        assert MAX_AUDIO_UPLOAD_BYTES == 15 * 1024 * 1024
        oversized_audio = b"\x00" * (MAX_AUDIO_UPLOAD_BYTES + 1)
        resp_audio_413 = client.post(
            f"/api/speaking/sessions/{sid}/audio-turn",
            data={"part": "1", "question_text": "Tell me about your hometown.", "transcript": ""},
            files={"audio": ("big.webm", oversized_audio, "audio/webm")},
        )
        assert resp_audio_413.status_code == 413

        # 5. Disallowed audio extension -> HTTP 400
        resp_audio_400 = client.post(
            f"/api/speaking/sessions/{sid}/audio-turn",
            data={"part": "1", "question_text": "Tell me about your hometown.", "transcript": ""},
            files={"audio": ("payload.exe", b"MZ...", "application/octet-stream")},
        )
        assert resp_audio_400.status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()


def test_masked_api_keys_and_upstream_error_secret_scrubbing(tmp_path: Path):
    settings_path = tmp_path / "ai_settings.json"
    store = AISettingsStore(settings_path=settings_path)
    raw_gemini_key = "AIzaSyD9999999999999999999999999998f3Q"
    raw_groq_key = "gsk_SecretGroqTokenValue1234567890ABCDEF"
    store.update_settings(provider="gemini", api_key=raw_gemini_key, model="gemini-2.5-flash")
    store.update_settings(provider="groq", api_key=raw_groq_key, model="llama-3.3-70b-versatile")

    app.dependency_overrides[get_ai_store] = lambda: store
    try:
        client = TestClient(app)
        resp = client.get("/api/settings/ai")
        assert resp.status_code == 200
        raw_text = resp.text
        # Raw secrets MUST NEVER appear in GET /api/settings/ai
        assert raw_gemini_key not in raw_text
        assert raw_groq_key not in raw_text
        body = resp.json()
        assert body["providers"]["gemini"]["has_api_key"] is True
        assert body["providers"]["gemini"]["masked_api_key"].startswith("AIza")
        assert body["providers"]["gemini"]["masked_api_key"].endswith("8f3Q")
        assert body["providers"]["groq"]["has_api_key"] is True
        assert body["providers"]["groq"]["masked_api_key"].startswith("gsk_")
    finally:
        app.dependency_overrides.pop(get_ai_store, None)

    # Upstream error scrubbing must strip literal keys, query ?key=, and Bearer headers
    gem_err = f"400 error for https://generativelanguage.googleapis.com/v1beta?key={raw_gemini_key}"
    assert raw_gemini_key not in scrub_gemini(gem_err, raw_gemini_key)
    assert "[REDACTED]" in scrub_gemini(gem_err, raw_gemini_key)

    oai_err = f"401 Unauthorized header Authorization: Bearer {raw_groq_key} failed"
    assert raw_groq_key not in scrub_openai(oai_err, raw_groq_key)
    assert "[REDACTED]" in scrub_openai(oai_err, raw_groq_key)


def test_global_exception_shield_returns_structured_internal_error_without_traceback():
    probe = FastAPI()
    probe.add_exception_handler(Exception, unhandled_exception_handler)

    @probe.get("/trigger-500")
    def trigger_500():
        raise RuntimeError("sensitive_db_password=supersecret_12345")

    client = TestClient(probe, raise_server_exceptions=False)
    resp = client.get("/trigger-500")
    assert resp.status_code == 500
    body = resp.json()
    assert body["detail"] == "Internal server error"
    assert body["code"] == "INTERNAL_ERROR"
    assert "error_id" in body and len(body["error_id"]) == 10
    assert "sensitive_db_password" not in resp.text
    assert "Traceback" not in resp.text


def test_optionless_cloze_payload_never_leaks_answers_or_options(tmp_path: Path):
    isolated_vocab = tmp_path / "vocab_cloze_sec.db"
    shutil.copyfile(VOCAB_DB_PATH, isolated_vocab)
    svc = VocabCourseService(db_path=isolated_vocab)

    class _OfflineStub:
        async def check_health(self) -> dict:
            return {"online": False}

        def current_target(self):
            class _A:
                async def check_health(self):
                    return {"online": False}

            class _T:
                provider = "ollama"
                provider_label = "Local Ollama"
                model = "gemma4:e4b"
                has_credentials = True
                adapter = _A()

            return _T()

    app.dependency_overrides[get_vocab_course_service] = lambda: svc
    app.dependency_overrides[get_vocab_course_grader] = lambda: _OfflineStub()
    try:
        client = TestClient(app)
        assert client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.0, "duration_days": 10, "target_total_words": 100},
        ).status_code == 200
        day1 = client.get("/api/vocab-course/day/1").json()
        learned_ids = [w["vocab_id"] for w in day1["words"][:6]]
        assert client.post(
            "/api/vocab-course/day/1/learn",
            json={"vocab_ids": learned_ids, "learned": True},
        ).status_code == 200

        res = client.post("/api/vocab-course/day/1/cloze/generate", json={"set_count": 2})
        assert res.status_code == 200
        payload = res.json()
        serialized = json.dumps(payload).lower()
        for forbidden in ("expected_term", "accepted_forms", "options", "choices", "word_bank", "distractors"):
            assert forbidden not in serialized, f"Optionless Cloze leaked forbidden key: {forbidden}"
    finally:
        app.dependency_overrides.pop(get_vocab_course_service, None)
        app.dependency_overrides.pop(get_vocab_course_grader, None)
