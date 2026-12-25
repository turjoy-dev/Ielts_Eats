"""Application use-cases for AI Speaking sessions, turns & acoustic analysis."""

from __future__ import annotations

import asyncio
from sqlalchemy.orm import Session

from app.application.ports import AIProviderUnavailableError, LineAnnotation, LLMGraderPort, SpeakingGradeResult, SpeechToTextPort
from app.domain.acoustics import analyze_speech, deterministic_speaking_fallback
from app.domain.annotations import verify_line_annotations
from app.domain.scoring import compute_overall_band
from app.infrastructure.llm_factory import provider_display_label
from app.infrastructure.models import SpeakingSession, SpeakingTopic, SpeakingTurn, UserProfile


class SpeakingService:
    def __init__(self, grader: LLMGraderPort, stt: SpeechToTextPort | None = None):
        self.grader = grader
        self.stt = stt

    def start_session(self, db: Session, topic_id: int) -> SpeakingSession:
        topic = db.get(SpeakingTopic, topic_id)
        if not topic:
            raise ValueError(f"Speaking topic {topic_id} not found.")
        session = SpeakingSession(topic_id=topic.id, status="in_progress")
        db.add(session)
        db.commit()
        db.refresh(session)
        return session

    async def evaluate_turn(
        self,
        db: Session,
        *,
        session_id: int,
        part: int,
        question_text: str,
        transcript: str,
        duration_seconds: float | None = None,
        audio_path: str | None = None,
        input_mode: str = "audio",
        model_override: str | None = None,
    ) -> SpeakingTurn:
        session = db.get(SpeakingSession, session_id)
        if not session:
            raise ValueError(f"Speaking session {session_id} not found.")

        word_timestamps: list[dict] = []
        final_transcript = (transcript or "").strip()
        final_duration = duration_seconds

        # If audio file was uploaded and no live transcript was supplied, transcribe locally
        if audio_path and not final_transcript and self.stt and self.stt.is_available():
            # Whisper is CPU-bound and synchronous: run it in a thread so other requests keep being served.
            stt_res = await asyncio.to_thread(self.stt.transcribe_file, audio_path)
            final_transcript = (stt_res.transcript or "").strip()
            word_timestamps = stt_res.word_timestamps
            if stt_res.duration_seconds:
                final_duration = stt_res.duration_seconds

        if not final_transcript:
            raise ValueError("Transcript is empty. Please speak clearly or enter your response.")

        metrics = analyze_speech(
            transcript=final_transcript,
            duration_seconds=final_duration,
            word_timestamps=word_timestamps or None,
        ).to_dict()

        if metrics["word_count"] < 5:
            raise ValueError(
                f"Response too short to grade honestly ({metrics['word_count']} words). "
                "Please speak at least a full sentence (5+ words) before evaluating."
            )

        profile = db.get(UserProfile, 1)
        if hasattr(self.grader, "current_target"):
            target = self.grader.current_target(model_override=model_override)
            model = target.model
            active_provider = target.provider
            active_label = target.provider_label
        else:
            model = model_override or (profile.ollama_model if profile else "gemma4:e4b")
            active_provider = "ollama"
            active_label = provider_display_label("ollama")

        provider_used = active_provider
        provider_label = active_label
        evaluation_mode = f"{active_label} ({model})"
        failover_events: list[str] = []
        try:
            grade = await self.grader.grade_speaking_turn(
                part=part,
                question_text=question_text,
                transcript=final_transcript,
                metrics=metrics,
                model=model,
            )
            if grade.provider_used:
                provider_used = grade.provider_used
                provider_label = provider_display_label(provider_used)
            failover_events = list(getattr(grade, "failover_events", []) or [])
            evaluation_mode = f"{provider_label} ({grade.model_used or model})"
        except AIProviderUnavailableError as exc:
            # Never mask invalid API keys (401/403) or rate limits (429)
            if exc.status_code in (401, 403, 429):
                raise
            # If failover was disabled and a cloud provider returned 503 directly, surface it honestly;
            # if local Ollama or a full failover chain exhausted with 503, use deterministic offline fallback.
            failover_events = list(getattr(exc, "failover_events", []) or [])
            if active_provider in ("gemini", "groq", "openrouter") and len(failover_events) <= 1:
                raise
            fb = deterministic_speaking_fallback(
                part=part,
                question_text=question_text,
                transcript=final_transcript,
                metrics=metrics,
                input_mode=input_mode,
            )
            evaluation_mode = fb["evaluation_mode"]
            provider_used = "deterministic_offline"
            provider_label = "Deterministic Offline Fallback"
            grade = SpeakingGradeResult(
                fluency_coherence=fb["fluency_coherence"],
                lexical_resource=fb["lexical_resource"],
                grammatical_range=fb["grammatical_range"],
                pronunciation_estimated=fb["pronunciation_estimated"],
                feedback=fb["feedback"],
                suggested_answer=fb["suggested_answer"],
                band9_model_rewrite=fb.get("band9_model_rewrite", fb["suggested_answer"]),
                lexical_upgrades=fb["lexical_upgrades"],
                grammar_corrections=fb["grammar_corrections"],
                line_annotations=[LineAnnotation(**la) for la in fb.get("line_annotations", [])],
                pronunciation_note=fb["pronunciation_note"],
                model_used=fb["model_used"],
                provider_used=provider_used,
                failover_events=failover_events,
            )

        overall = compute_overall_band(
            [
                grade.fluency_coherence,
                grade.lexical_resource,
                grade.grammatical_range,
                grade.pronunciation_estimated,
            ]
        )

        verified_lines = verify_line_annotations(
            final_transcript,
            [
                {
                    "original_excerpt": la.original_excerpt,
                    "issue_type": la.issue_type,
                    "explanation": la.explanation,
                    "suggested_fix": la.suggested_fix,
                    "band9_alternative": la.band9_alternative,
                }
                for la in getattr(grade, "line_annotations", [])
            ],
        )
        band9_rewrite = (getattr(grade, "band9_model_rewrite", "") or grade.suggested_answer).strip()

        # Persist extra structured diagnostics cleanly alongside acoustic metrics
        metrics["lexical_upgrades"] = grade.lexical_upgrades
        metrics["grammar_corrections"] = grade.grammar_corrections
        metrics["line_annotations"] = verified_lines
        metrics["band9_model_rewrite"] = band9_rewrite
        metrics["failover_events"] = failover_events
        metrics["pronunciation_note"] = grade.pronunciation_note or (
            "Estimated from speech-recognition pacing (raw audio waveform not directly graded)."
            if input_mode == "audio"
            else "Text-only mode: pronunciation score reflects phrasing clarity only."
        )
        metrics["evaluation_mode"] = evaluation_mode
        metrics["provider_used"] = provider_used
        metrics["provider_label"] = provider_label
        metrics["model_used"] = grade.model_used or model

        turn = SpeakingTurn(
            session_id=session.id,
            part=part,
            question_text=question_text,
            transcript=final_transcript,
            input_mode=input_mode,
            audio_path=audio_path,
            duration_seconds=final_duration,
            metrics_json=metrics,
            fluency_coherence=grade.fluency_coherence,
            lexical_resource=grade.lexical_resource,
            grammatical_range=grade.grammatical_range,
            pronunciation_estimated=grade.pronunciation_estimated,
            overall_band=overall,
            feedback=grade.feedback,
            suggested_answer=grade.suggested_answer,
        )
        db.add(turn)
        db.flush()

        # Recompute aggregate session band across all completed turns
        turns = db.query(SpeakingTurn).filter(SpeakingTurn.session_id == session.id).all()
        session.fluency_coherence = compute_overall_band([t.fluency_coherence for t in turns])
        session.lexical_resource = compute_overall_band([t.lexical_resource for t in turns])
        session.grammatical_range = compute_overall_band([t.grammatical_range for t in turns])
        session.pronunciation_estimated = compute_overall_band([t.pronunciation_estimated for t in turns])
        session.overall_band = compute_overall_band(
            [
                session.fluency_coherence,
                session.lexical_resource,
                session.grammatical_range,
                session.pronunciation_estimated,
            ]
        )
        session.status = "completed" if len(turns) >= 3 else "in_progress"
        db.commit()
        db.refresh(turn)
        return turn
