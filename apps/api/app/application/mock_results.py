"""Bands a learner earned on the exact tests a mock exam is made of."""
from __future__ import annotations

from sqlalchemy.orm import Session, selectinload

from app.domain.scoring import compute_weighted_writing_band
from app.infrastructure.content.writing_loader import load_writing_mocks
from app.infrastructure.models import (
    ListeningAttempt,
    ReadingAttempt,
    SpeakingSession,
    WritingPrompt,
    WritingSubmission,
)

SPEAKING_PARTS = {1, 2, 3}


def _latest_full_test_bands(db: Session, model: type[ReadingAttempt] | type[ListeningAttempt]) -> dict[int, float]:
    rows = (
        db.query(model.test_id, model.band_score)
        .filter(model.counts_toward_band)
        .order_by(model.created_at, model.id)
    )
    return {test_id: band for test_id, band in rows}


def _writing_bands(db: Session) -> dict[int, float]:
    """Band by Task 2 prompt. A paired set needs an essay for both tasks."""
    essays = {
        prompt_id: band
        for prompt_id, band in db.query(WritingSubmission.prompt_id, WritingSubmission.overall_band).order_by(
            WritingSubmission.created_at, WritingSubmission.id
        )
    }
    if not essays:
        return {}
    id_by_slug = {slug: prompt_id for slug, prompt_id in db.query(WritingPrompt.slug, WritingPrompt.id)}
    bands = dict(essays)  # a prompt outside a paired set stands on its own
    for pair in load_writing_mocks(pool="all"):
        task1, task2 = (id_by_slug.get(str(pair[task]["slug"]).strip()) for task in ("task1", "task2"))
        if task2 not in essays:
            continue
        if task1 in essays:
            bands[task2] = compute_weighted_writing_band(essays[task1], essays[task2])
        else:
            bands.pop(task2)
    return bands


def _speaking_bands(db: Session) -> dict[int, float]:
    sessions = (
        db.query(SpeakingSession)
        .options(selectinload(SpeakingSession.turns))
        .filter(SpeakingSession.overall_band.is_not(None))
        .order_by(SpeakingSession.created_at, SpeakingSession.id)
    )
    return {s.topic_id: s.overall_band for s in sessions if SPEAKING_PARTS <= {t.part for t in s.turns}}


def attach_own_bands(db: Session, mocks: list[dict]) -> None:
    """Give each mock `own_bands`: its latest complete result per skill, or None where there is none."""
    bands = {
        "listening": _latest_full_test_bands(db, ListeningAttempt),
        "reading": _latest_full_test_bands(db, ReadingAttempt),
        "writing": _writing_bands(db),
        "speaking": _speaking_bands(db),
    }
    for mock in mocks:
        mock["own_bands"] = {skill: by_test.get(mock[f"{skill}_app_id"]) for skill, by_test in bands.items()}
