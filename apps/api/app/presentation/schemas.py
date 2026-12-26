"""Pydantic v2 API request and response schemas."""

from __future__ import annotations

import json

from datetime import date
import ipaddress
import re
import socket
from typing import Literal
import urllib.parse

from pydantic import BaseModel, Field, field_validator

from app.infrastructure.local_file_parser import MAX_IMPORT_FILE_BYTES

_SAFE_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")


def _validate_iso_date(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return ""
    if len(cleaned) > 32:
        raise ValueError("exam_date must be a valid ISO date (YYYY-MM-DD).")
    try:
        date.fromisoformat(cleaned[:10])
    except ValueError as exc:
        raise ValueError("exam_date must be a valid ISO date (YYYY-MM-DD).") from exc
    return cleaned[:10]


def _validate_model_id(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return ""
    if ".." in cleaned or not _SAFE_MODEL_ID_RE.fullmatch(cleaned):
        raise ValueError("Model identifier contains unsafe characters.")
    return cleaned


def _is_blocked_target(host: str, ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None) -> bool:
    """Link-local (cloud metadata lives there), multicast or unspecified, written out or behind a name."""

    def blocked(address) -> bool:
        return address.is_link_local or address.is_multicast or address.is_unspecified

    if ip is not None:
        return blocked(ip)
    try:
        found = {ipaddress.ip_address(info[4][0].split("%")[0]) for info in socket.getaddrinfo(host, None)}
    except (OSError, ValueError):
        return False  # can't be looked up right now, so nothing can be reached either
    # A home computer's name often has a link-local IPv6 address next to its real one, so that alone is fine.
    return bool(found) and (all(map(blocked, found)) or any(blocked(a) for a in found if a.version == 4))


def _validate_http_base_url(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return ""
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("ollama_base_url must be a valid http:// or https:// URL with a hostname.")
    if parsed.username or parsed.password:
        raise ValueError("ollama_base_url must not contain embedded credentials.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("ollama_base_url contains an invalid port.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("ollama_base_url port must be between 1 and 65535.")

    host = parsed.hostname.strip().lower()
    if host in {"metadata.google.internal", "metadata"}:
        raise ValueError("ollama_base_url cannot target cloud metadata hosts.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if _is_blocked_target(host, ip):
        raise ValueError("ollama_base_url cannot target link-local, metadata, multicast, or unspecified IP addresses.")
    return cleaned


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    exam_type: str | None = Field(default=None, pattern="^(Academic|General)$")
    target_band: float | None = Field(default=None, ge=4.0, le=9.0)
    exam_date: str | None = None
    ollama_model: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator("exam_date")
    @classmethod
    def _check_exam_date(cls, v: str | None) -> str | None:
        return _validate_iso_date(v)


class WritingEvaluateRequest(BaseModel):
    prompt_id: int = Field(ge=1)
    essay_text: str = Field(min_length=1, max_length=25000)
    time_spent_seconds: int = Field(default=0, ge=0, le=86400)
    model_override: str | None = Field(default=None, max_length=120)

    @field_validator("model_override")
    @classmethod
    def _check_model_override(cls, v: str | None) -> str | None:
        return _validate_model_id(v)


class WritingPairEvaluateRequest(BaseModel):
    task1_prompt_id: int = Field(ge=1)
    task1_essay: str = Field(min_length=1, max_length=25000)
    task2_prompt_id: int = Field(ge=1)
    task2_essay: str = Field(min_length=1, max_length=25000)
    time_spent_seconds: int = Field(default=0, ge=0, le=86400)
    model_override: str | None = Field(default=None, max_length=120)

    @field_validator("model_override")
    @classmethod
    def _check_model_override(cls, v: str | None) -> str | None:
        return _validate_model_id(v)


class SpeakingSessionStartRequest(BaseModel):
    topic_id: int = Field(ge=1)


class SpeakingTurnEvaluateRequest(BaseModel):
    part: int = Field(ge=1, le=3)
    question_text: str = Field(min_length=3, max_length=2000)
    transcript: str = Field(min_length=2, max_length=20000)
    duration_seconds: float | None = Field(default=None, ge=0.0, le=3600.0)
    input_mode: str = Field(default="audio", pattern="^(audio|text)$")
    model_override: str | None = Field(default=None, max_length=120)

    @field_validator("model_override")
    @classmethod
    def _check_model_override(cls, v: str | None) -> str | None:
        return _validate_model_id(v)


class ObjectiveMockSubmitRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    time_spent_seconds: int = Field(default=0, ge=0, le=86400)
    part_index: int | None = Field(default=None, ge=0, le=3)

    @field_validator("answers")
    @classmethod
    def _check_answers(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > 100:
            raise ValueError("Too many answers submitted (max 100).")
        for k, val in v.items():
            if len(str(k)) > 32 or len(str(val)) > 300:
                raise ValueError("Answer key or value exceeds safe length bounds.")
        return v


class FactoryImportRequest(BaseModel):
    module: str = Field(pattern="^(reading|listening|writing|speaking)$")
    data: dict

    @field_validator("data")
    @classmethod
    def _check_data_size(cls, v: dict) -> dict:
        if len(json.dumps(v)) > MAX_IMPORT_FILE_BYTES:
            raise ValueError("Import data is larger than the 5 MB limit.")
        return v


class FactoryGenerateRequest(BaseModel):
    module: str = Field(pattern="^(reading|listening|writing|speaking)$")
    theme: str = Field(min_length=3, max_length=200)
    model_override: str | None = Field(default=None, max_length=120)

    @field_validator("model_override")
    @classmethod
    def _check_model_override(cls, v: str | None) -> str | None:
        return _validate_model_id(v)


class FullMockExamRequest(BaseModel):
    title: str = Field(default="Full 4-Module IELTS Mock Exam", min_length=3, max_length=200)
    exam_track: str = Field(default="Academic", pattern="^(Academic|General)$")
    listening_band: float | None = Field(default=None, ge=0.0, le=9.0)
    reading_band: float | None = Field(default=None, ge=0.0, le=9.0)
    writing_band: float | None = Field(default=None, ge=0.0, le=9.0)
    speaking_band: float | None = Field(default=None, ge=0.0, le=9.0)


class AISettingsUpdateRequest(BaseModel):
    provider: str | None = Field(default=None, pattern="^(gemini|groq|openrouter|ollama)$")
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=512)
    ollama_base_url: str | None = Field(default=None, max_length=300)
    clear_api_key: bool = False
    auto_failover_enabled: bool | None = None
    failover_order: list[str] | None = Field(default=None, max_length=8)

    @field_validator("model")
    @classmethod
    def _check_model(cls, v: str | None) -> str | None:
        return _validate_model_id(v)

    @field_validator("ollama_base_url")
    @classmethod
    def _check_ollama_base_url(cls, v: str | None) -> str | None:
        return _validate_http_base_url(v)

    @field_validator("failover_order")
    @classmethod
    def _check_failover_order(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        allowed = {"gemini", "groq", "openrouter", "ollama"}
        cleaned: list[str] = []
        for item in v:
            p = str(item or "").strip().lower()
            if p not in allowed:
                raise ValueError(f"Unsupported provider '{item}' in failover_order.")
            if p not in cleaned:
                cleaned.append(p)
        return cleaned


class AISettingsTestRequest(BaseModel):
    provider: str | None = Field(default=None, pattern="^(gemini|groq|openrouter|ollama)$")
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=512)
    ollama_base_url: str | None = Field(default=None, max_length=300)

    @field_validator("model")
    @classmethod
    def _check_model(cls, v: str | None) -> str | None:
        return _validate_model_id(v)

    @field_validator("ollama_base_url")
    @classmethod
    def _check_ollama_base_url(cls, v: str | None) -> str | None:
        return _validate_http_base_url(v)


class OpenSourceBuildRequest(BaseModel):
    module: str = Field(pattern="^(reading|listening|writing|speaking)$")
    topic: str = Field(min_length=2, max_length=200)
    source: str = Field(default="auto", pattern="^(auto|wikipedia|arxiv|worldbank)$")
    difficulty: str = Field(default="Band 7-8", pattern="^(Band 7-8|Band 8-9)$")
    writing_task_type: str = Field(default="TASK_1", pattern="^(TASK_1|TASK_2)$")
    listening_section_part: int = Field(default=1, ge=1, le=4)
    model_override: str | None = Field(default=None, max_length=200)


class MockBundleCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    exam_track: str = Field(default="Academic", pattern="^(Academic|General)$")
    listening_test_id: int | None = None
    reading_test_id: int | None = None
    writing_prompt_id: int | None = None
    speaking_set_id: int | None = None


class MockBundleScoreUpdateRequest(BaseModel):
    listening_band: float | None = Field(default=None, ge=0.0, le=9.0)
    reading_band: float | None = Field(default=None, ge=0.0, le=9.0)
    writing_band: float | None = Field(default=None, ge=0.0, le=9.0)
    speaking_band: float | None = Field(default=None, ge=0.0, le=9.0)


class AnalyticsGoalUpdateRequest(BaseModel):
    daily_goal_sessions: int | None = Field(default=None, ge=1, le=10)
    daily_minutes: int | None = Field(default=None, ge=15, le=360)
    target_band: float | None = Field(default=None, ge=4.0, le=9.0)
    exam_date: str | None = None

    @field_validator("exam_date")
    @classmethod
    def _check_exam_date(cls, v: str | None) -> str | None:
        return _validate_iso_date(v)


class PlannerProfileUpdateRequest(BaseModel):
    target_band: float | None = Field(default=None, ge=4.0, le=9.0)
    exam_date: str | None = None
    daily_minutes: int | None = Field(default=None, ge=15, le=360)
    daily_goal_sessions: int | None = Field(default=None, ge=1, le=10)

    @field_validator("exam_date")
    @classmethod
    def _check_exam_date(cls, v: str | None) -> str | None:
        return _validate_iso_date(v)


class CheckpointMockRecordRequest(BaseModel):
    listening_band: float = Field(ge=0.0, le=9.0)
    reading_band: float = Field(ge=0.0, le=9.0)
    writing_band: float = Field(ge=0.0, le=9.0)
    speaking_band: float = Field(ge=0.0, le=9.0)
    checkpoint_type: str | None = Field(default=None, pattern="^(diagnostic|phase_checkpoint)$")


class MistakeRetryRequest(BaseModel):
    user_answer: str = Field(min_length=1, max_length=300)


class MistakeResolveRequest(BaseModel):
    resolved: bool | None = None


class ScalerStartRequest(BaseModel):
    job_type: Literal["vocab_shards", "listening_mocks", "reading_mocks", "writing_mocks"]
    count: int = Field(default=2, ge=1, le=50)
    provider_override: Literal["auto", "gemini", "groq", "openrouter", "ollama"] = "auto"







