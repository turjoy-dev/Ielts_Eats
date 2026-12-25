"""1-3-7 Active Recall Vocabulary & Paragraph Writing Course Engine (SQLite WAL).

Implements a complete 7-to-30-day IELTS Band 8-9 Vocabulary Mastery workflow:
- Day D (Stage 1): Learn assigned new words (Bangla + English meaning, IPA, collocations)
- Same-Day / 24h (Stage 2): Strictly optionless 1-5 short IELTS paragraph Cloze challenge
- Day 3 (Stage 3, Day D - 2): Re-Learn (prioritizing missed Cloze words) + Freehand Paragraph AI Audit
- Day 7 (Stage 4, Day D - 6): Final Mastery Re-Learn + Freehand Paragraph AI Exam
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.domain.local_day import local_today
from app.application.ports import AIProviderUnavailableError
from app.domain.grading import normalize_answer
from app.domain.scoring import round_ielts_band
from app.infrastructure.content.vocab_bank import VOCAB_DB_PATH, VocabBank


COURSE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vocab_course_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'default',
    target_ielts_band REAL NOT NULL DEFAULT 8.0,
    duration_days INTEGER NOT NULL CHECK(duration_days BETWEEN 7 AND 30),
    target_total_words INTEGER NOT NULL CHECK(target_total_words BETWEEN 10 AND 5000),
    words_per_day INTEGER NOT NULL CHECK(words_per_day >= 1),
    start_date TEXT NOT NULL,
    current_day INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'completed', 'archived')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vcp_user_status ON vocab_course_plans(user_id, status);

CREATE TABLE IF NOT EXISTS vocab_course_day_words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    day_number INTEGER NOT NULL CHECK(day_number BETWEEN 1 AND 30),
    vocab_id INTEGER NOT NULL,
    position_index INTEGER NOT NULL DEFAULT 0,
    learned_at TEXT,
    day1_mastered INTEGER NOT NULL DEFAULT 0,
    day3_reviewed INTEGER NOT NULL DEFAULT 0,
    day7_reviewed INTEGER NOT NULL DEFAULT 0,
    cloze_missed_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(plan_id, day_number, vocab_id),
    FOREIGN KEY (plan_id) REFERENCES vocab_course_plans(id) ON DELETE CASCADE,
    FOREIGN KEY (vocab_id) REFERENCES vocab_items(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_vcdw_plan_day ON vocab_course_day_words(plan_id, day_number);
CREATE INDEX IF NOT EXISTS idx_vcdw_learned ON vocab_course_day_words(plan_id, learned_at);

CREATE TABLE IF NOT EXISTS vocab_cloze_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'default',
    day_number INTEGER NOT NULL,
    set_count INTEGER NOT NULL CHECK(set_count BETWEEN 1 AND 5),
    paragraphs_json TEXT NOT NULL,
    blanks_json TEXT NOT NULL,
    user_answers_json TEXT,
    score_0_100 REAL,
    missed_vocab_ids_json TEXT,
    generation_mode TEXT NOT NULL DEFAULT 'deterministic_template',
    status TEXT NOT NULL DEFAULT 'generated' CHECK(status IN ('generated', 'submitted')),
    created_at TEXT NOT NULL,
    submitted_at TEXT,
    FOREIGN KEY (plan_id) REFERENCES vocab_course_plans(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_vcs_plan_day ON vocab_cloze_sets(plan_id, day_number, created_at);

CREATE TABLE IF NOT EXISTS vocab_paragraph_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER,
    user_id TEXT NOT NULL DEFAULT 'default',
    day_number INTEGER NOT NULL,
    review_cycle TEXT NOT NULL CHECK(review_cycle IN ('day3', 'day7')),
    target_vocab_ids_json TEXT NOT NULL,
    user_paragraph TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    evaluation_json TEXT NOT NULL,
    overall_score_0_100 REAL NOT NULL,
    estimated_band REAL NOT NULL,
    grammar_score REAL NOT NULL,
    evaluation_mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (plan_id) REFERENCES vocab_course_plans(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_vps_user_day ON vocab_paragraph_submissions(user_id, day_number, created_at);
"""

MIN_PARAGRAPH_WORDS = 20

_DISCOURSE_CONNECTORS = (
    "",
    "Furthermore, ",
    "In addition, ",
    "Consequently, ",
    "At the same time, ",
    "Equally important, ",
    "From a policy perspective, ",
    "Over the long term, ",
)

