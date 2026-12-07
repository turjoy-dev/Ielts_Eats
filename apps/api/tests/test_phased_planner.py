from __future__ import annotations

import asyncio
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.planner_service import PlannerService
from app.infrastructure.db import Base, get_db
from app.infrastructure.models import (
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    SpeakingTopic,
    StudyProfile,
    WritingPrompt,
    WritingSubmission,
)
from app.presentation.routers import api as api_router_mod
from app.presentation.routers.vocab import get_vocab_bank


def _make_memory_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal, engine


def _seed_minimal_content(db) -> tuple[int, int, int, int]:
    rt = ReadingTest(
        slug="diag-reading-test",
        title="Diag Reading",
        exam_track="Academic",
        passages_json=[],
    )
    lt = ListeningTest(
        slug="diag-listening-test",
        title="Diag Listening",
        sections_json=[],
    )
    wp = WritingPrompt(
        slug="diag-writing-prompt",
        title="Diag Writing",
        task_type="TASK_2",
        exam_track="Academic",
        category="Education",
        prompt_text="Discuss.",
        min_words=250,
    )
    st = SpeakingTopic(
        slug="diag-speaking-topic",
        title="Diag Speaking",
        category="Education",
    )
    db.add_all([rt, lt, wp, st])
    db.commit()
    return rt.id, lt.id, wp.id, st.id


def _make_writing_submission(prompt_id: int, band: float, created_at: datetime) -> WritingSubmission:
    return WritingSubmission(
        prompt_id=prompt_id,
        essay_text="Academic essay response text.",
        word_count=260,
        task_achievement=band,
        coherence_cohesion=band,
        lexical_resource=band,
        grammatical_range=band,
        overall_band=band,
        summary_feedback="Evaluated",
        model_used="test",
        created_at=created_at,
    )


def test_pending_diagnostic_honesty_never_fabricates_baseline():
    SessionLocal, engine = _make_memory_session()
    svc = PlannerService()
    with SessionLocal() as db:
        ov_empty = svc.get_phased_overview(db)
        assert ov_empty["diagnostic_status"] == "pending"
        assert ov_empty["module_completion"] == {
            "listening": False,
            "reading": False,
            "writing": False,
            "speaking": False,
        }
        assert ov_empty["baseline_bands"]["overall"] is None
        assert ov_empty["current_bands"]["overall"] is None
        assert ov_empty["checkpoint_gate"]["status"] == "not_started"

        # Seed only 2 of 4 modules -> MUST remain pending
        rt_id, lt_id, _, _ = _seed_minimal_content(db)
        db.add(
            ListeningAttempt(
                test_id=lt_id,
                answers_json={},
                results_json=[],
                correct_count=30,
                total_questions=40,
                band_score=7.0,
            )
        )
        db.add(
            ReadingAttempt(
                test_id=rt_id,
                answers_json={},
                results_json=[],
                correct_count=27,
                total_questions=40,
                band_score=6.5,
            )
        )
        db.commit()

        ov_partial = svc.get_phased_overview(db)
        assert ov_partial["diagnostic_status"] == "pending"
        assert ov_partial["module_completion"] == {
            "listening": True,
            "reading": True,
            "writing": False,
            "speaking": False,
        }
        assert ov_partial["baseline_bands"]["listening"] == 7.0
        assert ov_partial["baseline_bands"]["reading"] == 6.5
        assert ov_partial["baseline_bands"]["writing"] is None
        assert ov_partial["baseline_bands"]["overall"] is None
    engine.dispose()


