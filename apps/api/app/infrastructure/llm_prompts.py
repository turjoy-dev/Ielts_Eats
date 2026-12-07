"""Shared IELTS rubric prompts, safe JSON fence extraction, and Pydantic validation."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.application.ports import (
    LineAnnotation,
    SpeakingGradeResult,
    WritingAnnotation,
    WritingGradeResult,
)
from app.domain.annotations import verify_line_annotations
from app.domain.scoring import round_ielts_band


def _coerce_null_optionals(data: Any, *, str_fields: tuple[str, ...], list_fields: tuple[str, ...] = ()) -> Any:
    if not isinstance(data, dict):
        return data
    cleaned = dict(data)
    for key in str_fields:
        if key in cleaned and cleaned[key] is None:
            cleaned[key] = ""
    for key in list_fields:
        if key in cleaned and cleaned[key] is None:
            cleaned[key] = []
    return cleaned


class AnnotationDTO(BaseModel):
    original: str = ""
    issue: str = ""
    suggestion: str = ""
    category: str = "Grammar"

    @model_validator(mode="before")
    @classmethod
    def _clean_nulls(cls, data: Any) -> Any:
        return _coerce_null_optionals(data, str_fields=("original", "issue", "suggestion", "category"))


class LineAnnotationDTO(BaseModel):
    original_excerpt: str = ""
    issue_type: str = "grammar"
    explanation: str = ""
    suggested_fix: str = ""
    band9_alternative: str = ""

    @model_validator(mode="before")
    @classmethod
    def _clean_nulls(cls, data: Any) -> Any:
        return _coerce_null_optionals(
            data,
            str_fields=("original_excerpt", "issue_type", "explanation", "suggested_fix", "band9_alternative"),
        )


class WritingLLMResponse(BaseModel):
    task_achievement: float = Field(ge=0.0, le=9.0)
    coherence_cohesion: float = Field(ge=0.0, le=9.0)
    lexical_resource: float = Field(ge=0.0, le=9.0)
    grammatical_range: float = Field(ge=0.0, le=9.0)
    summary_feedback: str
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    annotations: list[AnnotationDTO] = Field(default_factory=list)
    line_annotations: list[LineAnnotationDTO] = Field(default_factory=list)
    band8_rewrite: str = ""
    band9_model_rewrite: str = ""
    paragraph_feedback: str = ""

    @model_validator(mode="before")
    @classmethod
    def _clean_nulls(cls, data: Any) -> Any:
        return _coerce_null_optionals(
            data,
            str_fields=("band8_rewrite", "band9_model_rewrite", "paragraph_feedback"),
            list_fields=("strengths", "improvements", "annotations", "line_annotations"),
        )


class SpeakingLLMResponse(BaseModel):
    fluency_coherence: float = Field(ge=0.0, le=9.0)
    lexical_resource: float = Field(ge=0.0, le=9.0)
    grammatical_range: float = Field(ge=0.0, le=9.0)
    pronunciation_estimated: float = Field(ge=0.0, le=9.0)
    feedback: str
    suggested_answer: str = ""
    band9_model_rewrite: str = ""
    lexical_upgrades: list[str] = Field(default_factory=list)
    grammar_corrections: list[str] = Field(default_factory=list)
    line_annotations: list[LineAnnotationDTO] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _clean_nulls(cls, data: Any) -> Any:
        return _coerce_null_optionals(
            data,
            str_fields=("suggested_answer", "band9_model_rewrite"),
            list_fields=("lexical_upgrades", "grammar_corrections", "line_annotations"),
        )


PING_SYSTEM_PROMPT = 'Respond ONLY with valid JSON: {"ok": true}'
PING_USER_PROMPT = 'Health check ping. Reply with {"ok": true}.'


def _try_parse_json_dict(candidate: str) -> dict[str, Any] | None:
    """Attempt to parse a JSON object, tolerating minor trailing commas."""
    text = candidate.strip()
    if not text:
        return None
    for variant in (text, re.sub(r",\s*([}\]])", r"\1", text)):
        try:
            parsed = json.loads(variant)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def _scan_json_objects(text: str) -> dict[str, Any] | None:
    """Scan text from each '{' using JSONDecoder.raw_decode so trailing '{...}' prose never breaks parsing."""
    decoder = json.JSONDecoder()
    for variant in (text, re.sub(r",\s*([}\]])", r"\1", text)):
        pos = 0
        while True:
            idx = variant.find("{", pos)
            if idx == -1:
                break
            try:
                obj, _ = decoder.raw_decode(variant, idx)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
            pos = idx + 1
    return None


def extract_json_block(raw: str) -> dict[str, Any]:
    """Robustly parse JSON from an LLM response, stripping think tags, markdown fences, and surrounding prose."""
    text = (raw or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("Empty response from AI provider.")

    # Strip <think>...</think> reasoning blocks emitted by reasoning models (e.g., Qwen3)
    without_think = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    candidates_text = [without_think, text] if without_think and without_think != text else [text]

    for body in candidates_text:
        # 1. Direct parse if body is already clean JSON
        direct = _try_parse_json_dict(body)
        if direct is not None:
            return direct

        # 2. Markdown code fences (try greedy outer fence first so embedded backticks inside JSON strings don't truncate)
        greedy_fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", body, flags=re.DOTALL | re.IGNORECASE)
        if greedy_fence:
            parsed = _try_parse_json_dict(greedy_fence.group(1))
            if parsed is not None:
                return parsed

        for fence in re.finditer(r"```(?:json)?\s*(.*?)\s*```", body, flags=re.DOTALL | re.IGNORECASE):
            parsed = _try_parse_json_dict(fence.group(1))
            if parsed is not None:
                return parsed

        # 3. Balanced object scan via raw_decode (ignores prose before/after, even with '{...}' in trailing text)
        scanned = _scan_json_objects(body)
        if scanned is not None:
            return scanned

    raise ValueError("Expected valid top-level JSON object from AI provider.")


def build_writing_prompts(
    *,
    task_type: str,
    prompt_text: str,
    essay_text: str,
    word_count: int,
    min_words: int,
) -> tuple[str, str]:
    system_prompt = (
        "You are a certified, strict, honest IELTS Writing Examiner. "
        "Grade strictly against official Cambridge IELTS Band Descriptors (0.0 to 9.0 in 0.5 increments). "
        "Do NOT inflate scores. Penalize under-length essays, off-topic arguments, repetitive vocabulary, "
        "and grammatical errors honestly. Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "task_achievement": 6.5,\n'
        '  "coherence_cohesion": 6.5,\n'
        '  "lexical_resource": 6.0,\n'
        '  "grammatical_range": 6.0,\n'
        '  "summary_feedback": "2-3 concise sentences summarizing band justification.",\n'
        '  "strengths": ["specific strength 1", "specific strength 2"],\n'
        '  "improvements": ["actionable fix 1", "actionable fix 2", "actionable fix 3"],\n'
        '  "annotations": [\n'
        '    {"original": "exact short phrase from essay", "issue": "why it loses marks", "suggestion": "Band 8+ replacement", "category": "Grammar|Vocabulary|Coherence|Task"}\n'
        "  ],\n"
        '  "line_annotations": [\n'
        '    {"original_excerpt": "EXACT verbatim substring copied from candidate essay", "issue_type": "grammar|lexical|coherence|task", "explanation": "specific examiner reason", "suggested_fix": "corrected phrase", "band9_alternative": "Band 9 phrasing"}\n'
        "  ],\n"
        '  "paragraph_feedback": "1-2 sentences evaluating paragraphing, topic sentences, and logical flow.",\n'
        '  "band8_rewrite": "A polished Band 8.5-9.0 rewrite of the student\'s response.",\n'
        '  "band9_model_rewrite": "A polished Band 9.0 model rewrite preserving the candidate\'s core argument."\n'
        "}"
    )
    length_note = (
        f"WARNING: Essay is UNDER LENGTH ({word_count} words vs minimum {min_words} words). "
        "Task Achievement MUST be capped at 5.5 or lower."
        if word_count < min_words
        else f"Word count meets minimum ({word_count}/{min_words} words)."
    )
    user_prompt = (
        f"Task Type: {task_type}\n"
        f"Length Check: {length_note}\n\n"
        f"PROMPT:\n{prompt_text}\n\n"
        f"CANDIDATE ESSAY:\n{essay_text}"
    )
    return system_prompt, user_prompt


def parse_writing_grade(
    raw: dict[str, Any],
    *,
    word_count: int,
    min_words: int,
    model: str,
    provider: str,
    essay_text: str = "",
) -> WritingGradeResult:
    parsed = WritingLLMResponse.model_validate(raw)
    ta = round_ielts_band(parsed.task_achievement)
    if word_count < min_words:
        ta = min(ta, 5.5)

    raw_line_dicts = [la.model_dump() for la in parsed.line_annotations] or [
        {
            "original_excerpt": a.original,
            "issue_type": a.category,
            "explanation": a.issue,
            "suggested_fix": a.suggestion,
            "band9_alternative": a.suggestion,
        }
        for a in parsed.annotations
    ]
    verified_lines = (
        verify_line_annotations(essay_text, raw_line_dicts) if essay_text else []
    )
    band9_text = (parsed.band9_model_rewrite or parsed.band8_rewrite).strip()

    return WritingGradeResult(
        task_achievement=ta,
        coherence_cohesion=round_ielts_band(parsed.coherence_cohesion),
        lexical_resource=round_ielts_band(parsed.lexical_resource),
        grammatical_range=round_ielts_band(parsed.grammatical_range),
        summary_feedback=parsed.summary_feedback.strip(),
        strengths=parsed.strengths[:5],
        improvements=parsed.improvements[:5],
        annotations=[
            WritingAnnotation(
                original=a.original,
                issue=a.issue,
                suggestion=a.suggestion,
                category=a.category,
            )
            for a in parsed.annotations[:8]
        ],
        line_annotations=[LineAnnotation(**la) for la in verified_lines],
        band8_rewrite=parsed.band8_rewrite.strip() or band9_text,
        band9_model_rewrite=band9_text,
        paragraph_feedback=parsed.paragraph_feedback.strip(),
        model_used=model,
        provider_used=provider,
    )


def build_speaking_prompts(
    *,
    part: int,
    question_text: str,
    transcript: str,
    metrics: dict,
) -> tuple[str, str, str]:
    system_prompt = (
        "You are a certified, strict, honest IELTS Speaking Examiner. "
        "Evaluate the candidate's actual response using official IELTS Speaking Band Descriptors "
        "(Fluency & Coherence, Lexical Resource, Grammatical Range & Accuracy, and Estimated Pronunciation/Delivery). "
        "Do NOT inflate scores for short or repetitive answers. Ground feedback strictly in the candidate's transcript "
        "and objective metrics (WPM, filler count, repetitions). Return ONLY valid JSON:\n"
        "{\n"
        '  "fluency_coherence": 6.5,\n'
        '  "lexical_resource": 6.5,\n'
        '  "grammatical_range": 6.0,\n'
        '  "pronunciation_estimated": 6.5,\n'
        '  "feedback": "Direct, honest 2-4 sentence examiner feedback citing specific phrasing and fluency metrics.",\n'
        '  "lexical_upgrades": ["simple phrase -> Band 8-9 upgrade", "simple word -> Band 8-9 upgrade"],\n'
        '  "grammar_corrections": ["original error -> corrected natural sentence"],\n'
        '  "line_annotations": [\n'
        '    {"original_excerpt": "EXACT verbatim substring from candidate transcript", "issue_type": "grammar|lexical|coherence|task", "explanation": "why it lowers band", "suggested_fix": "natural spoken fix", "band9_alternative": "Band 9 spoken alternative"}\n'
        "  ],\n"
        '  "suggested_answer": "Natural Band 8.5-9.0 upgraded version rewritten from the candidate\'s own ideas.",\n'
        '  "band9_model_rewrite": "Band 9.0 natural spoken version preserving the candidate\'s exact ideas."\n'
        "}"
    )
    user_prompt = (
        f"IELTS Speaking Part {part}\n"
        f"Examiner Question: {question_text}\n"
        f"Objective Acoustic Metrics: {json.dumps(metrics)}\n\n"
        f"Candidate Transcript:\n{transcript}"
    )

    has_conf = metrics.get("avg_word_confidence") is not None
    has_wpm = metrics.get("words_per_minute") is not None
    pron_note = (
        "Estimated from local Whisper word confidence & speaking pace (not full phoneme-level audio)."
        if has_conf
        else (
            "Estimated from live browser speech-recognition clarity & measured WPM pacing (raw audio waveform not directly graded)."
            if has_wpm
            else "Text-only mode: pronunciation cannot be heard; score reflects phrasing clarity only."
        )
    )
    return system_prompt, user_prompt, pron_note


def parse_speaking_grade(
    raw: dict[str, Any],
    *,
    pron_note: str,
    model: str,
    provider: str,
    transcript: str = "",
) -> SpeakingGradeResult:
    parsed = SpeakingLLMResponse.model_validate(raw)
    verified_lines = (
        verify_line_annotations(transcript, [la.model_dump() for la in parsed.line_annotations])
        if transcript
        else []
    )
    band9_text = (parsed.band9_model_rewrite or parsed.suggested_answer).strip()
    return SpeakingGradeResult(
        fluency_coherence=round_ielts_band(parsed.fluency_coherence),
        lexical_resource=round_ielts_band(parsed.lexical_resource),
        grammatical_range=round_ielts_band(parsed.grammatical_range),
        pronunciation_estimated=round_ielts_band(parsed.pronunciation_estimated),
        feedback=parsed.feedback.strip(),
        suggested_answer=parsed.suggested_answer.strip() or band9_text,
        band9_model_rewrite=band9_text,
        lexical_upgrades=parsed.lexical_upgrades[:5],
        grammar_corrections=parsed.grammar_corrections[:5],
        line_annotations=[LineAnnotation(**la) for la in verified_lines],
        pronunciation_note=pron_note,
        model_used=model,
        provider_used=provider,
    )
