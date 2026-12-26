"""Pages should ask the database only for what they show."""
from __future__ import annotations

from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.application.analytics_service import AnalyticsService
from app.application.planner_service import PlannerService
from app.infrastructure.db import SessionLocal, engine
from app.main import app


@contextmanager
def _statements():
    seen: list[str] = []

    def _record(_conn, _cursor, statement, *_rest):
        seen.append(statement.lower())

    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _record)


def test_the_dashboard_does_not_read_essays_or_answer_sheets():
    with TestClient(app):
        with SessionLocal() as db, _statements() as seen:
            AnalyticsService().get_overview(db)
    text = " ".join(seen)
    for column in ("essay_text", "band8_rewrite", "results_json", "answers_json", "overall_feedback"):
        assert column not in text


def test_practice_is_counted_in_the_database():
    with TestClient(app):
        with SessionLocal() as db, _statements() as seen:
            PlannerService()._count_self_practice_in_window(db, start_date_str="2026-01-01", end_date_str="2026-01-07")
    attempts = [s for s in seen if any(t in s for t in ("_attempts", "writing_submissions", "speaking_sessions"))]
    assert len(attempts) == 4 and all("count(" in s for s in attempts)


def test_the_mistake_list_comes_in_pages():
    with TestClient(app) as client:
        reading = client.get("/api/reading/tests").json()[0]["id"]
        questions = client.get(f"/api/reading/tests/{reading}").json()
        ids = [str(q["number"]) for p in questions["passages"] for q in p["questions"]]
        sent = client.post(
            f"/api/reading/tests/{reading}/submit",
            json={"answers": {i: "definitely wrong" for i in ids}, "time_spent_seconds": 60},
        )
        assert sent.status_code == 200, sent.text
        everything = client.get("/api/mistakes").json()
        first = client.get("/api/mistakes?limit=2").json()
        second = client.get("/api/mistakes?limit=2&offset=2").json()
    assert everything["total_filtered"] >= 4
    assert len(first["items"]) == 2 and first["total_filtered"] == everything["total_filtered"]
    assert [i["mistake_key"] for i in first["items"] + second["items"]] == [
        i["mistake_key"] for i in everything["items"][:4]
    ]