def test_phase01_weak_module_weighting_and_self_practice_autocredit(tmp_path: Path):
    SessionLocal, engine = _make_memory_session()
    svc = PlannerService()
    start_day = date(2026, 5, 1)

    # Create an isolated temporary vocab.db with 2 completed vocab test sessions in window
    fake_vocab_db = tmp_path / "vocab.db"
    conn = sqlite3.connect(fake_vocab_db)
    conn.execute("CREATE TABLE vocab_test_sessions (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
    conn.execute("INSERT INTO vocab_test_sessions (created_at) VALUES (?)", ("2026-05-02T10:00:00+00:00",))
    conn.execute("INSERT INTO vocab_test_sessions (created_at) VALUES (?)", ("2026-05-03T11:00:00+00:00",))
    conn.commit()
    conn.close()

    class _StubVocabBank:
        db_path = fake_vocab_db

    with SessionLocal() as db:
        db.add(StudyProfile(target_band=8.0, daily_minutes=60, daily_goal_sessions=2))
        rt_id, lt_id, wp_id, st_id = _seed_minimal_content(db)

        # Diagnostic baseline via 4 module attempts: Writing (5.5) & Speaking (6.0) are the 2 weakest
        pre_diag_ts = datetime(2026, 4, 29, 12, 0, tzinfo=timezone.utc)
        db.add(
            ListeningAttempt(
                test_id=lt_id,
                answers_json={},
                results_json=[],
                correct_count=33,
                total_questions=40,
                band_score=7.5,
                created_at=pre_diag_ts,
            )
        )
        db.add(
            ReadingAttempt(
                test_id=rt_id,
                answers_json={},
                results_json=[],
                correct_count=30,
                total_questions=40,
                band_score=7.0,
                created_at=pre_diag_ts,
            )
        )
        db.add(_make_writing_submission(wp_id, 5.5, pre_diag_ts))
        db.add(
            SpeakingSession(
                topic_id=st_id,
                status="completed",
                overall_band=6.0,
                created_at=pre_diag_ts,
            )
        )
        db.commit()

        ov = asyncio.run(
            svc.generate_phased_plan(db, vocab_bank=_StubVocabBank(), grader=None, start_date_override=start_day)
        )
        assert ov["diagnostic_status"] == "completed"
        assert ov["baseline_bands"]["overall"] == 6.5
        assert ov["band_gaps"] == {"listening": 0.5, "reading": 1.0, "writing": 2.5, "speaking": 2.0}

        phase = ov["active_phase"]
        assert phase is not None
        assert phase["phase_code"] == "Phase-01"
        assert phase["focus_modules"] == ["writing", "speaking"]
        assert phase["weekly_quotas"] == {
            "writing": 4,
            "speaking": 4,
            "reading": 2,
            "listening": 2,
            "vocabulary": 5,
        }
        assert "Writing & Speaking" in phase["coach_note"]

        # Log real self-directed practices inside Week 1 of Phase-01
        in_window = datetime(2026, 5, 2, 15, 0, tzinfo=timezone.utc)
        db.add(_make_writing_submission(wp_id, 6.0, in_window))
        db.add(_make_writing_submission(wp_id, 6.5, in_window + timedelta(hours=4)))
        db.add(
            ReadingAttempt(
                test_id=rt_id,
                answers_json={},
                results_json=[],
                correct_count=31,
                total_questions=40,
                band_score=7.0,
                created_at=in_window,
            )
        )
        db.commit()

        ov_after = svc.get_phased_overview(
            db, vocab_bank=_StubVocabBank(), today_override=date(2026, 5, 4)
        )
        prog = {m["module"]: m for m in ov_after["active_phase"]["module_progress"]}
        assert prog["writing"]["weekly_completed"] == 2
        assert prog["writing"]["phase_completed"] == 2
        assert prog["reading"]["weekly_completed"] == 1
        assert prog["vocabulary"]["weekly_completed"] == 2
        assert ov_after["active_phase"]["phase_completed_sessions"] == 5
        assert ov_after["checkpoint_gate"]["status"] == "in_progress"
    engine.dispose()


def test_checkpoint_gate_unlocks_at_14_days_and_recalibrates_phase02():
    SessionLocal, engine = _make_memory_session()
    svc = PlannerService()
    start_day = date(2026, 6, 1)

    with SessionLocal() as db:
        rt_id, lt_id, wp_id, st_id = _seed_minimal_content(db)

        # Record Diagnostic directly -> launches Phase-01 focusing on Writing (5.5) & Speaking (6.0)
        diag_res = asyncio.run(
            svc.record_checkpoint_and_recalibrate(
                db,
                listening_band=7.5,
                reading_band=7.0,
                writing_band=5.5,
                speaking_band=6.0,
                checkpoint_type="diagnostic",
                today_override=start_day,
            )
        )
        assert diag_res["recorded_checkpoint"]["checkpoint_type"] == "diagnostic"
        assert diag_res["recorded_checkpoint"]["overall_band"] == 6.5
        p1 = diag_res["recalibrated_phase"]
        assert p1["phase_code"] == "Phase-01"
        assert p1["focus_modules"] == ["writing", "speaking"]

        # 1) Time trigger: on Day 14 (2026-06-15), checkpoint gate MUST unlock automatically
        ov_day14 = svc.get_phased_overview(db, today_override=start_day + timedelta(days=14))
        assert ov_day14["checkpoint_gate"]["status"] == "due_now"
        assert ov_day14["active_phase"]["status"] == "checkpoint_due"
        assert ov_day14["active_phase"]["checkpoint_due"] is True

        # 2) Record Checkpoint #1 where Writing & Speaking jump (+1.5, +1.0) and Listening/Reading dip ->
        #    Phase-01 completes and Phase-02 auto-recalibrates around NEW weakest modules (Listening & Reading)!
        cp1_res = asyncio.run(
            svc.record_checkpoint_and_recalibrate(
                db,
                listening_band=6.0,
                reading_band=6.5,
                writing_band=7.0,
                speaking_band=7.0,
                checkpoint_type="phase_checkpoint",
                today_override=start_day + timedelta(days=14),
            )
        )
        cp1 = cp1_res["recorded_checkpoint"]
        assert cp1["checkpoint_type"] == "phase_checkpoint"
        assert cp1["overall_band"] == 6.5
        assert cp1["delta_vs_baseline"] == {
            "listening": -1.5,
            "reading": -0.5,
            "writing": 1.5,
            "speaking": 1.0,
            "overall": 0.0,
        }

        p2 = cp1_res["recalibrated_phase"]
        assert p2["phase_code"] == "Phase-02"
        assert p2["focus_modules"] == ["listening", "reading"]
        assert p2["weekly_quotas"]["listening"] == 4
        assert p2["weekly_quotas"]["reading"] == 4
        assert p2["weekly_quotas"]["writing"] == 2
        assert p2["weekly_quotas"]["speaking"] == 2

        ov_p2 = cp1_res["overview"]
        assert ov_p2["phases"][0]["status"] == "completed"
        assert ov_p2["phases"][1]["status"] == "active"
        assert len(ov_p2["progress_history"]) == 2
        assert ov_p2["progress_history"][0]["label"] == "Diagnostic Baseline"
        assert ov_p2["progress_history"][1]["label"] == "Checkpoint #1"

        # 3) Partial quota check inside Phase-02: 24/34 = 71% -> still in_progress on Day 2
        p2_ts = datetime(2026, 6, 16, 10, 0, tzinfo=timezone.utc)
        for _ in range(8):
            db.add(
                ListeningAttempt(
                    test_id=lt_id,
                    answers_json={},
                    results_json=[],
                    correct_count=30,
                    total_questions=40,
                    band_score=7.0,
                    created_at=p2_ts,
                )
            )
            db.add(
                ReadingAttempt(
                    test_id=rt_id,
                    answers_json={},
                    results_json=[],
                    correct_count=30,
                    total_questions=40,
                    band_score=7.0,
                    created_at=p2_ts,
                )
            )
        for _ in range(4):
            db.add(_make_writing_submission(wp_id, 7.0, p2_ts))
            db.add(
                SpeakingSession(
                    topic_id=st_id,
                    status="completed",
                    overall_band=7.0,
                    created_at=p2_ts,
                )
            )
        db.commit()

        ov_mid = svc.get_phased_overview(db, today_override=date(2026, 6, 17))
        assert ov_mid["active_phase"]["completion_pct"] == 71
        assert ov_mid["checkpoint_gate"]["status"] == "in_progress"
    engine.dispose()


def test_checkpoint_gate_early_80_pct_and_api_routes(tmp_path: Path):
    SessionLocal, engine = _make_memory_session()

    app = FastAPI()
    app.include_router(api_router_mod.router)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Isolate vocab.db and disable live LLM network calls
    tmp_vdb = tmp_path / "vocab.db"
    conn = sqlite3.connect(tmp_vdb)
    conn.execute("CREATE TABLE vocab_test_sessions (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
    today_iso = datetime.now(timezone.utc).date().isoformat()
    for _ in range(10):
        conn.execute("INSERT INTO vocab_test_sessions (created_at) VALUES (?)", (f"{today_iso}T09:00:00+00:00",))
    conn.commit()
    conn.close()

    class _IsoVocabBank:
        db_path = tmp_vdb

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_vocab_bank] = lambda: _IsoVocabBank()
    app.dependency_overrides[api_router_mod.get_grader] = lambda: None

    try:
        client = TestClient(app)

        r0 = client.get("/api/planner/phased-overview")
        assert r0.status_code == 200
        assert r0.json()["diagnostic_status"] == "pending"

        r1 = client.post(
            "/api/planner/checkpoint/record",
            json={
                "listening_band": 7.5,
                "reading_band": 7.5,
                "writing_band": 5.5,
                "speaking_band": 6.0,
                "checkpoint_type": "diagnostic",
            },
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["recalibrated_phase"]["phase_code"] == "Phase-01"
        assert body1["recalibrated_phase"]["focus_modules"] == ["writing", "speaking"]

        # Seed 8 Writing + 8 Speaking + 4 Reading + 4 Listening + 10 Vocab = 34/34 (100% >= 80% early unlock!)
        with SessionLocal() as db:
            rt_id, lt_id, wp_id, st_id = _seed_minimal_content(db)
            now_dt = datetime.now(timezone.utc)
            for _ in range(8):
                db.add(_make_writing_submission(wp_id, 6.5, now_dt))
                db.add(
                    SpeakingSession(
                        topic_id=st_id,
                        status="completed",
                        overall_band=6.5,
                        created_at=now_dt,
                    )
                )
            for _ in range(4):
                db.add(
                    ReadingAttempt(
                        test_id=rt_id,
                        answers_json={},
                        results_json=[],
                        correct_count=32,
                        total_questions=40,
                        band_score=7.5,
                        created_at=now_dt,
                    )
                )
                db.add(
                    ListeningAttempt(
                        test_id=lt_id,
                        answers_json={},
                        results_json=[],
                        correct_count=32,
                        total_questions=40,
                        band_score=7.5,
                        created_at=now_dt,
                    )
                )
            db.commit()

        r2 = client.get("/api/planner/phased-overview")
        assert r2.status_code == 200
        ov2 = r2.json()
        assert ov2["active_phase"]["completion_pct"] == 100
        assert ov2["active_phase"]["status"] == "checkpoint_due"
        assert ov2["checkpoint_gate"]["status"] == "due_now"

        r3 = client.post("/api/planner/generate-phased-plan")
        assert r3.status_code == 200
        assert r3.json()["active_phase"]["phase_code"] == "Phase-01"
    finally:
        engine.dispose()
