"""Dedicated FastAPI QA integration tests for IELTS Listening & Speaking modules."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import AIProviderUnavailableError
from app.application.speaking_service import SpeakingService
from app.infrastructure.content.listening_loader import load_listening_mocks, validate_listening_mock
from app.infrastructure.db import Base, get_db
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_speaking_service


class _OfflineOllamaGrader:
    async def check_health(self) -> dict:
        return {"online": False, "base_url": "http://127.0.0.1:11434", "models": [], "error": "offline"}

    async def grade_writing(self, **kwargs):
        raise AIProviderUnavailableError("Ollama offline")

    async def grade_speaking_turn(self, **kwargs):
        raise AIProviderUnavailableError("Ollama offline")


def _build_client() -> TestClient:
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

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_speaking_service] = lambda: SpeakingService(
        grader=_OfflineOllamaGrader(), stt=None
    )
    return TestClient(app)


def test_listening_40q_full_and_section_grading_with_ielts_variants():
    client = _build_client()
    try:
        tests = client.get("/api/listening/tests").json()
        assert len(tests) >= 5
        assert tests[0]["section_count"] == 4
        assert tests[0]["question_count"] == 40
        assert tests[0]["completed"] is False
        assert tests[0]["best_band"] is None

        detail = client.get(f"/api/listening/tests/{tests[0]['id']}").json()
        assert len(detail["sections"]) == 4
        # Ensure answer keys are never leaked to the exam runner
        for s in detail["sections"]:
            for q in s["questions"]:
                assert "accepted_answers" not in q

        # Submit Section 1 using real IELTS number-word, currency, case & article variants
        sec1_answers = {
            "1": "hartmann",
            "2": "OAK",
            "3": "gf48lr",
            "4": "thirty-eight",
            "5": "fifteen",
            "6": "£6",
            "7": "wednesday",
            "8": "Marcus",
            "9": "a padlock",
            "10": "three",
        }
        sec1_res = client.post(
            f"/api/listening/tests/{tests[0]['id']}/submit",
            json={"answers": sec1_answers, "time_spent_seconds": 360, "part_index": 0},
        )
        assert sec1_res.status_code == 200
        body = sec1_res.json()
        assert body["total_questions"] == 10
        assert body["correct_count"] == 10
        assert body["band_score"] == 9.0

        # Verify Best Band badge & completed flag update immediately after submit
        tests_after = client.get("/api/listening/tests").json()
        assert tests_after[0]["completed"] is True
        assert tests_after[0]["best_band"] == 9.0
        assert tests_after[0]["attempts_count"] == 1
    finally:
        app.dependency_overrides.clear()


def test_speaking_50_mocks_rejects_short_and_uses_honest_offline_fallback():
    client = _build_client()
    try:
        topics = client.get("/api/speaking/topics").json()
        assert len(topics) == 50
        seen_qs: set[str] = set()
        for t in topics:
            assert 4 <= len(t["part1_questions"]) <= 5
            assert len(t["part2_cue_card"]["bullets"]) == 4
            assert 1 <= len(t["part2_cue_card"].get("rounding_off_questions", [])) <= 2
            assert 4 <= len(t["part3_questions"]) <= 5
            for q in [
                *t["part1_questions"],
                t["part2_cue_card"]["prompt"],
                *t["part2_cue_card"]["rounding_off_questions"],
                *t["part3_questions"],
            ]:
                norm = q.strip().lower()
                assert norm not in seen_qs, f"Duplicate speaking question: {q}"
                seen_qs.add(norm)
        assert len(seen_qs) >= 550

        sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()

        # Must reject empty / <5 word stub answers honestly
        stub = client.post(
            f"/api/speaking/sessions/{sess['id']}/turns",
            json={
                "part": 1,
                "question_text": topics[0]["part1_questions"][0],
                "transcript": "yes good",
                "duration_seconds": 1.0,
                "input_mode": "audio",
            },
        )
        assert stub.status_code == 400

        # Valid spoken response when Ollama is offline -> transparent deterministic fallback (non-random)
        payload = {
            "part": 2,
            "question_text": topics[0]["part2_cue_card"]["prompt"],
            "transcript": (
                "Um I use a very good local IELTS app every morning because although I have a busy schedule, "
                "it helps me practice speaking and writing consistently. Actually, it tracks my words per minute "
                "and gives very important feedback on things I need to improve."
            ),
            "duration_seconds": 24.0,
            "input_mode": "audio",
        }
        r1 = client.post(f"/api/speaking/sessions/{sess['id']}/turns", json=payload)
        r2 = client.post(f"/api/speaking/sessions/{sess['id']}/turns", json=payload)
        assert r1.status_code == 200
        d1 = r1.json()
        d2 = r2.json()

        # Verify deterministic (identical scores on identical input — zero random numbers)
        assert d1["scores"] == d2["scores"]
        assert d1["evaluation_mode"] == "deterministic_offline_fallback"
        assert d1["metrics"]["filler_count"] >= 2  # um, actually
        assert d1["metrics"]["words_per_minute"] is not None
        assert len(d1["lexical_upgrades"]) >= 1
        assert "deterministic offline fallback" in d1["pronunciation_note"].lower()

        # Verify GET /api/speaking/topics reflects completion & best band immediately
        topics_after = client.get("/api/speaking/topics").json()
        assert topics_after[0]["completed"] is True
        assert topics_after[0]["best_band"] == d1["session_overall_band"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_listening_50_mock_generator_cli_validator_retry_and_loader(tmp_path: Path):
    """Verify the 50-mock CLI retries invalid Parts, saves validated mock_XX.json, and loads cleanly."""
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "generate_50_listening_mocks.py"
    spec = importlib.util.spec_from_file_location("gen_50_listening_cli", script_path)
    assert spec and spec.loader
    cli_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)

    assert len(cli_mod.BLUEPRINTS_50) == 50
    assert len({bp.short_title for bp in cli_mod.BLUEPRINTS_50}) == 50

    class _MockRetryingLLM:
        def __init__(self):
            self.calls_by_part: dict[int, int] = {}

        async def generate_json(self, *, model: str, system_prompt: str, user_prompt: str) -> dict:
            for p_num in (1, 2, 3, 4):
                if f"Part {p_num} Topic:" in user_prompt:
                    self.calls_by_part[p_num] = self.calls_by_part.get(p_num, 0) + 1
                    # Force Part 1 Attempt 1 to fail validation (answer missing from transcript) to prove auto-retry!
                    if p_num == 1 and self.calls_by_part[p_num] == 1:
                        return {
                            "part": 1,
                            "title": "Part 1: Faulty Draft (Q1–10)",
                            "context": "Faulty context for retry test.",
                            "script_turns": [
                                {"speaker": "Clerk", "text": "Hello welcome to the desk."},
                                {"speaker": "Guest", "text": "Hi I need a booking."},
                                {"speaker": "Clerk", "text": "Sure thing."},
                                {"speaker": "Guest", "text": "Thanks."},
                            ],
                            "questions": [
                                {
                                    "number": 1,
                                    "type": "FILL_BLANK",
                                    "prompt": "Broken question without word limit",
                                    "options": [],
                                    "accepted_answers": ["nonexistenttoken999"],
                                    "explanation": "Missing.",
                                }
                            ],
                        }
                    q_start = (p_num - 1) * 10 + 1
                    spk2 = "Guest" if p_num == 1 else ("Student" if p_num == 3 else "Lecturer")
                    spk1 = "Clerk" if p_num == 1 else ("Guide" if p_num == 2 else ("Tutor" if p_num == 3 else "Lecturer"))
                    turns = [
                        {"speaker": spk1, "text": f"Welcome to part {p_num}. The key code is alpha{p_num}, beta{p_num}, gamma{p_num}, delta{p_num}."},
                        {"speaker": spk2, "text": f"Thanks! We also verified epsilon{p_num}, zeta{p_num}, eta{p_num}, theta{p_num}, iota{p_num}, kappa{p_num}."},
                        {"speaker": spk1, "text": f"Please note the schedule was revised from 10 to 12 in part {p_num}."},
                        {"speaker": spk2, "text": f"Confirmed, we will record 12 for part {p_num}."},
                    ]
                    tokens = [f"alpha{p_num}", f"beta{p_num}", f"gamma{p_num}", f"delta{p_num}", f"epsilon{p_num}",
                              f"zeta{p_num}", f"eta{p_num}", f"theta{p_num}", f"iota{p_num}", f"kappa{p_num}"]
                    questions = []
                    for offset in range(10):
                        q_num = q_start + offset
                        if offset < 8:
                            questions.append(
                                {
                                    "number": q_num,
                                    "type": "FILL_BLANK",
                                    "prompt": f"Part {p_num} verified detail #{q_num}: ______ (ONE WORD ONLY)",
                                    "options": [],
                                    "accepted_answers": [tokens[offset]],
                                    "explanation": f"Speaker explicitly mentions {tokens[offset]} in Part {p_num}.",
                                }
                            )
                        else:
                            q_type = "MAP_LABEL" if p_num == 2 else ("MATCHING" if p_num == 3 else "MCQ")
                            questions.append(
                                {
                                    "number": q_num,
                                    "type": q_type,
                                    "prompt": f"Part {p_num} choice item #{q_num}: Which revised value applies?",
                                    "options": ["A. 10", "B. 12", "C. 15"],
                                    "accepted_answers": ["B", "B. 12"],
                                    "explanation": f"Speaker corrects 10 to 12 in Part {p_num}.",
                                }
                            )
                    return {
                        "part": p_num,
                        "title": f"Part {p_num}: Validated Mock Part (Q{q_start}–{q_start + 9})",
                        "context": f"You will hear an authentic IELTS Part {p_num} recording.",
                        "script_turns": turns,
                        "questions": questions,
                    }
            raise AssertionError(f"Unexpected prompt: {user_prompt}")

    llm = _MockRetryingLLM()
    bp6 = cli_mod.BLUEPRINTS_50[5]  # Mock 06
    mock_obj = await cli_mod.generate_single_mock(
        grader=llm,
        model="mock-model",
        bp=bp6,
        output_dir=tmp_path,
        max_retries=3,
    )
    assert llm.calls_by_part[1] == 2  # Proves Attempt 1 failed validation and Attempt 2 auto-repaired!
    assert (tmp_path / "mock_06.json").exists()
    assert validate_listening_mock(mock_obj) == []

    loaded = load_listening_mocks(mocks_dir=tmp_path, strict=True)
    assert len(loaded) == 1
    assert loaded[0]["slug"] == "listening-full-mock-06"
    assert sum(len(s["questions"]) for s in loaded[0]["sections_json"]) == 40
