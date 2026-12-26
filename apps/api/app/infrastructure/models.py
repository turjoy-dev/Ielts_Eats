from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserProfile(Base):
    __tablename__ = "user_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    name: Mapped[str] = mapped_column(String(120), default="IELTS Candidate")
    exam_type: Mapped[str] = mapped_column(String(32), default="Academic")
    target_band: Mapped[float] = mapped_column(Float, default=7.5)
    exam_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ollama_model: Mapped[str] = mapped_column(String(120), default="gemma4:e4b")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class WritingPrompt(Base):
    __tablename__ = "writing_prompts"
    __table_args__ = (
        Index("ix_writing_prompts_task_type_id", "task_type", "id"),
        Index("ix_writing_prompts_pool_id", "pool_type", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    task_type: Mapped[str] = mapped_column(String(16))  # TASK_1 or TASK_2
    exam_track: Mapped[str] = mapped_column(String(24), default="Academic")
    pool_type: Mapped[str] = mapped_column(String(24), default="full_mock", index=True)
    difficulty_tier: Mapped[str] = mapped_column(String(24), default="standard")
    category: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    prompt_text: Mapped[str] = mapped_column(Text)
    chart_data_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    min_words: Mapped[int] = mapped_column(Integer, default=250)
    recommended_minutes: Mapped[int] = mapped_column(Integer, default=40)


class WritingSubmission(Base):
    __tablename__ = "writing_submissions"
    __table_args__ = (
        Index("ix_writing_submissions_created_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prompt_id: Mapped[int] = mapped_column(ForeignKey("writing_prompts.id"), index=True)
    essay_text: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)
    time_spent_seconds: Mapped[int] = mapped_column(Integer, default=0)
    task_achievement: Mapped[float] = mapped_column(Float)
    coherence_cohesion: Mapped[float] = mapped_column(Float)
    lexical_resource: Mapped[float] = mapped_column(Float)
    grammatical_range: Mapped[float] = mapped_column(Float)
    overall_band: Mapped[float] = mapped_column(Float)
    summary_feedback: Mapped[str] = mapped_column(Text)
    strengths_json: Mapped[list] = mapped_column(JSON, default=list)
    improvements_json: Mapped[list] = mapped_column(JSON, default=list)
    annotations_json: Mapped[list] = mapped_column(JSON, default=list)
    band8_rewrite: Mapped[str] = mapped_column(Text, default="")
    model_used: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    prompt: Mapped[WritingPrompt] = relationship("WritingPrompt")


class SpeakingTopic(Base):
    __tablename__ = "speaking_topics"
    __table_args__ = (
        Index("ix_speaking_topics_pool_id", "pool_type", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(64))
    difficulty: Mapped[str] = mapped_column(String(32), default="Band 6.5-8.0")
    pool_type: Mapped[str] = mapped_column(String(24), default="full_mock", index=True)
    difficulty_tier: Mapped[str] = mapped_column(String(24), default="standard")
    part1_questions_json: Mapped[list] = mapped_column(JSON, default=list)
    part2_cue_card_json: Mapped[dict] = mapped_column(JSON, default=dict)
    part3_questions_json: Mapped[list] = mapped_column(JSON, default=list)


class SpeakingSession(Base):
    __tablename__ = "speaking_sessions"
    __table_args__ = (
        Index("ix_speaking_sessions_created_id", "created_at", "id"),
        Index("ix_speaking_sessions_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("speaking_topics.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="in_progress")
    fluency_coherence: Mapped[float | None] = mapped_column(Float, nullable=True)
    lexical_resource: Mapped[float | None] = mapped_column(Float, nullable=True)
    grammatical_range: Mapped[float | None] = mapped_column(Float, nullable=True)
    pronunciation_estimated: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_feedback: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    topic: Mapped[SpeakingTopic] = relationship("SpeakingTopic")
    turns: Mapped[list[SpeakingTurn]] = relationship(
        "SpeakingTurn", back_populates="session", cascade="all, delete-orphan"
    )


class SpeakingTurn(Base):
    __tablename__ = "speaking_turns"
    __table_args__ = (
        Index("ix_speaking_turns_session_created", "session_id", "created_at"),
        Index("ix_speaking_turns_created_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("speaking_sessions.id"), index=True)
    part: Mapped[int] = mapped_column(Integer)  # 1, 2, or 3
    question_text: Mapped[str] = mapped_column(Text)
    transcript: Mapped[str] = mapped_column(Text)
    input_mode: Mapped[str] = mapped_column(String(16), default="audio")  # audio or text
    audio_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict)
    fluency_coherence: Mapped[float] = mapped_column(Float, default=0.0)
    lexical_resource: Mapped[float] = mapped_column(Float, default=0.0)
    grammatical_range: Mapped[float] = mapped_column(Float, default=0.0)
    pronunciation_estimated: Mapped[float] = mapped_column(Float, default=0.0)
    overall_band: Mapped[float] = mapped_column(Float, default=0.0)
    feedback: Mapped[str] = mapped_column(Text, default="")
    suggested_answer: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    session: Mapped[SpeakingSession] = relationship("SpeakingSession", back_populates="turns")


class ReadingTest(Base):
    __tablename__ = "reading_tests"
    __table_args__ = (
        Index("ix_reading_tests_pool_id", "pool_type", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    exam_track: Mapped[str] = mapped_column(String(24), default="Academic")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    pool_type: Mapped[str] = mapped_column(String(24), default="full_mock", index=True)
    difficulty_tier: Mapped[str] = mapped_column(String(24), default="standard")
    passages_json: Mapped[list] = mapped_column(JSON, default=list)


class ReadingAttempt(Base):
    __tablename__ = "reading_attempts"
    __table_args__ = (
        Index("ix_reading_attempts_created_id", "created_at", "id"),
        Index("ix_reading_attempts_test_band", "test_id", "band_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("reading_tests.id"), index=True)
    answers_json: Mapped[dict] = mapped_column(JSON, default=dict)
    results_json: Mapped[list] = mapped_column(JSON, default=list)
    correct_count: Mapped[int] = mapped_column(Integer)
    total_questions: Mapped[int] = mapped_column(Integer)
    band_score: Mapped[float] = mapped_column(Float)
    # False for one-passage or one-part practice, which is not a full test.
    counts_toward_band: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    time_spent_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    test: Mapped[ReadingTest] = relationship("ReadingTest")


class ListeningTest(Base):
    __tablename__ = "listening_tests"
    __table_args__ = (
        Index("ix_listening_tests_pool_id", "pool_type", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    pool_type: Mapped[str] = mapped_column(String(24), default="full_mock", index=True)
    difficulty_tier: Mapped[str] = mapped_column(String(24), default="standard")
    sections_json: Mapped[list] = mapped_column(JSON, default=list)


class ListeningAttempt(Base):
    __tablename__ = "listening_attempts"
    __table_args__ = (
        Index("ix_listening_attempts_created_id", "created_at", "id"),
        Index("ix_listening_attempts_test_band", "test_id", "band_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("listening_tests.id"), index=True)
    answers_json: Mapped[dict] = mapped_column(JSON, default=dict)
    results_json: Mapped[list] = mapped_column(JSON, default=list)
    correct_count: Mapped[int] = mapped_column(Integer)
    total_questions: Mapped[int] = mapped_column(Integer)
    band_score: Mapped[float] = mapped_column(Float)
    # False for one-passage or one-part practice, which is not a full test.
    counts_toward_band: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    time_spent_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    test: Mapped[ListeningTest] = relationship("ListeningTest")


class FullMockExam(Base):
    __tablename__ = "full_mock_exams"
    __table_args__ = (
        Index("ix_full_mock_exams_created_id", "created_at", "id"),
        Index("ix_full_mock_exams_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), default="Full 4-Module IELTS Mock Exam")
    exam_track: Mapped[str] = mapped_column(String(24), default="Academic")
    status: Mapped[str] = mapped_column(String(24), default="in_progress")
    listening_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    reading_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    writing_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    speaking_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class StudyProfile(Base):
    __tablename__ = "study_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    target_band: Mapped[float] = mapped_column(Float, default=7.5)
    exam_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    daily_minutes: Mapped[int] = mapped_column(Integer, default=45)
    daily_goal_sessions: Mapped[int] = mapped_column(Integer, default=2)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PlannerTask(Base):
    __tablename__ = "planner_tasks"
    __table_args__ = (
        Index("ix_planner_tasks_completed_scheduled", "completed", "scheduled_date"),
        Index("ix_planner_tasks_week_sched_id", "week_number", "scheduled_date", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    week_number: Mapped[int] = mapped_column(Integer, default=1, index=True)
    phase: Mapped[str] = mapped_column(String(48), default="Foundation")
    scheduled_date: Mapped[str] = mapped_column(String(16), index=True)  # YYYY-MM-DD
    module: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(220))
    description: Mapped[str] = mapped_column(Text, default="")
    href: Mapped[str] = mapped_column(String(200), default="/")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=20)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class StudyPhase(Base):
    __tablename__ = "study_phases"
    __table_args__ = (
        Index("ix_study_phases_number_id", "phase_number", "id"),
        Index("ix_study_phases_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phase_number: Mapped[int] = mapped_column(Integer, default=1)
    phase_code: Mapped[str] = mapped_column(String(24), default="Phase-01")
    title: Mapped[str] = mapped_column(String(200), default="Phase-01: Targeted Band Growth")
    start_date: Mapped[str] = mapped_column(String(16))  # YYYY-MM-DD
    end_date: Mapped[str] = mapped_column(String(16))  # YYYY-MM-DD (14-day window)
    focus_modules_json: Mapped[list] = mapped_column(JSON, default=list)
    weekly_quotas_json: Mapped[dict] = mapped_column(JSON, default=dict)
    coach_note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="active")  # active | checkpoint_due | completed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CheckpointMock(Base):
    __tablename__ = "checkpoint_mocks"
    __table_args__ = (
        Index("ix_checkpoint_mocks_type_created", "checkpoint_type", "created_at"),
        Index("ix_checkpoint_mocks_phase_id", "phase_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phase_id: Mapped[int | None] = mapped_column(ForeignKey("study_phases.id"), nullable=True)
    checkpoint_type: Mapped[str] = mapped_column(String(32), default="phase_checkpoint")  # diagnostic | phase_checkpoint
    listening_band: Mapped[float] = mapped_column(Float)
    reading_band: Mapped[float] = mapped_column(Float)
    writing_band: Mapped[float] = mapped_column(Float)
    speaking_band: Mapped[float] = mapped_column(Float)
    overall_band: Mapped[float] = mapped_column(Float)
    delta_vs_baseline_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ResolvedMistake(Base):
    __tablename__ = "resolved_mistakes"
    __table_args__ = (
        Index("ix_resolved_mistakes_module_resolved", "module", "resolved_at"),
    )

    mistake_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    module: Mapped[str] = mapped_column(String(32), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_attempts: Mapped[int] = mapped_column(Integer, default=0)


class SavedSubmission(Base):
    """The reply to a submission, kept for a short time so a repeat of it is not saved twice."""

    __tablename__ = "saved_submissions"

    submission: Mapped[str] = mapped_column(String(300), primary_key=True)  # path and Idempotency-Key
    status_code: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