_INFORMAL_CHECKS: tuple[tuple[str, str, str], ...] = (
    (r"\bvery big\b", "substantial / formidable", "Replace vague intensifier 'very big' with precise academic modifiers."),
    (r"\bvery good\b", "compelling / highly effective", "Replace basic 'very good' with Band 8+ evaluative vocabulary."),
    (r"\bvery bad\b", "detrimental / adverse", "Use formal academic adjectives instead of 'very bad'."),
    (r"\ba lot of\b", "a considerable proportion of / numerous", "Avoid conversational 'a lot of' in IELTS Academic writing."),
    (r"\bkids\b", "children / adolescents", "Use formal noun 'children' instead of informal 'kids'."),
    (r"\bdon't\b", "do not", "Avoid contractions in formal academic paragraphs."),
    (r"\bcan't\b", "cannot", "Avoid contractions in formal academic paragraphs."),
    (r"\bwon't\b", "will not", "Avoid contractions in formal academic paragraphs."),
    (r"\bisn't\b", "is not", "Avoid contractions in formal academic paragraphs."),
    (r"\bdoesn't\b", "does not", "Avoid contractions in formal academic paragraphs."),
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _utcnow_iso() -> str:
    return _utcnow().isoformat()


def _normalize_token(text: str) -> str:
    return normalize_answer(text or "")


def _build_accepted_forms(term: str, pos: str = "") -> list[str]:
    """Generate case-insensitive inflection/plural/tense/UK-US accepted variants for fair Cloze grading."""
    base = term.strip()
    low = base.lower()
    forms: list[str] = [base, low]
    norm = _normalize_token(base)
    if norm and norm not in forms:
        forms.append(norm)

    # Single-word morphological tolerances (plurals, past tense, gerund, 3rd person, UK/US spelling)
    if " " not in low and len(low) >= 3:
        candidates = {low, norm} if norm else {low}
        if low.endswith("ize"):
            candidates.add(low[:-3] + "ise")
        elif low.endswith("ise"):
            candidates.add(low[:-3] + "ize")

        expanded: set[str] = set()
        for c in candidates:
            expanded.add(c)
            expanded.add(c + "s")
            if c.endswith(("s", "x", "z", "ch", "sh")):
                expanded.add(c + "es")
            elif c.endswith("y") and len(c) > 3 and c[-2] not in "aeiou":
                expanded.add(c[:-1] + "ies")
                expanded.add(c[:-1] + "ied")
            if c.endswith("e"):
                expanded.add(c + "d")
                if len(c) > 4:
                    expanded.add(c[:-1] + "ing")
            else:
                expanded.add(c + "ed")
                expanded.add(c + "ing")
            if pos.lower().startswith("adj"):
                expanded.add(c + "ly")
        for f in sorted(expanded):
            if f not in forms:
                forms.append(f)

    return forms


def _count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*", text or ""))


def _term_pattern(term: str, pos: str = "") -> re.Pattern[str]:
    forms = _build_accepted_forms(term, pos)
    escaped = sorted({re.escape(f.lower()) for f in forms if f.strip()}, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b", re.IGNORECASE)


def _safe_float(value: Any, default: float) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


_FORBIDDEN_CLOZE_LEAK_RE = re.compile(
    r"\b(?:word\s*bank|options|choices|answer\s*key)\s*:",
    re.IGNORECASE,
)


def _safe_blank_sentence(
    cloze_sentence: str,
    term: str,
    blank_index: int,
    *,
    pos: str = "",
    forbidden_patterns: list[re.Pattern[str]] | None = None,
) -> str:
    """Ensure a sentence has an exact numbered blank `___N___` without leaking any answer."""
    marker = f"___{blank_index}___"
    fallback = f"In contemporary academic discourse, policymakers often highlight {marker} as a decisive factor."
    sent = (cloze_sentence or "").strip()
    own_pat = _term_pattern(term, pos)

    if re.search(r"_{3,}", sent):
        candidate = re.sub(r"_{3,}", marker, sent, count=1)
    elif own_pat.search(sent):
        candidate = own_pat.sub(marker, sent, count=1)
    else:
        return fallback

    # Guarantee neither this word/inflection nor any sibling target word leaks in the sentence
    if own_pat.search(candidate) or _FORBIDDEN_CLOZE_LEAK_RE.search(candidate):
        return fallback
    for other_pat in forbidden_patterns or ():
        if other_pat.search(candidate):
            return fallback
    return candidate


class VocabCourseService:
    """SQLite-backed 1-3-7 Active Recall Vocabulary & Paragraph Writing Course Engine."""

    @staticmethod
    def default_start_date() -> str:
        return local_today().isoformat()

    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else VOCAB_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Ensure base vocab_items table exists first
        VocabBank(db_path=self.db_path)
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 15000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(COURSE_SCHEMA_SQL)

    def _get_active_plan_row(self, conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
        return conn.execute(
            """
            SELECT * FROM vocab_course_plans
            WHERE user_id = ? AND status = 'active'
            ORDER BY id DESC LIMIT 1
            """,
            (user_id,),
        ).fetchone()

    def _serialize_word_card(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        return {
            "vocab_id": d["vocab_id"] if "vocab_id" in d else d["id"],
            "day_number": d.get("day_number"),
            "term": d["term"],
            "entry_type": d["entry_type"],
            "ipa": d["ipa"],
            "pos": d["pos"],
            "band_level": d["band_level"],
            "module_focus": d["module_focus"],
            "topic": d["topic"],
            "en_meaning": d["en_meaning"],
            "bn_meaning": d["bn_meaning"],
            "band6_equivalent": d["band6_equivalent"],
            "collocations": json.loads(d["collocations_json"]),
            "writing_example": d["writing_example"],
            "speaking_example": d["speaking_example"],
            "learned_at": d.get("learned_at"),
            "learned": bool(d.get("learned_at")),
            "day1_mastered": bool(d.get("day1_mastered", 0)),
            "day3_reviewed": bool(d.get("day3_reviewed", 0)),
            "day7_reviewed": bool(d.get("day7_reviewed", 0)),
            "cloze_missed_count": int(d.get("cloze_missed_count", 0) or 0),
        }

    # ---------------- 1. COURSE SETUP & 1-3-7 OVERVIEW ----------------

    def setup_course(
        self,
        *,
        user_id: str = "default",
        target_ielts_band: float = 8.0,
        duration_days: int = 14,
        target_total_words: int = 5000,
        start_date: str | None = None,
    ) -> dict[str, Any]:
        if not (6.5 <= float(target_ielts_band) <= 9.0):
            raise ValueError("target_ielts_band must be between 6.5 and 9.0.")
        if not (7 <= int(duration_days) <= 30):
            raise ValueError("duration_days must be between 7 and 30.")
        if not (10 <= int(target_total_words) <= 5000):
            raise ValueError("target_total_words must be between 10 and 5000.")

        dur = int(duration_days)
        target_words = int(target_total_words)
        words_per_day = math.ceil(target_words / dur)
        if start_date is not None and start_date.strip():
            raw_start = start_date.strip()[:10]
            try:
                plan_start = date.fromisoformat(raw_start).isoformat()
            except ValueError as exc:
                raise ValueError("start_date must be a valid ISO date (YYYY-MM-DD).") from exc
        else:
            plan_start = self.default_start_date()
        now_iso = _utcnow_iso()

        with self._connect() as conn:
            available_rows = conn.execute(
                """
                SELECT id FROM vocab_items
                ORDER BY
                    CASE band_level WHEN 'Band 8' THEN 1 WHEN 'Band 8.5' THEN 2 ELSE 3 END ASC,
                    id ASC
                """
            ).fetchall()
            available_ids = [int(r["id"]) for r in available_rows]
            available_in_db = len(available_ids)
            if available_in_db == 0:
                raise ValueError("No vocabulary items found in data/vocab.db.")

            # Archive previous active plan cleanly
            conn.execute(
                "UPDATE vocab_course_plans SET status = 'archived' WHERE user_id = ? AND status = 'active'",
                (user_id,),
            )
            cur = conn.execute(
                """
                INSERT INTO vocab_course_plans (
                    user_id, target_ielts_band, duration_days, target_total_words,
                    words_per_day, start_date, current_day, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, 'active', ?)
                """,
                (user_id, float(target_ielts_band), dur, target_words, words_per_day, plan_start, now_iso),
            )
            plan_id = int(cur.lastrowid)

            # Assign real DB words evenly without duplicating across days
            pool = available_ids[: min(target_words, available_in_db)]
            total_to_assign = len(pool)
            base_quota = total_to_assign // dur
            remainder = total_to_assign % dur

            cursor_idx = 0
            day_rows: list[tuple[int, int, int, int]] = []
            for d_num in range(1, dur + 1):
                count_for_day = base_quota + (1 if d_num <= remainder else 0)
                if count_for_day == 0 and cursor_idx < total_to_assign:
                    count_for_day = 1
                day_slice = pool[cursor_idx : cursor_idx + count_for_day]
                cursor_idx += len(day_slice)
                for pos_idx, vid in enumerate(day_slice):
                    day_rows.append((plan_id, d_num, vid, pos_idx))

            conn.executemany(
                """
                INSERT INTO vocab_course_day_words (plan_id, day_number, vocab_id, position_index)
                VALUES (?, ?, ?, ?)
                """,
                day_rows,
            )

        return self.get_overview(user_id=user_id)

    def get_overview(self, *, user_id: str = "default") -> dict[str, Any]:
        with self._connect() as conn:
            available_in_db = int(conn.execute("SELECT COUNT(*) FROM vocab_items").fetchone()[0])
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                return {
                    "has_active_plan": False,
                    "available_in_db": available_in_db,
                    "plan": None,
                    "schedule": [],
                    "summary": {
                        "assigned_total_words": 0,
                        "learned_words": 0,
                        "day1_mastered_words": 0,
                        "day3_reviewed_words": 0,
                        "day7_reviewed_words": 0,
                        "cloze_sets_completed": 0,
                        "paragraphs_evaluated": 0,
                    },
                }

            plan_id = int(plan["id"])
            dur = int(plan["duration_days"])
            try:
                start_dt = date.fromisoformat(str(plan["start_date"])[:10])
            except ValueError:
                start_dt = local_today()

            # Single aggregated query per day (zero N+1!)
            day_stats_rows = conn.execute(
                """
                SELECT day_number,
                       COUNT(*) AS assigned_count,
                       SUM(CASE WHEN learned_at IS NOT NULL THEN 1 ELSE 0 END) AS learned_count,
                       SUM(day1_mastered) AS day1_mastered_count,
                       SUM(day3_reviewed) AS day3_reviewed_count,
                       SUM(day7_reviewed) AS day7_reviewed_count,
                       SUM(CASE WHEN cloze_missed_count > 0 THEN 1 ELSE 0 END) AS missed_count
                FROM vocab_course_day_words
                WHERE plan_id = ?
                GROUP BY day_number
                """,
                (plan_id,),
            ).fetchall()
            stats_by_day = {int(r["day_number"]): dict(r) for r in day_stats_rows}

            cloze_rows = conn.execute(
                """
                SELECT day_number, MAX(score_0_100) AS best_score, COUNT(*) AS attempts
                FROM vocab_cloze_sets
                WHERE plan_id = ? AND status = 'submitted'
                GROUP BY day_number
                """,
                (plan_id,),
            ).fetchall()
            cloze_by_day = {int(r["day_number"]): dict(r) for r in cloze_rows}

            para_rows = conn.execute(
                """
                SELECT day_number, review_cycle, MAX(overall_score_0_100) AS best_score, MAX(estimated_band) AS best_band
                FROM vocab_paragraph_submissions
                WHERE plan_id = ?
                GROUP BY day_number, review_cycle
                """,
                (plan_id,),
            ).fetchall()
            para_by_day_cycle = {(int(r["day_number"]), str(r["review_cycle"])): dict(r) for r in para_rows}

            total_cloze_done = int(
                conn.execute(
                    "SELECT COUNT(*) FROM vocab_cloze_sets WHERE plan_id = ? AND status = 'submitted'",
                    (plan_id,),
                ).fetchone()[0]
            )
            total_paras_done = int(
                conn.execute(
                    "SELECT COUNT(*) FROM vocab_paragraph_submissions WHERE plan_id = ?",
                    (plan_id,),
                ).fetchone()[0]
            )

        schedule: list[dict[str, Any]] = []
        assigned_total = 0
        learned_total = 0
        d1_mastered_total = 0
        d3_rev_total = 0
        d7_rev_total = 0

        for d in range(1, dur + 1):
            st = stats_by_day.get(d, {})
            assigned = int(st.get("assigned_count") or 0)
            learned = int(st.get("learned_count") or 0)
            d1_m = int(st.get("day1_mastered_count") or 0)
            d3_r = int(st.get("day3_reviewed_count") or 0)
            d7_r = int(st.get("day7_reviewed_count") or 0)

            assigned_total += assigned
            learned_total += learned
            d1_mastered_total += d1_m
            d3_rev_total += d3_r
            d7_rev_total += d7_r

            day3_src = d - 2 if d >= 3 else None
            day7_src = d - 6 if d >= 7 else None
            day3_src_count = int(stats_by_day.get(day3_src, {}).get("assigned_count") or 0) if day3_src else 0
            day7_src_count = int(stats_by_day.get(day7_src, {}).get("assigned_count") or 0) if day7_src else 0

            c_info = cloze_by_day.get(d)
            p3 = para_by_day_cycle.get((d, "day3"))
            p7 = para_by_day_cycle.get((d, "day7"))

            schedule.append(
                {
                    "day_number": d,
                    "calendar_date": (start_dt + timedelta(days=d - 1)).isoformat(),
                    "stage1_new_words_count": assigned,
                    "stage1_learned_count": learned,
                    "stage2_cloze_ready": learned > 0,
                    "stage2_cloze_best_score": c_info["best_score"] if c_info else None,
                    "stage2_cloze_attempts": int(c_info["attempts"]) if c_info else 0,
                    "stage3_day3_source_day": day3_src,
                    "stage3_day3_words_count": day3_src_count,
                    "stage3_day3_best_band": p3["best_band"] if p3 else None,
                    "stage4_day7_source_day": day7_src,
                    "stage4_day7_words_count": day7_src_count,
                    "stage4_day7_best_band": p7["best_band"] if p7 else None,
                }
            )

        target_total = int(plan["target_total_words"])
        return {
            "has_active_plan": True,
            "available_in_db": available_in_db,
            "plan": {
                "id": plan_id,
                "user_id": plan["user_id"],
                "target_ielts_band": float(plan["target_ielts_band"]),
                "duration_days": dur,
                "target_total_words": target_total,
                "words_per_day": int(plan["words_per_day"]),
                "available_in_db": available_in_db,
                "assigned_total_words": assigned_total,
                "assigned_per_day_avg": round(assigned_total / dur, 1) if dur > 0 else 0,
                "remaining_shards_needed": max(0, target_total - available_in_db),
                "start_date": plan["start_date"],
                "current_day": int(plan["current_day"]),
                "status": plan["status"],
                "created_at": plan["created_at"],
            },
            "schedule": schedule,
            "summary": {
                "assigned_total_words": assigned_total,
                "learned_words": learned_total,
                "day1_mastered_words": d1_mastered_total,
                "day3_reviewed_words": d3_rev_total,
                "day7_reviewed_words": d7_rev_total,
                "cloze_sets_completed": total_cloze_done,
                "paragraphs_evaluated": total_paras_done,
            },
        }

    def get_day_words(self, *, day_number: int, user_id: str = "default") -> dict[str, Any]:
        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                raise ValueError("No active vocabulary course plan found. Call POST /api/vocab-course/setup first.")
            dur = int(plan["duration_days"])
            if not (1 <= day_number <= dur):
                raise ValueError(f"day_number must be between 1 and {dur}.")

            rows = conn.execute(
                """
                SELECT dw.day_number, dw.vocab_id, dw.learned_at, dw.day1_mastered,
                       dw.day3_reviewed, dw.day7_reviewed, dw.cloze_missed_count,
                       v.entry_type, v.term, v.ipa, v.pos, v.band_level, v.module_focus,
                       v.topic, v.en_meaning, v.bn_meaning, v.band6_equivalent,
                       v.collocations_json, v.writing_example, v.speaking_example
                FROM vocab_course_day_words dw
                JOIN vocab_items v ON v.id = dw.vocab_id
                WHERE dw.plan_id = ? AND dw.day_number = ?
                ORDER BY dw.position_index ASC, dw.id ASC
                """,
                (plan["id"], day_number),
            ).fetchall()

            latest_cloze = conn.execute(
                """
                SELECT id, set_count, score_0_100, status, generation_mode, created_at, submitted_at
                FROM vocab_cloze_sets
                WHERE plan_id = ? AND day_number = ?
                ORDER BY id DESC LIMIT 1
                """,
                (plan["id"], day_number),
            ).fetchone()

        words = [self._serialize_word_card(r) for r in rows]
        learned_count = sum(1 for w in words if w["learned"])
        return {
            "plan_id": int(plan["id"]),
            "day_number": day_number,
            "total_words": len(words),
            "learned_count": learned_count,
            "words": words,
            "day3_source_day": day_number - 2 if day_number >= 3 else None,
            "day7_source_day": day_number - 6 if day_number >= 7 else None,
            "latest_cloze": dict(latest_cloze) if latest_cloze else None,
        }

    # ---------------- 2. MARK LEARNED & 24H TRACKING ----------------

    def mark_words_learned(
        self,
        *,
        day_number: int,
        vocab_ids: list[int],
        learned: bool = True,
        user_id: str = "default",
    ) -> dict[str, Any]:
        if not vocab_ids:
            raise ValueError("Provide at least one vocab_id.")
        ts = _utcnow_iso() if learned else None

        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                raise ValueError("No active vocabulary course plan found. Call POST /api/vocab-course/setup first.")
            dur = int(plan["duration_days"])
            if not (1 <= day_number <= dur):
                raise ValueError(f"day_number must be between 1 and {dur}.")

            plan_id = int(plan["id"])
            placeholders = ",".join("?" for _ in vocab_ids)
            cur = conn.execute(
                f"""
                UPDATE vocab_course_day_words
                SET learned_at = ?
                WHERE plan_id = ? AND day_number = ? AND vocab_id IN ({placeholders})
                """,
                [ts, plan_id, day_number, *vocab_ids],
            )
            updated = int(cur.rowcount)

            if learned and day_number > int(plan["current_day"]):
                conn.execute(
                    "UPDATE vocab_course_plans SET current_day = ? WHERE id = ?",
                    (day_number, plan_id),
                )

            counts = conn.execute(
                """
                SELECT COUNT(*) AS total_words,
                       SUM(CASE WHEN learned_at IS NOT NULL THEN 1 ELSE 0 END) AS learned_count
                FROM vocab_course_day_words
                WHERE plan_id = ? AND day_number = ?
                """,
                (plan_id, day_number),
            ).fetchone()

        return {
            "plan_id": plan_id,
            "day_number": day_number,
            "updated_count": updated,
            "learned": learned,
            "learned_at": ts,
            "day_learned_count": int(counts["learned_count"] or 0),
            "day_total_words": int(counts["total_words"] or 0),
        }

    # ---------------- 3. STRICTLY OPTIONLESS 1-5 PARAGRAPH CLOZE ----------------

    def _get_learned_words_for_cloze(
        self,
        conn: sqlite3.Connection,
        plan_id: int,
        day_number: int,
        max_words: int = 25,
    ) -> list[sqlite3.Row]:
        cutoff_24h = (_utcnow() - timedelta(hours=24)).isoformat()
        rows = conn.execute(
            """
            SELECT dw.vocab_id, dw.day_number, dw.learned_at, dw.cloze_missed_count,
                   v.term, v.pos, v.topic, v.en_meaning, v.bn_meaning,
                   v.collocations_json, v.writing_example, v.cloze_sentence
            FROM vocab_course_day_words dw
            JOIN vocab_items v ON v.id = dw.vocab_id
            WHERE dw.plan_id = ?
              AND dw.learned_at IS NOT NULL
              AND (dw.day_number = ? OR dw.learned_at >= ?)
            ORDER BY
                CASE WHEN dw.day_number = ? THEN 0 ELSE 1 END ASC,
                dw.cloze_missed_count DESC,
                dw.learned_at DESC
            LIMIT ?
            """,
            (plan_id, day_number, cutoff_24h, day_number, max_words),
        ).fetchall()
        return rows

    def _build_deterministic_cloze_paragraphs(
        self,
        words: list[sqlite3.Row],
        set_count: int,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Compose 1-5 cohesive IELTS paragraphs with exact `___N___` blanks (ZERO options)."""
        actual_sets = max(1, min(set_count, len(words)))
        buckets: list[list[sqlite3.Row]] = [[] for _ in range(actual_sets)]
        for i, w in enumerate(words):
            buckets[i % actual_sets].append(w)

        all_term_patterns = [_term_pattern(str(w["term"]), str(w["pos"])) for w in words]
        word_to_idx = {id(w): i for i, w in enumerate(words)}

        paragraphs: list[dict[str, Any]] = []
        blanks_secret: list[dict[str, Any]] = []
        blank_idx = 1

        for p_idx, group in enumerate(buckets, start=1):
            sentences: list[str] = []
            p_blank_indices: list[int] = []
            for s_pos, w in enumerate(group):
                w_pos = word_to_idx[id(w)]
                other_patterns = [pat for idx_p, pat in enumerate(all_term_patterns) if idx_p != w_pos]
                sent = _safe_blank_sentence(
                    w["cloze_sentence"],
                    w["term"],
                    blank_idx,
                    pos=str(w["pos"]),
                    forbidden_patterns=other_patterns,
                )
                connector = _DISCOURSE_CONNECTORS[s_pos % len(_DISCOURSE_CONNECTORS)]
                if connector and sent:
                    # Lowercase first letter unless proper/blank
                    if not sent.startswith("___") and len(sent) > 1 and sent[0].isupper() and sent[1].islower():
                        sent = sent[0].lower() + sent[1:]
                    sent = connector + sent
                sentences.append(sent)
                p_blank_indices.append(blank_idx)
                blanks_secret.append(
                    {
                        "index": blank_idx,
                        "vocab_id": int(w["vocab_id"]),
                        "expected_term": str(w["term"]).strip(),
                        "accepted_forms": _build_accepted_forms(str(w["term"]), str(w["pos"])),
                        "pos": str(w["pos"]),
                        "topic": str(w["topic"]),
                    }
                )
                blank_idx += 1

            paragraphs.append(
                {
                    "paragraph_index": p_idx,
                    "text": " ".join(sentences),
                    "blank_indices": p_blank_indices,
                }
            )
        return paragraphs, blanks_secret

    async def _try_llm_cloze_paragraphs(
        self,
        words: list[sqlite3.Row],
        set_count: int,
        grader: Any,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str] | None:
        if grader is None:
            return None

        actual_sets = max(1, min(set_count, len(words)))
        blanks_secret: list[dict[str, Any]] = []
        word_specs: list[str] = []
        for idx, w in enumerate(words, start=1):
            blanks_secret.append(
                {
                    "index": idx,
                    "vocab_id": int(w["vocab_id"]),
                    "expected_term": str(w["term"]).strip(),
                    "accepted_forms": _build_accepted_forms(str(w["term"]), str(w["pos"])),
                    "pos": str(w["pos"]),
                    "topic": str(w["topic"]),
                }
            )
            word_specs.append(f"___{idx}___ = {w['term']} ({w['pos']}: {w['en_meaning']})")

        sys_prompt = (
            "You are an IELTS Band 9 Academic writer creating an OPTIONLESS active-recall cloze test. "
            "Write natural, cohesive IELTS Academic paragraphs where each target word is replaced ONLY by its exact "
            "marker `___1___`, `___2___`, etc. NEVER include the target word itself or any word bank/options in the text. "
            'Return ONLY valid JSON: {"paragraphs": [{"paragraph_index": 1, "text": "... ___1___ ... ___2___ ..."}]}'
        )
        user_prompt = (
            f"Create exactly {actual_sets} cohesive short IELTS Academic paragraphs using ALL {len(words)} blanks below "
            f"(every marker ___1___ through ___{len(words)}___ MUST appear exactly once across the paragraphs):\n"
            + "\n".join(word_specs)
        )

        ai_payload: dict[str, Any] | None = None
        gen_mode = "deterministic_template"
        try:
            if hasattr(grader, "current_target"):
                target = grader.current_target()
                if target.provider in ("gemini", "groq", "openrouter"):
                    if not target.has_credentials:
                        return None
                    ai_payload = await target.adapter.generate_json(
                        model=target.model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    gen_mode = f"{target.provider_label} ({target.model})"
                else:
                    health = await target.adapter.check_health()
                    if not health.get("online"):
                        return None
                    ai_payload = await target.adapter.generate_json(
                        model=target.model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    gen_mode = f"{target.provider_label} ({target.model})"
            elif hasattr(grader, "generate_json"):
                ai_payload = await grader.generate_json(
                    model="",
                    system_prompt=sys_prompt,
                    user_prompt=user_prompt,
                )
                gen_mode = "ai_generated"
        except Exception:
            return None

        if not isinstance(ai_payload, dict) or not isinstance(ai_payload.get("paragraphs"), list):
            return None

        raw_paras = ai_payload["paragraphs"]
        if len(raw_paras) != actual_sets:
            return None

        # Strictly verify EVERY marker ___1___..___N___ appears once and ZERO target answers leaked
        parsed_paras: list[dict[str, Any]] = []
        seen_indices: list[int] = []
        for p_i, p_obj in enumerate(raw_paras, start=1):
            text = str(p_obj.get("text", "")).strip() if isinstance(p_obj, dict) else ""
            if len(text) < 35:
                return None
            found_nums = [int(m) for m in re.findall(r"___(\d+)___", text)]
            if not found_nums:
                return None
            seen_indices.extend(found_nums)
            parsed_paras.append(
                {
                    "paragraph_index": p_i,
                    "text": text,
                    "blank_indices": found_nums,
                }
            )

        expected_indices = list(range(1, len(words) + 1))
        if sorted(seen_indices) != expected_indices:
            return None

        # Verify no target word, inflected form, or word-bank/options block leaked into the paragraph text
        full_text = " ".join(p["text"] for p in parsed_paras)
        if _FORBIDDEN_CLOZE_LEAK_RE.search(full_text):
            return None
        for b in blanks_secret:
            pat = _term_pattern(b["expected_term"], b.get("pos", ""))
            if pat.search(full_text):
                return None

        return parsed_paras, blanks_secret, gen_mode

    async def generate_cloze_set(
        self,
        *,
        day_number: int,
        set_count: int = 2,
        include_pos_hints: bool = False,
        user_id: str = "default",
        grader: Any | None = None,
    ) -> dict[str, Any]:
        if not (1 <= int(set_count) <= 5):
            raise ValueError("set_count must be between 1 and 5.")

        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                raise ValueError("No active vocabulary course plan found. Call POST /api/vocab-course/setup first.")
            dur = int(plan["duration_days"])
            if not (1 <= day_number <= dur):
                raise ValueError(f"day_number must be between 1 and {dur}.")
            plan_id = int(plan["id"])
            learned_rows = self._get_learned_words_for_cloze(conn, plan_id, day_number)

        if not learned_rows:
            raise ValueError(
                f"No learned words found for Day {day_number} (or last 24h). "
                "Mark at least 1 word as learned in Stage 1 first."
            )

        llm_res = await self._try_llm_cloze_paragraphs(learned_rows, int(set_count), grader)
        if llm_res is not None:
            paragraphs, blanks_secret, gen_mode = llm_res
        else:
            paragraphs, blanks_secret = self._build_deterministic_cloze_paragraphs(learned_rows, int(set_count))
            gen_mode = "deterministic_template"

        now_iso = _utcnow_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO vocab_cloze_sets (
                    plan_id, user_id, day_number, set_count, paragraphs_json,
                    blanks_json, generation_mode, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'generated', ?)
                """,
                (
                    plan_id,
                    user_id,
                    day_number,
                    len(paragraphs),
                    json.dumps(paragraphs, ensure_ascii=False),
                    json.dumps(blanks_secret, ensure_ascii=False),
                    gen_mode,
                    now_iso,
                ),
            )
            cloze_set_id = int(cur.lastrowid)

        # STRICT ACTIVE RECALL: NEVER return expected_term, accepted_forms, options, or distractors!
        public_blanks = [
            {
                "index": b["index"],
                "pos": b["pos"] if include_pos_hints else None,
            }
            for b in blanks_secret
        ]
        return {
            "cloze_set_id": cloze_set_id,
            "plan_id": plan_id,
            "day_number": day_number,
            "set_count": len(paragraphs),
            "total_blanks": len(public_blanks),
            "optionless": True,
            "generation_mode": gen_mode,
            "paragraphs": paragraphs,
            "blanks": public_blanks,
            "created_at": now_iso,
        }

    def submit_cloze_set(
        self,
        *,
        day_number: int,
        cloze_set_id: int,
        answers: dict[str, str],
        user_id: str = "default",
    ) -> dict[str, Any]:
        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                raise ValueError("No active vocabulary course plan found.")
            plan_id = int(plan["id"])
            row = conn.execute(
                """
                SELECT * FROM vocab_cloze_sets
                WHERE id = ? AND plan_id = ? AND day_number = ?
                """,
                (cloze_set_id, plan_id, day_number),
            ).fetchone()
            if not row:
                raise KeyError(f"Cloze set {cloze_set_id} not found for Day {day_number}.")

            blanks_secret: list[dict[str, Any]] = json.loads(row["blanks_json"])
            vocab_ids = [int(b["vocab_id"]) for b in blanks_secret]
            placeholders = ",".join("?" for _ in vocab_ids)
            v_rows = conn.execute(
                f"SELECT id, term, pos, en_meaning, bn_meaning, collocations_json FROM vocab_items WHERE id IN ({placeholders})",
                vocab_ids,
            ).fetchall()
            v_map = {int(r["id"]): dict(r) for r in v_rows}

            correct_count = 0
            missed_ids: list[int] = []
            results: list[dict[str, Any]] = []

            for b in blanks_secret:
                idx_str = str(b["index"])
                raw_user = str(answers.get(idx_str, "") or "").strip()
                norm_user = _normalize_token(raw_user)
                accepted_norms = {_normalize_token(f) for f in b.get("accepted_forms", [])}
                accepted_norms.add(_normalize_token(b["expected_term"]))
                is_correct = bool(norm_user) and norm_user in accepted_norms

                vid = int(b["vocab_id"])
                v_info = v_map.get(vid, {})
                if is_correct:
                    correct_count += 1
                    conn.execute(
                        """
                        UPDATE vocab_course_day_words
                        SET day1_mastered = 1
                        WHERE plan_id = ? AND vocab_id = ?
                        """,
                        (plan_id, vid),
                    )
                else:
                    missed_ids.append(vid)
                    conn.execute(
                        """
                        UPDATE vocab_course_day_words
                        SET cloze_missed_count = cloze_missed_count + 1
                        WHERE plan_id = ? AND vocab_id = ?
                        """,
                        (plan_id, vid),
                    )

                results.append(
                    {
                        "index": b["index"],
                        "vocab_id": vid,
                        "user_answer": raw_user,
                        "is_correct": is_correct,
                        "expected_term": b["expected_term"],
                        "pos": v_info.get("pos", b.get("pos", "")),
                        "en_meaning": v_info.get("en_meaning", ""),
                        "bn_meaning": v_info.get("bn_meaning", ""),
                        "collocations": json.loads(v_info["collocations_json"]) if v_info.get("collocations_json") else [],
                    }
                )

            total = len(blanks_secret)
            score_0_100 = round((correct_count / total) * 100.0, 1) if total > 0 else 0.0
            submitted_at = _utcnow_iso()
            unique_missed = list(dict.fromkeys(missed_ids))

            conn.execute(
                """
                UPDATE vocab_cloze_sets
                SET user_answers_json = ?, score_0_100 = ?, missed_vocab_ids_json = ?,
                    status = 'submitted', submitted_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(answers, ensure_ascii=False),
                    score_0_100,
                    json.dumps(unique_missed),
                    submitted_at,
                    cloze_set_id,
                ),
            )

        return {
            "cloze_set_id": cloze_set_id,
            "day_number": day_number,
            "total_blanks": total,
            "correct_count": correct_count,
            "score_0_100": score_0_100,
            "missed_vocab_ids": unique_missed,
            "results": results,
            "submitted_at": submitted_at,
        }

    # ---------------- 4. DAY 3 & DAY 7 REVIEW QUEUE ----------------

    def get_review_queue(self, *, day_number: int, user_id: str = "default") -> dict[str, Any]:
        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            if not plan:
                raise ValueError("No active vocabulary course plan found. Call POST /api/vocab-course/setup first.")
            dur = int(plan["duration_days"])
            if not (1 <= day_number <= dur):
                raise ValueError(f"day_number must be between 1 and {dur}.")
            plan_id = int(plan["id"])

            day3_src = day_number - 2 if day_number >= 3 else None
            day7_src = day_number - 6 if day_number >= 7 else None

            def _fetch_for_source(src_day: int | None) -> list[dict[str, Any]]:
                if src_day is None:
                    return []
                rows = conn.execute(
                    """
                    SELECT dw.day_number, dw.vocab_id, dw.learned_at, dw.day1_mastered,
                           dw.day3_reviewed, dw.day7_reviewed, dw.cloze_missed_count,
                           v.entry_type, v.term, v.ipa, v.pos, v.band_level, v.module_focus,
                           v.topic, v.en_meaning, v.bn_meaning, v.band6_equivalent,
                           v.collocations_json, v.writing_example, v.speaking_example
                    FROM vocab_course_day_words dw
                    JOIN vocab_items v ON v.id = dw.vocab_id
                    WHERE dw.plan_id = ? AND dw.day_number = ?
                    ORDER BY dw.cloze_missed_count DESC, dw.day1_mastered ASC, dw.position_index ASC
                    """,
                    (plan_id, src_day),
                ).fetchall()
                items = []
                for r in rows:
                    card = self._serialize_word_card(r)
                    card["priority_missed"] = card["cloze_missed_count"] > 0
                    items.append(card)
                return items

            day3_words = _fetch_for_source(day3_src)
            day7_words = _fetch_for_source(day7_src)

        return {
            "plan_id": plan_id,
            "day_number": day_number,
            "day3": {
                "due": day3_src is not None and len(day3_words) > 0,
                "source_day": day3_src,
                "total_words": len(day3_words),
                "priority_missed_count": sum(1 for w in day3_words if w["priority_missed"]),
                "words": day3_words,
            },
            "day7": {
                "due": day7_src is not None and len(day7_words) > 0,
                "source_day": day7_src,
                "total_words": len(day7_words),
                "priority_missed_count": sum(1 for w in day7_words if w["priority_missed"]),
                "words": day7_words,
            },
        }

    # ---------------- 5. DAY 3 & DAY 7 PARAGRAPH AI EXAMINER ----------------

    def _deterministic_paragraph_eval(
        self,
        *,
        user_paragraph: str,
        target_words: list[dict[str, Any]],
        review_cycle: str,
    ) -> dict[str, Any]:
        para = user_paragraph.strip()
        wc = _count_words(para)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", para) if s.strip()]

        word_usage_results: list[dict[str, Any]] = []
        correct_words = 0
        misused_words = 0

        for w in target_words:
            term = w["term"]
            pos = w["pos"]
            colls: list[str] = w["collocations"]
            pat = _term_pattern(term, pos)
            found = pat.search(para) is not None
            matched_coll = next((c for c in colls if c.lower() in para.lower()), None)

            if not found:
                status = "missing"
                why = f"Target term '{term}' was not used in your paragraph."
            else:
                # Check minimal contextual well-formedness (sentence length >= 6 words)
                matching_sent = next((s for s in sentences if pat.search(s)), para)
                if _count_words(matching_sent) < 6:
                    status = "misused"
                    misused_words += 1
                    why = (
                        f"'{term}' appeared in a very fragmented clause ({_count_words(matching_sent)} words). "
                        "Embed it inside a complete IELTS Academic clause with a natural collocation."
                    )
                else:
                    status = "correct"
                    correct_words += 1
                    if matched_coll:
                        why = f"Used '{term}' accurately with Band 8-9 collocation '{matched_coll}'."
                    else:
                        why = (
                            f"Used '{term}' accurately in context. To reach Band 9, pair it with "
                            f"'{colls[0]}'." if colls else f"Used '{term}' accurately in context."
                        )

            example_sentence = w["writing_example"]
            if colls and colls[0].lower() not in example_sentence.lower():
                correct_usage_example = f"{example_sentence} (Key collocation: {colls[0]})"
            else:
                correct_usage_example = example_sentence

            word_usage_results.append(
                {
                    "vocab_id": w["id"],
                    "term": term,
                    "bn_meaning": w["bn_meaning"],
                    "status": status,
                    "why_wrong_or_right": why,
                    "correct_usage_example": correct_usage_example,
                }
            )

        # Deterministic grammar & academic register audit
        grammar_corrections: list[dict[str, str]] = []
        for pattern, replacement, explanation in _INFORMAL_CHECKS:
            m = re.search(pattern, para, re.IGNORECASE)
            if m:
                grammar_corrections.append(
                    {
                        "original": m.group(0),
                        "corrected": replacement,
                        "rule_explanation": explanation,
                    }
                )

        if para and not para[0].isupper():
            grammar_corrections.append(
                {
                    "original": para[:25],
                    "corrected": para[0].upper() + para[1:25],
                    "rule_explanation": "Begin every academic paragraph with a capital letter.",
                }
            )
        if para and not para.endswith((".", "!", "?")):
            grammar_corrections.append(
                {
                    "original": para[-25:],
                    "corrected": para[-25:] + ".",
                    "rule_explanation": "Close the final sentence with terminal punctuation.",
                }
            )
        if len(sentences) == 1 and wc >= 35:
            grammar_corrections.append(
                {
                    "original": para[:60] + "...",
                    "corrected": "Split into 2-3 cohesive sentences linked with academic connectors (e.g. 'Furthermore,', 'Consequently,').",
                    "rule_explanation": "Avoid long run-on single-sentence paragraphs to protect Grammatical Range & Accuracy.",
                }
            )

        # Transparent deterministic scoring
        total_t = max(1, len(target_words))
        lexical_ratio = (correct_words + 0.4 * misused_words) / total_t
        lexical_score = round(min(100.0, max(20.0, lexical_ratio * 92.0 + (8.0 if wc >= 60 else 0.0))), 1)

        grammar_base = 84.0 if wc >= 45 else 74.0
        grammar_score = round(max(40.0, min(95.0, grammar_base - len(grammar_corrections) * 7.0)), 1)
        overall_score = round(0.55 * lexical_score + 0.45 * grammar_score, 1)

        # Map 0..100 -> honest IELTS Band 4.5..8.5
        est_band = round_ielts_band(4.0 + (overall_score / 100.0) * 4.5)

        # Build a clean Band 9 reference rewrite weaving the target words
        polished_parts = [w["writing_example"] for w in target_words[:4]]
        band9_rewrite = " ".join(polished_parts)

        missing_terms = [r["term"] for r in word_usage_results if r["status"] != "correct"]
        if missing_terms:
            bn_tip = (
                f"আপনার প্যারাগ্রাফে {', '.join(missing_terms[:3])} শব্দগুলো সঠিকভাবে ব্যবহার হয়নি। "
                f"{'Day 3' if review_cycle == 'day3' else 'Day 7'} রিভিউয়ে প্রতিটি শব্দের সঠিক collocation সহ "
                "একটি পূর্ণাঙ্গ IELTS বাক্য লিখে আবার অনুশীলন করুন।"
            )
        else:
            bn_tip = (
                f"চমৎকার! {'Day 3' if review_cycle == 'day3' else 'Day 7'} রিভিউয়ে সব টার্গেট শব্দ সঠিকভাবে ব্যবহার করেছেন। "
                "Band 8.5–9.0 পেতে complex clause ও formal academic connectors আরও বাড়ান।"
            )

        return {
            "overall_score_0_100": overall_score,
            "estimated_band": est_band,
            "grammar_score": grammar_score,
            "grammar_score_0_100": grammar_score,
            "lexical_score_0_100": lexical_score,
            "word_usage_results": word_usage_results,
            "grammar_corrections": grammar_corrections,
            "band9_rewrite": band9_rewrite,
            "bangla_coach_tip": bn_tip,
            "evaluation_mode": "deterministic_offline_fallback",
            "provider_used": "deterministic_offline",
            "provider_label": "Deterministic Offline Fallback",
            "model_used": "deterministic-rubric-v1",
        }

    async def evaluate_paragraph(
        self,
        *,
        day_number: int,
        review_cycle: str,
        target_vocab_ids: list[int],
        user_paragraph: str,
        user_id: str = "default",
        grader: Any | None = None,
    ) -> dict[str, Any]:
        if review_cycle not in ("day3", "day7"):
            raise ValueError("review_cycle must be 'day3' or 'day7'.")
        if not target_vocab_ids:
            raise ValueError("Provide at least 1 target_vocab_id to audit.")

        wc = _count_words(user_paragraph)
        if wc < MIN_PARAGRAPH_WORDS:
            raise ValueError(
                f"Paragraph too short ({wc} words). Write at least {MIN_PARAGRAPH_WORDS} words "
                "so the examiner can evaluate your grammar and vocabulary usage accurately."
            )

        with self._connect() as conn:
            plan = self._get_active_plan_row(conn, user_id)
            plan_id = int(plan["id"]) if plan else None

            placeholders = ",".join("?" for _ in target_vocab_ids)
            v_rows = conn.execute(
                f"""
                SELECT id, term, pos, en_meaning, bn_meaning, collocations_json, writing_example
                FROM vocab_items WHERE id IN ({placeholders})
                """,
                target_vocab_ids,
            ).fetchall()

        if not v_rows:
            raise ValueError("None of the provided target_vocab_ids exist in data/vocab.db.")

        by_id = {
            int(r["id"]): {
                "id": int(r["id"]),
                "term": str(r["term"]),
                "pos": str(r["pos"]),
                "en_meaning": str(r["en_meaning"]),
                "bn_meaning": str(r["bn_meaning"]),
                "collocations": json.loads(r["collocations_json"]),
                "writing_example": str(r["writing_example"]),
            }
            for r in v_rows
        }
        ordered_targets = [by_id[vid] for vid in dict.fromkeys(target_vocab_ids) if vid in by_id]

        det = self._deterministic_paragraph_eval(
            user_paragraph=user_paragraph,
            target_words=ordered_targets,
            review_cycle=review_cycle,
        )

        final_eval = det

        if grader is not None:
            sys_prompt = (
                "You are an official IELTS Band 9 Lexical Resource & Grammar Examiner. "
                "Audit the student's self-written paragraph against EVERY target vocabulary word. "
                "Return ONLY valid JSON matching this schema:\n"
                "{\n"
                '  "overall_score_0_100": 78,\n'
                '  "estimated_band": 7.5,\n'
                '  "grammar_score": 80,\n'
                '  "word_usage_results": [\n'
                '    {"vocab_id": 1, "term": "...", "status": "correct|misused|missing", '
                '"why_wrong_or_right": "...", "correct_usage_example": "..."}\n'
                "  ],\n"
                '  "grammar_corrections": [{"original": "...", "corrected": "...", "rule_explanation": "..."}],\n'
                '  "band9_rewrite": "Cohesive Band 9 rewrite of the student paragraph using all target words naturally.",\n'
                '  "bangla_coach_tip": "Concise 1-2 sentence coaching tip in proper Unicode Bangla."\n'
                "}"
            )
            word_list_txt = "\n".join(
                f"- vocab_id={w['id']} | {w['term']} ({w['pos']}): {w['en_meaning']} | Collocations: {', '.join(w['collocations'])}"
                for w in ordered_targets
            )
            user_prompt = (
                f"Review Cycle: {review_cycle.upper()} (Day {day_number})\n"
                f"Target Vocabulary Words:\n{word_list_txt}\n\n"
                f"Student Paragraph ({wc} words):\n{user_paragraph.strip()}"
            )

            ai_res: dict[str, Any] | None = None
            provider_used = ""
            provider_label = ""
            model_used = ""
            failover_events: list[str] = []

            if hasattr(grader, "generate_json_with_meta"):
                try:
                    ai_res, meta = await grader.generate_json_with_meta(
                        model="",
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    provider_used = meta["provider_used"]
                    provider_label = meta["provider_label"]
                    model_used = meta["model_used"]
                    failover_events = list(meta.get("failover_events") or [])
                except AIProviderUnavailableError as exc:
                    if exc.status_code in (401, 403, 429):
                        raise
                    failover_events = list(getattr(exc, "failover_events", []) or [])
                    ai_res = None
            elif hasattr(grader, "current_target"):
                target = grader.current_target()
                if target.provider in ("gemini", "groq", "openrouter"):
                    # Cloud providers: surface real auth/rate/network errors honestly
                    ai_res = await target.adapter.generate_json(
                        model=target.model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    provider_used = target.provider
                    provider_label = target.provider_label
                    model_used = target.model
                else:
                    health = await target.adapter.check_health()
                    if health.get("online"):
                        try:
                            ai_res = await target.adapter.generate_json(
                                model=target.model,
                                system_prompt=sys_prompt,
                                user_prompt=user_prompt,
                            )
                            provider_used = target.provider
                            provider_label = target.provider_label
                            model_used = target.model
                        except AIProviderUnavailableError:
                            ai_res = None
            elif hasattr(grader, "generate_json"):
                try:
                    ai_res = await grader.generate_json(
                        model="",
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                    )
                    provider_used = "ai_provider"
                    provider_label = "AI Examiner"
                    model_used = "configured-model"
                except AIProviderUnavailableError:
                    raise
                except Exception:
                    ai_res = None

            if not (isinstance(ai_res, dict) and ai_res) and failover_events:
                final_eval["failover_events"] = failover_events

            if isinstance(ai_res, dict) and ai_res:
                # Merge AI word audits cleanly while guaranteeing EVERY target word is audited
                ai_by_term: dict[str, dict[str, Any]] = {}
                for item in ai_res.get("word_usage_results") or []:
                    if isinstance(item, dict) and item.get("term"):
                        ai_by_term[str(item["term"]).strip().lower()] = item

                merged_words: list[dict[str, Any]] = []
                for det_w in det["word_usage_results"]:
                    ai_w = ai_by_term.get(det_w["term"].lower())
                    if ai_w and str(ai_w.get("status", "")).lower() in ("correct", "misused", "missing"):
                        merged_words.append(
                            {
                                "vocab_id": det_w["vocab_id"],
                                "term": det_w["term"],
                                "bn_meaning": det_w["bn_meaning"],
                                "status": str(ai_w["status"]).lower(),
                                "why_wrong_or_right": str(ai_w.get("why_wrong_or_right") or det_w["why_wrong_or_right"]).strip(),
                                "correct_usage_example": str(ai_w.get("correct_usage_example") or det_w["correct_usage_example"]).strip(),
                            }
                        )
                    else:
                        merged_words.append(det_w)

                raw_overall = _safe_float(ai_res.get("overall_score_0_100"), det["overall_score_0_100"])
                raw_grammar = _safe_float(
                    ai_res.get("grammar_score", ai_res.get("grammar_score_0_100")),
                    det["grammar_score"],
                )
                raw_band = _safe_float(ai_res.get("estimated_band"), det["estimated_band"])

                clean_corr: list[dict[str, str]] = []
                for c in ai_res.get("grammar_corrections") or []:
                    if isinstance(c, dict) and c.get("original") and c.get("corrected"):
                        clean_corr.append(
                            {
                                "original": str(c["original"]).strip(),
                                "corrected": str(c["corrected"]).strip(),
                                "rule_explanation": str(c.get("rule_explanation") or "").strip(),
                            }
                        )

                final_eval = {
                    "overall_score_0_100": round(max(0.0, min(100.0, raw_overall)), 1),
                    "estimated_band": round_ielts_band(raw_band),
                    "grammar_score": round(max(0.0, min(100.0, raw_grammar)), 1),
                    "grammar_score_0_100": round(max(0.0, min(100.0, raw_grammar)), 1),
                    "lexical_score_0_100": det["lexical_score_0_100"],
                    "word_usage_results": merged_words,
                    "grammar_corrections": clean_corr or det["grammar_corrections"],
                    "band9_rewrite": str(ai_res.get("band9_rewrite") or det["band9_rewrite"]).strip(),
                    "bangla_coach_tip": str(ai_res.get("bangla_coach_tip") or det["bangla_coach_tip"]).strip(),
                    "evaluation_mode": f"{provider_label} ({model_used})" if provider_label else "ai_examiner",
                    "provider_used": provider_used or "ai_provider",
                    "provider_label": provider_label or "AI Examiner",
                    "model_used": model_used or "configured-model",
                    "failover_events": failover_events,
                }

        now_iso = _utcnow_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO vocab_paragraph_submissions (
                    plan_id, user_id, day_number, review_cycle, target_vocab_ids_json,
                    user_paragraph, word_count, evaluation_json, overall_score_0_100,
                    estimated_band, grammar_score, evaluation_mode, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    user_id,
                    day_number,
                    review_cycle,
                    json.dumps([w["id"] for w in ordered_targets]),
                    user_paragraph.strip(),
                    wc,
                    json.dumps(final_eval, ensure_ascii=False),
                    final_eval["overall_score_0_100"],
                    final_eval["estimated_band"],
                    final_eval["grammar_score"],
                    final_eval["evaluation_mode"],
                    now_iso,
                ),
            )
            sub_id = int(cur.lastrowid)

            # Update Day 3 / Day 7 reviewed flags for words used correctly
            if plan_id is not None:
                col_flag = "day3_reviewed" if review_cycle == "day3" else "day7_reviewed"
                correct_vids = [
                    int(r["vocab_id"])
                    for r in final_eval["word_usage_results"]
                    if r["status"] == "correct"
                ]
                if correct_vids:
                    ph = ",".join("?" for _ in correct_vids)
                    conn.execute(
                        f"UPDATE vocab_course_day_words SET {col_flag} = 1 WHERE plan_id = ? AND vocab_id IN ({ph})",
                        [plan_id, *correct_vids],
                    )

        return {
            "submission_id": sub_id,
            "plan_id": plan_id,
            "day_number": day_number,
            "review_cycle": review_cycle,
            "word_count": wc,
            "created_at": now_iso,
            **final_eval,
        }

    def list_paragraph_submissions(self, *, user_id: str = "default", limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, plan_id, day_number, review_cycle, word_count,
                       overall_score_0_100, estimated_band, grammar_score,
                       evaluation_mode, created_at
                FROM vocab_paragraph_submissions
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]
