from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base, get_db
from app.infrastructure.models import (
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    ResolvedMistake,
    SpeakingSession,
    SpeakingTopic,
    SpeakingTurn,
    WritingPrompt,
    WritingSubmission,
)
from app.presentation.routers import api as api_router_mod
from app.presentation.routers.vocab import get_vocab_bank


def _make_isolated_app(tmp_path: Path, seed_vocab: bool = True):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    tmp_vdb = tmp_path / "vocab.db"
    conn = sqlite3.connect(tmp_vdb)
    conn.executescript(
        """
        CREATE TABLE vocab_items (
            id INTEGER PRIMARY KEY,
            entry_type TEXT NOT NULL,
            term TEXT NOT NULL,
            term_normalized TEXT NOT NULL,
            ipa TEXT NOT NULL,
            pos TEXT NOT NULL,
            band_level TEXT NOT NULL,
            module_focus TEXT NOT NULL,
            topic TEXT NOT NULL,
            en_meaning TEXT NOT NULL,
            bn_meaning TEXT NOT NULL,
            band6_equivalent TEXT NOT NULL,
            collocations_json TEXT NOT NULL,
            writing_example TEXT NOT NULL,
            speaking_example TEXT NOT NULL,
            cloze_sentence TEXT NOT NULL,
            distractors_json TEXT NOT NULL
        );
        CREATE TABLE vocab_course_day_words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL,
            day_number INTEGER NOT NULL,
            vocab_id INTEGER NOT NULL,
            cloze_missed_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE user_vocab_progress (
            user_id TEXT NOT NULL,
            vocab_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            lapses INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        """
    )
    if seed_vocab:
        conn.execute(
            """
            INSERT INTO vocab_items VALUES (
                101, 'word', 'ubiquitous', 'ubiquitous', '/juːˈbɪk.wɪ.təs/', 'adjective',
                'Band 8.5', 'both', 'technology_ai',
                'Present or found everywhere.', 'সর্বব্যাপী', 'very common',
                ?, 'Smartphones have become ubiquitous in modern classrooms.',
                'Coffee shops are ubiquitous in my neighbourhood.',
                'Digital payment platforms have become _____ in urban retail.', '[]'
            )
            """,
            (json.dumps(["ubiquitous presence", "become ubiquitous"]),),
        )
        conn.execute(
            """
            INSERT INTO vocab_items VALUES (
                102, 'word', 'mitigate', 'mitigate', '/ˈmɪt.ɪ.ɡeɪt/', 'verb',
                'Band 8', 'writing', 'environment_climate',
                'Make less severe or painful.', 'প্রশমিত করা', 'reduce',
                ?, 'Carbon pricing can mitigate industrial emissions.',
                'We need to mitigate traffic congestion.',
                'Coastal wetlands help _____ the impact of storm surges.', '[]'
            )
            """,
            (json.dumps(["mitigate risks", "mitigate climate change"]),),
        )
        conn.execute(
            "INSERT INTO vocab_course_day_words (plan_id, day_number, vocab_id, cloze_missed_count) VALUES (1, 1, 101, 2)"
        )
        conn.execute(
            "INSERT INTO user_vocab_progress (user_id, vocab_id, status, lapses, updated_at) VALUES ('default', 102, 'learning', 1, '2026-05-05T10:00:00+00:00')"
        )
    conn.commit()
    conn.close()

    class _IsoVocabBank:
        db_path = tmp_vdb

    app = FastAPI()
    app.include_router(api_router_mod.router)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_vocab_bank] = lambda: _IsoVocabBank()
    return app, SessionLocal, engine


def test_mistake_bank_honest_empty_state(tmp_path: Path):
    app, _, engine = _make_isolated_app(tmp_path, seed_vocab=False)
    try:
        client = TestClient(app)
        res = client.get("/api/mistakes")
        assert res.status_code == 200
        body = res.json()
        assert body["total_mistakes"] == 0
        assert body["total_open"] == 0
        assert body["total_resolved"] == 0
        assert body["items"] == []
        assert body["top_weak_patterns"] == []
        assert body["counts_by_module"] == {
            "reading": 0,
            "listening": 0,
            "writing": 0,
            "speaking": 0,
            "vocabulary": 0,
        }
    finally:
        engine.dispose()


