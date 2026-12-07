"""Hexagonal Architecture Ports (interfaces) for Multi-Provider AI & Speech engines."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class AIProviderUnavailableError(RuntimeError):
    """Raised when an AI provider fails, is misconfigured, rate-limited, or unreachable."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 503,
        provider: str = "",
        retryable: bool = True,
        failover_events: list[str] | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.provider = provider
        self.retryable = retryable
        self.failover_events: list[str] = list(failover_events or [])


class AIProviderAuthError(AIProviderUnavailableError):
    """Raised on missing, invalid, or unauthorized API keys (HTTP 401)."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        failover_events: list[str] | None = None,
    ):
        super().__init__(
            message,
            status_code=401,
            provider=provider,
            retryable=False,
            failover_events=failover_events,
        )


class AIProviderRateLimitError(AIProviderUnavailableError):
    """Raised when a free-tier or cloud API quota / rate limit is hit (HTTP 429)."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        failover_events: list[str] | None = None,
    ):
        super().__init__(
            message,
            status_code=429,
            provider=provider,
            retryable=False,
            failover_events=failover_events,
        )


@dataclass(frozen=True)
class WritingAnnotation:
    original: str
    issue: str
    suggestion: str
    category: str  # Grammar | Vocabulary | Coherence | Task


@dataclass(frozen=True)
class LineAnnotation:
    original_excerpt: str
    issue_type: str  # grammar | lexical | coherence | task
    explanation: str
    suggested_fix: str
    band9_alternative: str


@dataclass(frozen=True)
class WritingGradeResult:
    task_achievement: float
    coherence_cohesion: float
    lexical_resource: float
    grammatical_range: float
    summary_feedback: str
    strengths: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    annotations: list[WritingAnnotation] = field(default_factory=list)
    line_annotations: list[LineAnnotation] = field(default_factory=list)
    band8_rewrite: str = ""
    band9_model_rewrite: str = ""
    paragraph_feedback: str = ""
    model_used: str = ""
    provider_used: str = ""
    failover_events: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SpeakingGradeResult:
    fluency_coherence: float
    lexical_resource: float
    grammatical_range: float
    pronunciation_estimated: float
    feedback: str
    suggested_answer: str
    lexical_upgrades: list[str] = field(default_factory=list)
    grammar_corrections: list[str] = field(default_factory=list)
    line_annotations: list[LineAnnotation] = field(default_factory=list)
    band9_model_rewrite: str = ""
    pronunciation_note: str = ""
    model_used: str = ""
    provider_used: str = ""
    failover_events: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TranscriptionResult:
    transcript: str
    duration_seconds: float | None = None
    word_timestamps: list[dict] = field(default_factory=list)


class LLMGraderPort(Protocol):
    async def check_health(self) -> dict: ...

    async def generate_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]: ...

    async def test_connection(self, *, model: str) -> dict[str, Any]: ...

    async def grade_writing(
        self,
        *,
        task_type: str,
        prompt_text: str,
        essay_text: str,
        word_count: int,
        min_words: int,
        model: str,
    ) -> WritingGradeResult: ...

    async def grade_speaking_turn(
        self,
        *,
        part: int,
        question_text: str,
        transcript: str,
        metrics: dict,
        model: str,
    ) -> SpeakingGradeResult: ...


class SpeechToTextPort(Protocol):
    def is_available(self) -> bool: ...

    def transcribe_file(self, audio_path: str) -> TranscriptionResult: ...
