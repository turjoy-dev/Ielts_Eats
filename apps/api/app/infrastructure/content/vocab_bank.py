"""SQLite Vocabulary Bank, SM-2 Active Learning & 4-Mode Testing Engine (`data/vocab.db`)."""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.domain.local_day import local_date, local_today
from app.application.ports import AIProviderUnavailableError
from app.config import DATA_DIR, STATE_DIR
from app.domain.sm2 import compute_sm2, deterministic_active_check, estimate_vocab_band
from app.infrastructure.ollama_adapter import OllamaGraderAdapter


VOCAB_DB_PATH = STATE_DIR / "vocab.db"
VOCAB_SHARDS_DIR = DATA_DIR / "vocab"

TOPICS_20: tuple[str, ...] = (
    "education_academia",
    "technology_ai",
    "environment_climate",
    "health_medicine",
    "economy_finance",
    "government_policy",
    "society_demographics",
    "work_career",
    "culture_tradition",
    "media_communication",
    "crime_law",
    "urbanization_housing",
    "globalization_trade",
    "science_innovation",
    "transport_infrastructure",
    "family_relationships",
    "arts_literature",
    "tourism_migration",
    "ethics_philosophy",
    "language_psychology",
)

PHRASE_PACKS_5: tuple[str, ...] = (
    "writing_task2_arguments",
    "writing_task1_data_trends",
    "speaking_idioms_natural",
    "speaking_discourse_fluency",
    "band9_universal_collocations",
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vocab_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_type TEXT NOT NULL CHECK(entry_type IN ('word', 'phrase')),
    term TEXT NOT NULL UNIQUE,
    term_normalized TEXT NOT NULL UNIQUE,
    ipa TEXT NOT NULL,
    pos TEXT NOT NULL,
    band_level TEXT NOT NULL CHECK(band_level IN ('Band 8', 'Band 8.5', 'Band 9')),
    module_focus TEXT NOT NULL CHECK(module_focus IN ('writing', 'speaking', 'both')),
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

CREATE INDEX IF NOT EXISTS idx_vocab_entry_type ON vocab_items(entry_type);
CREATE INDEX IF NOT EXISTS idx_vocab_topic ON vocab_items(topic);
CREATE INDEX IF NOT EXISTS idx_vocab_entry_topic ON vocab_items(entry_type, topic);
CREATE INDEX IF NOT EXISTS idx_vocab_module_focus ON vocab_items(module_focus);
CREATE INDEX IF NOT EXISTS idx_vocab_term_norm ON vocab_items(term_normalized);

CREATE TABLE IF NOT EXISTS user_vocab_progress (
    user_id TEXT NOT NULL,
    vocab_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new', 'learning', 'review', 'mastered')),
    ease_factor REAL NOT NULL DEFAULT 2.5,
    interval_days INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    next_review_at TEXT,
    last_recall_score INTEGER,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, vocab_id),
    FOREIGN KEY (vocab_id) REFERENCES vocab_items(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_uvp_due ON user_vocab_progress(user_id, next_review_at);
CREATE INDEX IF NOT EXISTS idx_uvp_status ON user_vocab_progress(user_id, status);
CREATE INDEX IF NOT EXISTS idx_uvp_user_updated ON user_vocab_progress(user_id, updated_at);

CREATE TABLE IF NOT EXISTS vocab_test_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    topic TEXT NOT NULL,
    total_questions INTEGER NOT NULL,
    correct_count INTEGER NOT NULL,
    band_estimate REAL NOT NULL,
    answers_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vts_user ON vocab_test_sessions(user_id, created_at);
"""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(value: Any, default: float) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_str_list(value: Any, default: list[str], *, limit: int = 4) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()][:limit]
    return list(default)[:limit]


def _row_to_item(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "entry_type": data["entry_type"],
        "term": data["term"],
        "term_normalized": data["term_normalized"],
        "ipa": data["ipa"],
        "pos": data["pos"],
        "band_level": data["band_level"],
        "module_focus": data["module_focus"],
        "topic": data["topic"],
        "en_meaning": data["en_meaning"],
        "bn_meaning": data["bn_meaning"],
        "band6_equivalent": data["band6_equivalent"],
        "collocations": json.loads(data["collocations_json"]),
        "writing_example": data["writing_example"],
        "speaking_example": data["speaking_example"],
        "cloze_sentence": data["cloze_sentence"],
        "distractors": json.loads(data["distractors_json"]),
        "progress": {
            "status": data.get("status") or "new",
            "ease_factor": data.get("ease_factor") if data.get("ease_factor") is not None else 2.5,
            "interval_days": data.get("interval_days") if data.get("interval_days") is not None else 0,
            "repetitions": data.get("repetitions") if data.get("repetitions") is not None else 0,
            "lapses": data.get("lapses") if data.get("lapses") is not None else 0,
            "next_review_at": data.get("next_review_at"),
            "last_recall_score": data.get("last_recall_score"),
        },
    }


class VocabBank:
    """Fast SQLite-backed vocabulary store, SM-2 scheduler & testing engine."""

    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else VOCAB_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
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

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(SCHEMA_SQL)

    def upsert_items(self, items: list[dict[str, Any]]) -> int:
        """Upsert validated items into vocab_items while preserving user progress."""
        sql = """
        INSERT INTO vocab_items (
            entry_type, term, term_normalized, ipa, pos, band_level, module_focus,
            topic, en_meaning, bn_meaning, band6_equivalent, collocations_json,
            writing_example, speaking_example, cloze_sentence, distractors_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(term_normalized) DO UPDATE SET
            entry_type = excluded.entry_type,
            term = excluded.term,
            ipa = excluded.ipa,
            pos = excluded.pos,
            band_level = excluded.band_level,
            module_focus = excluded.module_focus,
            topic = excluded.topic,
            en_meaning = excluded.en_meaning,
            bn_meaning = excluded.bn_meaning,
            band6_equivalent = excluded.band6_equivalent,
            collocations_json = excluded.collocations_json,
            writing_example = excluded.writing_example,
            speaking_example = excluded.speaking_example,
            cloze_sentence = excluded.cloze_sentence,
            distractors_json = excluded.distractors_json
        """
        rows = [
            (
                it["entry_type"],
                it["term"].strip(),
                it["term"].strip().lower(),
                it["ipa"].strip(),
                it["pos"].strip(),
                it["band_level"].strip(),
                it["module_focus"].strip(),
                it["topic"].strip(),
                it["en_meaning"].strip(),
                it["bn_meaning"].strip(),
                it["band6_equivalent"].strip(),
                json.dumps(it["collocations"], ensure_ascii=False),
                it["writing_example"].strip(),
                it["speaking_example"].strip(),
                it["cloze_sentence"].strip(),
                json.dumps(it["distractors"], ensure_ascii=False),
            )
            for it in items
        ]
        with self._connect() as conn:
            conn.executemany(sql, rows)
            conn.commit()
        return len(rows)

    def get_due_count(self, user_id: str = "default") -> int:
        """Lightweight single-index COUNT(*) of currently due SM-2 review items."""
        now_iso = _utcnow_iso()
        with self._connect() as conn:
            return int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM user_vocab_progress
                    WHERE user_id = ? AND next_review_at IS NOT NULL AND next_review_at <= ?
                    """,
                    (user_id, now_iso),
                ).fetchone()[0]
            )

    def get_analytics_snapshot(self, user_id: str = "default") -> dict[str, Any]:
        """Single-connection analytics summary + active study dates for AnalyticsService."""
        now_iso = _utcnow_iso()
        with self._connect() as conn:
            total_items = int(conn.execute("SELECT COUNT(*) FROM vocab_items").fetchone()[0])
            prog = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'mastered' THEN 1 ELSE 0 END), 0) AS mastered_count,
                    COALESCE(SUM(CASE WHEN status IN ('learning', 'review') THEN 1 ELSE 0 END), 0) AS learning_count,
                    COALESCE(SUM(CASE WHEN next_review_at IS NOT NULL AND next_review_at <= ? THEN 1 ELSE 0 END), 0) AS due_reviews
                FROM user_vocab_progress
                WHERE user_id = ?
                """,
                (now_iso, user_id),
            ).fetchone()
            tests_taken = int(
                conn.execute(
                    "SELECT COUNT(*) FROM vocab_test_sessions WHERE user_id = ?",
                    (user_id,),
                ).fetchone()[0]
            )
            stamp_rows = conn.execute(
                """
                SELECT updated_at AS t FROM user_vocab_progress WHERE user_id = ?
                UNION
                SELECT created_at AS t FROM vocab_test_sessions WHERE user_id = ?
                """,
                (user_id, user_id),
            ).fetchall()

        return {
            "total_items": total_items,
            "mastered_count": int(prog["mastered_count"]),
            "learning_count": int(prog["learning_count"]),
            "due_reviews": int(prog["due_reviews"]),
            "tests_taken": tests_taken,
            # The learner's calendar days, not UTC days.
            "active_dates": sorted(
                {local_date(datetime.fromisoformat(r["t"])).isoformat() for r in stamp_rows if r["t"]}
            ),
        }

    def get_stats(self, user_id: str = "default") -> dict[str, Any]:
        now_iso = _utcnow_iso()
        with self._connect() as conn:
            topic_rows = conn.execute(
                """
                SELECT topic, entry_type, COUNT(*) AS cnt
                FROM vocab_items
                GROUP BY topic, entry_type
                ORDER BY entry_type ASC, topic ASC
                """
            ).fetchall()

            words_count = sum(int(r["cnt"]) for r in topic_rows if r["entry_type"] == "word")
            phrases_count = sum(int(r["cnt"]) for r in topic_rows if r["entry_type"] == "phrase")

            prog = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'mastered' THEN 1 ELSE 0 END), 0) AS mastered_count,
                    COALESCE(SUM(CASE WHEN status IN ('learning', 'review') THEN 1 ELSE 0 END), 0) AS learning_count,
                    COALESCE(SUM(CASE WHEN next_review_at IS NOT NULL AND next_review_at <= ? THEN 1 ELSE 0 END), 0) AS due_count
                FROM user_vocab_progress
                WHERE user_id = ?
                """,
                (now_iso, user_id),
            ).fetchone()
            mastered_count = int(prog["mastered_count"])
            learning_count = int(prog["learning_count"])
            due_count = int(prog["due_count"])

            tests_taken = conn.execute(
                "SELECT COUNT(*) FROM vocab_test_sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]

            # Real active study days streak (the learner's local dates with reviews or tests)
            stamp_rows = conn.execute(
                """
                SELECT updated_at AS t FROM user_vocab_progress WHERE user_id = ?
                UNION
                SELECT created_at AS t FROM vocab_test_sessions WHERE user_id = ?
                """,
                (user_id, user_id),
            ).fetchall()

        active_days = [local_date(datetime.fromisoformat(r["t"])).isoformat() for r in stamp_rows if r["t"]]
        streak = 0
        if active_days:
            today = local_today()
            cursor = today
            day_set = set(active_days)
            if cursor.isoformat() not in day_set:
                cursor = today.fromordinal(today.toordinal() - 1)
            while cursor.isoformat() in day_set:
                streak += 1
                cursor = cursor.fromordinal(cursor.toordinal() - 1)

        return {
            "total_items": words_count + phrases_count,
            "words_count": words_count,
            "phrases_count": phrases_count,
            "target_words": 5000,
            "target_phrases": 250,
            "mastered_count": mastered_count,
            "learning_count": learning_count,
            "due_reviews": due_count,
            "tests_taken": tests_taken,
            "active_streak_days": streak,
            "topics": [
                {"topic": r["topic"], "entry_type": r["entry_type"], "count": r["cnt"]} for r in topic_rows
            ],
        }

    def list_items(
        self,
        *,
        user_id: str = "default",
        entry_type: str | None = None,
        topic: str | None = None,
        module_focus: str | None = None,
        status: str | None = None,
        q: str | None = None,
        page: int = 1,
        page_size: int = 24,
    ) -> dict[str, Any]:
        where: list[str] = []
        params: list[Any] = [user_id]

        if entry_type and entry_type in {"word", "phrase"}:
            where.append("v.entry_type = ?")
            params.append(entry_type)
        if topic and topic != "all":
            where.append("v.topic = ?")
            params.append(topic)
        if module_focus and module_focus in {"writing", "speaking", "both"}:
            where.append("(v.module_focus = ? OR v.module_focus = 'both')")
            params.append(module_focus)
        if status and status in {"new", "learning", "review", "mastered"}:
            if status == "new":
                where.append("(p.status IS NULL OR p.status = 'new')")
            else:
                where.append("p.status = ?")
                params.append(status)
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            where.append(
                "(v.term_normalized LIKE ? OR LOWER(v.en_meaning) LIKE ? OR v.bn_meaning LIKE ? OR LOWER(v.band6_equivalent) LIKE ?)"
            )
            params.extend([like, like, f"%{q.strip()}%", like])

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        offset = max(0, (page - 1) * page_size)

        base_from = """
        FROM vocab_items v
        LEFT JOIN user_vocab_progress p
            ON p.vocab_id = v.id AND p.user_id = ?
        """
        with self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) {base_from} {where_sql}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT v.*, p.status, p.ease_factor, p.interval_days, p.repetitions,
                       p.lapses, p.next_review_at, p.last_recall_score
                {base_from}
                {where_sql}
                ORDER BY v.id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()

        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": [_row_to_item(r) for r in rows],
        }

    def get_due_queue(
        self,
        *,
        user_id: str = "default",
        limit: int = 20,
        topic: str | None = None,
        entry_type: str | None = None,
    ) -> list[dict[str, Any]]:
        now_iso = _utcnow_iso()
        filters: list[str] = []
        fparams: list[Any] = []
        if topic and topic != "all":
            filters.append("v.topic = ?")
            fparams.append(topic)
        if entry_type and entry_type in {"word", "phrase"}:
            filters.append("v.entry_type = ?")
            fparams.append(entry_type)
        extra_and = f"AND {' AND '.join(filters)}" if filters else ""

        with self._connect() as conn:
            due_rows = conn.execute(
                f"""
                SELECT v.*, p.status, p.ease_factor, p.interval_days, p.repetitions,
                       p.lapses, p.next_review_at, p.last_recall_score
                FROM vocab_items v
                INNER JOIN user_vocab_progress p
                    ON p.vocab_id = v.id AND p.user_id = ?
                WHERE p.next_review_at IS NOT NULL AND p.next_review_at <= ?
                {extra_and}
                ORDER BY p.next_review_at ASC
                LIMIT ?
                """,
                [user_id, now_iso, *fparams, limit],
            ).fetchall()

            results = [_row_to_item(r) for r in due_rows]
            remaining = limit - len(results)
            if remaining > 0:
                new_rows = conn.execute(
                    f"""
                    SELECT v.*, p.status, p.ease_factor, p.interval_days, p.repetitions,
                           p.lapses, p.next_review_at, p.last_recall_score
                    FROM vocab_items v
                    LEFT JOIN user_vocab_progress p
                        ON p.vocab_id = v.id AND p.user_id = ?
                    WHERE p.vocab_id IS NULL
                    {extra_and}
                    ORDER BY v.id ASC
                    LIMIT ?
                    """,
                    [user_id, *fparams, remaining],
                ).fetchall()
                results.extend(_row_to_item(r) for r in new_rows)
        return results

    def _apply_review_in_conn(
        self,
        conn: sqlite3.Connection,
        *,
        user_id: str,
        vocab_id: int,
        quality: int,
        now: datetime,
    ) -> dict[str, Any]:
        exists = conn.execute("SELECT id, term FROM vocab_items WHERE id = ?", (vocab_id,)).fetchone()
        if not exists:
            raise ValueError(f"Vocabulary item {vocab_id} not found.")

        cur = conn.execute(
            "SELECT * FROM user_vocab_progress WHERE user_id = ? AND vocab_id = ?",
            (user_id, vocab_id),
        ).fetchone()

        sm2 = compute_sm2(
            quality=quality,
            ease_factor=cur["ease_factor"] if cur else 2.5,
            interval_days=cur["interval_days"] if cur else 0,
            repetitions=cur["repetitions"] if cur else 0,
            lapses=cur["lapses"] if cur else 0,
            now=now,
        )

        conn.execute(
            """
            INSERT INTO user_vocab_progress (
                user_id, vocab_id, status, ease_factor, interval_days,
                repetitions, lapses, next_review_at, last_recall_score, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, vocab_id) DO UPDATE SET
                status = excluded.status,
                ease_factor = excluded.ease_factor,
                interval_days = excluded.interval_days,
                repetitions = excluded.repetitions,
                lapses = excluded.lapses,
                next_review_at = excluded.next_review_at,
                last_recall_score = excluded.last_recall_score,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                vocab_id,
                sm2.status,
                sm2.ease_factor,
                sm2.interval_days,
                sm2.repetitions,
                sm2.lapses,
                sm2.next_review_at,
                sm2.last_recall_score,
                now.isoformat(),
            ),
        )
        return {
            "vocab_id": vocab_id,
            "term": exists["term"],
            "status": sm2.status,
            "ease_factor": sm2.ease_factor,
            "interval_days": sm2.interval_days,
            "repetitions": sm2.repetitions,
            "lapses": sm2.lapses,
            "next_review_at": sm2.next_review_at,
            "last_recall_score": sm2.last_recall_score,
        }

    def record_review(self, *, user_id: str = "default", vocab_id: int, quality: int) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            result = self._apply_review_in_conn(
                conn,
                user_id=user_id,
                vocab_id=vocab_id,
                quality=quality,
                now=now,
            )
            conn.commit()
        return result

    def enqueue_for_review(self, *, user_id: str = "default", vocab_ids: list[int]) -> int:
        if not vocab_ids:
            return 0
        now_iso = _utcnow_iso()
        unique_ids = list(dict.fromkeys(int(v) for v in vocab_ids))
        placeholders = ",".join("?" for _ in unique_ids)
        with self._connect() as conn:
            valid_ids = {
                int(r[0])
                for r in conn.execute(
                    f"SELECT id FROM vocab_items WHERE id IN ({placeholders})",
                    unique_ids,
                ).fetchall()
            }
            rows = [(user_id, int(vid), now_iso, now_iso) for vid in vocab_ids if int(vid) in valid_ids]
            if rows:
                conn.executemany(
                    """
                    INSERT INTO user_vocab_progress (
                        user_id, vocab_id, status, ease_factor, interval_days,
                        repetitions, lapses, next_review_at, last_recall_score, updated_at
                    ) VALUES (?, ?, 'learning', 2.5, 0, 0, 0, ?, NULL, ?)
                    ON CONFLICT(user_id, vocab_id) DO UPDATE SET
                        next_review_at = excluded.next_review_at,
                        updated_at = excluded.updated_at
                    """,
                    rows,
                )
                conn.commit()
        return len(rows)

    def generate_test(
        self,
        *,
        entry_type: str | None = None,
        topic: str | None = None,
        module_focus: str | None = None,
        mode: str = "mixed",
        count: int = 10,
    ) -> dict[str, Any]:
        where: list[str] = []
        params: list[Any] = []
        if entry_type and entry_type in {"word", "phrase"}:
            where.append("entry_type = ?")
            params.append(entry_type)
        if topic and topic != "all":
            where.append("topic = ?")
            params.append(topic)
        if module_focus and module_focus in {"writing", "speaking", "both"}:
            where.append("(module_focus = ? OR module_focus = 'both')")
            params.append(module_focus)

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM vocab_items {where_sql} ORDER BY RANDOM() LIMIT ?",
                [*params, max(1, min(40, int(count)))],
            ).fetchall()

        if not rows:
            raise ValueError("No vocabulary items match the selected filters.")

        sub_modes = ["cloze", "band_upgrade", "bn_to_en"]
        questions: list[dict[str, Any]] = []
        for idx, r in enumerate(rows):
            q_mode = sub_modes[idx % 3] if mode == "mixed" else mode
            distractors = json.loads(r["distractors_json"])
            options = list(dict.fromkeys([r["term"], *distractors]))
            random.shuffle(options)

            if q_mode == "cloze":
                prompt = r["cloze_sentence"]
                hint = f"Bangla: {r['bn_meaning']} ({r['pos']})"
            elif q_mode == "band_upgrade":
                prompt = f"Upgrade this Band 6 expression to Band 8–9 ({r['pos']}): \"{r['band6_equivalent']}\""
                hint = f"Context: {r['en_meaning']}"
            else:
                prompt = f"Select the exact Band 8–9 English term for: \"{r['bn_meaning']}\""
                hint = f"Part of speech: {r['pos']} • Replaces '{r['band6_equivalent']}'"

            questions.append(
                {
                    "question_number": idx + 1,
                    "vocab_id": r["id"],
                    "question_mode": q_mode,
                    "topic": r["topic"],
                    "band_level": r["band_level"],
                    "prompt": prompt,
                    "hint": hint,
                    "options": options,
                }
            )

        return {
            "mode": mode,
            "topic": topic or "all",
            "total_questions": len(questions),
            "questions": questions,
        }

    def submit_test(
        self,
        *,
        user_id: str = "default",
        mode: str,
        topic: str,
        answers: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not answers:
            raise ValueError("At least one answer is required to submit a test.")

        results: list[dict[str, Any]] = []
        correct_count = 0
        missed_ids: list[int] = []
        requested_ids = list(dict.fromkeys(int(ans["vocab_id"]) for ans in answers))
        placeholders = ",".join("?" for _ in requested_ids)

        now = datetime.now(timezone.utc)
        created_at = now.isoformat()
        session_id = f"vs_{uuid4().hex[:12]}"

        with self._connect() as conn:
            vocab_by_id = {
                int(r["id"]): r
                for r in conn.execute(
                    f"SELECT * FROM vocab_items WHERE id IN ({placeholders})",
                    requested_ids,
                ).fetchall()
            }

            for ans in answers:
                vid = int(ans["vocab_id"])
                selected = str(ans.get("selected_answer", "")).strip()
                row = vocab_by_id.get(vid)
                if not row:
                    continue
                is_correct = selected.lower() == row["term_normalized"]
                if is_correct:
                    correct_count += 1
                else:
                    missed_ids.append(vid)
                results.append(
                    {
                        "vocab_id": vid,
                        "term": row["term"],
                        "selected_answer": selected,
                        "is_correct": is_correct,
                        "ipa": row["ipa"],
                        "bn_meaning": row["bn_meaning"],
                        "en_meaning": row["en_meaning"],
                        "band6_equivalent": row["band6_equivalent"],
                        "writing_example": row["writing_example"],
                        "collocations": json.loads(row["collocations_json"]),
                    }
                )

            total = len(results)
            if total == 0:
                raise ValueError("No valid vocabulary IDs were submitted.")

            band_est = estimate_vocab_band(correct_count, total)
            conn.execute(
                """
                INSERT INTO vocab_test_sessions (
                    session_id, user_id, mode, topic, total_questions,
                    correct_count, band_estimate, answers_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    user_id,
                    mode,
                    topic,
                    total,
                    correct_count,
                    band_est,
                    json.dumps(results, ensure_ascii=False),
                    created_at,
                ),
            )

            # Batch-fetch existing SM-2 state & atomically upsert in the same transaction (zero N+1)
            valid_ids = list(dict.fromkeys(item["vocab_id"] for item in results))
            vp_placeholders = ",".join("?" for _ in valid_ids)
            progress_by_id: dict[int, dict[str, Any]] = {
                int(r["vocab_id"]): dict(r)
                for r in conn.execute(
                    f"SELECT * FROM user_vocab_progress WHERE user_id = ? AND vocab_id IN ({vp_placeholders})",
                    [user_id, *valid_ids],
                ).fetchall()
            }
            upsert_rows: list[tuple[Any, ...]] = []
            for item in results:
                vid = item["vocab_id"]
                cur = progress_by_id.get(vid)
                sm2 = compute_sm2(
                    quality=4 if item["is_correct"] else 1,
                    ease_factor=cur["ease_factor"] if cur else 2.5,
                    interval_days=cur["interval_days"] if cur else 0,
                    repetitions=cur["repetitions"] if cur else 0,
                    lapses=cur["lapses"] if cur else 0,
                    now=now,
                )
                progress_by_id[vid] = {
                    "ease_factor": sm2.ease_factor,
                    "interval_days": sm2.interval_days,
                    "repetitions": sm2.repetitions,
                    "lapses": sm2.lapses,
                }
                upsert_rows.append(
                    (
                        user_id,
                        vid,
                        sm2.status,
                        sm2.ease_factor,
                        sm2.interval_days,
                        sm2.repetitions,
                        sm2.lapses,
                        sm2.next_review_at,
                        sm2.last_recall_score,
                        created_at,
                    )
                )
            conn.executemany(
                """
                INSERT INTO user_vocab_progress (
                    user_id, vocab_id, status, ease_factor, interval_days,
                    repetitions, lapses, next_review_at, last_recall_score, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, vocab_id) DO UPDATE SET
                    status = excluded.status,
                    ease_factor = excluded.ease_factor,
                    interval_days = excluded.interval_days,
                    repetitions = excluded.repetitions,
                    lapses = excluded.lapses,
                    next_review_at = excluded.next_review_at,
                    last_recall_score = excluded.last_recall_score,
                    updated_at = excluded.updated_at
                """,
                upsert_rows,
            )
            conn.commit()

        return {
            "session_id": session_id,
            "mode": mode,
            "topic": topic,
            "total_questions": total,
            "correct_count": correct_count,
            "band_estimate": band_est,
            "missed_vocab_ids": missed_ids,
            "results": results,
            "created_at": created_at,
        }

    def list_test_sessions(self, user_id: str = "default", limit: int = 15) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, mode, topic, total_questions, correct_count, band_estimate, created_at
                FROM vocab_test_sessions
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    async def active_check(
        self,
        *,
        vocab_id: int,
        user_sentence: str,
        ollama: Any | None = None,
        model: str = "gemma4:e4b",
    ) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM vocab_items WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            raise ValueError(f"Vocabulary item {vocab_id} not found.")

        collocations = json.loads(row["collocations_json"])
        det = deterministic_active_check(
            term=row["term"],
            pos=row["pos"],
            collocations=collocations,
            writing_example=row["writing_example"],
            bn_meaning=row["bn_meaning"],
            user_sentence=user_sentence,
        )

        # Try active AI provider (Gemini / Groq / OpenRouter / Local Ollama) for Band 9 polish + Bangla tip
        if ollama is not None:
            sys_prompt = (
                "You are an IELTS Band 9 Lexical Resource examiner. Evaluate the student's sentence "
                "using the target term. Return ONLY valid JSON:\n"
                '{"estimated_usage_band": 7.5, "strengths": ["..."], "issues": ["..."], '
                '"band9_polish": "Refined Band 9 sentence using the target term naturally.", '
                '"bn_tip": "Concise 1-2 sentence tip in proper Unicode Bangla explaining how to elevate usage."}'
            )
            user_prompt = (
                f"Target Term: {row['term']} ({row['pos']}, meaning: {row['en_meaning']})\n"
                f"Collocations: {', '.join(collocations)}\n"
                f"Student Sentence: {user_sentence.strip()}"
            )

            # Dynamic multi-provider grader with Auto-Failover (Gemini / Groq / OpenRouter / Ollama)
            if hasattr(ollama, "generate_json_with_meta"):
                try:
                    ai, meta = await ollama.generate_json_with_meta(
                        model="",
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    band_val = _safe_float(ai.get("estimated_usage_band"), det["estimated_usage_band"])
                    p_used = meta["provider_used"]
                    p_label = meta["provider_label"]
                    m_used = meta["model_used"]
                    return {
                        "evaluation_mode": f"{p_label} ({m_used})",
                        "provider_used": p_used,
                        "provider_label": p_label,
                        "model_used": m_used,
                        "failover_events": list(meta.get("failover_events") or []),
                        "term_used": det["term_used"],
                        "matched_collocations": det["matched_collocations"],
                        "word_count": det["word_count"],
                        "estimated_usage_band": max(0.0, min(9.0, round(band_val * 2) / 2)),
                        "strengths": _safe_str_list(ai.get("strengths"), det["strengths"]),
                        "issues": _safe_str_list(ai.get("issues"), det["issues"]),
                        "band9_polish": str(ai.get("band9_polish") or det["band9_polish"]).strip(),
                        "bn_tip": str(ai.get("bn_tip") or det["bn_tip"]).strip(),
                    }
                except AIProviderUnavailableError as exc:
                    if exc.status_code in (401, 403, 429):
                        raise
                    det["failover_events"] = list(getattr(exc, "failover_events", []) or [])
                    det["provider_used"] = "deterministic_offline"
                    det["provider_label"] = "Deterministic Offline Fallback"
                    det["model_used"] = "deterministic-lexicon-v1"
            elif hasattr(ollama, "current_target"):
                target = ollama.current_target()
                if target.provider in ("gemini", "groq", "openrouter"):
                    ai = await target.adapter.generate_json(
                        model=target.model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    band_val = _safe_float(ai.get("estimated_usage_band"), det["estimated_usage_band"])
                    return {
                        "evaluation_mode": f"{target.provider_label} ({target.model})",
                        "provider_used": target.provider,
                        "provider_label": target.provider_label,
                        "model_used": target.model,
                        "failover_events": [],
                        "term_used": det["term_used"],
                        "matched_collocations": det["matched_collocations"],
                        "word_count": det["word_count"],
                        "estimated_usage_band": max(0.0, min(9.0, round(band_val * 2) / 2)),
                        "strengths": _safe_str_list(ai.get("strengths"), det["strengths"]),
                        "issues": _safe_str_list(ai.get("issues"), det["issues"]),
                        "band9_polish": str(ai.get("band9_polish") or det["band9_polish"]).strip(),
                        "bn_tip": str(ai.get("bn_tip") or det["bn_tip"]).strip(),
                    }
                health = await target.adapter.check_health()
                if health.get("online"):
                    try:
                        ai = await target.adapter.generate_json(
                            model=target.model,
                            system_prompt=sys_prompt,
                            user_prompt=user_prompt,
                        )
                        band_val = _safe_float(ai.get("estimated_usage_band"), det["estimated_usage_band"])
                        return {
                            "evaluation_mode": f"{target.provider_label} ({target.model})",
                            "provider_used": target.provider,
                            "provider_label": target.provider_label,
                            "model_used": target.model,
                            "failover_events": [],
                            "term_used": det["term_used"],
                            "matched_collocations": det["matched_collocations"],
                            "word_count": det["word_count"],
                            "estimated_usage_band": max(0.0, min(9.0, round(band_val * 2) / 2)),
                            "strengths": _safe_str_list(ai.get("strengths"), det["strengths"]),
                            "issues": _safe_str_list(ai.get("issues"), det["issues"]),
                            "band9_polish": str(ai.get("band9_polish") or det["band9_polish"]).strip(),
                            "bn_tip": str(ai.get("bn_tip") or det["bn_tip"]).strip(),
                        }
                    except AIProviderUnavailableError:
                        pass
            else:
                # Direct legacy Ollama adapter / test stub
                health = await ollama.check_health()
                if health.get("online"):
                    try:
                        ai = await ollama._generate_json(model, sys_prompt, user_prompt)
                        band_val = _safe_float(ai.get("estimated_usage_band"), det["estimated_usage_band"])
                        return {
                            "evaluation_mode": f"Local Ollama ({model})",
                            "provider_used": "ollama",
                            "provider_label": "Local Ollama",
                            "model_used": model,
                            "term_used": det["term_used"],
                            "matched_collocations": det["matched_collocations"],
                            "word_count": det["word_count"],
                            "estimated_usage_band": max(0.0, min(9.0, round(band_val * 2) / 2)),
                            "strengths": _safe_str_list(ai.get("strengths"), det["strengths"]),
                            "issues": _safe_str_list(ai.get("issues"), det["issues"]),
                            "band9_polish": str(ai.get("band9_polish") or det["band9_polish"]).strip(),
                            "bn_tip": str(ai.get("bn_tip") or det["bn_tip"]).strip(),
                        }
                    except Exception:
                        pass

        return det