def test_mistake_bank_aggregates_all_5_modules_retries_with_grading_and_persists(tmp_path: Path):
    app, SessionLocal, engine = _make_isolated_app(tmp_path, seed_vocab=True)
    try:
        with SessionLocal() as db:
            rt = ReadingTest(
                slug="mb-reading-1",
                title="Cambridge Academic Reading #01",
                exam_track="Academic",
                passages_json=[
                    {
                        "title": "Urban Microclimates",
                        "questions": [
                            {
                                "number": 1,
                                "type": "TFNG",
                                "prompt": "All European cities have banned dark asphalt since 2015.",
                                "accepted_answers": ["NOT GIVEN"],
                                "explanation": "The passage discusses reflective coatings but never mentions a ban.",
                            },
                            {
                                "number": 2,
                                "type": "FILL_BLANK",
                                "prompt": "Tree canopy cools street surfaces through _____.",
                                "accepted_answers": ["evapotranspiration"],
                                "explanation": "Paragraph C explicitly cites evapotranspiration.",
                            },
                        ],
                    }
                ],
            )
            lt = ListeningTest(
                slug="mb-listening-1",
                title="Cambridge Listening #01",
                sections_json=[
                    {
                        "part": 1,
                        "title": "Library Registration",
                        "questions": [
                            {
                                "number": 4,
                                "type": "FILL_BLANK",
                                "prompt": "Community _____ membership costs £15.",
                                "accepted_answers": ["organization"],
                                "explanation": "Speaker spells out the community organization discount.",
                            }
                        ],
                    }
                ],
            )
            wp = WritingPrompt(
                slug="mb-writing-1",
                title="Public Transport Funding",
                task_type="TASK_2",
                exam_track="Academic",
                category="Urbanization",
                prompt_text="Governments should invest more in public rail than highways.",
                min_words=250,
            )
            st = SpeakingTopic(
                slug="mb-speaking-1",
                title="Modern Architecture",
                category="Cities",
            )
            db.add_all([rt, lt, wp, st])
            db.flush()

            r_att = ReadingAttempt(
                test_id=rt.id,
                answers_json={"1": "FALSE", "2": "evapotranspiration"},
                results_json=[
                    {
                        "number": 1,
                        "type": "TFNG",
                        "user_answer": "FALSE",
                        "accepted_answers": ["NOT GIVEN"],
                        "is_correct": False,
                        "explanation": "The passage never mentions a ban.",
                    },
                    {
                        "number": 2,
                        "type": "FILL_BLANK",
                        "user_answer": "evapotranspiration",
                        "accepted_answers": ["evapotranspiration"],
                        "is_correct": True,
                        "explanation": "Correct.",
                    },
                ],
                correct_count=1,
                total_questions=2,
                band_score=6.0,
            )
            l_att = ListeningAttempt(
                test_id=lt.id,
                answers_json={"4": "club"},
                results_json=[
                    {
                        "number": 4,
                        "section": 1,
                        "type": "FILL_BLANK",
                        "user_answer": "club",
                        "accepted_answers": ["organization"],
                        "is_correct": False,
                        "explanation": "Speaker mentions organization.",
                    }
                ],
                correct_count=0,
                total_questions=1,
                band_score=4.0,
            )
            w_sub = WritingSubmission(
                prompt_id=wp.id,
                essay_text="Cars is causing many problem in city center.",
                word_count=260,
                task_achievement=6.5,
                coherence_cohesion=6.5,
                lexical_resource=6.0,
                grammatical_range=6.0,
                overall_band=6.5,
                summary_feedback="Tighten subject-verb agreement.",
                annotations_json=[
                    {
                        "original_excerpt": "Cars is causing many problem",
                        "issue_type": "grammar",
                        "explanation": "Plural subject requires plural verb and plural noun.",
                        "suggested_fix": "Cars are causing numerous problems",
                        "band9_alternative": "Private vehicles generate severe congestion and emissions",
                    }
                ],
                model_used="test",
            )
            s_sess = SpeakingSession(topic_id=st.id, status="completed", overall_band=6.5)
            db.add_all([r_att, l_att, w_sub, s_sess])
            db.flush()

            s_turn = SpeakingTurn(
                session_id=s_sess.id,
                part=3,
                question_text="Why do cities preserve historic buildings?",
                transcript="Old buildings is very good for tourism.",
                metrics_json={
                    "line_annotations": [
                        {
                            "original_excerpt": "very good for tourism",
                            "issue_type": "lexical",
                            "explanation": "Avoid vague Band 5 intensifier 'very good'.",
                            "suggested_fix": "highly beneficial for cultural tourism",
                            "band9_alternative": "instrumental in sustaining heritage tourism",
                        }
                    ]
                },
                overall_band=6.5,
            )
            db.add(s_turn)
            db.commit()
            r_att_id = r_att.id
            l_att_id = l_att.id
            w_sub_id = w_sub.id
            s_turn_id = s_turn.id

        client = TestClient(app)

        # 1) Aggregated across all 5 modules (1 reading + 1 listening + 1 writing + 1 speaking + 2 vocab = 6)
        res = client.get("/api/mistakes")
        assert res.status_code == 200
        body = res.json()
        assert body["total_mistakes"] == 6
        assert body["total_open"] == 6
        assert body["total_resolved"] == 0
        assert body["counts_by_module"] == {
            "reading": 1,
            "listening": 1,
            "writing": 1,
            "speaking": 1,
            "vocabulary": 2,
        }
        assert len(body["top_weak_patterns"]) >= 1

        # 2) Filter by vocabulary -> returns real Bangla meanings, collocations & blanked Cloze
        v_res = client.get("/api/mistakes?module=vocabulary&status=open")
        assert v_res.status_code == 200
        v_items = {it["mistake_key"]: it for it in v_res.json()["items"]}
        assert "vocab_v101" in v_items
        assert v_items["vocab_v101"]["bn_meaning"] == "সর্বব্যাপী"
        assert "_____" in v_items["vocab_v101"]["prompt"]
        assert "ubiquitous presence" in v_items["vocab_v101"]["collocations"]
        assert "vocab_v102" in v_items
        assert v_items["vocab_v102"]["error_type"] == "sm2_lapse"

        # 3) Reading TFNG retry: wrong first -> retry_attempts=1, still open; then "NG" via grading.py -> resolved!
        r_key = f"reading_a{r_att_id}_q1"
        r_miss = client.post(f"/api/mistakes/{r_key}/retry", json={"user_answer": "TRUE"})
        assert r_miss.status_code == 200
        assert r_miss.json()["is_correct"] is False
        assert r_miss.json()["resolved"] is False
        assert r_miss.json()["retry_attempts"] == 1

        r_hit = client.post(f"/api/mistakes/{r_key}/retry", json={"user_answer": "NG"})
        assert r_hit.status_code == 200
        assert r_hit.json()["is_correct"] is True
        assert r_hit.json()["resolved"] is True
        assert r_hit.json()["retry_attempts"] == 2

        # 4) Listening UK/US spelling retry ("organisation" matches "organization" via grading.py!)
        l_key = f"listening_a{l_att_id}_q4"
        l_hit = client.post(f"/api/mistakes/{l_key}/retry", json={"user_answer": "organisation"})
        assert l_hit.status_code == 200
        assert l_hit.json()["is_correct"] is True
        assert l_hit.json()["resolved"] is True

        # 5) Vocab retry (case-insensitive via grading.py)
        v_hit = client.post("/api/mistakes/vocab_v101/retry", json={"user_answer": "Ubiquitous"})
        assert v_hit.status_code == 200
        assert v_hit.json()["is_correct"] is True
        assert v_hit.json()["resolved"] is True

        # 6) Manual resolve toggle for Writing & Speaking annotations
        w_key = f"writing_s{w_sub_id}_i0"
        s_key = f"speaking_t{s_turn_id}_i0"
        w_res = client.post(f"/api/mistakes/{w_key}/resolve", json={"resolved": True})
        assert w_res.status_code == 200
        assert w_res.json()["resolved"] is True
        # Toggle speaking without explicit body -> becomes resolved
        s_res = client.post(f"/api/mistakes/{s_key}/resolve")
        assert s_res.status_code == 200
        assert s_res.json()["resolved"] is True

        # 7) Verify reload persistence & non-destructive original historical attempts
        after_open = client.get("/api/mistakes?status=open").json()
        assert after_open["total_open"] == 1  # only vocab_v102 left open
        assert after_open["total_resolved"] == 5

        after_resolved = client.get("/api/mistakes?status=resolved").json()
        assert len(after_resolved["items"]) == 5

        with SessionLocal() as db:
            orig_r = db.get(ReadingAttempt, r_att_id)
            assert orig_r is not None
            assert orig_r.results_json[0]["is_correct"] is False  # NEVER mutated!
            assert orig_r.results_json[0]["user_answer"] == "FALSE"
            assert db.query(ResolvedMistake).count() == 5
    finally:
        engine.dispose()
