"""Google Gemini REST API adapter (Free Tier via Google AI Studio)."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from typing import Any

import httpx
from pydantic import ValidationError

from app.application.ports import (
    AIProviderAuthError,
    AIProviderRateLimitError,
    AIProviderUnavailableError,
    SpeakingGradeResult,
    WritingGradeResult,
)
from app.infrastructure.llm_prompts import (
    PING_SYSTEM_PROMPT,
    PING_USER_PROMPT,
    build_speaking_prompts,
    build_writing_prompts,
    extract_json_block,
    parse_speaking_grade,
    parse_writing_grade,
)


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
_SAFE_GEMINI_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


def _validate_gemini_model(raw_model: str) -> str:
    clean = (raw_model or "").strip()
    if clean.startswith("models/"):
        clean = clean[len("models/") :]
    if not clean or ".." in clean or not _SAFE_GEMINI_MODEL_RE.fullmatch(clean):
        raise ValueError(f"Invalid Google Gemini model identifier: '{raw_model}'.")
    return clean


class GeminiGraderAdapter:
    provider_name = "gemini"
    provider_label = "Google Gemini"

    def __init__(
        self,
        api_key: str,
        *,
        default_model: str = "gemini-2.5-flash",
        timeout_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = (api_key or "").strip()
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout or self.timeout_seconds}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["verify"] = True
        return httpx.AsyncClient(**kwargs)

    async def check_health(self) -> dict:
        return {
            "online": bool(self.api_key),
            "provider": self.provider_name,
            "models": [self.default_model],
            "error": None if self.api_key else "Google Gemini API key is not configured.",
        }

    async def generate_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise AIProviderAuthError(
                "Google Gemini API key is missing. Add a free key from aistudio.google.com in Settings.",
                provider=self.provider_name,
            )

        try:
            target_model = _validate_gemini_model(model or self.default_model)
        except ValueError as exc:
            raise AIProviderUnavailableError(
                str(exc),
                status_code=400,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        safe_segment = urllib.parse.quote(target_model, safe="")
        url = f"{GEMINI_API_BASE}/models/{safe_segment}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }

        try:
            async with self._client() as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderUnavailableError(
                f"Google Gemini request timed out after {int(self.timeout_seconds)}s. Please try again.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderUnavailableError(
                "Cannot reach Google Gemini API (network unreachable). Check your internet connection.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            detail = _scrub_secret(_extract_gemini_error(exc.response), self.api_key)
            if code in (401, 403):
                raise AIProviderAuthError(
                    f"Google Gemini rejected the API key (HTTP {code}): {detail}",
                    provider=self.provider_name,
                ) from exc
            if code == 429:
                raise AIProviderRateLimitError(
                    f"Google Gemini free-tier rate limit reached (HTTP 429): {detail}",
                    provider=self.provider_name,
                ) from exc
            raise AIProviderUnavailableError(
                f"Google Gemini returned HTTP {code} for '{target_model}': {detail}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderUnavailableError(
                f"Google Gemini transport error: {_scrub_secret(str(exc), self.api_key)[:200]}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                f"Google Gemini returned non-JSON response for '{target_model}'. Try again.",
                status_code=503,
                provider=self.provider_name,
            ) from exc

        if not isinstance(data, dict):
            raise AIProviderUnavailableError(
                f"Google Gemini returned unexpected response shape for '{target_model}'.",
                status_code=503,
                provider=self.provider_name,
            )

        candidates = data.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            raise AIProviderUnavailableError(
                f"Google Gemini returned no candidates for model '{target_model}'.",
                status_code=503,
                provider=self.provider_name,
            )

        content = candidates[0].get("content")
        parts = (content.get("parts") if isinstance(content, dict) else None) or []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
        try:
            return extract_json_block(text)
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                f"Google Gemini model '{target_model}' returned malformed JSON. Try again.",
                status_code=503,
                provider=self.provider_name,
            ) from exc

    async def test_connection(self, *, model: str) -> dict[str, Any]:
        target_model = (model or self.default_model).strip()
        start = time.perf_counter()
        try:
            res = await self.generate_json(
                model=target_model,
                system_prompt=PING_SYSTEM_PROMPT,
                user_prompt=PING_USER_PROMPT,
            )
            latency_ms = int((time.perf_counter() - start) * 1000)
            ok = bool(res.get("ok") is True)
            if not ok:
                return {
                    "ok": False,
                    "provider": self.provider_name,
                    "model": target_model,
                    "latency_ms": latency_ms,
                    "error_detail": f"Unexpected ping response from {self.provider_label}: {res}",
                    "status_code": 503,
                }
            return {
                "ok": True,
                "provider": self.provider_name,
                "model": target_model,
                "latency_ms": latency_ms,
                "error_detail": None,
                "status_code": 200,
            }
        except AIProviderUnavailableError as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "ok": False,
                "provider": self.provider_name,
                "model": target_model,
                "latency_ms": latency_ms,
                "error_detail": str(exc),
                "status_code": exc.status_code,
            }

    async def grade_writing(
        self,
        *,
        task_type: str,
        prompt_text: str,
        essay_text: str,
        word_count: int,
        min_words: int,
        model: str,
    ) -> WritingGradeResult:
        target_model = (model or self.default_model).strip()
        system_prompt, user_prompt = build_writing_prompts(
            task_type=task_type,
            prompt_text=prompt_text,
            essay_text=essay_text,
            word_count=word_count,
            min_words=min_words,
        )
        last_err: Exception | None = None
        for _ in range(2):
            try:
                raw = await self.generate_json(
                    model=target_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
                return parse_writing_grade(
                    raw,
                    word_count=word_count,
                    min_words=min_words,
                    model=target_model,
                    provider=self.provider_name,
                    essay_text=essay_text,
                )
            except (AIProviderAuthError, AIProviderRateLimitError):
                raise
            except AIProviderUnavailableError as exc:
                if not exc.retryable:
                    raise
                last_err = exc
            except ValidationError as exc:
                last_err = exc
        raise AIProviderUnavailableError(
            _scrub_secret(str(last_err), self.api_key),
            status_code=503,
            provider=self.provider_name,
        )

    async def grade_speaking_turn(
        self,
        *,
        part: int,
        question_text: str,
        transcript: str,
        metrics: dict,
        model: str,
    ) -> SpeakingGradeResult:
        target_model = (model or self.default_model).strip()
        system_prompt, user_prompt, pron_note = build_speaking_prompts(
            part=part,
            question_text=question_text,
            transcript=transcript,
            metrics=metrics,
        )
        last_err: Exception | None = None
        for _ in range(2):
            try:
                raw = await self.generate_json(
                    model=target_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
                return parse_speaking_grade(
                    raw,
                    pron_note=pron_note,
                    model=target_model,
                    provider=self.provider_name,
                    transcript=transcript,
                )
            except (AIProviderAuthError, AIProviderRateLimitError):
                raise
            except AIProviderUnavailableError as exc:
                if not exc.retryable:
                    raise
                last_err = exc
            except ValidationError as exc:
                last_err = exc
        raise AIProviderUnavailableError(
            _scrub_secret(str(last_err), self.api_key),
            status_code=503,
            provider=self.provider_name,
        )


_SECRET_PATTERN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-~+/]+=*|AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z_\-]{16,}|sk-or-v1-[0-9A-Za-z_\-]{16,})",
    re.IGNORECASE,
)
_QUERY_KEY_RE = re.compile(r"([?&](?:api_)?key=)[^&\s\"']+", re.IGNORECASE)


def _scrub_secret(text: str, secret: str) -> str:
    cleaned = str(text or "")
    raw_secret = (secret or "").strip()
    if raw_secret:
        if raw_secret in cleaned:
            cleaned = cleaned.replace(raw_secret, "[REDACTED]")
        quoted = urllib.parse.quote(raw_secret, safe="")
        if quoted and quoted in cleaned:
            cleaned = cleaned.replace(quoted, "[REDACTED]")
    cleaned = _QUERY_KEY_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERN_RE.sub("[REDACTED]", cleaned)
    return cleaned


def _extract_gemini_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        msg = body.get("error", {}).get("message")
        if msg:
            return str(msg)[:240]
    except Exception:
        pass
    return (resp.text or "Unknown upstream error")[:240]
