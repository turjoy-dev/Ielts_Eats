"""Unit & integration tests for multi-provider AI adapters (Gemini, Groq, OpenRouter, Ollama) & Settings API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import (
    AIProviderAuthError,
    AIProviderRateLimitError,
    AIProviderUnavailableError,
)
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.db import Base, get_db
from app.infrastructure.gemini_adapter import GeminiGraderAdapter
from app.infrastructure.llm_factory import (
    AISettingsStore,
    DynamicLLMGrader,
    LLMFactory,
    mask_api_key,
)
from app.infrastructure.ollama_adapter import OllamaGraderAdapter
from app.infrastructure.openai_compat_adapter import OpenAICompatGraderAdapter
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_ai_store, get_grader
from app.presentation.routers.vocab import get_vocab_bank, get_vocab_ollama


WRITING_SAMPLE_JSON = {
    "task_achievement": 7.5,
    "coherence_cohesion": 7.0,
    "lexical_resource": 7.5,
    "grammatical_range": 7.0,
    "summary_feedback": "Clear thesis and coherent academic progression.",
    "strengths": ["Clear overview", "Precise lexical range"],
    "improvements": ["Add a counter-argument nuance"],
    "annotations": [
        {
            "original": "very big impact",
            "issue": "Informal intensifier",
            "suggestion": "profound structural impact",
            "category": "Vocabulary",
        }
    ],
    "band8_rewrite": "Technological disruption exerts a profound structural impact on labor markets.",
}

SPEAKING_SAMPLE_JSON = {
    "fluency_coherence": 7.5,
    "lexical_resource": 7.5,
    "grammatical_range": 7.0,
    "pronunciation_estimated": 7.0,
    "feedback": "Natural delivery with well-developed reasoning.",
    "lexical_upgrades": ["very good -> remarkably effective"],
    "grammar_corrections": ["it help -> it helps"],
    "suggested_answer": "I find this approach remarkably effective for building daily consistency.",
}


@pytest.mark.asyncio
async def test_gemini_adapter_request_format_fence_strip_and_errors():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        fenced = f"```json\n{json.dumps(WRITING_SAMPLE_JSON)}\n```"
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": fenced}]}}]},
        )

    adapter = GeminiGraderAdapter(
        api_key="AIzaSyTestSecretKey987654321",
        transport=httpx.MockTransport(handler),
    )
    res = await adapter.grade_writing(
        task_type="TASK_2",
        prompt_text="Discuss AI in education.",
        essay_text="AI is reshaping classrooms across universities. " * 40,
        word_count=260,
        min_words=250,
        model="gemini-2.5-flash",
    )
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    assert captured["headers"]["x-goog-api-key"] == "AIzaSyTestSecretKey987654321"
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert res.provider_used == "gemini"
    assert res.model_used == "gemini-2.5-flash"
    assert res.task_achievement == 7.5

    # Missing key -> 401
    empty_adapter = GeminiGraderAdapter(api_key="", transport=httpx.MockTransport(handler))
    with pytest.raises(AIProviderAuthError) as auth_exc:
        await empty_adapter.generate_json(model="gemini-2.5-flash", system_prompt="s", user_prompt="u")
    assert auth_exc.value.status_code == 401

    # 401 invalid key -> AIProviderAuthError
    bad_key_adapter = GeminiGraderAdapter(
        api_key="bad-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(401, json={"error": {"message": "API key invalid"}})),
    )
    with pytest.raises(AIProviderAuthError) as exc401:
        await bad_key_adapter.generate_json(model="gemini-2.5-flash", system_prompt="s", user_prompt="u")
    assert exc401.value.status_code == 401

    # 429 rate limit -> AIProviderRateLimitError
    rl_adapter = GeminiGraderAdapter(
        api_key="ok-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(429, json={"error": {"message": "Quota exceeded"}})),
    )
    with pytest.raises(AIProviderRateLimitError) as exc429:
        await rl_adapter.generate_json(model="gemini-2.5-flash", system_prompt="s", user_prompt="u")
    assert exc429.value.status_code == 429

    # Network error -> 503
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("DNS failure")

    net_adapter = GeminiGraderAdapter(api_key="ok-key", transport=httpx.MockTransport(boom))
    with pytest.raises(AIProviderUnavailableError) as exc503:
        await net_adapter.generate_json(model="gemini-2.5-flash", system_prompt="s", user_prompt="u")
    assert exc503.value.status_code == 503


@pytest.mark.asyncio
async def test_groq_and_openrouter_adapters_headers_fences_and_errors():
    groq_seen: dict = {}

    def groq_handler(request: httpx.Request) -> httpx.Response:
        groq_seen["url"] = str(request.url)
        groq_seen["auth"] = request.headers.get("authorization")
        groq_seen["body"] = json.loads(request.content.decode("utf-8"))
        fenced = f"Sure! Here is JSON:\n```json\n{json.dumps(SPEAKING_SAMPLE_JSON)}\n```"
        return httpx.Response(200, json={"choices": [{"message": {"content": fenced}}]})

    groq = OpenAICompatGraderAdapter(
        provider="groq",
        api_key="gsk_test_groq_key_9999",
        transport=httpx.MockTransport(groq_handler),
    )
    sp = await groq.grade_speaking_turn(
        part=2,
        question_text="Describe a skill you learned.",
        transcript="I learned touch typing last year and it saved me hours every week.",
        metrics={"word_count": 13, "words_per_minute": 130.0},
        model="llama-3.3-70b-versatile",
    )
    assert groq_seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert groq_seen["auth"] == "Bearer gsk_test_groq_key_9999"
    assert groq_seen["body"]["response_format"] == {"type": "json_object"}
    assert sp.provider_used == "groq"
    assert sp.fluency_coherence == 7.5

    # OpenRouter checks HTTP-Referer, X-Title, and fallback retry if response_format rejected with 400
    or_calls: list[dict] = []

    def or_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        or_calls.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        if "response_format" in body:
            return httpx.Response(400, text="response_format is not supported by this free provider")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    openrouter = OpenAICompatGraderAdapter(
        provider="openrouter",
        api_key="sk-or-v1-secret-openrouter-key",
        transport=httpx.MockTransport(or_handler),
    )
    ping = await openrouter.test_connection(model="meta-llama/llama-3.3-70b-instruct:free")
    assert ping["ok"] is True
    assert ping["provider"] == "openrouter"
    assert ping["status_code"] == 200
    assert len(or_calls) == 2
    assert or_calls[0]["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert or_calls[0]["headers"]["http-referer"] == "http://localhost:3000"
    assert or_calls[0]["headers"]["x-title"] == "IELTS Eats"

    # Error mapping on OpenAI-compat (401, 429, 503)
    for code, expected_cls in [(401, AIProviderAuthError), (429, AIProviderRateLimitError), (503, AIProviderUnavailableError)]:
        err_adapter = OpenAICompatGraderAdapter(
            provider="groq",
            api_key="gsk_key",
            transport=httpx.MockTransport(lambda _, c=code: httpx.Response(c, json={"error": {"message": f"err {c}"}})),
        )
        with pytest.raises(expected_cls) as exc:
            await err_adapter.generate_json(model="llama-3.3-70b-versatile", system_prompt="s", user_prompt="u")
        assert exc.value.status_code == code


@pytest.mark.asyncio
async def test_ollama_adapter_ping_and_error_handling():
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        return httpx.Response(200, json={"message": {"content": '{"ok": true}'}})

    ol = OllamaGraderAdapter(base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(ok_handler))
    res = await ol.test_connection(model="gemma4:e4b")
    assert res["ok"] is True
    assert res["provider"] == "ollama"
    assert res["model"] == "gemma4:e4b"

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    ol_down = OllamaGraderAdapter(base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(down))
    res_down = await ol_down.test_connection(model="gemma4:e4b")
    assert res_down["ok"] is False
    assert res_down["status_code"] == 503


def test_settings_api_key_masking_blank_key_preservation_and_runtime_switching(tmp_path: Path):
    assert mask_api_key("") is None
    assert mask_api_key("AIzaSyFakeKey987658f3Q") == "AIza...8f3Q"

    # Build isolated SQLite DB + isolated AI settings store + mocked HTTP transport
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    seed_database(db)
    db.close()

    def override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    def mock_cloud_router(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        # Gemini ping / grading / vocab active check
        if "generativelanguage.googleapis.com" in url:
            key = request.headers.get("x-goog-api-key", "")
            if key == "INVALID_KEY":
                return httpx.Response(401, json={"error": {"message": "API key not valid"}})
            user_txt = body["contents"][0]["parts"][0]["text"]
            if "Health check ping" in user_txt:
                return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})
            if "CANDIDATE ESSAY" in user_txt:
                return httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": json.dumps(WRITING_SAMPLE_JSON)}]}}]},
                )
            if "Target Term:" in user_txt:
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "estimated_usage_band": 8.5,
                                                    "strengths": ["Accurate collocation"],
                                                    "issues": [],
                                                    "band9_polish": "Cities must mitigate adverse climate impacts proactively.",
                                                    "bn_tip": "চমৎকার ব্যবহার! আরও জোরালো করতে 'proactively' যোগ করতে পারেন।",
                                                }
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )
        # Groq ping / speaking grading
        if "api.groq.com" in url:
            auth = request.headers.get("authorization", "")
            if "RATE_LIMIT" in auth:
                return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})
            user_txt = body["messages"][1]["content"]
            if "Health check ping" in user_txt:
                return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(SPEAKING_SAMPLE_JSON)}}]})
        return httpx.Response(503, text="Unexpected mock route")

    store = AISettingsStore(settings_path=tmp_path / "ai_settings.json")
    factory = LLMFactory(store=store, transport=httpx.MockTransport(mock_cloud_router))
    grader = DynamicLLMGrader(factory=factory)

    vbank = VocabBank(db_path=tmp_path / "test_vocab.db")
    vbank.upsert_items(
        [
            {
                "entry_type": "word",
                "term": "mitigate",
                "ipa": "/ˈmɪt.ɪ.ɡeɪt/",
                "pos": "verb",
                "band_level": "Band 8",
                "module_focus": "both",
                "topic": "environment_climate",
                "en_meaning": "To make less severe.",
                "bn_meaning": "তীব্রতা কমানো",
                "band6_equivalent": "reduce",
                "collocations": ["mitigate climate risks"],
                "writing_example": "Wetlands help mitigate climate risks.",
                "speaking_example": "Trees mitigate summer heat.",
                "cloze_sentence": "Solar energy can ____ emissions.",
                "distractors": ["worsen", "ignore", "delay"],
            }
        ]
    )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_ai_store] = lambda: store
    app.dependency_overrides[get_grader] = lambda: grader
    app.dependency_overrides[get_vocab_bank] = lambda: vbank
    app.dependency_overrides[get_vocab_ollama] = lambda: grader

    client = TestClient(app)
    try:
        raw_gemini_key = "AIzaSySuperSecretGeminiKey8f3Q"

        # 1. Save Gemini with secret key -> GET must mask and NEVER leak raw key
        put_res = client.put(
            "/api/settings/ai",
            json={"provider": "gemini", "model": "gemini-2.5-flash", "api_key": raw_gemini_key},
        )
        assert put_res.status_code == 200
        assert raw_gemini_key not in put_res.text

        get_res = client.get("/api/settings/ai")
        assert get_res.status_code == 200
        assert raw_gemini_key not in get_res.text
        cfg = get_res.json()
        assert cfg["active_provider"] == "gemini"
        assert cfg["active_model"] == "gemini-2.5-flash"
        assert cfg["providers"]["gemini"]["has_api_key"] is True
        assert cfg["providers"]["gemini"]["masked_api_key"] == "AIza...8f3Q"

        # 2. Update model while leaving api_key blank -> saved key MUST be preserved
        put_blank = client.put(
            "/api/settings/ai",
            json={"provider": "gemini", "model": "gemini-2.5-flash-lite", "api_key": ""},
        )
        assert put_blank.status_code == 200
        cfg2 = put_blank.json()
        assert cfg2["active_model"] == "gemini-2.5-flash-lite"
        assert cfg2["providers"]["gemini"]["has_api_key"] is True
        assert cfg2["providers"]["gemini"]["masked_api_key"] == "AIza...8f3Q"

        # 3. Live Test Connection -> 200 ok on valid key, 401 on invalid key
        ok_ping = client.post("/api/settings/ai/test", json={})
        assert ok_ping.status_code == 200
        assert ok_ping.json()["ok"] is True
        assert ok_ping.json()["provider"] == "gemini"

        bad_ping = client.post("/api/settings/ai/test", json={"provider": "gemini", "api_key": "INVALID_KEY"})
        assert bad_ping.status_code == 401
        assert bad_ping.json()["ok"] is False

        # 4. Writing grading & Vocab Active-Check immediately use Gemini without server restart
        prompts = client.get("/api/writing/prompts").json()
        w_res = client.post(
            "/api/writing/evaluate",
            json={
                "prompt_id": prompts[0]["id"],
                "essay_text": "Modern cities must balance innovation and sustainability carefully. " * 35,
                "time_spent_seconds": 900,
            },
        )
        assert w_res.status_code == 200
        w_data = w_res.json()
        assert w_data["provider_used"] == "gemini"
        assert w_data["provider_label"] == "Google Gemini"
        assert w_data["model_used"] == "gemini-2.5-flash-lite"

        v_items = client.get("/api/vocab/items").json()["items"]
        v_chk = client.post(
            "/api/vocab/active-check",
            json={"vocab_id": v_items[0]["id"], "user_sentence": "Urban forests mitigate climate risks effectively."},
        )
        assert v_chk.status_code == 200
        assert v_chk.json()["provider_used"] == "gemini"
        assert "Google Gemini" in v_chk.json()["evaluation_mode"]

        # 5. Switch dynamically to Groq -> Speaking immediately routes to Groq & 429 propagates honestly
        client.put(
            "/api/settings/ai",
            json={"provider": "groq", "model": "llama-3.3-70b-versatile", "api_key": "gsk_valid_key_7777"},
        )
        topics = client.get("/api/speaking/topics").json()
        sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
        sp_res = client.post(
            f"/api/speaking/sessions/{sess['id']}/turns",
            json={
                "part": 1,
                "question_text": topics[0]["part1_questions"][0],
                "transcript": "I organize my study timetable every evening using a dedicated calendar app.",
                "duration_seconds": 8.0,
                "input_mode": "audio",
            },
        )
        assert sp_res.status_code == 200
        assert sp_res.json()["provider_used"] == "groq"
        assert sp_res.json()["provider_label"] == "Groq"

        # Rate-limited Groq key -> honest HTTP 429 (never faked)
        client.put(
            "/api/settings/ai",
            json={"provider": "groq", "api_key": "gsk_RATE_LIMIT_key"},
        )
        rl_res = client.post(
            f"/api/speaking/sessions/{sess['id']}/turns",
            json={
                "part": 1,
                "question_text": topics[0]["part1_questions"][0],
                "transcript": "I organize my study timetable every evening using a dedicated calendar app.",
                "duration_seconds": 8.0,
                "input_mode": "audio",
            },
        )
        assert rl_res.status_code == 429
    finally:
        app.dependency_overrides.clear()


def test_zero_cost_auto_failover_chain_rate_limit_skip_toggle_and_offline_fallback(tmp_path: Path):
    """Verify:
    1. Primary gemini returns HTTP 429 -> seamlessly fails over to groq -> provider_used='groq' & failover_events=['gemini:429 -> groq:200'].
    2. Unconfigured cloud providers (openrouter with no API key) are skipped automatically without network calls.
    3. When auto_failover_enabled=False, HTTP 429 propagates immediately without failover.
    4. When all providers fail (503/unreachable), AIProviderUnavailableError triggers deterministic offline fallback honestly.
    5. Settings persist auto_failover_enabled & failover_order and POST /api/settings/ai/test-chain reports live per-provider status.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    seed_database(db)
    db.close()

    def override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    state = {"mode": "gemini_429_groq_200", "called_hosts": []}

    def failover_transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        state["called_hosts"].append(request.url.host)
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if state["mode"] == "all_503":
            return httpx.Response(503, json={"error": {"message": "Upstream unavailable"}})

        if "generativelanguage.googleapis.com" in url:
            user_txt = body.get("contents", [{}])[0].get("parts", [{}])[0].get("text", "")
            if "Health check ping" in user_txt:
                return httpx.Response(429, json={"error": {"message": "Gemini quota exceeded"}})
            return httpx.Response(429, json={"error": {"message": "Gemini free-tier 429"}})

        if "openrouter.ai" in url:
            raise AssertionError("Unconfigured OpenRouter should NEVER be called when no API key is saved!")

        if "api.groq.com" in url:
            user_txt = body.get("messages", [{}, {}])[1].get("content", "")
            if "Health check ping" in user_txt:
                return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
            if "CANDIDATE ESSAY" in user_txt:
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(WRITING_SAMPLE_JSON)}}]})
            if "Target Term:" in user_txt:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "estimated_usage_band": 8.0,
                                            "strengths": ["Clear Band 8 collocation"],
                                            "issues": [],
                                            "band9_polish": "Cities mitigate flood risks proactively.",
                                            "bn_tip": "ভালো ব্যবহার!",
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(SPEAKING_SAMPLE_JSON)}}]})

        # Ollama down in this test
        return httpx.Response(503, text="Ollama offline")

    store = AISettingsStore(settings_path=tmp_path / "ai_failover_settings.json")
    factory = LLMFactory(store=store, transport=httpx.MockTransport(failover_transport))
    grader = DynamicLLMGrader(factory=factory)

    vbank = VocabBank(db_path=tmp_path / "vocab_failover.db")
    vbank.upsert_items(
        [
            {
                "entry_type": "word",
                "term": "mitigate",
                "ipa": "/ˈmɪt.ɪ.ɡeɪt/",
                "pos": "verb",
                "band_level": "Band 8",
                "module_focus": "both",
                "topic": "environment_climate",
                "en_meaning": "To make less severe.",
                "bn_meaning": "তীব্রতা কমানো",
                "band6_equivalent": "reduce",
                "collocations": ["mitigate climate risks"],
                "writing_example": "Wetlands help mitigate climate risks.",
                "speaking_example": "Trees mitigate summer heat.",
                "cloze_sentence": "Solar energy can ____ emissions.",
                "distractors": ["worsen", "ignore", "delay"],
            }
        ]
    )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_ai_store] = lambda: store
    app.dependency_overrides[get_grader] = lambda: grader
    app.dependency_overrides[get_vocab_bank] = lambda: vbank
    app.dependency_overrides[get_vocab_ollama] = lambda: grader

    client = TestClient(app)
    try:
        # Configure Groq backup key and Gemini primary key; leave OpenRouter unconfigured!
        client.put("/api/settings/ai", json={"provider": "groq", "api_key": "gsk_backup_key_1234", "model": "llama-3.3-70b-versatile"})
        put_cfg = client.put(
            "/api/settings/ai",
            json={
                "provider": "gemini",
                "api_key": "AIzaSyPrimaryRateLimitedKey1234",
                "model": "gemini-2.5-flash",
                "auto_failover_enabled": True,
                "failover_order": ["gemini", "openrouter", "groq", "ollama"],
            },
        )
        assert put_cfg.status_code == 200
        cfg = put_cfg.json()
        assert cfg["auto_failover_enabled"] is True
        assert cfg["failover_order"] == ["gemini", "openrouter", "groq", "ollama"]

        # 1 & 2. Primary Gemini 429 -> skips unconfigured OpenRouter -> succeeds on Groq!
        prompts = client.get("/api/writing/prompts").json()
        state["called_hosts"].clear()
        w_res = client.post(
            "/api/writing/evaluate",
            json={
                "prompt_id": prompts[0]["id"],
                "essay_text": "Modern cities must balance innovation and sustainability carefully. " * 35,
                "time_spent_seconds": 900,
            },
        )
        assert w_res.status_code == 200
        w_data = w_res.json()
        assert w_data["provider_used"] == "groq"
        assert w_data["model_used"] == "llama-3.3-70b-versatile"
        assert w_data["failover_events"] == ["gemini:429 -> groq:200"]
        assert "openrouter.ai" not in state["called_hosts"]

        # Vocab Active-Check also transparently fails over to Groq
        v_items = client.get("/api/vocab/items").json()["items"]
        v_res = client.post(
            "/api/vocab/active-check",
            json={"vocab_id": v_items[0]["id"], "user_sentence": "Urban forests mitigate climate risks effectively."},
        )
        assert v_res.status_code == 200
        assert v_res.json()["provider_used"] == "groq"
        assert v_res.json()["failover_events"] == ["gemini:429 -> groq:200"]

        # Chain test endpoint reports Gemini error, OpenRouter skipped, Groq ready
        chain_res = client.post("/api/settings/ai/test-chain")
        assert chain_res.status_code == 200
        chain_body = chain_res.json()
        by_prov = {r["provider"]: r for r in chain_body["results"]}
        assert by_prov["gemini"]["status"] == "error" and by_prov["gemini"]["status_code"] == 429
        assert by_prov["openrouter"]["status"] == "not_configured" and by_prov["openrouter"]["configured"] is False
        assert by_prov["groq"]["status"] == "ready" and by_prov["groq"]["ok"] is True

        # 3. Disable auto_failover_enabled -> HTTP 429 propagates immediately without calling Groq
        toggle_off = client.put("/api/settings/ai", json={"auto_failover_enabled": False})
        assert toggle_off.status_code == 200
        assert toggle_off.json()["auto_failover_enabled"] is False
        state["called_hosts"].clear()
        w_429 = client.post(
            "/api/writing/evaluate",
            json={
                "prompt_id": prompts[0]["id"],
                "essay_text": "Modern cities must balance innovation and sustainability carefully. " * 35,
                "time_spent_seconds": 900,
            },
        )
        assert w_429.status_code == 429
        assert "api.groq.com" not in state["called_hosts"]

        # 4. Re-enable auto_failover_enabled, simulate ALL providers returning 503 -> honest deterministic offline fallback
        client.put("/api/settings/ai", json={"auto_failover_enabled": True})
        state["mode"] = "all_503"
        w_off = client.post(
            "/api/writing/evaluate",
            json={
                "prompt_id": prompts[0]["id"],
                "essay_text": "Modern cities must balance innovation and sustainability carefully. " * 35,
                "time_spent_seconds": 900,
            },
        )
        assert w_off.status_code == 200
        w_off_data = w_off.json()
        assert w_off_data["provider_used"] == "deterministic_offline"
        assert any("gemini:503" in ev for ev in w_off_data["failover_events"])
        assert any("groq:503" in ev for ev in w_off_data["failover_events"])

        topics = client.get("/api/speaking/topics").json()
        sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
        sp_off = client.post(
            f"/api/speaking/sessions/{sess['id']}/turns",
            json={
                "part": 1,
                "question_text": topics[0]["part1_questions"][0],
                "transcript": "I organize my study timetable every evening using a dedicated calendar app.",
                "duration_seconds": 8.0,
                "input_mode": "audio",
            },
        )
        assert sp_off.status_code == 200
        assert sp_off.json()["provider_used"] == "deterministic_offline"
        assert any("gemini:503" in ev for ev in sp_off.json()["failover_events"])
    finally:
        app.dependency_overrides.clear()
