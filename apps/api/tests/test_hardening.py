"""Errors the learner can read, limits on repeated work, and secrets staying where they were put."""
from __future__ import annotations

import asyncio
import json
import socket
import time

import pytest
from fastapi.testclient import TestClient

from app.application.audio_service import NeuralAudioService
from app.application.job_runner_service import DatasetScalerJobRunner, JobAlreadyRunningError
from app.application.ports import AIProviderUnavailableError
from app.infrastructure import llm_factory
from app.infrastructure.llm_factory import AISettingsStore, FailoverLLMAdapter, LLMFactory
from app.main import app
from app.presentation import ai_limit
from app.presentation.routers import api as api_router
from app.presentation.schemas import _validate_http_base_url

ORIGIN = {"Origin": "http://127.0.0.1:3000"}


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


# ---------------- errors ----------------


def test_a_server_error_still_reaches_the_web_app(client):
    def _broken():
        raise RuntimeError("secret internal detail")

    app.dependency_overrides[api_router.get_qb_store] = _broken
    try:
        res = client.get("/api/mock-bundles", headers=ORIGIN)
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 500
    assert res.headers["access-control-allow-origin"] == ORIGIN["Origin"]  # or the browser hides the message
    assert res.json()["code"] == "INTERNAL_ERROR" and res.json()["error_id"]
    assert "secret" not in res.text


def test_an_impossibly_large_id_is_not_found(client):
    res = client.get(f"/api/reading/tests/{2**63}", headers=ORIGIN)
    assert res.status_code == 404


def test_validation_errors_are_one_readable_sentence(client):
    res = client.post("/api/writing/evaluate", json={"essay_text": "x"})
    assert res.status_code == 422
    assert isinstance(res.json()["detail"], str) and "prompt_id" in res.json()["detail"]
    assert res.json()["errors"]


def test_api_answers_are_not_sniffed(client):
    assert client.get("/api/health").headers["x-content-type-options"] == "nosniff"


def test_a_server_error_is_written_to_the_log_file(client):
    from app.config import LOG_PATH

    def _broken():
        raise RuntimeError("log me please")

    app.dependency_overrides[api_router.get_qb_store] = _broken
    try:
        error_id = client.get("/api/mock-bundles").json()["error_id"]
    finally:
        app.dependency_overrides.clear()
    text = LOG_PATH.read_text(encoding="utf-8")
    assert error_id in text and "log me please" in text


# ---------------- limits ----------------


def test_only_a_few_ai_requests_run_at_once(client, monkeypatch):
    monkeypatch.setattr(ai_limit, "_running", ai_limit.MAX_AI_AT_ONCE)
    res = client.post("/api/writing/evaluate", json={"prompt_id": 1, "essay_text": "words " * 40})
    assert res.status_code == 429
    assert "try again" in res.json()["detail"].lower()
    assert client.get("/api/writing/mocks").status_code == 200  # reading stored data is never limited


def test_a_hung_voice_engine_gives_up(tmp_path):
    async def _hang(text, voice, path):
        await asyncio.sleep(30)

    service = NeuralAudioService(cache_dir=tmp_path, synthesizer=_hang, timeout_seconds=0.05)
    started = time.monotonic()
    result = asyncio.run(
        service.build_part_audio_manifest(part_number=1, script_turns=[{"speaker": "A", "text": "Hello"}])
    )
    assert result["engine"] == "web_speech_fallback"
    assert time.monotonic() - started < 5


def test_the_oldest_audio_is_removed_past_the_size_limit(tmp_path):
    async def _write(text, voice, path):
        path.write_bytes(b"x" * 100)

    service = NeuralAudioService(cache_dir=tmp_path, synthesizer=_write, max_cache_bytes=250)

    async def _say(text):
        return await service.build_part_audio_manifest(part_number=1, script_turns=[{"speaker": "A", "text": text}])

    import os

    for n, text in enumerate(("one", "two", "three")):
        result = asyncio.run(_say(text))
        newest = tmp_path / f"{result['turns'][0]['audio_url'].rsplit('/', 1)[1]}"
        os.utime(newest, (1000 + n, 1000 + n))
    result = asyncio.run(_say("four"))
    kept = sorted(p.stat().st_size for p in tmp_path.glob("*.mp3"))
    assert sum(kept) <= 250
    assert (tmp_path / result["turns"][0]["audio_url"].rsplit("/", 1)[1]).is_file()


