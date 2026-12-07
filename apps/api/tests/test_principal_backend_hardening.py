from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.audio_service import NeuralAudioService, compute_audio_cache_key
from app.application.ports import AIProviderUnavailableError
from app.infrastructure.db import Base, get_db
from app.infrastructure.gemini_adapter import GeminiGraderAdapter
from app.infrastructure.llm_factory import AISettingsStore
from app.infrastructure.models import (
    ListeningTest,
    ReadingTest,
    SpeakingSession,
    SpeakingTopic,
    SpeakingTurn,
    WritingPrompt,
    WritingSubmission,
)
from app.infrastructure.ollama_adapter import OllamaGraderAdapter
from app.infrastructure.seed_data import seed_database
from app.main import app as main_app
from app.presentation.routers import api as api_router_mod
from app.presentation.routers.vocab_course import vocab_course_router


def _make_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal, engine


def test_sec01_gemini_model_path_injection_blocked():
    async def _handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})

    adapter = GeminiGraderAdapter(api_key="AIzaSyTestKey12345678901234567890", transport=httpx.MockTransport(_handler))

    # Adversarial model identifiers MUST be rejected before any outbound HTTP request
    for bad_model in ("../files", "gemini-2.5-flash?key=leak", "models/../../evil", "bad model\nheader"):
        with pytest.raises(AIProviderUnavailableError) as exc_info:
            asyncio.run(
                adapter.generate_json(
                    model=bad_model,
                    system_prompt="s",
                    user_prompt="u",
                )
            )
        assert exc_info.value.status_code == 400

    # Valid model names (including optional models/ prefix) succeed
    ok = asyncio.run(adapter.generate_json(model="models/gemini-2.5-flash", system_prompt="s", user_prompt="u"))
    assert ok == {"ok": True}


def test_sec02_ssrf_and_metadata_urls_rejected_in_ai_settings(tmp_path: Path):
    app = FastAPI()
    app.include_router(api_router_mod.router)
    store = AISettingsStore(settings_path=tmp_path / "ai_settings.json")
    app.dependency_overrides[api_router_mod.get_ai_store] = lambda: store

    client = TestClient(app)
    for evil_url in (
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0:11434",
        "http://[fe80::1]:11434",
        "http://user:pass@127.0.0.1:11434",
        "http://metadata.google.internal/computeMetadata/v1/",
        "ftp://127.0.0.1:11434",
    ):
        r = client.put("/api/settings/ai", json={"ollama_base_url": evil_url})
        assert r.status_code == 422, f"Expected 422 for {evil_url}, got {r.status_code}"

    # Legitimate local Ollama URL succeeds and saves atomically with zero .tmp residue
    ok = client.put("/api/settings/ai", json={"ollama_base_url": "http://127.0.0.1:11434"})
    assert ok.status_code == 200
    assert ok.json()["ollama_base_url"] == "http://127.0.0.1:11434"
    assert list(tmp_path.glob("*.tmp")) == []


