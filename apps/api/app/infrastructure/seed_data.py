"""Idempotent database seeder powered by modular original IELTS content banks."""

from __future__ import annotations

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.infrastructure.db import ensure_schema_migrations
from app.infrastructure.models import (
    ListeningTest,
    ReadingTest,
    SpeakingTopic,
    UserProfile,
    WritingPrompt,
)
from app.infrastructure.question_bank_store import (
    compute_builtin_shards_fingerprint,
    get_cached_builtin_banks,
)


def _sync_fields(obj: object, values: dict) -> bool:
    """Update only changed attributes on an ORM object so unchanged rows aren't rewritten."""
    changed = False
    for key, val in values.items():
        if getattr(obj, key) != val:
            setattr(obj, key, val)
            changed = True
    return changed


def seed_database(db: Session, *, force: bool = False) -> None:
    """Idempotently seed default profile and full original IELTS mock banks.

    Uses a lightweight `_seed_meta` fingerprint check so unchanged restarts finish in <3 ms
    while any added, edited, or deleted mock shard updates immediately.
    """
    ensure_schema_migrations(db.get_bind())
    profile_created = False
    if not db.get(UserProfile, 1):
        db.add(UserProfile(id=1))
        profile_created = True

    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS _seed_meta ("
            "key TEXT PRIMARY KEY, "
            "value TEXT NOT NULL)"
        )
    )

    fp = compute_builtin_shards_fingerprint()
    if not force:
        row = db.execute(
            text("SELECT value FROM _seed_meta WHERE key = 'builtin_shards_fp'")
        ).fetchone()
        if row and row[0] == fp:
            has_all = (
                (db.scalar(select(func.count(WritingPrompt.id))) or 0) > 0
                and (db.scalar(select(func.count(SpeakingTopic.id))) or 0) > 0
                and (db.scalar(select(func.count(ReadingTest.id))) or 0) > 0
                and (db.scalar(select(func.count(ListeningTest.id))) or 0) > 0
            )
            if has_all:
                if profile_created:
                    db.commit()
                return

    _, banks = get_cached_builtin_banks()

    existing_w = {row.slug: row for row in db.query(WritingPrompt).all()}
    for item in banks["writing_prompts"]:
        clean_w = {
            "slug": item["slug"],
            "task_type": item["task_type"],
            "exam_track": item["exam_track"],
            "pool_type": item.get("pool_type", "full_mock"),
            "difficulty_tier": item.get("difficulty_tier", "standard"),
            "category": item["category"],
            "title": item["title"],
            "prompt_text": item["prompt_text"],
            "chart_data_json": item.get("chart_data_json"),
            "min_words": item["min_words"],
            "recommended_minutes": item["recommended_minutes"],
        }
        if clean_w["slug"] not in existing_w:
            db.add(WritingPrompt(**clean_w))
        else:
            _sync_fields(existing_w[clean_w["slug"]], clean_w)

    existing_s = {row.slug: row for row in db.query(SpeakingTopic).all()}
    all_speaking = [*banks["speaking"], *banks.get("speaking_practice", [])]
    for item in all_speaking:
        clean_s = {
            "slug": item["slug"],
            "title": item["title"],
            "category": item["category"],
            "difficulty": item["difficulty"],
            "pool_type": item.get("pool_type", "full_mock"),
            "difficulty_tier": item.get("difficulty_tier", "standard"),
            "part1_questions_json": item["part1_questions_json"],
            "part2_cue_card_json": item["part2_cue_card_json"],
            "part3_questions_json": item["part3_questions_json"],
        }
        if clean_s["slug"] not in existing_s:
            db.add(SpeakingTopic(**clean_s))
        else:
            _sync_fields(existing_s[clean_s["slug"]], clean_s)

    existing_r = {row.slug: row for row in db.query(ReadingTest).all()}
    all_reading = [*banks["reading"], *banks.get("reading_practice", [])]
    for item in all_reading:
        clean_r = {
            "slug": item["slug"],
            "title": item["title"],
            "exam_track": item["exam_track"],
            "duration_minutes": item["duration_minutes"],
            "pool_type": item.get("pool_type", "full_mock"),
            "difficulty_tier": item.get("difficulty_tier", "standard"),
            "passages_json": item["passages_json"],
        }
        if clean_r["slug"] not in existing_r:
            db.add(ReadingTest(**clean_r))
        else:
            _sync_fields(existing_r[clean_r["slug"]], clean_r)

    existing_l = {row.slug: row for row in db.query(ListeningTest).all()}
    all_listening = [*banks["listening"], *banks.get("listening_practice", [])]
    for item in all_listening:
        clean_item = {
            "slug": item["slug"],
            "title": item["title"],
            "duration_minutes": item["duration_minutes"],
            "pool_type": item.get("pool_type", "full_mock"),
            "difficulty_tier": item.get("difficulty_tier", "standard"),
            "sections_json": item["sections_json"],
        }
        if clean_item["slug"] not in existing_l:
            db.add(ListeningTest(**clean_item))
        else:
            _sync_fields(existing_l[clean_item["slug"]], clean_item)

    db.execute(
        text(
            "INSERT INTO _seed_meta (key, value) VALUES ('builtin_shards_fp', :fp) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        ),
        {"fp": fp},
    )
    db.commit()
