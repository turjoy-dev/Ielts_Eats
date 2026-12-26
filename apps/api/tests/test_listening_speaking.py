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

        # One section is practice: it is counted, but it neither completes the test nor sets its band
        tests_after = client.get("/api/listening/tests").json()
        assert tests_after[0]["completed"] is False
        assert tests_after[0]["best_band"] is None
        assert tests_after[0]["attempts_count"] == 1
    finally:
        app.dependency_overrides.clear()


def test_speaking_50_mocks_rejects_short_and_uses_honest_offline_fallback():
    client = _build_client()
    try:
        topics = client.get("/api/speaking/topics?pool=full_mock").json()
        assert len(topics) == 50
        all_topics = client.get("/api/speaking/topics").json()
        assert len(all_topics) >= 65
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


def test_listening_dual_pool_strict_separation_hard_mode_and_cli_blueprints(tmp_path: Path):
    """Verify strict Pool A (full_mock) vs Pool B (practice_bank) separation, Hard Mode metadata, and CLI dry-run."""
    from app.infrastructure.question_bank_store import QuestionBankStore

    client = _build_client()
    try:
        full_mocks = client.get("/api/listening/tests?pool=full_mock").json()
        practice_tests = client.get("/api/listening/tests?pool=practice_bank").json()
        bad_pool = client.get("/api/listening/tests?pool=bogus_pool")
        assert bad_pool.status_code == 400

        assert len(full_mocks) >= 8
        assert len(practice_tests) >= 5
        assert all(t["pool_type"] == "full_mock" for t in full_mocks)
        assert all(t["pool_type"] == "practice_bank" for t in practice_tests)
        assert all(t["difficulty_tier"] == "hard_band9" for t in practice_tests)
        assert all(t["question_count"] == 40 and t["section_count"] == 4 for t in practice_tests)

        # Zero slug overlap between Pool A and Pool B
        mock_slugs = {t["slug"] for t in full_mocks}
        practice_slugs = {t["slug"] for t in practice_tests}
        assert mock_slugs.isdisjoint(practice_slugs)

        # Zero prompt overlap between Pool A and Pool B + no leaked answer keys
        mock_prompts: set[str] = set()
        for m in full_mocks:
            det = client.get(f"/api/listening/tests/{m['id']}").json()
            assert det["pool_type"] == "full_mock"
            for s in det["sections"]:
                for q in s["questions"]:
                    assert "accepted_answers" not in q
                    mock_prompts.add(q["prompt"].strip().lower())

        practice_prompts: set[str] = set()
        for p in practice_tests:
            det = client.get(f"/api/listening/tests/{p['id']}").json()
            assert det["pool_type"] == "practice_bank"
            assert det["difficulty_tier"] == "hard_band9"
            for s in det["sections"]:
                for q in s["questions"]:
                    assert "accepted_answers" not in q
                    norm_p = q["prompt"].strip().lower()
                    assert norm_p not in mock_prompts, f"Cross-pool prompt overlap: {q['prompt']}"
                    assert norm_p not in practice_prompts, f"Duplicate practice prompt: {q['prompt']}"
                    practice_prompts.add(norm_p)
        assert len(practice_prompts) >= 200

        # Submit Part 1 of Hard Practice 01 (Kowalski violin insurance) and confirm it is counted in its own pool only
        p1_id = practice_tests[0]["id"]
        sub = client.post(
            f"/api/listening/tests/{p1_id}/submit",
            json={
                "answers": {
                    "1": "Kowalski",
                    "2": "se108hy",
                    "3": "62500",
                    "4": "ironwood",
                    "5": "16",
                    "6": "B",
                    "7": "285",
                    "8": "350",
                    "9": "hygrometer",
                    "10": "Dalziel",
                },
                "time_spent_seconds": 410,
                "part_index": 0,
            },
        )
        assert sub.status_code == 200
        assert sub.json()["correct_count"] == 10
        assert sub.json()["band_score"] == 9.0

        practice_after = client.get("/api/listening/tests?pool=practice_bank").json()
        assert practice_after[0]["completed"] is False
        assert practice_after[0]["attempts_count"] == 1
        full_after = client.get("/api/listening/tests?pool=full_mock").json()
        assert all(m["attempts_count"] == 0 for m in full_after)
    finally:
        app.dependency_overrides.clear()

    # Verify QuestionBankStore bundles ONLY link to Pool A (full_mock)
    qb = QuestionBankStore(db_path=tmp_path / "qb_dual_pool.db")
    l_items = {row["id"]: row for row in qb.list_items("listening")["listening"]}
    for b in qb.list_bundles():
        lid = b.get("listening_test_id")
        if lid is not None:
            assert l_items[lid]["pool_type"] == "full_mock"

    # Verify CLI has 50 distinct non-overlapping PRACTICE_BLUEPRINTS_50 and --dry-run exits 0
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "generate_50_listening_mocks.py"
    spec = importlib.util.spec_from_file_location("gen_50_listening_dual_pool", script_path)
    assert spec and spec.loader
    cli_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)

    assert len(cli_mod.PRACTICE_BLUEPRINTS_50) == 50
    mock_titles = {bp.short_title for bp in cli_mod.BLUEPRINTS_50}
    practice_titles = {bp.short_title for bp in cli_mod.PRACTICE_BLUEPRINTS_50}
    assert len(practice_titles) == 50
    assert mock_titles.isdisjoint(practice_titles)
    assert cli_mod.main(["--pool", "practice_bank", "--difficulty", "hard_band9", "--dry-run"]) == 0


