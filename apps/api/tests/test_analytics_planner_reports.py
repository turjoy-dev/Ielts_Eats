"""Unit & integration tests for Analytics, Substring-Verified Line Annotations, Report History & Adaptive Planner."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.local_day import local_today
from app.application.analytics_service import compute_consecutive_streak
from app.application.ports import AIProviderUnavailableError
from app.application.speaking_service import SpeakingService
from app.application.writing_service import WritingService
from app.domain.annotations import verify_line_annotations
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.db import Base, get_db
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_speaking_service, get_writing_service
from app.presentation.routers.vocab import get_vocab_bank


class _OfflineGrader:
    async def check_health(self) -> dict:
        return {"online": False, "models": [], "error": "offline in sprint 1 test"}

    async def grade_writing(self, **kwargs):
        raise AIProviderUnavailableError("Offline provider", status_code=503)

    async def grade_speaking_turn(self, **kwargs):
        raise AIProviderUnavailableError("Offline provider", status_code=503)


def test_consecutive_streak_and_substring_annotation_verification():
    today = date(2026, 12, 5)
    assert compute_consecutive_streak(set(), today=today) == 0
    assert compute_consecutive_streak({"2026-12-05", "2026-12-04", "2026-12-03"}, today=today) == 3
    assert compute_consecutive_streak({"2026-12-04", "2026-12-03", "2026-12-01"}, today=today) == 2
    assert compute_consecutive_streak({"2026-12-01"}, today=today) == 0

    essay = "Rapid urbanization creates a Very Big challenge for kids in crowded cities."
    verified = verify_line_annotations(
        essay,
        [
            {
                "original_excerpt": "very big",
                "issue_type": "Vocabulary",
                "explanation": "Informal intensifier.",
                "suggested_fix": "substantial",
                "band9_alternative": "formidable",
            },
            {
                "original_excerpt": "this quote was hallucinated by the AI",
                "issue_type": "grammar",
                "explanation": "Should be dropped.",
                "suggested_fix": "none",
                "band9_alternative": "none",
            },
        ],
    )
    assert len(verified) == 1
    assert verified[0]["original_excerpt"] == "Very Big"  # exact verbatim casing recovered
    assert verified[0]["original_excerpt"] in essay
    assert verified[0]["issue_type"] == "lexical"


def test_analytics_reports_and_adaptive_planner_end_to_end(tmp_path: Path):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = SessionMaker()
    seed_database(db)
    db.close()

    def override_db():
        s = SessionMaker()
        try:
            yield s
        finally:
            s.close()

    vbank = VocabBank(db_path=tmp_path / "sprint1_vocab.db")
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
                "en_meaning": "Make less severe.",
                "bn_meaning": "প্রশমিত করা",
                "band6_equivalent": "reduce",
                "collocations": ["mitigate climate risks"],
                "writing_example": "Parks mitigate urban heat.",
                "speaking_example": "Trees mitigate summer heat.",
                "cloze_sentence": "Wetlands ____ floods.",
                "distractors": ["worsen", "ignore", "delay"],
            }
        ]
    )

    offline = _OfflineGrader()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_writing_service] = lambda: WritingService(grader=offline)
    app.dependency_overrides[get_speaking_service] = lambda: SpeakingService(grader=offline, stt=None)
    app.dependency_overrides[get_vocab_bank] = lambda: vbank

    client = TestClient(app)
    try:
        # 1. Clean empty-state analytics (zero fake points, zero fake streak)
        empty = client.get("/api/analytics/overview").json()
        assert empty["overall_band"] is None
        assert empty["total_attempts"] == 0
        assert empty["band_trend"] == []
        assert empty["streak"]["current_streak_days"] == 0
        assert empty["recent_activity"] == []

        # 2. Customize daily goal -> persists
        g_upd = client.put("/api/analytics/goal", json={"daily_goal_sessions": 3, "daily_minutes": 60, "target_band": 8.0})
        assert g_upd.status_code == 200
        assert g_upd.json()["daily_goal_sessions"] == 3

        # 3. Grade Writing essay & Speaking turn -> verify substring line_annotations + Report History
        prompts = client.get("/api/writing/prompts").json()
        essay_text = (
            "Artificial intelligence has a very big impact on kids and modern workers across global cities. "
            "However, although automation changes clerical tasks, governments must invest in lifelong training "
            "programs so citizens adapt smoothly and productivity benefits are shared fairly across society.\n\n"
            "Furthermore, transparent regulation ensures ethical deployment while preserving meaningful employment."
        )
        w_res = client.post(
            "/api/writing/evaluate",
            json={"prompt_id": prompts[0]["id"], "essay_text": essay_text, "time_spent_seconds": 900},
        )
        assert w_res.status_code == 200
        w_body = w_res.json()
        assert len(w_body["line_annotations"]) >= 1
        for la in w_body["line_annotations"]:
            assert la["original_excerpt"] in essay_text
            assert la["issue_type"] in {"grammar", "lexical", "coherence", "task"}
        assert len(w_body["band9_model_rewrite"]) >= 30

        topics = client.get("/api/speaking/topics").json()
        sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
        sp_transcript = (
            "Um I think studying every morning is very good for building daily focus because although my schedule is busy, "
            "it really helps me organize things consistently."
        )
        sp_res = client.post(
            f"/api/speaking/sessions/{sess['id']}/turns",
            json={
                "part": 1,
                "question_text": topics[0]["part1_questions"][0],
                "transcript": sp_transcript,
                "duration_seconds": 14.0,
                "input_mode": "audio",
            },
        )
        assert sp_res.status_code == 200
        sp_body = sp_res.json()
        assert len(sp_body["line_annotations"]) >= 1
        for la in sp_body["line_annotations"]:
            assert la["original_excerpt"] in sp_transcript

        # 4. Report History & Detail endpoints return saved Writing & Speaking reports
        hist = client.get("/api/reports/history?module=all").json()
        assert len(hist) == 2
        w_rep = client.get(f"/api/reports/writing/{w_body['id']}").json()
        assert w_rep["submitted_text"] == essay_text.strip()
        assert len(w_rep["line_annotations"]) >= 1
        s_rep = client.get(f"/api/reports/speaking/{sp_body['id']}").json()
        assert s_rep["submitted_text"] == sp_transcript

        # 5. Live Analytics now reflects real attempts, 0.5-rounded overall band, streak >= 1
        ov = client.get("/api/analytics/overview").json()
        assert ov["total_attempts"] == 2
        assert ov["overall_band"] is not None
        assert (ov["overall_band"] * 2).is_integer()  # valid 0.5-band rounding
        assert len(ov["band_trend"]) == 2
        assert ov["streak"]["current_streak_days"] >= 1
        assert ov["streak"]["today_completed_sessions"] >= 2
        assert ov["weakest_area"]["current_band"] is not None

        # 6. Adaptive Planner Profile + Generate Roadmap + Toggle Task Persistence
        future_date = (local_today() + timedelta(days=21)).isoformat()
        prof = client.put(
            "/api/planner/profile",
            json={"target_band": 8.0, "exam_date": future_date, "daily_minutes": 60},
        ).json()
        assert prof["target_band"] == 8.0
        assert prof["days_until_exam"] == 21

        gen = client.post("/api/planner/generate").json()
        assert gen["has_roadmap"] is True
        assert len(gen["roadmap_weeks"]) >= 3
        assert len(gen["today_tasks"]) >= 1
        assert any(t["module"] == "mock-exam" for wk in gen["roadmap_weeks"] for t in wk["tasks"])

        first_task_id = gen["today_tasks"][0]["id"]
        toggled = client.post(f"/api/planner/tasks/{first_task_id}/toggle").json()
        assert toggled["completed"] is True

        reloaded_today = client.get("/api/planner/today").json()
        assert reloaded_today["overall_progress"]["completed"] == 1
    finally:
        app.dependency_overrides.clear()