def _ollama_only(tmp_path):
    store = AISettingsStore(settings_path=tmp_path / "ai.json")
    store.update_settings(provider="ollama", auto_failover_enabled=False)
    return FailoverLLMAdapter(LLMFactory(store=store))


def test_a_brief_provider_hiccup_is_tried_once_more(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_factory, "RETRY_DELAY_SECONDS", 0)
    calls = []

    async def _flaky(candidate):
        calls.append(candidate.provider)
        if len(calls) == 1:
            raise AIProviderUnavailableError("busy", status_code=503)
        return "graded"

    result, _used, _events = asyncio.run(_ollama_only(tmp_path)._run_with_failover(model_override=None, call_fn=_flaky))
    assert result == "graded" and len(calls) == 2


def test_the_whole_provider_chain_has_a_deadline(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_factory, "AI_DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(llm_factory, "RETRY_DELAY_SECONDS", 0)

    async def _hang(candidate):
        await asyncio.sleep(30)

    started = time.monotonic()
    with pytest.raises(AIProviderUnavailableError):
        asyncio.run(_ollama_only(tmp_path)._run_with_failover(model_override=None, call_fn=_hang))
    assert time.monotonic() - started < 5


def test_a_job_left_running_by_an_earlier_app_blocks_a_second_one(tmp_path):
    import os

    (tmp_path / ".scaler_job.lock").write_text(json.dumps({"pid": os.getpid(), "started": time.time()}))
    runner = DatasetScalerJobRunner(data_dir=tmp_path, popen_factory=lambda *a, **k: pytest.fail("started twice"))
    with pytest.raises(JobAlreadyRunningError):
        runner.start_job(job_type="vocab_shards", count=1)


# ---------------- secrets and addresses ----------------


def test_saving_a_setting_does_not_copy_keys_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "env-gemini-key-123456")
    path = tmp_path / "ai.json"
    store = AISettingsStore(settings_path=path)

    store.update_settings(provider="ollama", auto_failover_enabled=False)
    assert "env-gemini-key-123456" not in path.read_text(encoding="utf-8")
    assert store.load_raw()["providers"]["gemini"]["api_key"] == "env-gemini-key-123456"

    store.update_settings(provider="groq", api_key="typed-groq-key-123456")
    saved = path.read_text(encoding="utf-8")
    assert "typed-groq-key-123456" in saved and "env-gemini-key-123456" not in saved


def test_a_name_that_points_at_a_blocked_address_is_refused(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 0, 0, "", ("169.254.169.254", 0))]
    )
    with pytest.raises(ValueError):
        _validate_http_base_url("http://innocent.example:11434")


def test_a_name_that_cannot_be_looked_up_is_still_accepted(monkeypatch):
    def _offline(*a, **k):
        raise socket.gaierror("offline")

    monkeypatch.setattr(socket, "getaddrinfo", _offline)
    assert _validate_http_base_url("http://my-pc.local:11434") == "http://my-pc.local:11434"


def test_an_upload_that_is_not_audio_is_refused(client):
    session = client.post("/api/speaking/sessions", json={"topic_id": client.get("/api/speaking/topics").json()[0]["id"]}).json()
    res = client.post(
        f"/api/speaking/sessions/{session['id']}/audio-turn",
        data={"part": "1", "question_text": "Where are you from?", "transcript": "I am from Dhaka."},
        files={"audio": ("answer.webm", b"<html>not audio</html>", "audio/webm")},
    )
    assert res.status_code == 400 and "audio" in res.json()["detail"].lower()