def test_speaking_dual_pool_strict_separation_50_plus_practice_and_mock_hub_isolation(tmp_path: Path):
    """Verify Speaking Pool A (50 full_mock) vs Pool B (practice_bank), 0 overlap, Mock Hub isolation & 50-set CLI."""
    from app.infrastructure.question_bank_store import QuestionBankStore

    client = _build_client()
    try:
        full_topics = client.get("/api/speaking/topics?pool=full_mock").json()
        practice_topics = client.get("/api/speaking/topics?pool=practice_bank").json()
        bad_pool = client.get("/api/speaking/topics?pool=invalid_pool")
        assert bad_pool.status_code == 400

        assert len(full_topics) == 50
        assert len(practice_topics) >= 15
        assert all(t["pool_type"] == "full_mock" for t in full_topics)
        assert all(t["pool_type"] == "practice_bank" for t in practice_topics)
        assert all(t["difficulty_tier"] == "hard_band9" for t in practice_topics)

        def _extract_qs(items: list[dict]) -> set[str]:
            out: set[str] = set()
            for t in items:
                p2 = t["part2_cue_card"]
                for q in [
                    *t["part1_questions"],
                    p2["prompt"],
                    *(p2.get("rounding_off_questions") or []),
                    *t["part3_questions"],
                ]:
                    out.add(str(q).strip().lower())
            return out

        full_qs = _extract_qs(full_topics)
        prac_qs = _extract_qs(practice_topics)
        assert full_qs.isdisjoint(prac_qs)
        assert len(prac_qs) >= 15 * 13  # 5 P1 + 1 P2 + 2 rounding + 5 P3 = 13 unique Qs per Hard Practice set

        # Verify Mock Exam Hub catalog links ONLY Pool A full_mock sets and reports live practice_counts across all 4 modules
        cat = client.get("/api/mock-bundles/catalog").json()
        assert cat["total_slots"] == 50
        assert cat["shard_counts"]["speaking"] == 50
        assert cat["practice_counts"]["listening"] >= 5
        assert cat["practice_counts"]["reading"] >= 5
        assert cat["practice_counts"]["writing"] >= 10
        assert cat["practice_counts"]["speaking"] >= 15
    finally:
        app.dependency_overrides.clear()

    # Verify QuestionBankStore bundles strictly reference Pool A full_mock speaking sets
    qb = QuestionBankStore(db_path=tmp_path / "qb_speaking_dual_pool.db")
    s_items = {row["id"]: row for row in qb.list_items("speaking")["speaking"]}
    for b in qb.list_bundles():
        sid = b.get("speaking_set_id")
        if sid is not None:
            assert s_items[sid]["pool_type"] == "full_mock"

    # Verify CLI has 50 distinct non-overlapping SPEAKING_PRACTICE_BLUEPRINTS_50 & --dry-run exits 0
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "generate_50_speaking_practice.py"
    spec = importlib.util.spec_from_file_location("gen_50_speaking_practice", script_path)
    assert spec and spec.loader
    cli_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)

    cli_mod._verify_blueprints_invariants()
    assert len(cli_mod.SPEAKING_PRACTICE_BLUEPRINTS_50) == 50
    assert cli_mod.main(["--start", "1", "--end", "50", "--dry-run"]) == 0
