"""Integration tests for FastAPI endpoints using an in-memory SQLite DB & fake AI grader."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.content_factory import ContentFactoryService
from app.application.ports import SpeakingGradeResult, WritingAnnotation, WritingGradeResult
from app.application.speaking_service import SpeakingService
from app.application.writing_service import WritingService
from app.infrastructure.db import Base, get_db
from app.infrastructure.question_bank_store import QuestionBankStore
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import (
    get_factory_service,
    get_qb_store,
    get_speaking_service,
    get_writing_service,
)


class _FakeLLMGrader:
    async def check_health(self) -> dict:
        return {"online": True, "base_url": "http://fake", "models": ["gemma4:e4b"], "error": None}

    async def grade_writing(self, **kwargs) -> WritingGradeResult:
        return WritingGradeResult(
            task_achievement=7.0,
            coherence_cohesion=7.0,
            lexical_resource=6.5,
            grammatical_range=6.5,
            summary_feedback="Clear position with well-structured paragraphs.",
            strengths=["Clear thesis", "Good paragraphing"],
            improvements=["Vary complex clauses"],
            annotations=[
                WritingAnnotation(
                    original="very big problem",
                    issue="Informal collocation",
                    suggestion="pressing structural challenge",
                    category="Vocabulary",
                )
            ],
            band8_rewrite="Artificial intelligence presents both disruption and opportunity...",
            model_used="fake-model",
        )

    async def grade_speaking_turn(self, **kwargs) -> SpeakingGradeResult:
        return SpeakingGradeResult(
            fluency_coherence=7.0,
            lexical_resource=6.5,
            grammatical_range=6.5,
            pronunciation_estimated=7.0,
            feedback="Natural pacing with minor filler usage.",
            suggested_answer="I rely heavily on my laptop for organizing my study schedule.",
            model_used="fake-model",
        )


def _make_test_client(tmp_path: Path) -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    seed_database(db)
    db.close()

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    fake = _FakeLLMGrader()
    isolated_qb = QuestionBankStore(db_path=tmp_path / "isolated_question_bank.db")
    isolated_factory = ContentFactoryService(ollama=fake, qb_store=isolated_qb)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_writing_service] = lambda: WritingService(grader=fake)
    app.dependency_overrides[get_speaking_service] = lambda: SpeakingService(grader=fake, stt=None)
    app.dependency_overrides[get_qb_store] = lambda: isolated_qb
    app.dependency_overrides[get_factory_service] = lambda: isolated_factory
    return TestClient(app)


def test_full_platform_endpoints_flow(tmp_path: Path):
    client = _make_test_client(tmp_path)

    # 1. Dashboard & seeded catalog
    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert dash.json()["profile"]["target_band"] == 7.5

    # 2. Writing evaluate
    prompts = client.get("/api/writing/prompts").json()
    assert len(prompts) >= 5
    w_resp = client.post(
        "/api/writing/evaluate",
        json={
            "prompt_id": prompts[0]["id"],
            "essay_text": "Artificial intelligence is transforming modern workplaces across many industries. " * 25,
            "time_spent_seconds": 1200,
        },
    )
    assert w_resp.status_code == 200
    w_data = w_resp.json()
    assert w_data["scores"]["overall_band"] == 7.0  # (7.0+7.0+6.5+6.5)/4 = 6.75 -> 7.0
    assert len(w_data["annotations"]) == 1

    # 3. Speaking session + reject <5-word stub + valid turn evaluation
    topics = client.get("/api/speaking/topics").json()
    assert len(topics) >= 5
    sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
    short_resp = client.post(
        f"/api/speaking/sessions/{sess['id']}/turns",
        json={
            "part": 1,
            "question_text": topics[0]["part1_questions"][0],
            "transcript": "hello yes",
            "duration_seconds": 1.0,
            "input_mode": "audio",
        },
    )
    assert short_resp.status_code == 400
    turn_resp = client.post(
        f"/api/speaking/sessions/{sess['id']}/turns",
        json={
            "part": 1,
            "question_text": topics[0]["part1_questions"][0],
            "transcript": "I rely on my laptop every morning to plan my studies and practice English.",
            "duration_seconds": 8.0,
            "input_mode": "audio",
        },
    )
    assert turn_resp.status_code == 200
    t_data = turn_resp.json()
    assert t_data["scores"]["overall_band"] == 7.0
    assert t_data["metrics"]["word_count"] == 14
    assert "pronunciation_note" in t_data

    # 4. Reading CBT submit (Full 40Q + Part-by-Part)
    r_tests = client.get("/api/reading/tests").json()
    assert r_tests[0]["question_count"] == 40
    r_detail = client.get(f"/api/reading/tests/{r_tests[0]['id']}").json()
    # Ensure answer keys were stripped from exam delivery
    assert "accepted_answers" not in r_detail["passages"][0]["questions"][0]
    r_sub = client.post(
        f"/api/reading/tests/{r_tests[0]['id']}/submit",
        json={"answers": {"1": "FALSE", "2": "TRUE", "6": "2.4", "9": "silt"}, "time_spent_seconds": 600, "part_index": 0},
    )
    assert r_sub.status_code == 200
    assert r_sub.json()["total_questions"] == 13
    assert r_sub.json()["correct_count"] == 4

    # 5. Listening CBT submit (Full 40Q + Section-by-Section)
    l_tests = client.get("/api/listening/tests").json()
    assert l_tests[0]["question_count"] == 40
    l_sub = client.post(
        f"/api/listening/tests/{l_tests[0]['id']}/submit",
        json={"answers": {"1": "hartmann", "2": "oak", "4": "38", "5": "15"}, "time_spent_seconds": 400, "part_index": 0},
    )
    assert l_sub.status_code == 200
    assert l_sub.json()["total_questions"] == 10
    assert l_sub.json()["correct_count"] == 4

    # 6. Factory Inventory Stats (verify >=30 Writing, 30 Speaking, 40Q Reading & 40Q Listening)
    stats = client.get("/api/factory/stats").json()
    initial_writing_count = stats["writing"]["total_prompts"]
    assert initial_writing_count >= 30
    assert stats["speaking"]["total_topics"] == 50
    assert stats["reading"]["full_40q_tests"] >= 1
    assert stats["listening"]["full_40q_tests"] >= 1

    # 7. Strict JSON Importer (accept valid, reject malformed)
    bad_imp = client.post("/api/factory/import", json={"module": "writing", "data": {"title": "x"}})
    assert bad_imp.status_code == 400
    good_imp = client.post(
        "/api/factory/import",
        json={
            "module": "writing",
            "data": {
                "task_type": "TASK_2",
                "exam_track": "Academic",
                "category": "Opinion",
                "title": "Custom Imported Essay Prompt",
                "prompt_text": "Should public universities provide completely free tuition to all citizens? Write at least 250 words.",
                "min_words": 250,
                "recommended_minutes": 40,
            },
        },
    )
    assert good_imp.status_code == 200
    assert client.get("/api/factory/stats").json()["writing"]["total_prompts"] == initial_writing_count + 1

    # 8. Full 4-Module Mock Exam tracker
    fm = client.post(
        "/api/mock-exams",
        json={"title": "Full Timed Mock #1", "listening_band": 7.5, "reading_band": 7.0, "writing_band": 6.5, "speaking_band": 7.0},
    )
    assert fm.status_code == 200
    assert fm.json()["status"] == "completed"
    assert fm.json()["overall_band"] == 7.0

    # 9. Dashboard reflects all 4 completed modules
    dash_after = client.get("/api/dashboard").json()
    assert dash_after["counts"]["writing"] == 1
    assert dash_after["counts"]["speaking"] == 1
    assert dash_after["counts"]["reading"] == 1
    assert dash_after["counts"]["listening"] == 1
    assert dash_after["estimated_overall"] is not None

    app.dependency_overrides.clear()
