"""FastAPI router for IELTS Band 8-9 Vocabulary, SM-2 Active Learning & 4-Mode Testing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.application.ports import AIProviderUnavailableError
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.db import get_db
from app.infrastructure.llm_factory import get_dynamic_grader
from app.infrastructure.models import UserProfile


vocab_router = APIRouter(prefix="/api/vocab", tags=["vocabulary"])

_vocab_bank = VocabBank()


def get_vocab_bank() -> VocabBank:
    return _vocab_bank


def get_vocab_ollama() -> Any:
    return get_dynamic_grader()


class VocabReviewRequest(BaseModel):
    vocab_id: int = Field(ge=1)
    quality: int = Field(ge=0, le=5)
    user_id: str = Field(default="default", min_length=1, max_length=64)


class VocabEnqueueRequest(BaseModel):
    vocab_ids: list[int] = Field(min_length=1, max_length=100)
    user_id: str = Field(default="default", min_length=1, max_length=64)


class VocabTestGenerateRequest(BaseModel):
    entry_type: str | None = Field(default=None, pattern="^(word|phrase)$")
    topic: str | None = Field(default=None, max_length=64)
    module_focus: str | None = Field(default=None, pattern="^(writing|speaking|both)$")
    mode: str = Field(default="mixed", pattern="^(cloze|band_upgrade|bn_to_en|mixed)$")
    count: int = Field(default=10, ge=1, le=40)


class VocabTestAnswerItem(BaseModel):
    vocab_id: int = Field(ge=1)
    selected_answer: str = Field(default="", max_length=500)


class VocabTestSubmitRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    mode: str = Field(default="mixed", pattern="^(cloze|band_upgrade|bn_to_en|mixed)$")
    topic: str = Field(default="all", max_length=64)
    answers: list[VocabTestAnswerItem] = Field(min_length=1, max_length=40)


class VocabActiveCheckRequest(BaseModel):
    vocab_id: int = Field(ge=1)
    user_sentence: str = Field(min_length=5, max_length=1200)


@vocab_router.get("/stats")
def vocab_stats(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    bank: VocabBank = Depends(get_vocab_bank),
):
    return bank.get_stats(user_id=user_id)


@vocab_router.get("/items")
def vocab_items(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    entry_type: str | None = Query(default=None, pattern="^(all|word|phrase)$"),
    topic: str | None = Query(default=None, max_length=64),
    module_focus: str | None = Query(default=None, pattern="^(all|writing|speaking|both)$"),
    status: str | None = Query(default=None, pattern="^(all|new|learning|review|mastered)$"),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
    bank: VocabBank = Depends(get_vocab_bank),
):
    return bank.list_items(
        user_id=user_id,
        entry_type=None if entry_type == "all" else entry_type,
        topic=topic,
        module_focus=None if module_focus == "all" else module_focus,
        status=None if status == "all" else status,
        q=q,
        page=page,
        page_size=page_size,
    )


@vocab_router.get("/due")
def vocab_due(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    limit: int = Query(default=20, ge=1, le=50),
    topic: str | None = Query(default=None, max_length=64),
    entry_type: str | None = Query(default=None, pattern="^(all|word|phrase)$"),
    bank: VocabBank = Depends(get_vocab_bank),
):
    items = bank.get_due_queue(
        user_id=user_id,
        limit=limit,
        topic=topic,
        entry_type=None if entry_type == "all" else entry_type,
    )
    return {"count": len(items), "items": items}


@vocab_router.post("/review")
def vocab_review(
    payload: VocabReviewRequest,
    bank: VocabBank = Depends(get_vocab_bank),
):
    try:
        return bank.record_review(
            user_id=payload.user_id,
            vocab_id=payload.vocab_id,
            quality=payload.quality,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@vocab_router.post("/enqueue")
def vocab_enqueue(
    payload: VocabEnqueueRequest,
    bank: VocabBank = Depends(get_vocab_bank),
):
    added = bank.enqueue_for_review(user_id=payload.user_id, vocab_ids=payload.vocab_ids)
    return {"enqueued": added}


@vocab_router.post("/test/generate")
def vocab_test_generate(
    payload: VocabTestGenerateRequest,
    bank: VocabBank = Depends(get_vocab_bank),
):
    try:
        return bank.generate_test(
            entry_type=payload.entry_type,
            topic=payload.topic,
            module_focus=payload.module_focus,
            mode=payload.mode,
            count=payload.count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_router.post("/test/submit")
def vocab_test_submit(
    payload: VocabTestSubmitRequest,
    bank: VocabBank = Depends(get_vocab_bank),
):
    try:
        return bank.submit_test(
            user_id=payload.user_id,
            mode=payload.mode,
            topic=payload.topic,
            answers=[a.model_dump() for a in payload.answers],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_router.get("/test/sessions")
def vocab_test_sessions(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    limit: int = Query(default=15, ge=1, le=100),
    bank: VocabBank = Depends(get_vocab_bank),
):
    return bank.list_test_sessions(user_id=user_id, limit=limit)


@vocab_router.post("/active-check")
async def vocab_active_check(
    payload: VocabActiveCheckRequest,
    db: Session = Depends(get_db),
    bank: VocabBank = Depends(get_vocab_bank),
    ollama: Any = Depends(get_vocab_ollama),
):
    profile = db.get(UserProfile, 1)
    model = profile.ollama_model if profile else "gemma4:e4b"
    db.rollback()  # the AI can take minutes: wait without a database connection
    try:
        return await bank.active_check(
            vocab_id=payload.vocab_id,
            user_sentence=payload.user_sentence,
            ollama=ollama,
            model=model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
