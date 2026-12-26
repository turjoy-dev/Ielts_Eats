"""A study day is the learner's day, not the UTC day."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.analytics_service import _date_iso, compute_consecutive_streak
from app.application.planner_service import PlannerService
from app.application.vocab_course_service import VocabCourseService
from app.domain import local_day
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.db import Base
from app.infrastructure.models import ReadingAttempt, ReadingTest

# 02:00 on 5 May in Dhaka is still 4 May in UTC.
NIGHT_UTC = datetime(2026, 5, 4, 20, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def dhaka_night(monkeypatch):
    monkeypatch.setattr(local_day, "_zone", lambda: timezone(timedelta(hours=6)))
    monkeypatch.setattr(local_day, "_now", lambda: NIGHT_UTC)


def test_today_and_stored_timestamps_use_the_local_date():
    assert local_day.local_today() == date(2026, 5, 5)
    assert _date_iso(datetime(2026, 5, 4, 20, 0)) == "2026-05-05"  # SQLite returns UTC without a zone
    assert local_day.utc_start_of(date(2026, 5, 5)) == datetime(2026, 5, 4, 18, 0)


def test_exam_countdown_and_streak_count_from_the_local_day():
    assert PlannerService()._days_until_exam("2026-05-08") == 3
    assert compute_consecutive_streak({"2026-05-05", "2026-05-04"}) == 2


def test_practice_after_midnight_counts_towards_the_new_day():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        test = ReadingTest(slug="t", title="T", passages_json=[])
        db.add(test)
        db.flush()
        db.add(ReadingAttempt(test_id=test.id, correct_count=1, total_questions=13, band_score=5.0, created_at=NIGHT_UTC))
        db.commit()

        count = PlannerService()._count_self_practice_in_window(db, start_date_str="2026-05-05", end_date_str="2026-05-05")

    assert count["reading"] == 1


def test_a_new_vocabulary_course_starts_on_the_local_day(tmp_path):
    VocabBank(db_path=tmp_path / "v.db")
    assert VocabCourseService(db_path=tmp_path / "v.db").default_start_date() == "2026-05-05"


def test_word_bank_streak_uses_local_days(tmp_path):
    bank = VocabBank(db_path=tmp_path / "v.db")
    with bank._connect() as conn:
        for n, stamp in enumerate(("2026-05-03T20:00:00+00:00", "2026-05-04T20:00:00+00:00")):  # 4 and 5 May in Dhaka
            conn.execute(
                "INSERT INTO vocab_test_sessions (session_id, user_id, mode, topic, total_questions, correct_count,"
                " band_estimate, answers_json, created_at) VALUES (?, 'default', 'mixed', 'all', 1, 1, 6.0, '[]', ?)",
                (str(n), stamp),
            )

    assert bank.get_stats()["active_streak_days"] == 2


def test_dashboard_counts_vocabulary_on_the_local_day(tmp_path):
    bank = VocabBank(db_path=tmp_path / "v.db")
    with bank._connect() as conn:
        conn.execute(
            "INSERT INTO vocab_test_sessions (session_id, user_id, mode, topic, total_questions, correct_count,"
            " band_estimate, answers_json, created_at) VALUES ('s', 'default', 'mixed', 'all', 1, 1, 6.0, '[]', ?)",
            ("2026-05-04T20:00:00+00:00",),  # 5 May in Dhaka
        )

    assert bank.get_analytics_snapshot()["active_dates"] == ["2026-05-05"]
