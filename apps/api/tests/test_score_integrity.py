"""Bands come only from full tests that were really answered."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.application.analytics_service import AnalyticsService
from app.application.mock_service import MockTestService
from app.application.planner_service import PlannerService
from app.infrastructure.db import Base, SessionLocal, ensure_schema_migrations
from app.infrastructure.models import (
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    SpeakingTurn,
    WritingSubmission,
)
from app.main import app

MODULES = {
    "reading": (ReadingTest, ReadingAttempt, "passages_json", "passages"),
    "listening": (ListeningTest, ListeningAttempt, "sections_json", "sections"),
}


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    """An empty database holding one two-part test per module."""
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with sessionmaker(bind=eng)() as session:
        for model, _, column, _ in MODULES.values():
            session.add(model(slug="t", title="T", **{column: _parts()}))
        session.commit()
        yield session


def _parts() -> list[dict]:
    def question(n: int) -> dict:
        return {"number": n, "type": "FILL_BLANK", "prompt": "?", "accepted_answers": ["yes"]}

    return [{"part": p + 1, "questions": [question(p * 10 + i) for i in range(1, 11)]} for p in range(2)]


def _right(first: int, last: int) -> dict[str, str]:
    return {str(n): "yes" for n in range(first, last + 1)}


def _grade(db, module: str, answers: dict, part_index: int | None = None):
    grade = getattr(MockTestService(), f"grade_{module}")
    return grade(db, test_id=1, answers=answers, part_index=part_index)


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("answers", [{}, {"1": "  "}, {"999": "TRUE"}])
def test_a_blank_test_is_refused_and_not_saved(client, module, answers):
    attempt = MODULES[module][1]
    with SessionLocal() as s:
        before = s.query(attempt).count()
    res = client.post(f"/api/{module}/tests/1/submit", json={"answers": answers})
    assert res.status_code == 400
    assert "Answer at least one question" in res.json()["detail"]
    with SessionLocal() as s:
        assert s.query(attempt).count() == before


@pytest.mark.parametrize("module", MODULES)
def test_part_practice_does_not_become_the_band(db, module):
    _grade(db, module, _right(1, 5))  # full test, 5 of 20
    full = _grade(db, module, _right(1, 5)).band_score
    part = _grade(db, module, _right(1, 10), part_index=0)  # 10 of 10
    assert part.band_score > full

    assert MockTestService().build_dashboard(db)["module_bands"][module] == full
    summary = AnalyticsService().get_overview(db)
    assert summary["modules"][module]["best_band"] == full
    assert summary["modules"][module]["latest_band"] == full
    assert [e["band"] for e in summary["band_trend"]] == [full, full]
    # It is still practice: the day and the session count.
    assert summary["streak"]["today_completed_sessions"] == 3
    current = PlannerService()._resolve_diagnostic_and_current(db)["current_bands"]
    assert current[module] == full


@pytest.mark.parametrize("module", MODULES)
def test_part_practice_alone_gives_no_band(db, module):
    _grade(db, module, _right(1, 10), part_index=0)
    assert MockTestService().build_dashboard(db)["module_bands"][module] is None
    summary = AnalyticsService().get_overview(db)["modules"][module]
    assert summary["average_band"] is None and summary["best_band"] is None


@pytest.mark.parametrize("module", MODULES)
def test_part_practice_does_not_complete_the_test(client, module):
    _, attempt, _, parts = MODULES[module]
    test_id = client.get(f"/api/{module}/tests").json()[-1]["id"]
    with SessionLocal() as s:
        assert s.query(attempt).filter_by(test_id=test_id).count() == 0
    number = client.get(f"/api/{module}/tests/{test_id}").json()[parts][0]["questions"][0]["number"]
    url, answers = f"/api/{module}/tests/{test_id}/submit", {str(number): "x"}

    def row():
        return next(t for t in client.get(f"/api/{module}/tests").json() if t["id"] == test_id)

    part = client.post(url, json={"answers": answers, "part_index": 0}).json()
    assert part["counts_toward_band"] is False
    assert (row()["completed"], row()["best_band"], row()["attempts_count"]) == (False, None, 1)

    full = client.post(url, json={"answers": answers}).json()
    assert full["counts_toward_band"] is True
    assert (row()["completed"], row()["best_band"]) == (True, full["band_score"])


@pytest.mark.parametrize("module", MODULES)
def test_upgrading_marks_old_part_and_blank_attempts(db, module):
    table = MODULES[module][1].__tablename__
    _grade(db, module, _right(1, 5))
    _grade(db, module, _right(1, 5), part_index=0)
    blank = _grade(db, module, _right(1, 1))
    blank.results_json = [{**r, "user_answer": ""} for r in blank.results_json]
    db.commit()
    eng = db.get_bind()
    db.close()
    with eng.begin() as conn:  # back to the table as older versions made it
        conn.execute(text(f"ALTER TABLE {table} DROP COLUMN counts_toward_band"))

    ensure_schema_migrations(eng)
    ensure_schema_migrations(eng)

    with eng.connect() as conn:
        rows = conn.execute(text(f"SELECT counts_toward_band FROM {table} ORDER BY id")).scalars().all()
    assert [bool(r) for r in rows] == [True, False, False]


# ---------------- Mock exams ----------------


def _slots(client) -> list[dict]:
    return client.get("/api/mock-bundles/catalog").json()["slots"]


def _essay(db, prompt_id: int, band: float) -> None:
    scores = dict.fromkeys(
        ("task_achievement", "coherence_cohesion", "lexical_resource", "grammatical_range", "overall_band"), band
    )
    db.add(WritingSubmission(prompt_id=prompt_id, essay_text="e", word_count=1, summary_feedback="", **scores))
    db.commit()


def _interview(db, topic_id: int, band: float, parts: tuple[int, ...]) -> None:
    turns = [SpeakingTurn(part=p, question_text="q", transcript="t") for p in parts]
    db.add(SpeakingSession(topic_id=topic_id, overall_band=band, status="completed", turns=turns))
    db.commit()


def test_a_mock_shows_only_its_own_results(client):
    mine, other = _slots(client)[23:25]
    nothing = dict.fromkeys(("listening", "reading", "writing", "speaking"))
    assert mine["own_bands"] == other["own_bands"] == nothing

    writing = next(
        w for w in client.get("/api/writing/mocks").json() if w["mock_number"] == mine["writing_mock_number"]
    )
    expected = {}
    for module, (*_, parts) in MODULES.items():
        test_id = mine[f"{module}_app_id"]
        number = client.get(f"/api/{module}/tests/{test_id}").json()[parts][0]["questions"][0]["number"]
        body = {"answers": {str(number): "x"}}
        client.post(f"/api/{module}/tests/{test_id}/submit", json={**body, "part_index": 0})
        assert _slots(client)[23]["own_bands"][module] is None  # one part is not the module
        expected[module] = client.post(f"/api/{module}/tests/{test_id}/submit", json=body).json()["band_score"]

    with SessionLocal() as s:
        _essay(s, writing["task2"]["id"], 7.0)
        assert _slots(client)[23]["own_bands"]["writing"] is None  # Task 1 is still missing
        _essay(s, writing["task1"]["id"], 5.5)
        _interview(s, mine["speaking_app_id"], 8.0, (1,))
        assert _slots(client)[23]["own_bands"]["speaking"] is None  # parts 2 and 3 are missing
        _interview(s, mine["speaking_app_id"], 6.0, (1, 2, 3))

    after = _slots(client)
    assert after[23]["own_bands"] == {**expected, "writing": 6.5, "speaking": 6.0}
    assert after[24]["own_bands"] == nothing


def test_a_custom_mock_gets_its_own_results_too(client):
    bank = client.get("/api/question-bank/items").json()
    reading = next(i for i in bank["reading"] if i["pool_type"] == "practice_bank")
    made = client.post("/api/mock-bundles", json={"title": "Mine", "reading_test_id": reading["id"]}).json()
    try:
        test_id = made["reading_app_id"]
        number = client.get(f"/api/reading/tests/{test_id}").json()["passages"][0]["questions"][0]["number"]
        band = client.post(f"/api/reading/tests/{test_id}/submit", json={"answers": {str(number): "x"}}).json()[
            "band_score"
        ]
        custom = client.get("/api/mock-bundles/catalog").json()["custom_bundles"]
        own = next(b for b in custom if b["id"] == made["id"])["own_bands"]
        assert own == {"listening": None, "reading": band, "writing": None, "speaking": None}
    finally:
        client.delete(f"/api/mock-bundles/{made['id']}")
