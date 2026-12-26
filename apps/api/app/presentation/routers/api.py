"""FastAPI REST endpoints for IELTS Eats."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload, load_only, selectinload

from app.application.analytics_service import AnalyticsService
from app.application.audio_service import NeuralAudioService, get_audio_service
from app.application.backup_service import (
    BackupService,
    BackupValidationError,
    MAX_BACKUP_UPLOAD_BYTES,
    get_backup_service,
)
from app.application.content_factory import ContentFactoryService, ValidationFailedError
from app.application.job_runner_service import (
    DatasetScalerJobRunner,
    JobAlreadyRunningError,
    JobValidationError,
    get_job_runner,
)
from app.application.mistake_bank_service import MistakeBankService
from app.application.mock_results import attach_own_bands
from app.application.mock_service import MockTestService
from app.application.planner_service import PlannerService
from app.application.ports import AIProviderUnavailableError
from app.application.speaking_service import SpeakingService
from app.application.writing_service import WritingService, WritingValidationError
from app.config import AUDIO_DIR, settings
from app.domain.annotations import verify_line_annotations
from app.domain.scoring import compute_weighted_writing_band
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.content.writing_loader import load_writing_mocks
from app.infrastructure.db import get_db
from app.infrastructure.llm_factory import (
    AISettingsStore,
    DynamicLLMGrader,
    get_ai_settings_store,
    get_dynamic_grader,
)
from app.infrastructure.local_file_parser import MAX_IMPORT_FILE_BYTES, sanitize_upload_filename
from app.infrastructure.models import (
    FullMockExam,
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    SpeakingTopic,
    SpeakingTurn,
    UserProfile,
    WritingPrompt,
    WritingSubmission,
)
from app.infrastructure.ollama_adapter import OllamaGraderAdapter
from app.infrastructure.open_sources import OpenSourceFetchError
from app.infrastructure.question_bank_store import QuestionBankStore, get_question_bank_store
from app.infrastructure.whisper_adapter import FasterWhisperAdapter
from app.presentation.routers.vocab import get_vocab_bank
from app.presentation.schemas import (
    AISettingsTestRequest,
    AISettingsUpdateRequest,
    AnalyticsGoalUpdateRequest,
    CheckpointMockRecordRequest,
    FactoryGenerateRequest,
    FactoryImportRequest,
    FullMockExamRequest,
    MistakeResolveRequest,
    MistakeRetryRequest,
    MockBundleCreateRequest,
    MockBundleScoreUpdateRequest,
    ObjectiveMockSubmitRequest,
    OpenSourceBuildRequest,
    PlannerProfileUpdateRequest,
    ProfileUpdateRequest,
    ScalerStartRequest,
    SpeakingSessionStartRequest,
    SpeakingTurnEvaluateRequest,
    WritingEvaluateRequest,
    WritingPairEvaluateRequest,
)


router = APIRouter(prefix="/api")

MAX_AUDIO_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB max audio upload per speaking turn
ALLOWED_AUDIO_EXTENSIONS = {".webm", ".wav", ".mp3", ".ogg", ".m4a"}
ALLOWED_AUDIO_MIMES = {
    "audio/webm",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/ogg",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "video/webm",
    "application/octet-stream",
}

_API_SECRET_PATTERN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-~+/]+=*|AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z_\-]{16,}|sk-or-v1-[0-9A-Za-z_\-]{16,})",
    re.IGNORECASE,
)
_API_QUERY_KEY_RE = re.compile(r"([?&](?:api_)?key=)[^&\s\"']+", re.IGNORECASE)


def _scrub_secret_detail(detail: str | None, secret: str | None) -> str | None:
    if not detail:
        return detail
    cleaned = str(detail)
    clean_secret = (secret or "").strip()
    if clean_secret and clean_secret in cleaned:
        cleaned = cleaned.replace(clean_secret, "[REDACTED]")
    cleaned = _API_QUERY_KEY_RE.sub(r"\1[REDACTED]", cleaned)
    return _API_SECRET_PATTERN_RE.sub("[REDACTED]", cleaned)

def _looks_like_audio(content: bytes) -> bool:
    """The first bytes of the formats a recording can arrive in: WebM, Ogg, WAV, MP3 and MP4/M4A."""
    return (
        content.startswith((b"\x1a\x45\xdf\xa3", b"OggS", b"ID3"))
        or (content.startswith(b"RIFF") and content[8:12] == b"WAVE")
        or content[4:8] == b"ftyp"
        or (len(content) > 1 and content[0] == 0xFF and content[1] & 0xE0 == 0xE0)
    )


_whisper = FasterWhisperAdapter()
_mock_service = MockTestService()
_analytics_service = AnalyticsService()
_planner_service = PlannerService(analytics=_analytics_service)
_mistake_service = MistakeBankService()


def get_ai_store() -> AISettingsStore:
    return get_ai_settings_store()


def get_grader() -> DynamicLLMGrader:
    return get_dynamic_grader()


def get_qb_store() -> QuestionBankStore:
    return get_question_bank_store()


def get_audio_svc() -> NeuralAudioService:
    return get_audio_service()


def get_backup_svc() -> BackupService:
    return get_backup_service()


def get_factory_service(
    grader: DynamicLLMGrader = Depends(get_grader),
    qb_store: QuestionBankStore = Depends(get_qb_store),
) -> ContentFactoryService:
    return ContentFactoryService(ollama=grader, qb_store=qb_store)


def get_writing_service(grader: DynamicLLMGrader = Depends(get_grader)) -> WritingService:
    return WritingService(grader=grader)


def get_speaking_service(grader: DynamicLLMGrader = Depends(get_grader)) -> SpeakingService:
    return SpeakingService(grader=grader, stt=_whisper)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


@router.get("/health")
async def get_health(
    db: Session = Depends(get_db),
    ai_store: AISettingsStore = Depends(get_ai_store),
):
    ai_cfg = ai_store.get_public_settings()
    ollama_adapter = OllamaGraderAdapter(base_url=ai_cfg["ollama_base_url"])
    ollama_status = await ollama_adapter.check_health()
    active_provider = ai_cfg["active_provider"]
    active_info = ai_cfg["providers"][active_provider]
    ai_ready = (
        bool(ollama_status.get("online"))
        if active_provider == "ollama"
        else bool(active_info.get("has_api_key"))
    )
    return {
        "status": "ok",
        "database": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
        "ollama": ollama_status,
        "whisper_local": {
            "available": _whisper.is_available(),
            "model_size": settings.whisper_model_size,
            "fallback": "Browser Web Speech API + Text Input",
        },
        "tts": {
            "mode": "Browser Offline SpeechSynthesis (Multi-Accent)",
            "available": True,
        },
        "active_provider": active_provider,
        "active_provider_label": ai_cfg["active_provider_label"],
        "active_model": ai_cfg["active_model"],
        "ai_ready": ai_ready,
    }


@router.get("/settings/ai")
def get_ai_settings(ai_store: AISettingsStore = Depends(get_ai_store)):
    return ai_store.get_public_settings()


@router.put("/settings/ai")
def update_ai_settings(
    payload: AISettingsUpdateRequest,
    db: Session = Depends(get_db),
    ai_store: AISettingsStore = Depends(get_ai_store),
):
    try:
        updated = ai_store.update_settings(
            provider=payload.provider,
            model=payload.model,
            api_key=payload.api_key,
            ollama_base_url=payload.ollama_base_url,
            clear_api_key=payload.clear_api_key,
            auto_failover_enabled=payload.auto_failover_enabled,
            failover_order=payload.failover_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Keep UserProfile.ollama_model synced when Ollama model changes
    if (payload.provider or updated.get("active_provider")) == "ollama" and payload.model and payload.model.strip():
        profile = db.get(UserProfile, 1)
        if profile:
            profile.ollama_model = payload.model.strip()
            db.commit()

    return updated


@router.post("/settings/ai/test")
async def test_ai_settings(
    payload: AISettingsTestRequest | None = None,
    grader: DynamicLLMGrader = Depends(get_grader),
):
    req = payload or AISettingsTestRequest()
    result = await grader.test_connection(
        provider=req.provider,
        model=req.model or "",
        api_key=req.api_key,
        ollama_base_url=req.ollama_base_url,
    )
    status_code = int(result.get("status_code", 200 if result.get("ok") else 503))
    body = {
        "ok": bool(result.get("ok")),
        "provider": result.get("provider"),
        "model": result.get("model"),
        "latency_ms": result.get("latency_ms", 0),
        "error_detail": _scrub_secret_detail(result.get("error_detail"), req.api_key),
    }
    return JSONResponse(status_code=status_code, content=body)


@router.post("/settings/ai/test-chain")
async def test_ai_failover_chain(
    grader: DynamicLLMGrader = Depends(get_grader),
):
    chain_report = await grader.test_failover_chain()
    for item in chain_report.get("results", []):
        if item.get("error_detail"):
            item["error_detail"] = _scrub_secret_detail(item["error_detail"], None)
    return chain_report


@router.get("/profile")
def get_profile(db: Session = Depends(get_db)):
    profile = db.get(UserProfile, 1)
    if not profile:
        profile = UserProfile(id=1)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return {
        "name": profile.name,
        "exam_type": profile.exam_type,
        "target_band": profile.target_band,
        "exam_date": profile.exam_date,
        "ollama_model": profile.ollama_model,
    }


@router.put("/profile")
def update_profile(payload: ProfileUpdateRequest, db: Session = Depends(get_db)):
    profile = db.get(UserProfile, 1) or UserProfile(id=1)
    updates = payload.model_dump(exclude_none=True)
    if "exam_date" in updates:
        updates["exam_date"] = updates["exam_date"].strip() or None
    for field, value in updates.items():
        setattr(profile, field, value)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    if payload.target_band is not None or payload.exam_date is not None:
        _analytics_service.update_goal(
            db,
            target_band=payload.target_band,
            exam_date=payload.exam_date,
        )
        db.refresh(profile)
    return {
        "name": profile.name,
        "exam_type": profile.exam_type,
        "target_band": profile.target_band,
        "exam_date": profile.exam_date,
        "ollama_model": profile.ollama_model,
    }


@router.get("/dashboard")
def get_dashboard(db: Session = Depends(get_db)):
    return _mock_service.build_dashboard(db)


# ---------------- WRITING ----------------


def _serialize_writing_prompt(p: WritingPrompt) -> dict:
    return {
        "id": p.id,
        "slug": p.slug,
        "task_type": p.task_type,
        "exam_track": p.exam_track,
        "pool_type": getattr(p, "pool_type", "full_mock") or "full_mock",
        "difficulty_tier": getattr(p, "difficulty_tier", "standard") or "standard",
        "category": p.category,
        "title": p.title,
        "prompt_text": p.prompt_text,
        "chart_data": p.chart_data_json,
        "min_words": p.min_words,
        "recommended_minutes": p.recommended_minutes,
    }


def _serialize_writing_eval(res: dict) -> dict:
    sub = res["submission"]
    return {
        "id": sub.id,
        "prompt_id": sub.prompt_id,
        "essay_text": sub.essay_text,
        "word_count": sub.word_count,
        "min_words": res["min_words"],
        "under_length": res["under_length"],
        "time_spent_seconds": sub.time_spent_seconds,
        "scores": {
            "task_achievement": sub.task_achievement,
            "coherence_cohesion": sub.coherence_cohesion,
            "lexical_resource": sub.lexical_resource,
            "grammatical_range": sub.grammatical_range,
            "overall_band": sub.overall_band,
        },
        "summary_feedback": sub.summary_feedback,
        "paragraph_feedback": res["paragraph_feedback"],
        "strengths": sub.strengths_json,
        "improvements": sub.improvements_json,
        "annotations": sub.annotations_json,
        "line_annotations": res["line_annotations"],
        "band8_rewrite": sub.band8_rewrite,
        "band9_model_rewrite": res["band9_model_rewrite"],
        "model_used": sub.model_used,
        "provider_used": res["provider_used"],
        "provider_label": res["provider_label"],
        "evaluation_mode": res["evaluation_mode"],
        "failover_events": list(res.get("failover_events") or []),
        "created_at": _iso(sub.created_at),
    }


@router.get("/writing/prompts")
def list_writing_prompts(
    pool: str | None = Query(default=None, pattern="^(full_mock|practice_bank|all)$"),
    db: Session = Depends(get_db),
):
    q = db.query(WritingPrompt)
    if pool in ("full_mock", "practice_bank"):
        q = q.filter(WritingPrompt.pool_type == pool)
    rows = q.order_by(WritingPrompt.task_type.desc(), WritingPrompt.id.asc()).all()
    return [_serialize_writing_prompt(p) for p in rows]


@router.get("/writing/mocks")
def list_writing_mocks(
    pool: str = Query(default="full_mock", pattern="^(full_mock|practice_bank|all)$"),
    db: Session = Depends(get_db),
):
    """Return paired 2026 CD-IELTS Academic Writing sets (Task 1 + Task 2) for the requested pool."""
    mocks = load_writing_mocks(pool=pool)
    all_prompts = db.query(WritingPrompt).all()
    prompt_by_slug = {p.slug: p for p in all_prompts}

    # Single query over WritingSubmission for zero-N+1 best-band/completion aggregation
    best_by_prompt: dict[int, float] = {}
    count_by_prompt: dict[int, int] = {}
    for sub in db.query(WritingSubmission).all():
        pid = sub.prompt_id
        count_by_prompt[pid] = count_by_prompt.get(pid, 0) + 1
        prev = best_by_prompt.get(pid)
        if prev is None or float(sub.overall_band) > prev:
            best_by_prompt[pid] = float(sub.overall_band)

    results = []
    for idx, mock in enumerate(mocks, start=1):
        t1_slug = str(mock["task1"]["slug"]).strip()
        t2_slug = str(mock["task2"]["slug"]).strip()
        t1_row = prompt_by_slug.get(t1_slug)
        t2_row = prompt_by_slug.get(t2_slug)
        if not t1_row or not t2_row:
            continue

        t1_best = best_by_prompt.get(t1_row.id)
        t2_best = best_by_prompt.get(t2_row.id)
        t1_cnt = count_by_prompt.get(t1_row.id, 0)
        t2_cnt = count_by_prompt.get(t2_row.id, 0)
        completed = t1_cnt > 0 and t2_cnt > 0
        combined_best = (
            compute_weighted_writing_band(t1_best, t2_best)
            if (t1_best is not None and t2_best is not None)
            else None
        )
        visual_type = (
            str((t1_row.chart_data_json or {}).get("type", "table")).strip().lower()
            if isinstance(t1_row.chart_data_json, dict)
            else "table"
        )
        results.append(
            {
                "mock_number": int(mock.get("mock_number", idx)),
                "slug": mock["slug"],
                "title": mock["title"],
                "exam_track": "Academic",
                "duration_minutes": 60,
                "pool_type": str(mock.get("pool_type", "full_mock")),
                "difficulty_tier": str(mock.get("difficulty_tier", "standard")),
                "visual_type": visual_type,
                "task2_category": t2_row.category,
                "completed": completed,
                "attempts_count": min(t1_cnt, t2_cnt),
                "best_band": combined_best,
                "task1_best_band": t1_best,
                "task2_best_band": t2_best,
                "task1": _serialize_writing_prompt(t1_row),
                "task2": _serialize_writing_prompt(t2_row),
            }
        )
    return results


@router.post("/writing/evaluate")
async def evaluate_writing(
    payload: WritingEvaluateRequest,
    db: Session = Depends(get_db),
    service: WritingService = Depends(get_writing_service),
):
    try:
        res = await service.evaluate_and_save(
            db,
            prompt_id=payload.prompt_id,
            essay_text=payload.essay_text,
            time_spent_seconds=payload.time_spent_seconds,
            model_override=payload.model_override,
        )
    except WritingValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return _serialize_writing_eval(res)


@router.post("/writing/evaluate-pair")
async def evaluate_writing_pair(
    payload: WritingPairEvaluateRequest,
    db: Session = Depends(get_db),
    service: WritingService = Depends(get_writing_service),
):
    try:
        res = await service.evaluate_paired_exam(
            db,
            task1_prompt_id=payload.task1_prompt_id,
            task1_essay=payload.task1_essay,
            task2_prompt_id=payload.task2_prompt_id,
            task2_essay=payload.task2_essay,
            time_spent_seconds=payload.time_spent_seconds,
            model_override=payload.model_override,
        )
    except WritingValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return {
        "overall_band": res["overall_band"],
        "task1_band": res["task1_band"],
        "task2_band": res["task2_band"],
        "formula": res["formula"],
        "task1": _serialize_writing_eval(res["task1"]),
        "task2": _serialize_writing_eval(res["task2"]),
    }


@router.get("/writing/submissions")
def list_writing_submissions(db: Session = Depends(get_db)):
    rows = (
        db.query(WritingSubmission)
        .options(
            joinedload(WritingSubmission.prompt).load_only(
                WritingPrompt.id, WritingPrompt.title, WritingPrompt.task_type
            )
        )
        .order_by(desc(WritingSubmission.created_at), desc(WritingSubmission.id))
        .limit(25)
        .all()
    )
    return [
        {
            "id": s.id,
            "prompt_id": s.prompt_id,
            "prompt_title": s.prompt.title if s.prompt else "",
            "task_type": s.prompt.task_type if s.prompt else "",
            "word_count": s.word_count,
            "overall_band": s.overall_band,
            "scores": {
                "task_achievement": s.task_achievement,
                "coherence_cohesion": s.coherence_cohesion,
                "lexical_resource": s.lexical_resource,
                "grammatical_range": s.grammatical_range,
                "overall_band": s.overall_band,
            },
            "summary_feedback": s.summary_feedback,
            "model_used": s.model_used,
            "created_at": _iso(s.created_at),
        }
        for s in rows
    ]


# ---------------- SPEAKING ----------------


@router.get("/speaking/topics")
def list_speaking_topics(
    pool: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    normalized_pool = (pool or "").strip().lower()
    if normalized_pool and normalized_pool not in ("all", "full_mock", "practice_bank"):
        raise HTTPException(
            status_code=400,
            detail="Invalid pool parameter. Expected 'full_mock', 'practice_bank', or 'all'.",
        )

    q = db.query(SpeakingTopic)
    if normalized_pool in ("full_mock", "practice_bank"):
        q = q.filter(SpeakingTopic.pool_type == normalized_pool)
    rows = q.order_by(SpeakingTopic.id.asc()).all()
    if not normalized_pool or normalized_pool == "all":
        rows.sort(key=lambda r: (0 if (getattr(r, "pool_type", "full_mock") or "full_mock") == "full_mock" else 1, r.id))

    best_by_topic: dict[int, float] = {}
    count_by_topic: dict[int, int] = {}
    for sess in db.query(SpeakingSession).all():
        if sess.overall_band is None:
            continue
        tid = sess.topic_id
        count_by_topic[tid] = count_by_topic.get(tid, 0) + 1
        prev = best_by_topic.get(tid)
        if prev is None or float(sess.overall_band) > prev:
            best_by_topic[tid] = float(sess.overall_band)

    return [
        {
            "id": t.id,
            "mock_number": idx,
            "slug": t.slug,
            "title": t.title,
            "category": t.category,
            "difficulty": t.difficulty,
            "pool_type": getattr(t, "pool_type", "full_mock") or "full_mock",
            "difficulty_tier": getattr(t, "difficulty_tier", "standard") or "standard",
            "part1_questions": t.part1_questions_json,
            "part2_cue_card": t.part2_cue_card_json,
            "part3_questions": t.part3_questions_json,
            "completed": count_by_topic.get(t.id, 0) > 0,
            "attempts_count": count_by_topic.get(t.id, 0),
            "best_band": best_by_topic.get(t.id),
        }
        for idx, t in enumerate(rows, start=1)
    ]


@router.post("/speaking/sessions")
def start_speaking_session(
    payload: SpeakingSessionStartRequest,
    db: Session = Depends(get_db),
    service: SpeakingService = Depends(get_speaking_service),
):
    try:
        session = service.start_session(db, payload.topic_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "id": session.id,
        "topic_id": session.topic_id,
        "status": session.status,
        "created_at": _iso(session.created_at),
    }


@router.post("/speaking/sessions/{session_id}/turns")
async def submit_speaking_turn(
    session_id: int,
    payload: SpeakingTurnEvaluateRequest,
    db: Session = Depends(get_db),
    service: SpeakingService = Depends(get_speaking_service),
):
    try:
        turn = await service.evaluate_turn(
            db,
            session_id=session_id,
            part=payload.part,
            question_text=payload.question_text,
            transcript=payload.transcript,
            duration_seconds=payload.duration_seconds,
            input_mode=payload.input_mode,
            model_override=payload.model_override,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    session = db.get(SpeakingSession, session_id)
    return {
        "id": turn.id,
        "session_id": turn.session_id,
        "part": turn.part,
        "question_text": turn.question_text,
        "transcript": turn.transcript,
        "input_mode": turn.input_mode,
        "metrics": turn.metrics_json,
        "scores": {
            "fluency_coherence": turn.fluency_coherence,
            "lexical_resource": turn.lexical_resource,
            "grammatical_range": turn.grammatical_range,
            "pronunciation_estimated": turn.pronunciation_estimated,
            "overall_band": turn.overall_band,
        },
        "feedback": turn.feedback,
        "suggested_answer": turn.suggested_answer,
        "band9_model_rewrite": turn.metrics_json.get("band9_model_rewrite", turn.suggested_answer),
        "lexical_upgrades": turn.metrics_json.get("lexical_upgrades", []),
        "grammar_corrections": turn.metrics_json.get("grammar_corrections", []),
        "line_annotations": turn.metrics_json.get("line_annotations", []),
        "pronunciation_note": turn.metrics_json.get("pronunciation_note", ""),
        "evaluation_mode": turn.metrics_json.get("evaluation_mode", ""),
        "provider_used": turn.metrics_json.get("provider_used", ""),
        "provider_label": turn.metrics_json.get("provider_label", ""),
        "model_used": turn.metrics_json.get("model_used", ""),
        "failover_events": turn.metrics_json.get("failover_events", []),
        "session_overall_band": session.overall_band if session else turn.overall_band,
    }


@router.post("/speaking/sessions/{session_id}/audio-turn")
async def submit_speaking_audio_turn(
    session_id: int,
    part: int = Form(..., ge=1, le=3),
    question_text: str = Form(..., min_length=3, max_length=2000),
    transcript: str = Form("", max_length=20000),
    duration_seconds: float | None = Form(None, ge=0.0, le=3600.0),
    audio: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    service: SpeakingService = Depends(get_speaking_service),
):
    if db.get(SpeakingSession, session_id) is None:
        raise HTTPException(status_code=404, detail=f"Speaking session {session_id} not found.")

    saved_path: Path | None = None
    if audio is not None:
        safe_audio_name = sanitize_upload_filename(audio.filename, default="recording.webm")
        raw_ext = Path(safe_audio_name).suffix.lower()
        if raw_ext and raw_ext not in ALLOWED_AUDIO_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported audio format '{raw_ext}'. Allowed: {', '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))}.",
            )
        raw_mime = (audio.content_type or "").split(";", 1)[0].strip().lower()
        if raw_mime and raw_mime not in ALLOWED_AUDIO_MIMES:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported audio MIME type '{raw_mime}'. Upload a valid audio recording.",
            )
        ext = raw_ext or ".webm"
        content = await audio.read(MAX_AUDIO_UPLOAD_BYTES + 1)
        if len(content) > MAX_AUDIO_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Audio upload exceeds maximum allowed size of {MAX_AUDIO_UPLOAD_BYTES // (1024 * 1024)} MB.",
            )
        if content and not _looks_like_audio(content):
            raise HTTPException(status_code=400, detail="That file is not an audio recording.")
        if content:
            audio_root = AUDIO_DIR.resolve()
            target = (audio_root / f"s{session_id}_p{part}_{uuid4().hex[:8]}{ext}").resolve()
            if target.parent != audio_root:
                raise HTTPException(status_code=400, detail="Invalid audio destination path.")
            target.write_bytes(content)
            saved_path = target

    try:
        turn = await service.evaluate_turn(
            db,
            session_id=session_id,
            part=part,
            question_text=question_text,
            transcript=transcript,
            duration_seconds=duration_seconds,
            audio_path=str(saved_path) if saved_path is not None else None,
            input_mode="audio",
        )
    except ValueError as exc:
        if saved_path is not None:
            saved_path.unlink(missing_ok=True)
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        if saved_path is not None:
            saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception:
        if saved_path is not None:
            saved_path.unlink(missing_ok=True)
        raise

    session = db.get(SpeakingSession, session_id)
    return {
        "id": turn.id,
        "session_id": turn.session_id,
        "part": turn.part,
        "question_text": turn.question_text,
        "transcript": turn.transcript,
        "metrics": turn.metrics_json,
        "scores": {
            "fluency_coherence": turn.fluency_coherence,
            "lexical_resource": turn.lexical_resource,
            "grammatical_range": turn.grammatical_range,
            "pronunciation_estimated": turn.pronunciation_estimated,
            "overall_band": turn.overall_band,
        },
        "feedback": turn.feedback,
        "suggested_answer": turn.suggested_answer,
        "band9_model_rewrite": turn.metrics_json.get("band9_model_rewrite", turn.suggested_answer),
        "lexical_upgrades": turn.metrics_json.get("lexical_upgrades", []),
        "grammar_corrections": turn.metrics_json.get("grammar_corrections", []),
        "line_annotations": turn.metrics_json.get("line_annotations", []),
        "pronunciation_note": turn.metrics_json.get("pronunciation_note", ""),
        "evaluation_mode": turn.metrics_json.get("evaluation_mode", ""),
        "provider_used": turn.metrics_json.get("provider_used", ""),
        "provider_label": turn.metrics_json.get("provider_label", ""),
        "model_used": turn.metrics_json.get("model_used", ""),
        "failover_events": turn.metrics_json.get("failover_events", []),
        "session_overall_band": session.overall_band if session else turn.overall_band,
    }


@router.get("/speaking/sessions")
def list_speaking_sessions(db: Session = Depends(get_db)):
    rows = (
        db.query(SpeakingSession)
        .options(
            joinedload(SpeakingSession.topic).load_only(SpeakingTopic.id, SpeakingTopic.title),
            selectinload(SpeakingSession.turns).load_only(SpeakingTurn.id, SpeakingTurn.session_id),
        )
        .order_by(desc(SpeakingSession.created_at), desc(SpeakingSession.id))
        .limit(20)
        .all()
    )
    return [
        {
            "id": s.id,
            "topic_title": s.topic.title if s.topic else "",
            "status": s.status,
            "overall_band": s.overall_band,
            "turn_count": len(s.turns),
            "created_at": _iso(s.created_at),
        }
        for s in rows
    ]


# ---------------- READING CBT ----------------


@router.get("/reading/tests")
def list_reading_tests(
    pool: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    normalized_pool = (pool or "").strip().lower()
    if normalized_pool and normalized_pool not in ("all", "full_mock", "practice_bank"):
        raise HTTPException(
            status_code=400,
            detail="Invalid pool parameter. Expected 'full_mock', 'practice_bank', or 'all'.",
        )

    q = db.query(ReadingTest)
    if normalized_pool in ("full_mock", "practice_bank"):
        q = q.filter(ReadingTest.pool_type == normalized_pool)
    rows = q.order_by(ReadingTest.id.asc()).all()
    if not normalized_pool or normalized_pool == "all":
        rows.sort(key=lambda r: (0 if (r.pool_type or "full_mock") == "full_mock" else 1, r.id))

    attempts = db.query(
        ReadingAttempt.test_id, ReadingAttempt.band_score, ReadingAttempt.counts_toward_band
    ).all()
    best_by_test: dict[int, float] = {}
    count_by_test: dict[int, int] = {}
    for tid, band, is_full_test in attempts:
        count_by_test[tid] = count_by_test.get(tid, 0) + 1
        if not is_full_test:
            continue
        if tid not in best_by_test or band > best_by_test[tid]:
            best_by_test[tid] = float(band)

    out = []
    pool_counters: dict[str, int] = {}
    for t in rows:
        p_type = (t.pool_type or "full_mock").strip()
        pool_counters[p_type] = pool_counters.get(p_type, 0) + 1
        m_num = pool_counters[p_type]
        slug_parts = (t.slug or "").rsplit("-", 1)
        if len(slug_parts) == 2 and slug_parts[1].isdigit():
            m_num = int(slug_parts[1])
        word_count = sum(
            len(str(para.get("text", "")).split())
            for p in t.passages_json
            for para in p.get("paragraphs", [])
        )
        out.append(
            {
                "id": t.id,
                "mock_number": m_num,
                "slug": t.slug,
                "title": t.title,
                "exam_track": t.exam_track,
                "duration_minutes": t.duration_minutes,
                "pool_type": p_type,
                "difficulty_tier": (t.difficulty_tier or "standard").strip(),
                "passage_count": len(t.passages_json),
                "question_count": sum(len(p.get("questions", [])) for p in t.passages_json),
                "word_count": word_count,
                "best_band": best_by_test.get(t.id),
                "attempts_count": count_by_test.get(t.id, 0),
                "completed": t.id in best_by_test,
            }
        )
    return out


@router.get("/reading/tests/{test_id}")
def get_reading_test(test_id: int, db: Session = Depends(get_db)):
    t = db.get(ReadingTest, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Reading test not found.")
    # Strip answer keys before sending to exam runner
    sanitized_passages = []
    for p in t.passages_json:
        sanitized_passages.append(
            {
                "id": p["id"],
                "title": p["title"],
                "paragraphs": p["paragraphs"],
                "questions": [
                    {
                        "number": q["number"],
                        "type": q["type"],
                        "prompt": q["prompt"],
                        "options": q.get("options", []),
                    }
                    for q in p.get("questions", [])
                ],
            }
        )
    return {
        "id": t.id,
        "slug": t.slug,
        "title": t.title,
        "exam_track": t.exam_track,
        "duration_minutes": t.duration_minutes,
        "pool_type": (t.pool_type or "full_mock").strip(),
        "difficulty_tier": (t.difficulty_tier or "standard").strip(),
        "passages": sanitized_passages,
    }


@router.post("/reading/tests/{test_id}/submit")
def submit_reading_test(
    test_id: int,
    payload: ObjectiveMockSubmitRequest,
    db: Session = Depends(get_db),
):
    try:
        attempt = _mock_service.grade_reading(
            db,
            test_id=test_id,
            answers=payload.answers,
            time_spent_seconds=payload.time_spent_seconds,
            part_index=payload.part_index,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return {
        "id": attempt.id,
        "test_id": attempt.test_id,
        "correct_count": attempt.correct_count,
        "total_questions": attempt.total_questions,
        "band_score": attempt.band_score,
        "counts_toward_band": attempt.counts_toward_band,
        "results": attempt.results_json,
        "created_at": _iso(attempt.created_at),
    }


# ---------------- LISTENING CBT ----------------


@router.get("/listening/tests")
def list_listening_tests(
    pool: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    normalized_pool = (pool or "").strip().lower()
    if normalized_pool and normalized_pool not in ("all", "full_mock", "practice_bank"):
        raise HTTPException(
            status_code=400,
            detail="Invalid pool parameter. Expected 'full_mock', 'practice_bank', or 'all'.",
        )

    q = db.query(ListeningTest)
    if normalized_pool in ("full_mock", "practice_bank"):
        q = q.filter(ListeningTest.pool_type == normalized_pool)
    rows = q.order_by(ListeningTest.id.asc()).all()
    if not normalized_pool or normalized_pool == "all":
        # Keep Pool A (full_mock) first for deterministic default selection, then Pool B (practice_bank)
        rows.sort(key=lambda r: (0 if (r.pool_type or "full_mock") == "full_mock" else 1, r.id))

    attempts = db.query(
        ListeningAttempt.test_id, ListeningAttempt.band_score, ListeningAttempt.counts_toward_band
    ).all()
    best_by_test: dict[int, float] = {}
    count_by_test: dict[int, int] = {}
    for tid, band, is_full_test in attempts:
        count_by_test[tid] = count_by_test.get(tid, 0) + 1
        if not is_full_test:
            continue
        if tid not in best_by_test or band > best_by_test[tid]:
            best_by_test[tid] = float(band)

    out = []
    pool_counters: dict[str, int] = {}
    for t in rows:
        p_type = (t.pool_type or "full_mock").strip()
        pool_counters[p_type] = pool_counters.get(p_type, 0) + 1
        m_num = pool_counters[p_type]
        slug_parts = (t.slug or "").rsplit("-", 1)
        if len(slug_parts) == 2 and slug_parts[1].isdigit():
            m_num = int(slug_parts[1])
        out.append(
            {
                "id": t.id,
                "mock_number": m_num,
                "slug": t.slug,
                "title": t.title,
                "duration_minutes": t.duration_minutes,
                "pool_type": p_type,
                "difficulty_tier": (t.difficulty_tier or "standard").strip(),
                "section_count": len(t.sections_json),
                "question_count": sum(len(s.get("questions", [])) for s in t.sections_json),
                "best_band": best_by_test.get(t.id),
                "attempts_count": count_by_test.get(t.id, 0),
                "completed": t.id in best_by_test,
            }
        )
    return out


@router.get("/listening/tests/{test_id}")
def get_listening_test(test_id: int, db: Session = Depends(get_db)):
    t = db.get(ListeningTest, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Listening test not found.")
    sanitized_sections = []
    for s in t.sections_json:
        sanitized_sections.append(
            {
                "part": s["part"],
                "title": s["title"],
                "context": s["context"],
                "script_turns": s["script_turns"],
                "questions": [
                    {
                        "number": q["number"],
                        "type": q["type"],
                        "prompt": q["prompt"],
                        "options": q.get("options", []),
                    }
                    for q in s.get("questions", [])
                ],
            }
        )
    return {
        "id": t.id,
        "slug": t.slug,
        "title": t.title,
        "duration_minutes": t.duration_minutes,
        "pool_type": (t.pool_type or "full_mock").strip(),
        "difficulty_tier": (t.difficulty_tier or "standard").strip(),
        "sections": sanitized_sections,
    }


@router.get("/audio/status")
def get_audio_engine_status(audio_svc: NeuralAudioService = Depends(get_audio_svc)):
    return audio_svc.get_status()


@router.post("/listening/{test_id}/part/{part_number}/audio-manifest")
async def get_listening_part_audio_manifest(
    test_id: int,
    part_number: int,
    db: Session = Depends(get_db),
    audio_svc: NeuralAudioService = Depends(get_audio_svc),
):
    if part_number < 1 or part_number > 4:
        raise HTTPException(status_code=400, detail="part_number must be between 1 and 4.")
    t = db.get(ListeningTest, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Listening test not found.")

    target_section = None
    for sec in t.sections_json or []:
        if int(sec.get("part", 0)) == part_number:
            target_section = sec
            break
    if target_section is None:
        raise HTTPException(status_code=404, detail=f"Part {part_number} not found in Listening test {test_id}.")
    db.rollback()  # making the voices can take a while: wait without a database connection

    return await audio_svc.build_part_audio_manifest(
        part_number=part_number,
        script_turns=list(target_section.get("script_turns") or []),
    )


@router.get("/audio/cache/{cache_key}.mp3")
def stream_cached_audio_mp3(
    cache_key: str,
    audio_svc: NeuralAudioService = Depends(get_audio_svc),
):
    try:
        mp3_path = audio_svc.resolve_cached_mp3(cache_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path=mp3_path,
        media_type="audio/mpeg",
        filename=f"{cache_key}.mp3",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.post("/listening/tests/{test_id}/submit")
def submit_listening_test(
    test_id: int,
    payload: ObjectiveMockSubmitRequest,
    db: Session = Depends(get_db),
):
    try:
        attempt = _mock_service.grade_listening(
            db,
            test_id=test_id,
            answers=payload.answers,
            time_spent_seconds=payload.time_spent_seconds,
            part_index=payload.part_index,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return {
        "id": attempt.id,
        "test_id": attempt.test_id,
        "correct_count": attempt.correct_count,
        "total_questions": attempt.total_questions,
        "band_score": attempt.band_score,
        "counts_toward_band": attempt.counts_toward_band,
        "results": attempt.results_json,
        "created_at": _iso(attempt.created_at),
    }


# ---------------- MOCK FACTORY & IMPORTER ----------------


@router.get("/factory/stats")
def get_factory_stats(
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    return factory.get_inventory_stats(db)


@router.post("/factory/import")
def import_factory_content(
    payload: FactoryImportRequest,
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return factory.import_content(db, module=payload.module, data=payload.data)
    except ValidationFailedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/factory/build-from-open-source")
async def build_factory_from_open_source(
    payload: OpenSourceBuildRequest,
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return await factory.build_from_open_source(
            db,
            module=payload.module,
            topic=payload.topic,
            source=payload.source,
            difficulty=payload.difficulty,
            writing_task_type=payload.writing_task_type,
            listening_section_part=payload.listening_section_part,
            model_override=payload.model_override,
        )
    except ValidationFailedError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc), "validation": exc.report.to_dict()})
    except OpenSourceFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/factory/import-file")
async def import_factory_local_file(
    module: str = Form(...),
    title: str | None = Form(None),
    difficulty: str = Form("Band 7-8"),
    preview_only: bool = Form(False),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    content_bytes = await file.read(MAX_IMPORT_FILE_BYTES + 1)
    if len(content_bytes) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds maximum allowed size of {MAX_IMPORT_FILE_BYTES // (1024 * 1024)} MB.",
        )
    safe_name = sanitize_upload_filename(file.filename, default="study_upload.txt")
    try:
        return factory.import_local_file(
            db,
            module=module,
            filename=safe_name,
            content_bytes=content_bytes,
            title_override=title,
            difficulty=difficulty,
            preview_only=preview_only,
        )
    except ValidationFailedError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc), "validation": exc.report.to_dict()})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/factory/scaler/status")
def get_factory_scaler_status(
    runner: DatasetScalerJobRunner = Depends(get_job_runner),
):
    """Return real-time dataset inventory counts, active AI info, job state, and latest logs."""
    return runner.get_status()


@router.post("/factory/scaler/start")
def start_factory_scaler_job(
    payload: ScalerStartRequest,
    runner: DatasetScalerJobRunner = Depends(get_job_runner),
):
    """Launch a single strictly allowlisted background dataset generator job."""
    try:
        return runner.start_job(
            job_type=payload.job_type,
            count=payload.count,
            provider_override=payload.provider_override,
        )
    except JobAlreadyRunningError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except JobValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/factory/scaler/stop")
def stop_factory_scaler_job(
    runner: DatasetScalerJobRunner = Depends(get_job_runner),
):
    """Gracefully stop the active dataset generator job while preserving atomic checkpoints."""
    return runner.stop_job()


@router.post("/factory/generate")
async def generate_factory_content(
    payload: FactoryGenerateRequest,
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return await factory.generate_with_ollama(
            db,
            module=payload.module,
            theme=payload.theme,
            model_override=payload.model_override,
        )
    except ValidationFailedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderUnavailableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


# ---------------- UNIFIED QUESTION BANK & MOCK BUNDLES ----------------


@router.get("/question-bank/items")
def list_question_bank_items(
    module: str = Query(default="all"),
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    mod = module.strip().lower()
    if mod not in ("all", "reading", "listening", "writing", "speaking"):
        raise HTTPException(
            status_code=400,
            detail="Unsupported module filter. Choose all, reading, listening, writing, or speaking.",
        )
    factory.sync_app_db_ids(db)
    return factory.qb_store.list_items(module=mod)


@router.delete("/question-bank/items/{module}/{item_id}")
def delete_question_bank_item(
    module: str,
    item_id: int,
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return factory.delete_bank_item(db, module=module, item_id=item_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/mock-bundles")
def list_mock_exam_bundles(
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    factory.sync_app_db_ids(db)
    return factory.qb_store.list_bundles()


@router.get("/mock-bundles/catalog")
def list_50_mock_exam_catalog(
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    factory.sync_app_db_ids(db)
    catalog = factory.qb_store.list_50_mock_catalog()
    attach_own_bands(db, [*catalog["slots"], *catalog["custom_bundles"]])
    return catalog


@router.post("/mock-bundles")
def create_mock_exam_bundle(
    payload: MockBundleCreateRequest,
    db: Session = Depends(get_db),
    factory: ContentFactoryService = Depends(get_factory_service),
):
    factory.sync_app_db_ids(db)
    try:
        return factory.qb_store.create_bundle(
            title=payload.title,
            exam_track=payload.exam_track,
            listening_test_id=payload.listening_test_id,
            reading_test_id=payload.reading_test_id,
            writing_prompt_id=payload.writing_prompt_id,
            speaking_set_id=payload.speaking_set_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/mock-bundles/{bundle_id}/scores")
def update_mock_bundle_scores(
    bundle_id: int,
    payload: MockBundleScoreUpdateRequest,
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return factory.qb_store.record_bundle_scores(
            bundle_id,
            listening_band=payload.listening_band,
            reading_band=payload.reading_band,
            writing_band=payload.writing_band,
            speaking_band=payload.speaking_band,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/mock-bundles/{bundle_id}")
def delete_mock_bundle(
    bundle_id: int,
    factory: ContentFactoryService = Depends(get_factory_service),
):
    try:
        return factory.qb_store.delete_bundle(bundle_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------- FULL 4-MODULE MOCK EXAMS ----------------


@router.get("/mock-exams")
def list_full_mock_exams(db: Session = Depends(get_db)):
    rows = (
        db.query(FullMockExam)
        .order_by(desc(FullMockExam.created_at), desc(FullMockExam.id))
        .limit(30)
        .all()
    )
    return [
        {
            "id": e.id,
            "title": e.title,
            "exam_track": e.exam_track,
            "status": e.status,
            "listening_band": e.listening_band,
            "reading_band": e.reading_band,
            "writing_band": e.writing_band,
            "speaking_band": e.speaking_band,
            "overall_band": e.overall_band,
            "created_at": _iso(e.created_at),
        }
        for e in rows
    ]


@router.post("/mock-exams")
def create_full_mock_exam(payload: FullMockExamRequest, db: Session = Depends(get_db)):
    exam = _mock_service.create_or_update_full_mock(
        db,
        title=payload.title,
        exam_track=payload.exam_track,
        listening_band=payload.listening_band,
        reading_band=payload.reading_band,
        writing_band=payload.writing_band,
        speaking_band=payload.speaking_band,
    )
    return {
        "id": exam.id,
        "title": exam.title,
        "exam_track": exam.exam_track,
        "status": exam.status,
        "listening_band": exam.listening_band,
        "reading_band": exam.reading_band,
        "writing_band": exam.writing_band,
        "speaking_band": exam.speaking_band,
        "overall_band": exam.overall_band,
        "created_at": _iso(exam.created_at),
    }


@router.patch("/mock-exams/{exam_id}")
def update_full_mock_exam(exam_id: int, payload: FullMockExamRequest, db: Session = Depends(get_db)):
    try:
        exam = _mock_service.create_or_update_full_mock(
            db,
            exam_id=exam_id,
            listening_band=payload.listening_band,
            reading_band=payload.reading_band,
            writing_band=payload.writing_band,
            speaking_band=payload.speaking_band,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "id": exam.id,
        "title": exam.title,
        "exam_track": exam.exam_track,
        "status": exam.status,
        "listening_band": exam.listening_band,
        "reading_band": exam.reading_band,
        "writing_band": exam.writing_band,
        "speaking_band": exam.speaking_band,
        "overall_band": exam.overall_band,
        "created_at": _iso(exam.created_at),
    }


# ---------------- ANALYTICS, REPORTS & ADAPTIVE PLANNER ----------------


@router.get("/analytics/overview")
def get_analytics_overview(
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    return _analytics_service.get_overview(db, vocab_bank=vocab_bank)


@router.get("/analytics/goal")
def get_analytics_goal(db: Session = Depends(get_db)):
    sp = _analytics_service.get_or_create_study_profile(db)
    return {
        "target_band": sp.target_band,
        "exam_date": sp.exam_date,
        "daily_minutes": sp.daily_minutes,
        "daily_goal_sessions": sp.daily_goal_sessions,
    }


@router.put("/analytics/goal")
def update_analytics_goal(payload: AnalyticsGoalUpdateRequest, db: Session = Depends(get_db)):
    return _analytics_service.update_goal(
        db,
        daily_goal_sessions=payload.daily_goal_sessions,
        daily_minutes=payload.daily_minutes,
        target_band=payload.target_band,
        exam_date=payload.exam_date,
    )


@router.get("/reports/history")
def get_reports_history(
    module: str = Query(default="all"),
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
):
    mod = module.strip().lower()
    if mod not in ("all", "writing", "speaking"):
        raise HTTPException(status_code=400, detail="Unsupported report module. Choose 'all', 'writing', or 'speaking'.")
    items: list[dict] = []

    if mod in ("all", "writing"):
        w_rows = (
            db.query(WritingSubmission)
            .options(
                joinedload(WritingSubmission.prompt).load_only(
                    WritingPrompt.id, WritingPrompt.title, WritingPrompt.task_type
                )
            )
            .order_by(desc(WritingSubmission.created_at), desc(WritingSubmission.id))
            .limit(limit)
            .all()
        )
        for r in w_rows:
            items.append(
                {
                    "id": r.id,
                    "module": "writing",
                    "title": r.prompt.title if r.prompt else f"Writing Essay #{r.id}",
                    "task_label": r.prompt.task_type.replace("_", " ") if r.prompt else "Writing",
                    "overall_band": r.overall_band,
                    "word_count": r.word_count,
                    "model_used": r.model_used,
                    "created_at": _iso(r.created_at),
                }
            )

    if mod in ("all", "speaking"):
        s_rows = (
            db.query(SpeakingTurn)
            .order_by(desc(SpeakingTurn.created_at), desc(SpeakingTurn.id))
            .limit(limit)
            .all()
        )
        for t in s_rows:
            items.append(
                {
                    "id": t.id,
                    "module": "speaking",
                    "title": t.question_text[:90],
                    "task_label": f"Speaking Part {t.part}",
                    "overall_band": t.overall_band,
                    "word_count": int(t.metrics_json.get("word_count", 0)) if isinstance(t.metrics_json, dict) else 0,
                    "model_used": t.metrics_json.get("model_used", "") if isinstance(t.metrics_json, dict) else "",
                    "created_at": _iso(t.created_at),
                }
            )

    items.sort(key=lambda x: (x["created_at"] or "", x["id"]), reverse=True)
    return items[:limit]


@router.get("/reports/{module}/{report_id}")
def get_report_detail(module: str, report_id: int, db: Session = Depends(get_db)):
    mod = module.strip().lower()
    if mod == "writing":
        sub = db.get(WritingSubmission, report_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Writing report not found.")
        raw_annotations = list(sub.annotations_json or [])
        verified_lines = verify_line_annotations(sub.essay_text, raw_annotations)
        normalized_annotations = [
            {
                "original": str(a.get("original") or a.get("original_excerpt") or "").strip(),
                "issue": str(a.get("issue") or a.get("explanation") or "").strip(),
                "suggestion": str(a.get("suggestion") or a.get("suggested_fix") or "").strip(),
                "category": str(a.get("category") or a.get("issue_type") or "Grammar").strip(),
            }
            for a in raw_annotations
            if isinstance(a, dict) and (a.get("original") or a.get("original_excerpt"))
        ]
        min_words = sub.prompt.min_words if sub.prompt else 250
        return {
            "id": sub.id,
            "module": "writing",
            "prompt_id": sub.prompt_id,
            "exam_track": sub.prompt.exam_track if sub.prompt else "Academic",
            "title": sub.prompt.title if sub.prompt else f"Writing Report #{sub.id}",
            "prompt_text": sub.prompt.prompt_text if sub.prompt else "",
            "task_type": sub.prompt.task_type if sub.prompt else "TASK_2",
            "submitted_text": sub.essay_text,
            "word_count": sub.word_count,
            "min_words": min_words,
            "under_length": sub.word_count < min_words,
            "time_spent_seconds": sub.time_spent_seconds,
            "scores": {
                "task_achievement": sub.task_achievement,
                "coherence_cohesion": sub.coherence_cohesion,
                "lexical_resource": sub.lexical_resource,
                "grammatical_range": sub.grammatical_range,
                "overall_band": sub.overall_band,
            },
            "summary_feedback": sub.summary_feedback,
            "strengths": sub.strengths_json,
            "improvements": sub.improvements_json,
            "annotations": normalized_annotations,
            "line_annotations": verified_lines,
            "band9_model_rewrite": sub.band8_rewrite,
            "model_used": sub.model_used,
            "created_at": _iso(sub.created_at),
        }

    if mod == "speaking":
        turn = db.get(SpeakingTurn, report_id)
        if not turn:
            raise HTTPException(status_code=404, detail="Speaking report not found.")
        metrics = turn.metrics_json if isinstance(turn.metrics_json, dict) else {}
        verified_lines = verify_line_annotations(turn.transcript, list(metrics.get("line_annotations", [])))
        sess = turn.session
        return {
            "id": turn.id,
            "module": "speaking",
            "session_id": turn.session_id,
            "topic_id": sess.topic_id if sess else None,
            "part": turn.part,
            "title": turn.question_text,
            "prompt_text": turn.question_text,
            "submitted_text": turn.transcript,
            "word_count": int(metrics.get("word_count", 0)),
            "metrics": metrics,
            "scores": {
                "fluency_coherence": turn.fluency_coherence,
                "lexical_resource": turn.lexical_resource,
                "grammatical_range": turn.grammatical_range,
                "pronunciation_estimated": turn.pronunciation_estimated,
                "overall_band": turn.overall_band,
            },
            "session_overall_band": (
                sess.overall_band if (sess and sess.overall_band is not None) else turn.overall_band
            ),
            "summary_feedback": turn.feedback,
            "lexical_upgrades": metrics.get("lexical_upgrades", []),
            "grammar_corrections": metrics.get("grammar_corrections", []),
            "pronunciation_note": metrics.get("pronunciation_note", ""),
            "line_annotations": verified_lines,
            "band9_model_rewrite": metrics.get("band9_model_rewrite", turn.suggested_answer),
            "model_used": metrics.get("model_used", ""),
            "provider_used": metrics.get("provider_used", ""),
            "provider_label": metrics.get("provider_label", ""),
            "evaluation_mode": metrics.get("evaluation_mode", ""),
            "created_at": _iso(turn.created_at),
        }

    raise HTTPException(status_code=400, detail="Unsupported report module. Choose 'writing' or 'speaking'.")


@router.get("/planner/profile")
def get_planner_profile(db: Session = Depends(get_db)):
    return _planner_service.get_profile(db)


@router.put("/planner/profile")
def update_planner_profile(payload: PlannerProfileUpdateRequest, db: Session = Depends(get_db)):
    return _planner_service.update_profile(
        db,
        target_band=payload.target_band,
        exam_date=payload.exam_date,
        daily_minutes=payload.daily_minutes,
        daily_goal_sessions=payload.daily_goal_sessions,
    )


@router.post("/planner/generate")
def generate_planner_roadmap(
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    return _planner_service.generate_roadmap(db, vocab_bank=vocab_bank)


@router.get("/planner/today")
def get_planner_today(
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    return _planner_service.get_today_and_roadmap(db, vocab_bank=vocab_bank)


@router.post("/planner/tasks/{task_id}/toggle")
def toggle_planner_task(task_id: int, db: Session = Depends(get_db)):
    try:
        return _planner_service.toggle_task(db, task_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/planner/phased-overview")
def get_planner_phased_overview(
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    return _planner_service.get_phased_overview(db, vocab_bank=vocab_bank)


@router.post("/planner/generate-phased-plan")
async def generate_planner_phased_plan(
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
    grader: DynamicLLMGrader = Depends(get_grader),
):
    return await _planner_service.generate_phased_plan(db, vocab_bank=vocab_bank, grader=grader)


@router.post("/planner/checkpoint/record")
async def record_planner_checkpoint(
    payload: CheckpointMockRecordRequest,
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
    grader: DynamicLLMGrader = Depends(get_grader),
):
    return await _planner_service.record_checkpoint_and_recalibrate(
        db,
        listening_band=payload.listening_band,
        reading_band=payload.reading_band,
        writing_band=payload.writing_band,
        speaking_band=payload.speaking_band,
        checkpoint_type=payload.checkpoint_type,
        vocab_bank=vocab_bank,
        grader=grader,
    )


# ---------------- SMART MISTAKE BANK & RETRY ENGINE ----------------


@router.get("/mistakes")
def list_mistakes(
    module: str = Query(default="all", pattern="^(all|reading|listening|writing|speaking|vocabulary)$"),
    error_type: str | None = Query(default=None, max_length=64),
    status: str = Query(default="open", pattern="^(open|resolved|all)$"),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    return _mistake_service.list_mistakes(
        db,
        vocab_bank=vocab_bank,
        module=module,
        error_type=error_type,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/mistakes/{mistake_key}/retry")
def retry_mistake(
    mistake_key: str,
    payload: MistakeRetryRequest,
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    try:
        return _mistake_service.retry_mistake(
            db,
            mistake_key=mistake_key,
            user_answer=payload.user_answer,
            vocab_bank=vocab_bank,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc


@router.post("/mistakes/{mistake_key}/resolve")
def resolve_mistake(
    mistake_key: str,
    payload: MistakeResolveRequest | None = None,
    db: Session = Depends(get_db),
    vocab_bank: VocabBank = Depends(get_vocab_bank),
):
    try:
        return _mistake_service.resolve_mistake(
            db,
            mistake_key=mistake_key,
            resolved=payload.resolved if payload is not None else None,
            vocab_bank=vocab_bank,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------- SQLITE ONLINE BACKUP & SAFE RESTORE ----------------


@router.get("/backup/status")
def get_backup_status(
    backup_svc: BackupService = Depends(get_backup_svc),
):
    return backup_svc.get_backup_status()


@router.get("/backup/download")
def download_backup_zip(
    backup_svc: BackupService = Depends(get_backup_svc),
):
    zip_bytes, filename, _manifest = backup_svc.create_backup_zip()
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/backup/restore")
async def restore_backup_zip(
    file: UploadFile = File(...),
    preview_only_query: bool | None = Query(default=None, alias="preview_only"),
    preview_only_form: bool | None = Form(default=None, alias="preview_only"),
    backup_svc: BackupService = Depends(get_backup_svc),
):
    safe_name = sanitize_upload_filename(file.filename, default="backup.zip")
    if Path(safe_name).suffix.lower() != ".zip":
        raise HTTPException(status_code=400, detail="Unsupported backup file extension. Upload a .zip archive.")

    raw_bytes = await file.read(MAX_BACKUP_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_BACKUP_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Backup archive exceeds maximum allowed size of {MAX_BACKUP_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    effective_preview = (
        preview_only_query
        if preview_only_query is not None
        else (preview_only_form if preview_only_form is not None else True)
    )
    try:
        return backup_svc.validate_and_restore_zip(raw_bytes, preview_only=effective_preview)
    except BackupValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


