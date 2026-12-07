"""FastAPI router for the 1-3-7 Active Recall Vocabulary & Paragraph Writing Course."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path as FastAPIPath, Query
from pydantic import BaseModel, Field, field_validator

from app.application.ports import AIProviderUnavailableError
from app.application.vocab_course_service import VocabCourseService
from app.infrastructure.llm_factory import get_dynamic_grader


vocab_course_router = APIRouter(prefix="/api/vocab-course", tags=["vocab-course"])

_course_service = VocabCourseService()


def get_vocab_course_service() -> VocabCourseService:
    return _course_service


def get_vocab_course_grader() -> Any:
    return get_dynamic_grader()


class VocabCourseSetupRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    target_ielts_band: float = Field(default=8.0, ge=6.5, le=9.0)
    duration_days: int = Field(default=14, ge=7, le=30)
    target_total_words: int = Field(default=5000, ge=10, le=5000)
    start_date: str | None = None

    @field_validator("start_date")
    @classmethod
    def _check_start_date(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if len(cleaned) > 32:
            raise ValueError("start_date must be a valid ISO date (YYYY-MM-DD).")
        try:
            date.fromisoformat(cleaned[:10])
        except ValueError as exc:
            raise ValueError("start_date must be a valid ISO date (YYYY-MM-DD).") from exc
        return cleaned[:10]


class VocabCourseLearnRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    vocab_ids: list[int] = Field(min_length=1, max_length=300)
    learned: bool = True


class VocabCourseClozeGenerateRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    set_count: int = Field(default=2, ge=1, le=5)
    include_pos_hints: bool = False


class VocabCourseClozeSubmitRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    cloze_set_id: int = Field(ge=1)
    answers: dict[str, str] = Field(default_factory=dict)

    @field_validator("answers")
    @classmethod
    def _check_answers(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > 100:
            raise ValueError("Too many cloze answers submitted (max 100).")
        for k, val in v.items():
            if len(str(k)) > 32 or len(str(val)) > 200:
                raise ValueError("Cloze answer key or value exceeds safe length bounds.")
        return v


class VocabCourseParagraphEvaluateRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=64)
    day_number: int = Field(ge=1, le=30)
    review_cycle: str = Field(pattern="^(day3|day7)$")
    target_vocab_ids: list[int] = Field(min_length=1, max_length=50)
    user_paragraph: str = Field(min_length=1, max_length=8000)


@vocab_course_router.post("/setup")
def setup_vocab_course(
    payload: VocabCourseSetupRequest,
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    try:
        return service.setup_course(
            user_id=payload.user_id,
            target_ielts_band=payload.target_ielts_band,
            duration_days=payload.duration_days,
            target_total_words=payload.target_total_words,
            start_date=payload.start_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_course_router.get("/overview")
def get_vocab_course_overview(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    return service.get_overview(user_id=user_id)


@vocab_course_router.get("/day/{day}")
def get_vocab_course_day(
    day: int = FastAPIPath(..., ge=1, le=30),
    user_id: str = Query(default="default", min_length=1, max_length=64),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    try:
        return service.get_day_words(day_number=day, user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_course_router.post("/day/{day}/learn")
def mark_day_words_learned(
    payload: VocabCourseLearnRequest,
    day: int = FastAPIPath(..., ge=1, le=30),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    try:
        return service.mark_words_learned(
            day_number=day,
            vocab_ids=payload.vocab_ids,
            learned=payload.learned,
            user_id=payload.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_course_router.post("/day/{day}/cloze/generate")
async def generate_optionless_cloze(
    payload: VocabCourseClozeGenerateRequest,
    day: int = FastAPIPath(..., ge=1, le=30),
    service: VocabCourseService = Depends(get_vocab_course_service),
    grader: Any = Depends(get_vocab_course_grader),
):
    try:
        return await service.generate_cloze_set(
            day_number=day,
            set_count=payload.set_count,
            include_pos_hints=payload.include_pos_hints,
            user_id=payload.user_id,
            grader=grader,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@vocab_course_router.post("/day/{day}/cloze/submit")
def submit_optionless_cloze(
    payload: VocabCourseClozeSubmitRequest,
    day: int = FastAPIPath(..., ge=1, le=30),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    try:
        return service.submit_cloze_set(
            day_number=day,
            cloze_set_id=payload.cloze_set_id,
            answers=payload.answers,
            user_id=payload.user_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_course_router.get("/day/{day}/review-queue")
def get_day_review_queue(
    day: int = FastAPIPath(..., ge=1, le=30),
    user_id: str = Query(default="default", min_length=1, max_length=64),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    try:
        return service.get_review_queue(day_number=day, user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@vocab_course_router.post("/paragraph/evaluate")
async def evaluate_course_paragraph(
    payload: VocabCourseParagraphEvaluateRequest,
    service: VocabCourseService = Depends(get_vocab_course_service),
    grader: Any = Depends(get_vocab_course_grader),
):
    try:
        return await service.evaluate_paragraph(
            day_number=payload.day_number,
            review_cycle=payload.review_cycle,
            target_vocab_ids=payload.target_vocab_ids,
            user_paragraph=payload.user_paragraph,
            user_id=payload.user_id,
            grader=grader,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@vocab_course_router.get("/submissions")
def list_paragraph_submissions(
    user_id: str = Query(default="default", min_length=1, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    service: VocabCourseService = Depends(get_vocab_course_service),
):
    return service.list_paragraph_submissions(user_id=user_id, limit=limit)
