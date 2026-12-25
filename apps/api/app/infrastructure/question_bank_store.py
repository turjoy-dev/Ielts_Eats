"""Unified SQLite Question Bank Store (data/question_bank.db) + Mock Exam Bundles."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, STATE_DIR
from app.domain.scoring import compute_overall_band
from app.infrastructure.content.listening_loader import load_listening_mocks, load_listening_practice
from app.infrastructure.content.reading_loader import load_reading_mocks, load_reading_practice
from app.infrastructure.content.speaking_loader import load_speaking_mocks, load_speaking_practice
from app.infrastructure.content.writing_loader import (
    load_all_writing_prompts,
    load_writing_mocks,
    load_writing_practice,
)


QUESTION_BANK_DB_PATH = STATE_DIR / "question_bank.db"

_CONTENT_TABLES = ("reading_tests", "listening_tests", "writing_prompts", "speaking_sets")
_AUTH_MIGRATION_COLUMNS = (
    ("source_url", "TEXT NOT NULL DEFAULT ''"),
    ("fetched_at", "TEXT NOT NULL DEFAULT ''"),
    ("content_sha256", "TEXT NOT NULL DEFAULT ''"),
)
_MOCK_SUBDIRS = ("reading", "listening", "writing", "speaking")
_PRACTICE_SUBDIRS = ("reading", "listening", "writing", "speaking")
_CONTENT_DIR = Path(__file__).resolve().parent / "content"
_STATIC_BANK_FILES = (
    "reading_bank.py",
    "listening_bank.py",
    "writing_bank.py",
    "speaking_bank.py",
)

_SHARD_CACHE_LOCK = threading.Lock()
_SHARD_CACHE_FP: str | None = None
_SHARD_CACHE_DATA: dict[str, list[dict[str, Any]]] | None = None


def compute_builtin_shards_fingerprint() -> str:
    """Fast O(N_files) metadata fingerprint over mock shards & static fallback banks (<2 ms)."""
    hasher = hashlib.sha256()
    mocks_root = DATA_DIR / "mocks"
    for subdir in _MOCK_SUBDIRS:
        d = mocks_root / subdir
        if not d.exists():
            hasher.update(f"{subdir}:missing\n".encode("utf-8"))
            continue
        entries: list[tuple[str, int, int]] = []
        with os.scandir(d) as it:
            for entry in it:
                if entry.is_file() and entry.name.startswith("mock_") and entry.name.endswith(".json"):
                    st = entry.stat()
                    entries.append((entry.name, st.st_size, st.st_mtime_ns))
        entries.sort()
        hasher.update(f"{subdir}:{len(entries)}\n".encode("utf-8"))
        for name, size, mtime_ns in entries:
            hasher.update(f"{name}:{size}:{mtime_ns}\n".encode("utf-8"))

    practice_root = DATA_DIR / "practice"
    for subdir in _PRACTICE_SUBDIRS:
        d = practice_root / subdir
        if not d.exists():
            hasher.update(f"practice:{subdir}:missing\n".encode("utf-8"))
            continue
        p_entries: list[tuple[str, int, int]] = []
        with os.scandir(d) as it:
            for entry in it:
                if entry.is_file() and entry.name.startswith("practice_") and entry.name.endswith(".json"):
                    st = entry.stat()
                    p_entries.append((entry.name, st.st_size, st.st_mtime_ns))
        p_entries.sort()
        hasher.update(f"practice:{subdir}:{len(p_entries)}\n".encode("utf-8"))
        for name, size, mtime_ns in p_entries:
            hasher.update(f"practice:{name}:{size}:{mtime_ns}\n".encode("utf-8"))

    for fname in _STATIC_BANK_FILES:
        fpath = _CONTENT_DIR / fname
        if fpath.exists():
            st = fpath.stat()
            hasher.update(f"static:{fname}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    return hasher.hexdigest()


def get_cached_builtin_banks() -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Load & validate built-in shards once per on-disk fingerprint (auto-reloads on any file change)."""
    global _SHARD_CACHE_FP, _SHARD_CACHE_DATA
    fp = compute_builtin_shards_fingerprint()
    with _SHARD_CACHE_LOCK:
        if _SHARD_CACHE_FP == fp and _SHARD_CACHE_DATA is not None:
            return fp, _SHARD_CACHE_DATA

    data = {
        "reading": load_reading_mocks(),
        "reading_practice": load_reading_practice(),
        "listening": load_listening_mocks(),
        "listening_practice": load_listening_practice(),
        "writing_mocks": load_writing_mocks(),
        "writing_practice": load_writing_practice(),
        "writing_prompts": load_all_writing_prompts(),
        "speaking": load_speaking_mocks(),
        "speaking_practice": load_speaking_practice(),
    }
    with _SHARD_CACHE_LOCK:
        _SHARD_CACHE_FP = fp
        _SHARD_CACHE_DATA = data
    return fp, data


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _content_checksum(obj: Any) -> str:
    canonical = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class QuestionBankStore:
    """Persistent SQLite repository unifying built-in banks, open-source builds, user imports & bundles."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or QUESTION_BANK_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self.sync_builtin_banks()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 15000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA cache_size = -16000;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reading_tests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    app_db_id INTEGER,
                    title TEXT NOT NULL,
                    exam_track TEXT NOT NULL DEFAULT 'Academic',
                    duration_minutes INTEGER NOT NULL DEFAULT 60,
                    pool_type TEXT NOT NULL DEFAULT 'full_mock',
                    difficulty_tier TEXT NOT NULL DEFAULT 'standard',
                    passages_json TEXT NOT NULL,
                    question_count INTEGER NOT NULL DEFAULT 0,
                    source_type TEXT NOT NULL DEFAULT 'built_in',
                    source_attribution TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL DEFAULT '',
                    fetched_at TEXT NOT NULL DEFAULT '',
                    content_sha256 TEXT NOT NULL DEFAULT '',
                    difficulty TEXT NOT NULL DEFAULT 'Band 7-8',
                    validated INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS listening_tests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    app_db_id INTEGER,
                    title TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL DEFAULT 30,
                    pool_type TEXT NOT NULL DEFAULT 'full_mock',
                    difficulty_tier TEXT NOT NULL DEFAULT 'standard',
                    sections_json TEXT NOT NULL,
                    question_count INTEGER NOT NULL DEFAULT 0,
                    source_type TEXT NOT NULL DEFAULT 'built_in',
                    source_attribution TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL DEFAULT '',
                    fetched_at TEXT NOT NULL DEFAULT '',
                    content_sha256 TEXT NOT NULL DEFAULT '',
                    difficulty TEXT NOT NULL DEFAULT 'Band 7-8',
                    validated INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS writing_prompts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    app_db_id INTEGER,
                    task_type TEXT NOT NULL,
                    exam_track TEXT NOT NULL DEFAULT 'Academic',
                    pool_type TEXT NOT NULL DEFAULT 'full_mock',
                    difficulty_tier TEXT NOT NULL DEFAULT 'standard',
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    prompt_text TEXT NOT NULL,
                    chart_data_json TEXT,
                    min_words INTEGER NOT NULL DEFAULT 250,
                    recommended_minutes INTEGER NOT NULL DEFAULT 40,
                    source_type TEXT NOT NULL DEFAULT 'built_in',
                    source_attribution TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL DEFAULT '',
                    fetched_at TEXT NOT NULL DEFAULT '',
                    content_sha256 TEXT NOT NULL DEFAULT '',
                    difficulty TEXT NOT NULL DEFAULT 'Band 7-8',
                    validated INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS speaking_sets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    app_db_id INTEGER,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    difficulty TEXT NOT NULL DEFAULT 'Band 7-8',
                    pool_type TEXT NOT NULL DEFAULT 'full_mock',
                    difficulty_tier TEXT NOT NULL DEFAULT 'standard',
                    part1_questions_json TEXT NOT NULL,
                    part2_cue_card_json TEXT NOT NULL,
                    part3_questions_json TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'built_in',
                    source_attribution TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL DEFAULT '',
                    fetched_at TEXT NOT NULL DEFAULT '',
                    content_sha256 TEXT NOT NULL DEFAULT '',
                    validated INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mock_exam_bundles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bundle_number INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    exam_track TEXT NOT NULL DEFAULT 'Academic',
                    listening_test_id INTEGER,
                    reading_test_id INTEGER,
                    writing_prompt_id INTEGER,
                    speaking_set_id INTEGER,
                    listening_band REAL,
                    reading_band REAL,
                    writing_band REAL,
                    speaking_band REAL,
                    overall_band REAL,
                    status TEXT NOT NULL DEFAULT 'ready',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS _qb_sync_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._migrate_schema(conn)
            conn.commit()

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        """Idempotently add source auth columns & hot-path indexes to existing question_bank.db tables."""
        for tbl in _CONTENT_TABLES:
            existing_cols = {row[1] for row in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            for col_name, col_ddl in _AUTH_MIGRATION_COLUMNS:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_name} {col_ddl}")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{tbl}_app_db_id ON {tbl}(app_db_id)")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{tbl}_source_type ON {tbl}(source_type)")

        r_cols = {row[1] for row in conn.execute("PRAGMA table_info(reading_tests)").fetchall()}
        if "pool_type" not in r_cols:
            conn.execute("ALTER TABLE reading_tests ADD COLUMN pool_type TEXT NOT NULL DEFAULT 'full_mock'")
        if "difficulty_tier" not in r_cols:
            conn.execute("ALTER TABLE reading_tests ADD COLUMN difficulty_tier TEXT NOT NULL DEFAULT 'standard'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reading_tests_pool_type ON reading_tests(pool_type)")

        l_cols = {row[1] for row in conn.execute("PRAGMA table_info(listening_tests)").fetchall()}
        if "pool_type" not in l_cols:
            conn.execute("ALTER TABLE listening_tests ADD COLUMN pool_type TEXT NOT NULL DEFAULT 'full_mock'")
        if "difficulty_tier" not in l_cols:
            conn.execute("ALTER TABLE listening_tests ADD COLUMN difficulty_tier TEXT NOT NULL DEFAULT 'standard'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_listening_tests_pool_type ON listening_tests(pool_type)")

        w_cols = {row[1] for row in conn.execute("PRAGMA table_info(writing_prompts)").fetchall()}
        if "pool_type" not in w_cols:
            conn.execute("ALTER TABLE writing_prompts ADD COLUMN pool_type TEXT NOT NULL DEFAULT 'full_mock'")
        if "difficulty_tier" not in w_cols:
            conn.execute("ALTER TABLE writing_prompts ADD COLUMN difficulty_tier TEXT NOT NULL DEFAULT 'standard'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_writing_prompts_pool_type ON writing_prompts(pool_type)")

        s_cols = {row[1] for row in conn.execute("PRAGMA table_info(speaking_sets)").fetchall()}
        if "pool_type" not in s_cols:
            conn.execute("ALTER TABLE speaking_sets ADD COLUMN pool_type TEXT NOT NULL DEFAULT 'full_mock'")
        if "difficulty_tier" not in s_cols:
            conn.execute("ALTER TABLE speaking_sets ADD COLUMN difficulty_tier TEXT NOT NULL DEFAULT 'standard'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_speaking_sets_pool_type ON speaking_sets(pool_type)")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_bundle_number ON mock_exam_bundles(bundle_number, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_status ON mock_exam_bundles(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_listening_test_id ON mock_exam_bundles(listening_test_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_reading_test_id ON mock_exam_bundles(reading_test_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_writing_prompt_id ON mock_exam_bundles(writing_prompt_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meb_speaking_set_id ON mock_exam_bundles(speaking_set_id)")

    def sync_builtin_banks(self, *, force: bool = False) -> None:
        """Idempotently populate built-in static banks and default Full Mock Exam bundles.

        Uses a fast file-metadata fingerprint over `data/mocks/**` and static bank modules so
        unchanged restarts complete in <3 ms while any added/edited/removed shard syncs immediately.
        """
        fp = compute_builtin_shards_fingerprint()
        with self._connect() as conn:
            if not force:
                meta_row = conn.execute(
                    "SELECT value FROM _qb_sync_meta WHERE key = 'builtin_shards_fp'"
                ).fetchone()
                if meta_row and meta_row["value"] == fp:
                    populated = conn.execute(
                        """
                        SELECT (SELECT COUNT(*) FROM reading_tests) > 0
                           AND (SELECT COUNT(*) FROM listening_tests) > 0
                           AND (SELECT COUNT(*) FROM writing_prompts) > 0
                           AND (SELECT COUNT(*) FROM speaking_sets) > 0
                           AND (SELECT COUNT(*) FROM mock_exam_bundles) > 0
                        """
                    ).fetchone()[0]
                    if populated:
                        return

            _, banks = get_cached_builtin_banks()
            r_mocks = banks["reading"]
            r_practice = banks.get("reading_practice", [])
            l_mocks = banks["listening"]
            l_practice = banks.get("listening_practice", [])
            w_prompts = banks["writing_prompts"]
            w_mocks = banks["writing_mocks"]
            s_mocks = banks["speaking"]
            s_practice = banks.get("speaking_practice", [])

            now = _utcnow_iso()
            for item in [*r_mocks, *r_practice]:
                q_count = sum(len(p.get("questions", [])) for p in item["passages_json"])
                checksum = _content_checksum(item["passages_json"])
                src_url = item.get("_source_file") or "local://reading_bank.py"
                pool_type = item.get("pool_type", "full_mock")
                diff_tier = item.get("difficulty_tier", "standard")
                diff_label = "Band 8.5-9.0" if diff_tier == "hard_band9" else "Band 7-8"
                attribution = (
                    "IELTS Eats Hard-Mode Academic Reading Practice Bank (Band 8.5-9.0)"
                    if pool_type == "practice_bank"
                    else "IELTS Eats Official 2026 CD-IELTS Academic Reading Bank"
                )
                conn.execute(
                    """
                    INSERT INTO reading_tests (
                        slug, title, exam_track, duration_minutes, pool_type, difficulty_tier, passages_json, question_count,
                        source_type, source_attribution, source_url, fetched_at, content_sha256,
                        difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'built_in', ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        title = excluded.title,
                        exam_track = excluded.exam_track,
                        duration_minutes = excluded.duration_minutes,
                        pool_type = excluded.pool_type,
                        difficulty_tier = excluded.difficulty_tier,
                        passages_json = excluded.passages_json,
                        question_count = excluded.question_count,
                        source_attribution = excluded.source_attribution,
                        source_url = excluded.source_url,
                        fetched_at = CASE WHEN reading_tests.fetched_at = '' THEN excluded.fetched_at ELSE reading_tests.fetched_at END,
                        content_sha256 = excluded.content_sha256,
                        difficulty = excluded.difficulty
                    """,
                    (
                        item["slug"],
                        item["title"],
                        item["exam_track"],
                        item["duration_minutes"],
                        pool_type,
                        diff_tier,
                        json.dumps(item["passages_json"], ensure_ascii=False),
                        q_count,
                        attribution,
                        src_url,
                        now,
                        checksum,
                        diff_label,
                        now,
                    ),
                )

            for item in [*l_mocks, *l_practice]:
                q_count = sum(len(s.get("questions", [])) for s in item["sections_json"])
                checksum = _content_checksum(item["sections_json"])
                src_url = item.get("_source_file") or "local://listening_bank.py"
                pool_type = item.get("pool_type", "full_mock")
                diff_tier = item.get("difficulty_tier", "standard")
                diff_label = "Band 8.5-9.0" if diff_tier == "hard_band9" else "Band 7-8"
                attribution = (
                    "IELTS Eats Hard-Mode Listening Practice Bank (Band 8.5-9.0)"
                    if pool_type == "practice_bank"
                    else "IELTS Eats Official 2026 CD-IELTS Listening Bank"
                )
                conn.execute(
                    """
                    INSERT INTO listening_tests (
                        slug, title, duration_minutes, pool_type, difficulty_tier, sections_json, question_count,
                        source_type, source_attribution, source_url, fetched_at, content_sha256,
                        difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'built_in', ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        title = excluded.title,
                        duration_minutes = excluded.duration_minutes,
                        pool_type = excluded.pool_type,
                        difficulty_tier = excluded.difficulty_tier,
                        sections_json = excluded.sections_json,
                        question_count = excluded.question_count,
                        source_attribution = excluded.source_attribution,
                        source_url = excluded.source_url,
                        fetched_at = CASE WHEN listening_tests.fetched_at = '' THEN excluded.fetched_at ELSE listening_tests.fetched_at END,
                        content_sha256 = excluded.content_sha256,
                        difficulty = excluded.difficulty
                    """,
                    (
                        item["slug"],
                        item["title"],
                        item["duration_minutes"],
                        pool_type,
                        diff_tier,
                        json.dumps(item["sections_json"], ensure_ascii=False),
                        q_count,
                        attribution,
                        src_url,
                        now,
                        checksum,
                        diff_label,
                        now,
                    ),
                )

            for item in w_prompts:
                checksum = _content_checksum(
                    {"title": item["title"], "prompt_text": item["prompt_text"], "chart_data_json": item.get("chart_data_json")}
                )
                src_url = item.get("_source_file") or "local://writing_bank.py"
                pool_type = item.get("pool_type", "full_mock")
                diff_tier = item.get("difficulty_tier", "standard")
                diff_label = "Band 8.5-9.0" if diff_tier == "hard_band9" else "Band 7-8"
                attribution = (
                    "IELTS Eats Hard-Mode Academic Writing Practice Bank (Band 8.5-9.0)"
                    if pool_type == "practice_bank" and diff_tier == "hard_band9"
                    else "IELTS Eats Official 2026 CD-IELTS Writing Bank"
                )
                conn.execute(
                    """
                    INSERT INTO writing_prompts (
                        slug, task_type, exam_track, pool_type, difficulty_tier, category, title, prompt_text, chart_data_json,
                        min_words, recommended_minutes, source_type, source_attribution,
                        source_url, fetched_at, content_sha256, difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'built_in', ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        task_type = excluded.task_type,
                        title = excluded.title,
                        category = excluded.category,
                        exam_track = excluded.exam_track,
                        pool_type = excluded.pool_type,
                        difficulty_tier = excluded.difficulty_tier,
                        prompt_text = excluded.prompt_text,
                        chart_data_json = excluded.chart_data_json,
                        min_words = excluded.min_words,
                        recommended_minutes = excluded.recommended_minutes,
                        source_attribution = excluded.source_attribution,
                        source_url = excluded.source_url,
                        fetched_at = CASE WHEN writing_prompts.fetched_at = '' THEN excluded.fetched_at ELSE writing_prompts.fetched_at END,
                        content_sha256 = excluded.content_sha256,
                        difficulty = excluded.difficulty
                    """,
                    (
                        item["slug"],
                        item["task_type"],
                        item["exam_track"],
                        pool_type,
                        diff_tier,
                        item["category"],
                        item["title"],
                        item["prompt_text"],
                        json.dumps(item["chart_data_json"], ensure_ascii=False) if item.get("chart_data_json") else None,
                        item["min_words"],
                        item["recommended_minutes"],
                        attribution,
                        src_url,
                        now,
                        checksum,
                        diff_label,
                        now,
                    ),
                )

            for item in [*s_mocks, *s_practice]:
                checksum = _content_checksum(
                    {
                        "title": item["title"],
                        "part1": item["part1_questions_json"],
                        "part2": item["part2_cue_card_json"],
                        "part3": item["part3_questions_json"],
                    }
                )
                src_url = item.get("_source_file") or "local://speaking_bank.py"
                pool_type = item.get("pool_type", "full_mock")
                diff_tier = item.get("difficulty_tier", "standard")
                attribution = (
                    "IELTS Eats Hard-Mode Speaking Practice Bank (Band 8.5-9.0)"
                    if pool_type == "practice_bank"
                    else "IELTS Eats Official 2026 Speaking Bank"
                )
                conn.execute(
                    """
                    INSERT INTO speaking_sets (
                        slug, title, category, difficulty, pool_type, difficulty_tier,
                        part1_questions_json, part2_cue_card_json, part3_questions_json,
                        source_type, source_attribution, source_url, fetched_at, content_sha256,
                        validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'built_in', ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        title = excluded.title,
                        category = excluded.category,
                        difficulty = excluded.difficulty,
                        pool_type = excluded.pool_type,
                        difficulty_tier = excluded.difficulty_tier,
                        part1_questions_json = excluded.part1_questions_json,
                        part2_cue_card_json = excluded.part2_cue_card_json,
                        part3_questions_json = excluded.part3_questions_json,
                        source_attribution = excluded.source_attribution,
                        source_url = excluded.source_url,
                        fetched_at = CASE WHEN speaking_sets.fetched_at = '' THEN excluded.fetched_at ELSE speaking_sets.fetched_at END,
                        content_sha256 = excluded.content_sha256
                    """,
                    (
                        item["slug"],
                        item["title"],
                        item["category"],
                        item.get("difficulty", "Band 8.5-9.0" if diff_tier == "hard_band9" else "Band 7-8"),
                        pool_type,
                        diff_tier,
                        json.dumps(item["part1_questions_json"], ensure_ascii=False),
                        json.dumps(item["part2_cue_card_json"], ensure_ascii=False),
                        json.dumps(item["part3_questions_json"], ensure_ascii=False),
                        attribution,
                        src_url,
                        now,
                        checksum,
                        now,
                    ),
                )

            # Auto-sync numbered Full 4-Module Academic Mock Exam Bundles (#1..#N for every complete 4-module set)
            l_by_slug = {
                r["slug"]: r["id"]
                for r in conn.execute("SELECT id, slug FROM listening_tests").fetchall()
            }
            r_by_slug = {
                r["slug"]: r["id"]
                for r in conn.execute("SELECT id, slug FROM reading_tests").fetchall()
            }
            w_by_slug = {
                r["slug"]: r["id"]
                for r in conn.execute("SELECT id, slug FROM writing_prompts").fetchall()
            }
            s_by_slug = {
                r["slug"]: r["id"]
                for r in conn.execute("SELECT id, slug FROM speaking_sets").fetchall()
            }

            complete_count = min(len(l_mocks), len(r_mocks), len(w_mocks), len(s_mocks), 50)
            existing_bundles = {
                r["bundle_number"]: r["id"]
                for r in conn.execute("SELECT id, bundle_number FROM mock_exam_bundles").fetchall()
            }
            for idx in range(complete_count):
                bnum = idx + 1
                lid = l_by_slug.get(l_mocks[idx]["slug"])
                rid = r_by_slug.get(r_mocks[idx]["slug"])
                wid = w_by_slug.get(w_mocks[idx]["task2"]["slug"])
                sid = s_by_slug.get(s_mocks[idx]["slug"])
                if not (lid and rid and wid and sid):
                    continue
                if bnum not in existing_bundles:
                    title_str = (
                        "Full Mock Exam #01 (2026 Academic Baseline)"
                        if bnum == 1
                        else f"Full Mock Exam #{bnum:02d} (2026 Academic)"
                    )
                    conn.execute(
                        """
                        INSERT INTO mock_exam_bundles (
                            bundle_number, title, exam_track,
                            listening_test_id, reading_test_id, writing_prompt_id, speaking_set_id,
                            status, created_at
                        ) VALUES (?, ?, 'Academic', ?, ?, ?, ?, 'ready', ?)
                        """,
                        (bnum, title_str, lid, rid, wid, sid, now),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE mock_exam_bundles
                        SET listening_test_id = COALESCE(listening_test_id, ?),
                            reading_test_id = COALESCE(reading_test_id, ?),
                            writing_prompt_id = COALESCE(writing_prompt_id, ?),
                            speaking_set_id = COALESCE(speaking_set_id, ?)
                        WHERE id = ?
                        """,
                        (lid, rid, wid, sid, existing_bundles[bnum]),
                    )
            conn.execute(
                "INSERT OR REPLACE INTO _qb_sync_meta (key, value) VALUES ('builtin_shards_fp', ?)",
                (fp,),
            )
            conn.commit()

    def attach_app_db_ids(self, mapping: dict[str, dict[str, int]]) -> None:
        """Sync SQLAlchemy app DB IDs into question_bank.db by slug (skips writes when already aligned)."""
        table_map = {
            "reading": "reading_tests",
            "listening": "listening_tests",
            "writing": "writing_prompts",
            "speaking": "speaking_sets",
        }
        with self._connect() as conn:
            dirty = False
            for mod, slug_to_id in mapping.items():
                tbl = table_map.get(mod)
                if not tbl or not slug_to_id:
                    continue
                existing = {
                    r["slug"]: r["app_db_id"]
                    for r in conn.execute(f"SELECT slug, app_db_id FROM {tbl}").fetchall()
                }
                updates = [
                    (app_id, slug)
                    for slug, app_id in slug_to_id.items()
                    if slug in existing and existing[slug] != app_id
                ]
                if updates:
                    conn.executemany(f"UPDATE {tbl} SET app_db_id = ? WHERE slug = ?", updates)
                    dirty = True
            if dirty:
                conn.commit()

    def get_existing_speaking_questions(self) -> set[str]:
        qs: set[str] = set()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT part1_questions_json, part2_cue_card_json, part3_questions_json FROM speaking_sets"
            ).fetchall()
        for r in rows:
            for q in json.loads(r["part1_questions_json"]):
                qs.add(str(q).strip().lower())
            p2 = json.loads(r["part2_cue_card_json"])
            if isinstance(p2, dict) and p2.get("prompt"):
                qs.add(str(p2["prompt"]).strip().lower())
            for q in json.loads(r["part3_questions_json"]):
                qs.add(str(q).strip().lower())
        return qs

    def save_item(
        self,
        *,
        module: str,
        slug: str,
        data: dict[str, Any],
        source_type: str,
        source_attribution: str,
        source_url: str = "",
        fetched_at: str | None = None,
        content_sha256: str | None = None,
        difficulty: str = "Band 7-8",
        app_db_id: int | None = None,
    ) -> dict[str, Any]:
        now = _utcnow_iso()
        resolved_fetched_at = (fetched_at or "").strip() or now
        resolved_checksum = (content_sha256 or "").strip() or _content_checksum(data)
        resolved_url = (source_url or "").strip()
        mod = module.lower()
        with self._connect() as conn:
            if mod == "reading":
                q_count = sum(len(p.get("questions", [])) for p in data["passages"])
                cur = conn.execute(
                    """
                    INSERT INTO reading_tests (
                        slug, app_db_id, title, exam_track, duration_minutes, passages_json, question_count,
                        source_type, source_attribution, source_url, fetched_at, content_sha256,
                        difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        slug,
                        app_db_id,
                        data["title"],
                        data.get("exam_track", "Academic"),
                        int(data.get("duration_minutes", 60)),
                        json.dumps(data["passages"], ensure_ascii=False),
                        q_count,
                        source_type,
                        source_attribution,
                        resolved_url,
                        resolved_fetched_at,
                        resolved_checksum,
                        difficulty,
                        now,
                    ),
                )
            elif mod == "listening":
                q_count = sum(len(s.get("questions", [])) for s in data["sections"])
                cur = conn.execute(
                    """
                    INSERT INTO listening_tests (
                        slug, app_db_id, title, duration_minutes, sections_json, question_count,
                        source_type, source_attribution, source_url, fetched_at, content_sha256,
                        difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        slug,
                        app_db_id,
                        data["title"],
                        int(data.get("duration_minutes", 30)),
                        json.dumps(data["sections"], ensure_ascii=False),
                        q_count,
                        source_type,
                        source_attribution,
                        resolved_url,
                        resolved_fetched_at,
                        resolved_checksum,
                        difficulty,
                        now,
                    ),
                )
            elif mod == "writing":
                cur = conn.execute(
                    """
                    INSERT INTO writing_prompts (
                        slug, app_db_id, task_type, exam_track, category, title, prompt_text, chart_data_json,
                        min_words, recommended_minutes, source_type, source_attribution,
                        source_url, fetched_at, content_sha256, difficulty, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        slug,
                        app_db_id,
                        data["task_type"],
                        data.get("exam_track", "Academic"),
                        data.get("category", "General"),
                        data["title"],
                        data["prompt_text"],
                        json.dumps(data["chart_data"], ensure_ascii=False) if data.get("chart_data") else None,
                        int(data.get("min_words", 250)),
                        int(data.get("recommended_minutes", 40)),
                        source_type,
                        source_attribution,
                        resolved_url,
                        resolved_fetched_at,
                        resolved_checksum,
                        difficulty,
                        now,
                    ),
                )
            elif mod == "speaking":
                cur = conn.execute(
                    """
                    INSERT INTO speaking_sets (
                        slug, app_db_id, title, category, difficulty, part1_questions_json, part2_cue_card_json,
                        part3_questions_json, source_type, source_attribution,
                        source_url, fetched_at, content_sha256, validated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        slug,
                        app_db_id,
                        data["title"],
                        data.get("category", "General"),
                        difficulty,
                        json.dumps(data["part1_questions"], ensure_ascii=False),
                        json.dumps(data["part2_cue_card"], ensure_ascii=False),
                        json.dumps(data["part3_questions"], ensure_ascii=False),
                        source_type,
                        source_attribution,
                        resolved_url,
                        resolved_fetched_at,
                        resolved_checksum,
                        now,
                    ),
                )
            else:
                raise ValueError(f"Unsupported module '{module}'.")
            conn.commit()
            return {
                "bank_id": cur.lastrowid,
                "app_db_id": app_db_id,
                "slug": slug,
                "module": mod,
                "title": data["title"],
                "source_type": source_type,
                "source_attribution": source_attribution,
                "source_url": resolved_url,
                "fetched_at": resolved_fetched_at,
                "content_sha256": resolved_checksum,
                "difficulty": difficulty,
                "validated": True,
                "created_at": now,
            }

    def list_items(self, module: str = "all") -> dict[str, list[dict[str, Any]]]:
        mod = (module or "").strip().lower()
        if mod not in ("all", "reading", "listening", "writing", "speaking"):
            raise ValueError(f"Unsupported module '{module}'. Choose all, reading, listening, writing, or speaking.")
        out: dict[str, list[dict[str, Any]]] = {}
        with self._connect() as conn:
            if mod in ("all", "reading"):
                rows = conn.execute(
                    """
                    SELECT id, slug, app_db_id, title, exam_track, duration_minutes, pool_type, difficulty_tier, question_count,
                           source_type, source_attribution, source_url, fetched_at, content_sha256,
                           difficulty, validated, created_at
                    FROM reading_tests ORDER BY id DESC
                    """
                ).fetchall()
                out["reading"] = [dict(r, validated=bool(r["validated"]), module="reading") for r in rows]

            if mod in ("all", "listening"):
                rows = conn.execute(
                    """
                    SELECT id, slug, app_db_id, title, duration_minutes, pool_type, difficulty_tier, question_count,
                           source_type, source_attribution, source_url, fetched_at, content_sha256,
                           difficulty, validated, created_at
                    FROM listening_tests ORDER BY id DESC
                    """
                ).fetchall()
                out["listening"] = [dict(r, validated=bool(r["validated"]), module="listening") for r in rows]

            if mod in ("all", "writing"):
                rows = conn.execute(
                    """
                    SELECT id, slug, app_db_id, task_type, exam_track, pool_type, difficulty_tier, category, title, min_words,
                           recommended_minutes, source_type, source_attribution, source_url, fetched_at,
                           content_sha256, difficulty, validated, created_at
                    FROM writing_prompts ORDER BY id DESC
                    """
                ).fetchall()
                out["writing"] = [dict(r, validated=bool(r["validated"]), module="writing") for r in rows]

            if mod in ("all", "speaking"):
                rows = conn.execute(
                    """
                    SELECT id, slug, app_db_id, title, category, difficulty, pool_type, difficulty_tier,
                           source_type, source_attribution, source_url, fetched_at, content_sha256,
                           validated, created_at
                    FROM speaking_sets ORDER BY id DESC
                    """
                ).fetchall()
                out["speaking"] = [dict(r, validated=bool(r["validated"]), module="speaking") for r in rows]
        return out

    def delete_item(self, module: str, item_id: int) -> dict[str, Any]:
        table_map = {
            "reading": ("reading_tests", "reading_test_id"),
            "listening": ("listening_tests", "listening_test_id"),
            "writing": ("writing_prompts", "writing_prompt_id"),
            "speaking": ("speaking_sets", "speaking_set_id"),
        }
        entry = table_map.get(module.lower())
        if not entry:
            raise ValueError(f"Unsupported module '{module}'.")
        tbl, bundle_col = entry
        with self._connect() as conn:
            row = conn.execute(f"SELECT id, slug, app_db_id, source_type, title FROM {tbl} WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise KeyError(f"{module} item {item_id} not found.")
            if row["source_type"] == "built_in":
                raise ValueError("Built-in IELTS Eats bank items cannot be deleted.")
            conn.execute(f"UPDATE mock_exam_bundles SET {bundle_col} = NULL WHERE {bundle_col} = ?", (item_id,))
            conn.execute(f"DELETE FROM {tbl} WHERE id = ?", (item_id,))
            conn.commit()
            return {"deleted_id": item_id, "slug": row["slug"], "app_db_id": row["app_db_id"], "title": row["title"]}

    _BUNDLE_JOIN_SQL = """
                SELECT b.*,
                       l.title AS listening_title, l.app_db_id AS listening_app_id,
                       r.title AS reading_title, r.app_db_id AS reading_app_id,
                       w.title AS writing_title, w.app_db_id AS writing_app_id,
                       s.title AS speaking_title, s.app_db_id AS speaking_app_id
                FROM mock_exam_bundles b
                LEFT JOIN listening_tests l ON l.id = b.listening_test_id
                LEFT JOIN reading_tests r ON r.id = b.reading_test_id
                LEFT JOIN writing_prompts w ON w.id = b.writing_prompt_id
                LEFT JOIN speaking_sets s ON s.id = b.speaking_set_id
    """

    def _get_bundle_by_id(self, conn: sqlite3.Connection, bundle_id: int) -> dict[str, Any]:
        row = conn.execute(f"{self._BUNDLE_JOIN_SQL} WHERE b.id = ?", (bundle_id,)).fetchone()
        if not row:
            raise KeyError(f"Mock Exam Bundle {bundle_id} not found.")
        return dict(row)

    def list_bundles(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"{self._BUNDLE_JOIN_SQL} ORDER BY b.bundle_number ASC, b.id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_50_mock_catalog(self) -> dict[str, Any]:
        """Return the complete 50-slot 2026 Academic Mock Exam Hub catalog + any user-created custom bundles.

        Every slot #01..#50 accurately reports module readiness (`4/4 Modules Ready` vs `Pending Shard`)
        and never fabricates links to missing tests.
        """
        _, banks = get_cached_builtin_banks()
        l_mocks = banks["listening"]
        r_mocks = banks["reading"]
        w_mocks = banks["writing_mocks"]
        s_mocks = banks["speaking"]

        with self._connect() as conn:
            bundle_rows = conn.execute(
                f"{self._BUNDLE_JOIN_SQL} ORDER BY b.bundle_number ASC, b.id ASC"
            ).fetchall()
            bundles = [dict(r) for r in bundle_rows]
            bundle_by_num = {int(b["bundle_number"]): b for b in bundles}

            l_rows = {
                r["slug"]: dict(r)
                for r in conn.execute("SELECT id, slug, app_db_id, title FROM listening_tests").fetchall()
            }
            r_rows = {
                r["slug"]: dict(r)
                for r in conn.execute("SELECT id, slug, app_db_id, title FROM reading_tests").fetchall()
            }
            w_rows = {
                r["slug"]: dict(r)
                for r in conn.execute("SELECT id, slug, app_db_id, title FROM writing_prompts").fetchall()
            }
            s_rows = {
                r["slug"]: dict(r)
                for r in conn.execute("SELECT id, slug, app_db_id, title FROM speaking_sets").fetchall()
            }

        slots: list[dict[str, Any]] = []
        ready_count = 0
        completed_count = 0

        for idx in range(50):
            num = idx + 1
            l_row = l_rows.get(l_mocks[idx]["slug"]) if idx < len(l_mocks) else None
            r_row = r_rows.get(r_mocks[idx]["slug"]) if idx < len(r_mocks) else None
            w_mock = w_mocks[idx] if idx < len(w_mocks) else None
            w_row = w_rows.get(w_mock["task2"]["slug"]) if w_mock else None
            s_row = s_rows.get(s_mocks[idx]["slug"]) if idx < len(s_mocks) else None

            missing: list[str] = []
            if not (l_row and l_row.get("app_db_id")):
                missing.append("listening")
            if not (r_row and r_row.get("app_db_id")):
                missing.append("reading")
            if not (w_row and w_row.get("app_db_id")):
                missing.append("writing")
            if not (s_row and s_row.get("app_db_id")):
                missing.append("speaking")

            ready_modules = 4 - len(missing)
            is_ready = ready_modules == 4
            if is_ready:
                ready_count += 1

            persisted = bundle_by_num.get(num) if is_ready else None
            if persisted and persisted.get("status") == "completed":
                completed_count += 1

            slots.append(
                {
                    "mock_number": num,
                    "bundle_id": persisted["id"] if persisted else None,
                    "title": (
                        persisted["title"]
                        if persisted
                        else f"Full Mock Exam #{num:02d} (2026 Academic)"
                    ),
                    "exam_track": "Academic",
                    "readiness": "ready" if is_ready else "pending_shard",
                    "ready_modules": ready_modules,
                    "missing_modules": missing,
                    "status": persisted["status"] if persisted else ("ready" if is_ready else "pending_shard"),
                    "listening_title": l_row["title"] if l_row else None,
                    "listening_app_id": l_row["app_db_id"] if l_row else None,
                    "reading_title": r_row["title"] if r_row else None,
                    "reading_app_id": r_row["app_db_id"] if r_row else None,
                    "writing_title": w_mock["title"] if w_mock else None,
                    "writing_app_id": w_row["app_db_id"] if w_row else None,
                    "writing_mock_number": int(w_mock.get("mock_number", num)) if w_mock else None,
                    "speaking_title": s_row["title"] if s_row else None,
                    "speaking_app_id": s_row["app_db_id"] if s_row else None,
                    "listening_band": persisted["listening_band"] if persisted else None,
                    "reading_band": persisted["reading_band"] if persisted else None,
                    "writing_band": persisted["writing_band"] if persisted else None,
                    "speaking_band": persisted["speaking_band"] if persisted else None,
                    "overall_band": persisted["overall_band"] if persisted else None,
                }
            )

        # Any custom user-created bundles beyond the synced ready sets
        custom_bundles = [
            b for b in bundles if int(b["bundle_number"]) > ready_count
        ]

        return {
            "total_slots": 50,
            "ready_count": ready_count,
            "completed_count": completed_count,
            "shard_counts": {
                "listening": len(l_mocks),
                "reading": len(r_mocks),
                "writing": len(w_mocks),
                "speaking": len(s_mocks),
            },
            "practice_counts": {
                "listening": len(banks.get("listening_practice", [])),
                "reading": len(banks.get("reading_practice", [])),
                "writing": len(banks.get("writing_practice", [])),
                "speaking": len(banks.get("speaking_practice", [])),
            },
            "slots": slots,
            "custom_bundles": custom_bundles,
        }

    def create_bundle(
        self,
        *,
        title: str | None = None,
        exam_track: str = "Academic",
        listening_test_id: int | None = None,
        reading_test_id: int | None = None,
        writing_prompt_id: int | None = None,
        speaking_set_id: int | None = None,
    ) -> dict[str, Any]:
        now = _utcnow_iso()
        with self._connect() as conn:
            checks = (
                ("listening_tests", "listening_test_id", listening_test_id),
                ("reading_tests", "reading_test_id", reading_test_id),
                ("writing_prompts", "writing_prompt_id", writing_prompt_id),
                ("speaking_sets", "speaking_set_id", speaking_set_id),
            )
            for tbl, field_name, ref_id in checks:
                if ref_id is not None:
                    exists = conn.execute(f"SELECT 1 FROM {tbl} WHERE id = ?", (ref_id,)).fetchone()
                    if not exists:
                        raise ValueError(f"Invalid {field_name}={ref_id}: record does not exist in {tbl}.")

            max_num = conn.execute("SELECT COALESCE(MAX(bundle_number), 0) FROM mock_exam_bundles").fetchone()[0]
            next_num = int(max_num) + 1
            final_title = (title or "").strip() or f"Full Mock Exam #{next_num}"
            cur = conn.execute(
                """
                INSERT INTO mock_exam_bundles (
                    bundle_number, title, exam_track,
                    listening_test_id, reading_test_id, writing_prompt_id, speaking_set_id,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready', ?)
                """,
                (
                    next_num,
                    final_title,
                    exam_track,
                    listening_test_id,
                    reading_test_id,
                    writing_prompt_id,
                    speaking_set_id,
                    now,
                ),
            )
            conn.commit()
            bundle_id = cur.lastrowid
            return self._get_bundle_by_id(conn, int(bundle_id))

    def record_bundle_scores(
        self,
        bundle_id: int,
        *,
        listening_band: float | None = None,
        reading_band: float | None = None,
        writing_band: float | None = None,
        speaking_band: float | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM mock_exam_bundles WHERE id = ?", (bundle_id,)).fetchone()
            if not row:
                raise KeyError(f"Mock Exam Bundle {bundle_id} not found.")
            lb = listening_band if listening_band is not None else row["listening_band"]
            rb = reading_band if reading_band is not None else row["reading_band"]
            wb = writing_band if writing_band is not None else row["writing_band"]
            sb = speaking_band if speaking_band is not None else row["speaking_band"]
            present = [s for s in (lb, rb, wb, sb) if s is not None]
            overall = compute_overall_band(present) if present else None
            status = "completed" if len(present) == 4 else ("in_progress" if present else "ready")
            conn.execute(
                """
                UPDATE mock_exam_bundles
                SET listening_band = ?, reading_band = ?, writing_band = ?, speaking_band = ?,
                    overall_band = ?, status = ?
                WHERE id = ?
                """,
                (lb, rb, wb, sb, overall, status, bundle_id),
            )
            conn.commit()
            return self._get_bundle_by_id(conn, bundle_id)

    def delete_bundle(self, bundle_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT id, bundle_number, title FROM mock_exam_bundles WHERE id = ?", (bundle_id,)).fetchone()
            if not row:
                raise KeyError(f"Mock Exam Bundle {bundle_id} not found.")
            if row["bundle_number"] == 1:
                raise ValueError("Baseline Full Mock Exam #1 cannot be deleted.")
            conn.execute("DELETE FROM mock_exam_bundles WHERE id = ?", (bundle_id,))
            conn.commit()
            return {"deleted_id": bundle_id, "title": row["title"]}


_DEFAULT_QB_LOCK = threading.Lock()
_default_qb_store: QuestionBankStore | None = None


def get_question_bank_store() -> QuestionBankStore:
    global _default_qb_store
    if _default_qb_store is None:
        with _DEFAULT_QB_LOCK:
            if _default_qb_store is None:
                _default_qb_store = QuestionBankStore()
    return _default_qb_store
