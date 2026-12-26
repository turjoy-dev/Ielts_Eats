"""First launch, database locks during AI calls, and getting data back after damage."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from pathlib import Path

import pytest
import restore_backup
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from test_backup_restore import _seed_isolated_three_dbs

from app.application import backup_service as backup_mod
from app.application.analytics_service import AnalyticsService
from app.application.backup_service import BackupService, get_backup_service
from app.application.planner_service import PlannerService
from app.application.ports import AIProviderUnavailableError
from app.application.writing_service import WritingService
from app.domain.writing_fallback import deterministic_writing_fallback
from app.infrastructure.db import Base
from app.infrastructure.models import (
    CheckpointMock,
    FullMockExam,
    StudyPhase,
    StudyProfile,
    WritingPrompt,
    WritingSubmission,
)
from app.main import app

BANDS = {"listening_band": 7.0, "reading_band": 7.0, "writing_band": 6.0, "speaking_band": 6.0}


@pytest.fixture
def file_engine(tmp_path: Path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'app.db').as_posix()}", connect_args={"timeout": 1.0})
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


# ---------------- First launch ----------------


def test_study_profile_survives_another_request_creating_it_first(file_engine, monkeypatch):
    service = AnalyticsService()
    with Session(file_engine) as slow:
        real_get = slow.get

        def get_then_lose_the_race(model, key):
            found = real_get(model, key)
            if model is StudyProfile and found is None:
                monkeypatch.undo()
                with Session(file_engine) as fast:
                    service.get_or_create_study_profile(fast)
            return found

        monkeypatch.setattr(slow, "get", get_then_lose_the_race)
        profile = service.get_or_create_study_profile(slow)
        assert (profile.id, profile.daily_minutes) == (1, 45)

    with Session(file_engine) as db:
        assert db.scalar(select(func.count(StudyProfile.id))) == 1


# ---------------- AI calls must not hold the database ----------------


class _WritingGrader:
    """Stands in for a slow AI: while it is 'thinking', another request saves something."""

    def __init__(self, engine):
        self.engine = engine
        self.other_saves: list[str] = []

    async def generate_json(self, **_kwargs):
        conn = sqlite3.connect(self.engine.url.database, timeout=0.2)
        try:
            conn.execute("CREATE TABLE other_request (id INTEGER)")
            conn.commit()
            self.other_saves.append("saved")
        except sqlite3.OperationalError as exc:
            self.other_saves.append(str(exc))
        finally:
            conn.close()
        return {"coach_note": "A coaching note written by the stand-in AI."}


def _add_full_mock(db: Session) -> None:
    db.add(FullMockExam(title="Mock", status="completed", overall_band=6.5, **BANDS))
    db.commit()


def _add_active_phase(db: Session) -> None:
    db.add(
        StudyPhase(
            phase_number=1,
            phase_code="Phase-01",
            title="Phase-01",
            start_date="2026-05-01",
            end_date="2026-05-14",
            focus_modules_json=["writing", "speaking"],
            weekly_quotas_json={"writing": 4},
            coach_note="",
            status="active",
        )
    )
    db.commit()


@pytest.mark.parametrize("with_phase", [False, True], ids=["first plan", "existing phase"])
def test_other_requests_can_save_while_ai_writes_the_plan_note(file_engine, with_phase):
    grader = _WritingGrader(file_engine)
    with Session(file_engine) as db:
        _add_full_mock(db)
        if with_phase:
            _add_active_phase(db)
        overview = asyncio.run(PlannerService().generate_phased_plan(db, grader=grader))

        assert grader.other_saves == ["saved"]
        assert overview["active_phase"]["phase_code"] == "Phase-01"
        assert overview["active_phase"]["coach_note"] == "A coaching note written by the stand-in AI."
        assert db.scalar(select(func.count(CheckpointMock.id))) == 1


@pytest.mark.parametrize(
    ("with_phase", "checkpoint_type", "next_phase"),
    [(False, None, "Phase-01"), (True, None, "Phase-02"), (True, "diagnostic", "Phase-01")],
    ids=["first diagnostic", "phase checkpoint", "diagnostic retake"],
)
def test_other_requests_can_save_while_ai_writes_the_checkpoint_note(
    file_engine, with_phase, checkpoint_type, next_phase
):
    grader = _WritingGrader(file_engine)
    with Session(file_engine) as db:
        if with_phase:
            _add_full_mock(db)
            _add_active_phase(db)
        result = asyncio.run(
            PlannerService().record_checkpoint_and_recalibrate(
                db, checkpoint_type=checkpoint_type, grader=grader, **BANDS
            )
        )
        assert grader.other_saves == ["saved"]
        assert result["recorded_checkpoint"]["overall_band"] == 6.5
        active = db.scalars(select(StudyPhase).where(StudyPhase.status == "active")).all()
        assert [(p.phase_code, p.coach_note) for p in active] == [
            (next_phase, "A coaching note written by the stand-in AI.")
        ]


# ---------------- Restore over a damaged database ----------------


@pytest.fixture
def three_dbs(tmp_path: Path):
    data_dir, backup_dir, svc, _app = _seed_isolated_three_dbs(tmp_path)
    yield data_dir, backup_dir, svc
    svc.db_engine.dispose()


def _vocab_count(data_dir: Path) -> int:
    conn = sqlite3.connect(data_dir / "vocab.db")
    try:
        return conn.execute("SELECT COUNT(*) FROM vocab_items").fetchone()[0]
    finally:
        conn.close()


DAMAGED = b"\x00" * 8192


def test_restore_works_over_a_damaged_database_and_keeps_the_damaged_file(three_dbs):
    data_dir, backup_dir, svc = three_dbs
    good_zip, _, _ = svc.create_backup_zip()
    (data_dir / "vocab.db").write_bytes(DAMAGED)
    (data_dir / "vocab.db-wal").write_bytes(b"unsaved pages")

    result = svc.validate_and_restore_zip(good_zip, preview_only=False)

    assert result["restored"] is True
    assert _vocab_count(data_dir) == 2
    kept = backup_dir / result["safety_backup_file"]
    assert kept.name.startswith("damaged_")
    assert (kept / "vocab.db").read_bytes() == DAMAGED
    assert (kept / "vocab.db-wal").read_bytes() == b"unsaved pages"
    # The healthy databases are kept too, as working copies
    conn = sqlite3.connect(kept / "ielts_prep.db")
    assert conn.execute("SELECT COUNT(*) FROM reading_attempts").fetchone()[0] == 2
    conn.close()


def test_restore_works_when_a_database_file_is_missing(three_dbs):
    data_dir, _, svc = three_dbs
    good_zip, _, _ = svc.create_backup_zip()
    (data_dir / "vocab.db").unlink()

    assert svc.validate_and_restore_zip(good_zip, preview_only=False)["restored"] is True
    assert _vocab_count(data_dir) == 2


def test_failed_restore_puts_the_damaged_files_back_as_they_were(three_dbs, monkeypatch):
    data_dir, _, svc = three_dbs
    good_zip, _, _ = svc.create_backup_zip()
    (data_dir / "vocab.db").write_bytes(DAMAGED)

    def fail(_engine):
        raise OSError("disk full")

    monkeypatch.setattr(backup_mod, "ensure_schema_migrations", fail)
    with pytest.raises(RuntimeError, match="rolled back"):
        svc.validate_and_restore_zip(good_zip, preview_only=False)
    assert (data_dir / "vocab.db").read_bytes() == DAMAGED


def test_a_busy_database_is_not_mistaken_for_a_damaged_one(three_dbs, monkeypatch):
    data_dir, backup_dir, svc = three_dbs
    good_zip, _, _ = svc.create_backup_zip()

    def busy(_src, _dst):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(backup_mod, "_sqlite_online_backup", busy)
    with pytest.raises(sqlite3.OperationalError):
        svc.validate_and_restore_zip(good_zip, preview_only=False)
    assert list(backup_dir.iterdir()) == []
    assert _vocab_count(data_dir) == 2


# ---------------- Restore command, for when the app can't start ----------------


def test_restore_command_uses_the_newest_backup(three_dbs, monkeypatch, capsys):
    data_dir, backup_dir, svc = three_dbs
    monkeypatch.setattr(restore_backup, "app_is_running", lambda: False)
    good = Path(svc.write_local_backup(prefix="auto")["path"])
    older = backup_dir / "auto_20200101_000000.zip"
    older.write_bytes(b"not a backup")
    os.utime(older, (0, 0))
    (data_dir / "vocab.db").write_bytes(DAMAGED)

    assert restore_backup.main(["--yes"], service=svc) == 0
    assert good.name in capsys.readouterr().out
    assert _vocab_count(data_dir) == 2


def test_restore_command_changes_nothing_without_a_yes(three_dbs, monkeypatch):
    data_dir, _, svc = three_dbs
    monkeypatch.setattr(restore_backup, "app_is_running", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    svc.write_local_backup(prefix="auto")
    (data_dir / "vocab.db").write_bytes(DAMAGED)

    assert restore_backup.main([], service=svc) == 1
    assert (data_dir / "vocab.db").read_bytes() == DAMAGED


def test_restore_command_refuses_while_the_app_is_open(three_dbs, monkeypatch, capsys):
    data_dir, _, svc = three_dbs
    monkeypatch.setattr(restore_backup, "app_is_running", lambda: True)
    svc.write_local_backup(prefix="auto")
    (data_dir / "vocab.db").write_bytes(DAMAGED)

    assert restore_backup.main(["--yes"], service=svc) == 1
    assert "Close" in capsys.readouterr().out
    assert (data_dir / "vocab.db").read_bytes() == DAMAGED


# ---------------- Automatic daily backup ----------------


def test_daily_backup_runs_once_a_day_and_keeps_the_newest(three_dbs):
    _, backup_dir, svc = three_dbs
    other = backup_dir / "pre_restore_20200101_000000.zip"
    other.write_bytes(b"x")
    os.utime(other, (0, 0))
    now = time.time()
    for days_ago in range(1, 13):
        old = backup_dir / f"auto_old{days_ago:02d}.zip"
        old.write_bytes(b"x")
        os.utime(old, (now - days_ago * 86400,) * 2)

    first = svc.write_daily_backup()
    assert first is not None and first["filename"].startswith("auto_")
    assert svc.write_daily_backup() is None

    kept = {p.name for p in backup_dir.glob("auto_*.zip")}
    assert kept == {first["filename"], *(f"auto_old{d:02d}.zip" for d in range(1, 10))}
    assert other.exists()


def test_a_damaged_database_does_not_push_out_good_daily_backups(three_dbs):
    data_dir, backup_dir, svc = three_dbs
    now = time.time()
    for days_ago in range(1, 13):
        old = backup_dir / f"auto_old{days_ago:02d}.zip"
        old.write_bytes(b"x")
        os.utime(old, (now - days_ago * 86400,) * 2)
    (data_dir / "vocab.db").write_bytes(DAMAGED)

    with pytest.raises(sqlite3.DatabaseError):
        svc.write_daily_backup()
    assert len(list(backup_dir.glob("*.zip"))) == 12


def test_starting_the_app_writes_the_daily_backup():
    backup_dir = get_backup_service().backup_dir
    for old in backup_dir.glob("auto_*.zip"):
        old.unlink()
    with TestClient(app):
        pass
    assert len(list(backup_dir.glob("auto_*.zip"))) == 1


def test_a_failing_daily_backup_does_not_stop_the_app(monkeypatch):
    calls = []

    def fail(_self):
        calls.append(1)
        raise OSError("disk full")

    monkeypatch.setattr(BackupService, "write_daily_backup", fail)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert calls == [1]


# ---------------- Writing Task 1 and Task 2 are saved together ----------------


class _GraderThatFailsOnTask2:
    """Grades Task 1, then hits a rate limit on Task 2 until `limited` is switched off."""

    limited = True

    async def grade_writing(self, *, task_type, prompt_text, essay_text, word_count, min_words, model):
        if task_type == "TASK_2" and self.limited:
            raise AIProviderUnavailableError("Rate limit reached.", status_code=429)
        grade, _mode = deterministic_writing_fallback(
            task_type=task_type,
            prompt_text=prompt_text,
            essay_text=essay_text,
            word_count=word_count,
            min_words=min_words,
        )
        return grade


def test_a_failed_task_2_does_not_leave_task_1_saved_alone(file_engine):
    grader = _GraderThatFailsOnTask2()
    essay = "Public transport deserves more money because it moves far more people than private cars do. " * 6
    with Session(file_engine) as db:
        db.add_all(
            WritingPrompt(
                slug=f"task-{n}", title="T", task_type=f"TASK_{n}", exam_track="Academic",
                category="C", prompt_text="Discuss public transport.", min_words=50,
            )
            for n in (1, 2)
        )
        db.commit()
        submit = {
            "task1_prompt_id": 1, "task1_essay": essay, "task2_prompt_id": 2, "task2_essay": essay,
        }
        for _attempt in range(2):
            with pytest.raises(AIProviderUnavailableError):
                asyncio.run(WritingService(grader).evaluate_paired_exam(db, **submit))
            assert db.scalar(select(func.count(WritingSubmission.id))) == 0

        grader.limited = False
        result = asyncio.run(WritingService(grader).evaluate_paired_exam(db, **submit))
        assert result["task1"]["submission"].id != result["task2"]["submission"].id
        assert db.scalar(select(func.count(WritingSubmission.id))) == 2
