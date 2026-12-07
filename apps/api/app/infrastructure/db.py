from __future__ import annotations

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


is_sqlite = settings.database_url.startswith("sqlite")
connect_args = {"check_same_thread": False, "timeout": 15.0} if is_sqlite else {}
engine = create_engine(settings.database_url, connect_args=connect_args, future=True)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _configure_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout = 15000;")
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.execute("PRAGMA cache_size = -16000;")
            if ":memory:" not in settings.database_url:
                cursor.execute("PRAGMA journal_mode = WAL;")
                cursor.execute("PRAGMA synchronous = NORMAL;")
        finally:
            cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


_HOT_PATH_INDEX_DDLS: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS ix_writing_prompts_task_type_id ON writing_prompts (task_type, id)",
    "CREATE INDEX IF NOT EXISTS ix_writing_submissions_created_id ON writing_submissions (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_sessions_created_id ON speaking_sessions (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_sessions_status ON speaking_sessions (status)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_turns_session_created ON speaking_turns (session_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_turns_created_id ON speaking_turns (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_reading_attempts_created_id ON reading_attempts (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_reading_attempts_test_band ON reading_attempts (test_id, band_score)",
    "CREATE INDEX IF NOT EXISTS ix_listening_attempts_created_id ON listening_attempts (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_listening_attempts_test_band ON listening_attempts (test_id, band_score)",
    "CREATE INDEX IF NOT EXISTS ix_full_mock_exams_created_id ON full_mock_exams (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_full_mock_exams_status ON full_mock_exams (status)",
    "CREATE INDEX IF NOT EXISTS ix_planner_tasks_completed_scheduled ON planner_tasks (completed, scheduled_date)",
    "CREATE INDEX IF NOT EXISTS ix_planner_tasks_week_sched_id ON planner_tasks (week_number, scheduled_date, id)",
    "CREATE INDEX IF NOT EXISTS ix_study_phases_number_id ON study_phases (phase_number, id)",
    "CREATE INDEX IF NOT EXISTS ix_study_phases_status ON study_phases (status)",
    "CREATE INDEX IF NOT EXISTS ix_checkpoint_mocks_type_created ON checkpoint_mocks (checkpoint_type, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_checkpoint_mocks_phase_id ON checkpoint_mocks (phase_id)",
    "CREATE INDEX IF NOT EXISTS ix_resolved_mistakes_module_resolved ON resolved_mistakes (module, resolved_at)",
)


def ensure_indexes(target_engine: Engine | None = None) -> None:
    """Idempotently create hot-path indexes on existing databases (safe on every boot)."""
    eng = target_engine or engine
    with eng.begin() as conn:
        for ddl in _HOT_PATH_INDEX_DDLS:
            conn.execute(text(ddl))


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
