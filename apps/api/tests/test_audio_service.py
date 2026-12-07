"""Unit & API tests for the Zero-Cost Neural UK/AU/CA Audio Engine (edge-tts + MP3 cache)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.audio_service import (
    IELTS_NEURAL_VOICES,
    NeuralAudioService,
    assign_speaker_voices,
    compute_audio_cache_key,
)
from app.infrastructure.db import Base, get_db
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_audio_svc


def _make_isolated_db():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)
    db = TestingSession()
    seed_database(db)
    db.close()
    return eng, TestingSession


def test_speaker_to_voice_mapping_is_deterministic_and_case_insensitive():
    turns = [
        {"speaker": "Receptionist", "text": "Good morning, Greenfield Sports Centre."},
        {"speaker": "Caller", "text": "Hi, I'd like to ask about membership."},
        {"speaker": "receptionist", "text": "Of course, let me check our timetable."},
        {"speaker": "Manager", "text": "Welcome aboard."},
    ]
    v1 = assign_speaker_voices(turns)
    v2 = assign_speaker_voices(turns)
    assert v1 == v2
    assert v1["receptionist"] == IELTS_NEURAL_VOICES[0]
    assert v1["caller"] == IELTS_NEURAL_VOICES[1]
    assert v1["manager"] == IELTS_NEURAL_VOICES[2]
    assert len(set(v1.values())) == 3

    # Cache key determinism
    k1 = compute_audio_cache_key("en-GB-SoniaNeural", "Hello world")
    k2 = compute_audio_cache_key("en-GB-SoniaNeural", "  Hello world  ")
    k3 = compute_audio_cache_key("en-GB-RyanNeural", "Hello world")
    assert k1 == k2
    assert k1 != k3
    assert len(k1) == 64


@pytest.mark.asyncio
async def test_neural_audio_manifest_cache_hit_reuse_and_mp3_streaming(tmp_path: Path):
    eng, TestingSession = _make_isolated_db()
    synth_calls: list[tuple[str, str]] = []

    async def fake_edge_tts(text: str, voice: str, out_path: Path) -> None:
        synth_calls.append((voice, text))
        # Write a tiny valid-looking MP3 header payload
        out_path.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00FAKE_MP3_BYTES")

    audio_svc = NeuralAudioService(cache_dir=tmp_path / "audio_cache", synthesizer=fake_edge_tts)

    def override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_audio_svc] = lambda: audio_svc
    client = TestClient(app)
    try:
        # 1. Status reports neural available
        st = client.get("/api/audio/status")
        assert st.status_code == 200
        assert st.json()["neural_available"] is True
        assert st.json()["engine"] == "edge_tts"
        assert "en-GB-SoniaNeural" in st.json()["voices"]
        assert st.json()["cached_files"] == 0

        # 2. First manifest call synthesizes all turns of Mock 01 Part 1
        tests = client.get("/api/listening/tests").json()
        tid = tests[0]["id"]
        m1 = client.post(f"/api/listening/{tid}/part/1/audio-manifest")
        assert m1.status_code == 200
        body1 = m1.json()
        assert body1["engine"] == "edge_tts"
        assert len(body1["turns"]) > 0
        assert body1["synthesized_now"] > 0
        first_call_count = len(synth_calls)

        # 3. Second manifest call hits 100% disk cache with ZERO extra synthesis calls
        m2 = client.post(f"/api/listening/{tid}/part/1/audio-manifest")
        assert m2.status_code == 200
        body2 = m2.json()
        assert body2["engine"] == "edge_tts"
        assert body2["synthesized_now"] == 0
        assert body2["cached_hits"] == len(body2["turns"])
        assert len(synth_calls) == first_call_count

        # 4. Streaming a valid cached MP3 returns HTTP 200 audio/mpeg
        first_url = body1["turns"][0]["audio_url"]
        mp3_res = client.get(first_url)
        assert mp3_res.status_code == 200
        assert mp3_res.headers["content-type"].startswith("audio/mpeg")
        assert mp3_res.content.startswith(b"ID3")

        # 5. Status cached_files reflects cached MP3s
        assert client.get("/api/audio/status").json()["cached_files"] >= 1

        # 6. Path traversal & malformed cache key rejections (HTTP 400 / 404 — NEVER 200 or 500)
        for bad_path in (
            "/api/audio/cache/../../etc/passwd.mp3",
            "/api/audio/cache/..%2Fsecret.mp3",
            "/api/audio/cache/not-a-sha256-key.mp3",
            "/api/audio/cache/ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ.mp3",
        ):
            r = client.get(bad_path)
            assert r.status_code in (400, 404), f"Expected 400/404 for {bad_path}, got {r.status_code}"

        # Non-existent valid SHA-256 key -> HTTP 404
        missing_key = "a" * 64
        assert client.get(f"/api/audio/cache/{missing_key}.mp3").status_code == 404
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_graceful_web_speech_fallback_when_edge_tts_missing_or_offline(tmp_path: Path):
    eng, TestingSession = _make_isolated_db()

    def override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    try:
        tests = client.get("/api/listening/tests").json()
        tid = tests[0]["id"]

        # Case A: edge_tts package is NOT installed
        missing_svc = NeuralAudioService(cache_dir=tmp_path / "cache_missing", availability_check=lambda: False)
        app.dependency_overrides[get_audio_svc] = lambda: missing_svc

        st = client.get("/api/audio/status").json()
        assert st["neural_available"] is False
        assert st["engine"] == "web_speech_fallback"
        assert "pip install edge-tts" in (st["install_hint"] or "")

        res_missing = client.post(f"/api/listening/{tid}/part/1/audio-manifest")
        assert res_missing.status_code == 200
        body_missing = res_missing.json()
        assert body_missing["engine"] == "web_speech_fallback"
        assert body_missing["turns"] == []
        assert "edge-tts" in (body_missing["reason"] or "")

        # Case B: edge_tts is installed, but network is offline -> clean fallback, ZERO HTTP 500
        async def failing_network(_text: str, _voice: str, _out: Path) -> None:
            raise ConnectionError("Offline laptop — cannot reach Microsoft neural TTS")

        offline_svc = NeuralAudioService(cache_dir=tmp_path / "cache_offline", synthesizer=failing_network)
        app.dependency_overrides[get_audio_svc] = lambda: offline_svc

        res_offline = client.post(f"/api/listening/{tid}/part/1/audio-manifest")
        assert res_offline.status_code == 200
        body_offline = res_offline.json()
        assert body_offline["engine"] == "web_speech_fallback"
        assert body_offline["turns"] == []
        assert "ConnectionError" in (body_offline["reason"] or "")
    finally:
        app.dependency_overrides.clear()
        eng.dispose()