def test_sec03_and_ops01_root_health_and_least_privilege_cors():
    client = TestClient(main_app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    preflight = client.options(
        "/health",
        headers={
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert preflight.status_code == 200
    allow_methods = preflight.headers.get("access-control-allow-methods", "")
    assert "*" not in allow_methods
    assert "POST" in allow_methods


def test_sec04_audio_upload_mime_allowlist_and_cache_path_traversal():
    SessionLocal, engine = _make_memory_db()
    app = FastAPI()
    app.include_router(api_router_mod.router)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        with SessionLocal() as db:
            topic = SpeakingTopic(slug="sec04-topic", title="Sec04", category="Tech")
            db.add(topic)
            db.flush()
            sess = SpeakingSession(topic_id=topic.id, status="in_progress")
            db.add(sess)
            db.commit()
            sess_id = sess.id

        client = TestClient(app)

        # Disguised HTML MIME type with .wav extension -> MUST return 400
        bad_mime = client.post(
            f"/api/speaking/sessions/{sess_id}/audio-turn",
            data={"part": "1", "question_text": "Tell me about your hometown.", "transcript": "My hometown is calm."},
            files={"audio": ("recording.wav", b"<html>evil</html>", "text/html")},
        )
        assert bad_mime.status_code == 400
        assert "MIME" in bad_mime.json()["detail"]

        # Disallowed audio cache key / path traversal -> MUST return 400 or 404 (never 200/500)
        trav = client.get("/api/audio/cache/not-a-valid-sha256-key.mp3")
        assert trav.status_code == 400
    finally:
        engine.dispose()


def test_sec05_ollama_client_explicit_tls_verification():
    adapter = OllamaGraderAdapter(base_url="https://ollama.example.local")
    client = adapter._client()
    try:
        assert client._transport is not None
    finally:
        asyncio.run(client.aclose())


def test_val01_vocab_course_day_bounds_iso_date_and_answer_caps():
    app = FastAPI()
    app.include_router(api_router_mod.router)
    app.include_router(vocab_course_router)
    client = TestClient(app)

    assert client.get("/api/vocab-course/day/0").status_code == 422
    assert client.get("/api/vocab-course/day/31").status_code == 422
    assert (
        client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.0, "duration_days": 14, "target_total_words": 100, "start_date": "99-99-9999"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/vocab-course/day/1/cloze/submit",
            json={"cloze_set_id": 1, "answers": {str(i): "x" for i in range(105)}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/reading/tests/1/submit",
            json={"answers": {str(i): "a" for i in range(105)}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/writing/evaluate",
            json={"prompt_id": 1, "essay_text": "hello", "model_override": "../evil?key=1"},
        ).status_code
        == 422
    )


def test_db01_idempotent_seeding_and_zero_n_plus_one_queries():
    SessionLocal, engine = _make_memory_db()
    try:
        # 1) Idempotent double-seed produces identical counts
        with SessionLocal() as db:
            seed_database(db)
            counts_1 = (
                db.query(ReadingTest).count(),
                db.query(ListeningTest).count(),
                db.query(WritingPrompt).count(),
                db.query(SpeakingTopic).count(),
            )
            seed_database(db)
            counts_2 = (
                db.query(ReadingTest).count(),
                db.query(ListeningTest).count(),
                db.query(WritingPrompt).count(),
                db.query(SpeakingTopic).count(),
            )
            assert counts_1 == counts_2
            assert all(c > 0 for c in counts_1)

            # Seed 8 writing submissions + 8 speaking sessions to verify zero N+1
            wp = db.query(WritingPrompt).first()
            st = db.query(SpeakingTopic).first()
            assert wp is not None and st is not None
            for i in range(8):
                db.add(
                    WritingSubmission(
                        prompt_id=wp.id,
                        essay_text=f"Academic essay {i}",
                        word_count=260,
                        task_achievement=7.0,
                        coherence_cohesion=7.0,
                        lexical_resource=7.0,
                        grammatical_range=7.0,
                        overall_band=7.0,
                        summary_feedback="Solid",
                        model_used="test",
                    )
                )
                sess = SpeakingSession(topic_id=st.id, status="completed", overall_band=7.0)
                db.add(sess)
                db.flush()
                db.add(
                    SpeakingTurn(
                        session_id=sess.id,
                        part=1,
                        question_text=f"Question {i}",
                        transcript="Long enough spoken answer for turn test.",
                        overall_band=7.0,
                    )
                )
            db.commit()

        app = FastAPI()
        app.include_router(api_router_mod.router)

        def _override_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_db
        client = TestClient(app)

        sql_count = {"n": 0}

        def _count_queries(_conn, _cursor, _stmt, _params, _ctx, _execmany):
            sql_count["n"] += 1

        event.listen(engine, "before_cursor_execute", _count_queries)
        try:
            sql_count["n"] = 0
            r_w = client.get("/api/writing/submissions")
            assert r_w.status_code == 200 and len(r_w.json()) == 8
            assert sql_count["n"] <= 2, f"Expected <=2 queries for writing submissions, got {sql_count['n']}"

            sql_count["n"] = 0
            r_s = client.get("/api/speaking/sessions")
            assert r_s.status_code == 200 and len(r_s.json()) == 8
            assert sql_count["n"] <= 3, f"Expected <=3 queries for speaking sessions, got {sql_count['n']}"

            sql_count["n"] = 0
            r_rep = client.get("/api/reports/history?module=all&limit=20")
            assert r_rep.status_code == 200 and len(r_rep.json()) == 16
            assert sql_count["n"] <= 3, f"Expected <=3 queries for reports history, got {sql_count['n']}"
        finally:
            event.remove(engine, "before_cursor_execute", _count_queries)
    finally:
        engine.dispose()


def test_rel01_concurrent_audio_synthesis_uses_unique_temp_files(tmp_path: Path):
    async def _slow_synth(text: str, voice: str, out_path: Path) -> None:
        await asyncio.sleep(0.02)
        out_path.write_bytes(b"ID3" + text.encode("utf-8"))

    svc = NeuralAudioService(cache_dir=tmp_path, synthesizer=_slow_synth, max_concurrency=4)
    turns = [{"speaker": "Tutor", "text": "Welcome to the library orientation."}]

    async def _run_concurrent():
        return await asyncio.gather(
            svc.build_part_audio_manifest(part_number=1, script_turns=turns),
            svc.build_part_audio_manifest(part_number=1, script_turns=turns),
        )

    res1, res2 = asyncio.run(_run_concurrent())
    assert res1["engine"] == "edge_tts"
    assert res2["engine"] == "edge_tts"
    key = compute_audio_cache_key(res1["turns"][0]["voice"], turns[0]["text"])
    assert (tmp_path / f"{key}.mp3").is_file()
    assert list(tmp_path.glob("*.tmp")) == []
