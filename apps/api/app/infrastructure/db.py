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
    "CREATE INDEX IF NOT EXISTS ix_writing_prompts_pool_id ON writing_prompts (pool_type, id)",
    "CREATE INDEX IF NOT EXISTS ix_writing_submissions_created_id ON writing_submissions (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_sessions_created_id ON speaking_sessions (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_topics_pool_id ON speaking_topics (pool_type, id)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_sessions_status ON speaking_sessions (status)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_turns_session_created ON speaking_turns (session_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_speaking_turns_created_id ON speaking_turns (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_reading_tests_pool_id ON reading_tests (pool_type, id)",
    "CREATE INDEX IF NOT EXISTS ix_reading_attempts_created_id ON reading_attempts (created_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_reading_attempts_test_band ON reading_attempts (test_id, band_score)",
    "CREATE INDEX IF NOT EXISTS ix_listening_tests_pool_id ON listening_tests (pool_type, id)",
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


_SAFE_COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("reading_tests", "pool_type", "VARCHAR(24) NOT NULL DEFAULT 'full_mock'"),
    ("reading_tests", "difficulty_tier", "VARCHAR(24) NOT NULL DEFAULT 'standard'"),
    ("listening_tests", "pool_type", "VARCHAR(24) NOT NULL DEFAULT 'full_mock'"),
    ("listening_tests", "difficulty_tier", "VARCHAR(24) NOT NULL DEFAULT 'standard'"),
    ("writing_prompts", "pool_type", "VARCHAR(24) NOT NULL DEFAULT 'full_mock'"),
    ("writing_prompts", "difficulty_tier", "VARCHAR(24) NOT NULL DEFAULT 'standard'"),
    ("speaking_topics", "pool_type", "VARCHAR(24) NOT NULL DEFAULT 'full_mock'"),
    ("speaking_topics", "difficulty_tier", "VARCHAR(24) NOT NULL DEFAULT 'standard'"),
    ("reading_attempts", "counts_toward_band", "BOOLEAN NOT NULL DEFAULT 1"),
    ("listening_attempts", "counts_toward_band", "BOOLEAN NOT NULL DEFAULT 1"),
)


def _backfill_counts_toward_band(attempts: str, tests: str, parts: str) -> str:
    """Older versions saved part practice and blank tests as full results, so mark those attempts."""
    return f"""
        UPDATE {attempts} SET counts_toward_band = 0
        WHERE total_questions < (
                SELECT SUM(json_array_length(p.value, '$.questions'))
                FROM {tests} t, json_each(t.{parts}) p WHERE t.id = {attempts}.test_id)
           OR NOT EXISTS (
                SELECT 1 FROM json_each({attempts}.results_json) r
                WHERE TRIM(COALESCE(json_extract(r.value, '$.user_answer'), '')) <> '')
    """


# Run once, together with the column they fill in.
_COLUMN_BACKFILLS: dict[tuple[str, str], str] = {
    ("reading_attempts", "counts_toward_band"): _backfill_counts_toward_band(
        "reading_attempts", "reading_tests", "passages_json"
    ),
    ("listening_attempts", "counts_toward_band"): _backfill_counts_toward_band(
        "listening_attempts", "listening_tests", "sections_json"
    ),
}


def ensure_schema_migrations(target_engine: Engine | None = None) -> None:
    """Idempotently add backward-compatible columns to existing SQLite tables without touching live data."""
    eng = target_engine or engine
    with eng.begin() as conn:
        # SQLite would otherwise save the new column at once, and a crash could then skip its backfill for good.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        for table_name, col_name, col_ddl in _SAFE_COLUMN_MIGRATIONS:
            exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:tbl"),
                {"tbl": table_name},
            ).fetchone()
            if not exists:
                continue
            cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()}
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}"))
                backfill = _COLUMN_BACKFILLS.get((table_name, col_name))
                if backfill:
                    conn.execute(text(backfill))


def ensure_indexes(target_engine: Engine | None = None) -> None:
    """Idempotently run safe column migrations and create hot-path indexes on existing databases."""
    eng = target_engine or engine
    ensure_schema_migrations(eng)
    with eng.begin() as conn:
        for ddl in _HOT_PATH_INDEX_DDLS:
            conn.execute(text(ddl))


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
