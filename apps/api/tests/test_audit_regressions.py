"""Regression tests covering critical bugs fixed by the 8-Agent Engineering Audit."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.writing_service import count_words
from app.domain.acoustics import analyze_speech, deterministic_speaking_fallback
from app.domain.annotations import find_exact_excerpt, verify_line_annotations
from app.domain.grading import grade_objective_question
from app.domain.scoring import compute_overall_band, compute_weighted_writing_band, round_ielts_band
from app.domain.sm2 import compute_sm2, deterministic_active_check
from app.domain.writing_fallback import deterministic_writing_fallback
from app.infrastructure.db import Base, ensure_indexes
from app.infrastructure.llm_factory import AISettingsStore
from app.infrastructure.llm_prompts import extract_json_block
from app.infrastructure.local_file_parser import MAX_IMPORT_FILE_BYTES, extract_text_from_upload, sanitize_upload_filename
from app.infrastructure.open_sources import OpenSourceFetchError, _normalize_https_url
from app.main import app


def test_domain_scoring_and_grading_audit_regressions():
    # BUG-DM-02: NaN must never become Band 9.0; weighted writing clamps out-of-range inputs
    assert round_ielts_band(float("nan")) == 0.0
    assert compute_overall_band([float("nan"), 7.0, 7.0, 7.0]) == 0.0
    assert compute_weighted_writing_band(15.0, 9.0) == 9.0
    assert compute_weighted_writing_band(-5.0, 6.0) == 4.0

    # BUG-DM-01: decimal variants, spoken number spans, strict MCQ option body matching
    assert grade_objective_question("12.50", ["12.5"], "FILL_BLANK")
    assert grade_objective_question(".5", ["0.5"], "FILL_BLANK")
    assert not grade_objective_question("35", ["3.5"], "FILL_BLANK")
    assert grade_objective_question("platform four", ["platform 4"], "FILL_BLANK")
    assert grade_objective_question("three point five", ["3.5"], "FILL_BLANK")
    assert not grade_objective_question("Only before noon", ["Only after noon"], "MCQ")


def test_annotations_acoustics_sm2_and_writing_guards_regressions():
    # BUG-DM-04: no mid-word short match ('er' in 'Modern'), smart-quote tolerant verbatim slice
    source = "Modern commuters don’t always notice “rapid” transit improvements."
    assert find_exact_excerpt(source, "er") is None
    assert find_exact_excerpt(source, "..") is None
    verified = verify_line_annotations(
        source,
        [
            {"original": "don't always notice", "issue_type": "style", "comment": "Use formal tone", "suggested": "rarely observe"},
            {"original": "er", "issue_type": "filler", "comment": "bogus", "suggested": ""},
        ],
    )
    assert len(verified) == 1
    assert verified[0]["original_excerpt"] == "don’t always notice"

    # BUG-DM-05: standalone apostrophes must NOT bypass <5 word Speaking guard; word boundaries in lexical upgrades
    metrics = analyze_speech("' ' ' ' ' '", duration_seconds=float("nan"))
    assert metrics.word_count == 0
    venice_transcript = "I visited Venice last summer and I walked along the historic canals with my family."
    fb = deterministic_speaking_fallback(
        part=1,
        question_text="Describe Venice.",
        transcript=venice_transcript,
        metrics=analyze_speech(venice_transcript, 15.0).to_dict(),
    )
    assert "Venice" in fb["suggested_answer"] or "I visited" in fb["suggested_answer"]
    assert "i visited" not in fb["suggested_answer"]

    # BUG-DM-06 & BUG-DM-07: underscore-only strings must NOT count as words; empty prompt_text must not crash
    assert count_words("___ ___ ___ " * 20) == 0
    essay = (
        "Governments should invest in reliable public transport because clean rail networks reduce traffic congestion and lower urban air pollution over time. "
        * 4
    )
    offline, _note = deterministic_writing_fallback(
        task_type="TASK_2",
        prompt_text="   ",
        essay_text=essay,
        word_count=count_words(essay),
        min_words=250,
    )
    assert offline.task_achievement > 0 and offline.coherence_cohesion > 0

    # BUG-DM-03: SM-2 clamps ease_factor >= 1.3 BEFORE interval calculation and outputs UTC +00:00
    sm2_res = compute_sm2(quality=4, repetitions=2, interval_days=6, ease_factor=0.5)
    assert sm2_res.ease_factor >= 1.3
    assert sm2_res.interval_days >= math.floor(6 * 1.3)
    assert sm2_res.next_review_at.endswith("+00:00")
    chk = deterministic_active_check(
        term="",
        pos="noun",
        collocations=[""],
        writing_example="Example sentence.",
        bn_meaning="উদাহরণ",
        user_sentence="Any random sentence here.",
    )
    assert chk["term_used"] is False
    assert chk["matched_collocations"] == []


def test_llm_json_extraction_and_clear_api_key_regression(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # BUG-DM-12: strip <think>...</think> blocks and recover trailing commas
    raw = '<think>Let me grade this carefully {"draft": 1}</think>\n```json\n{"overall_band": 7.5, "summary": "Strong",}\n```'
    parsed = extract_json_block(raw)
    assert parsed["overall_band"] == 7.5
    assert parsed["summary"] == "Strong"

    # BUG-DM-13: clearing an API key persists api_key_cleared=True instead of resurrecting .env key
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret-key-12345")
    settings_file = tmp_path / "ai_settings.json"
    store = AISettingsStore(settings_path=settings_file)
    store.update_settings(provider="gemini", clear_api_key=True)
    raw_saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert raw_saved["providers"]["gemini"]["api_key_cleared"] is True
    assert store.load_raw()["providers"]["gemini"]["api_key"] == ""


def test_security_upload_ssrf_and_db_index_regressions(tmp_path: Path):
    # BUG-BE-06: sanitize path traversal & enforce 5 MB file upload cap
    assert sanitize_upload_filename("../../etc/passwd") == "passwd"
    assert sanitize_upload_filename(r"C:\Windows\System32\evil.pdf") == "evil.pdf"
    with pytest.raises(ValueError, match="5 MB"):
        extract_text_from_upload("huge.txt", b"a" * (MAX_IMPORT_FILE_BYTES + 1))

    # BUG-BE-05: reject non-HTTPS, credentials, and non-allowlisted SSRF hosts
    with pytest.raises(OpenSourceFetchError):
        _normalize_https_url("http://en.wikipedia.org/wiki/Test", source="wikipedia")
    with pytest.raises(OpenSourceFetchError):
        _normalize_https_url("https://user:pass@en.wikipedia.org/wiki/Test", source="wikipedia")
    with pytest.raises(OpenSourceFetchError):
        _normalize_https_url("https://169.254.169.254/latest/meta-data/", source="wikipedia")

    # BUG-ARCH-01: ensure_indexes() runs idempotently on fresh SQLite engines
    test_db = tmp_path / "idx_test.db"
    eng = create_engine(f"sqlite:///{test_db}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    ensure_indexes(eng)
    ensure_indexes(eng)  # second run must be idempotent
    eng.dispose()


def test_global_unhandled_exception_handler_hides_raw_tracebacks():
    # Agent 08 hardening: unhandled exceptions return clean JSON 500 with error_id and NO traceback
    from fastapi import FastAPI
    from app.main import unhandled_exception_handler

    probe = FastAPI()
    probe.add_exception_handler(Exception, unhandled_exception_handler)

    @probe.get("/boom")
    def boom():
        raise RuntimeError("secret-internal-sql-details")

    client = TestClient(probe, raise_server_exceptions=False)
    resp = client.get("/boom")
    assert resp.status_code == 500
    body = resp.json()
    assert "error_id" in body and len(body["error_id"]) == 10
    assert "secret-internal-sql-details" not in resp.text
    assert "Traceback" not in resp.text


@pytest.mark.asyncio
async def test_mock_gen_common_backoff_and_paraphrase_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # BUG-BE-10: RFC-7231 Retry-After parsing, max_delay clamping, 401 no-retry, token-boundary n-gram check
    import sys

    scripts_dir = Path(__file__).resolve().parents[3] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from _mock_gen_common import (
        call_with_rate_limit_backoff,
        check_reading_paraphrase_authenticity,
        parse_retry_after_seconds,
    )
    from app.application.ports import AIProviderAuthError, AIProviderRateLimitError

    assert parse_retry_after_seconds(RuntimeError("HTTP 429 retry-after: 12")) == 12.0
    assert parse_retry_after_seconds(RuntimeError("HTTP 429 retry-after: NaN")) is None

    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("asyncio.sleep", fake_sleep)

    attempts = {"n": 0}

    async def flaky_429() -> str:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise AIProviderRateLimitError("Rate limit hit; Retry-After: 99999", provider="gemini")
        return "ok"

    res = await call_with_rate_limit_backoff(flaky_429, max_rate_retries=2, max_delay=5.0)
    assert res == "ok"
    assert len(slept) == 1 and slept[0] <= 6.0  # clamped to max_delay (5.0) + jitter (<=0.75)

    # 401 Auth errors must NOT retry
    auth_calls = {"n": 0}

    async def bad_auth() -> str:
        auth_calls["n"] += 1
        raise AIProviderAuthError("Invalid key", provider="gemini")

    with pytest.raises(AIProviderAuthError):
        await call_with_rate_limit_backoff(bad_auth, max_rate_retries=3)
    assert auth_calls["n"] == 1

    # Token-boundary n-gram check: partial word boundaries must NOT falsely trigger
    passage = {
        "paragraphs": [{"label": "A", "text": "Premodern urban transit systems evolved gradually across coastal cities worldwide."}],
        "questions": [{"number": 1, "type": "TFNG", "prompt": "Modern urban transit systems evolved gradually across coastal regions."}],
    }
    assert check_reading_paraphrase_authenticity(passage) == []


def test_vocab_course_start_date_and_cloze_zero_leak_regression(tmp_path: Path):
    # BUG-BE-04: invalid start_date rejected upfront; optionless Cloze never leaks target word or inflections
    import shutil
    from app.application.vocab_course_service import VocabCourseService, _safe_blank_sentence
    from app.infrastructure.content.vocab_bank import VOCAB_DB_PATH

    db_path = tmp_path / "vocab_regression.db"
    shutil.copyfile(VOCAB_DB_PATH, db_path)
    svc = VocabCourseService(db_path=db_path)

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        svc.setup_course(user_id="test-u", duration_days=7, target_total_words=70, start_date="not-a-date")

    overview = svc.setup_course(user_id="test-u", duration_days=7, target_total_words=70, start_date="2026-12-01")
    assert overview["plan"]["duration_days"] == 7
    day1 = svc.get_day_words(user_id="test-u", day_number=1)
    assert day1["total_words"] == 10
    word_ids = [w["vocab_id"] for w in day1["words"][:6]]
    marked = svc.mark_words_learned(user_id="test-u", day_number=1, vocab_ids=word_ids, learned=True)
    assert marked["day_learned_count"] == 6

    # Verify blank sanitizer masks exact term AND inflected forms (no answer leak)
    sanitized = _safe_blank_sentence(
        "Policymakers mitigated urban flooding while mitigating coastal erosion.",
        "mitigate",
        1,
        pos="verb",
    )
    assert "mitigat" not in sanitized.lower()
    assert "___1___" in sanitized


def test_profile_target_band_sync_to_study_profile_regression(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # BUG-FLOW-03: PUT /api/profile must sync target_band to StudyProfile for Dashboard & Planner
    from app.infrastructure.db import get_db
    from app.infrastructure.seed_data import seed_database

    test_db = tmp_path / "profile_sync.db"
    eng = create_engine(f"sqlite:///{test_db}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    TestSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with TestSession() as s:
        seed_database(s)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        resp = client.put("/api/profile", json={"full_name": "Audit Learner", "target_band": 8.0})
        assert resp.status_code == 200
        overview = client.get("/api/analytics/overview").json()
        assert overview["target_band"] == 8.0
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()

