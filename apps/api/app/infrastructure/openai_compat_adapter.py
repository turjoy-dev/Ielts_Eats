"""Unified OpenAI-compatible adapter for Groq (Free) and OpenRouter (Free Models)."""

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


PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "key_url": "console.groq.com",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "key_url": "openrouter.ai",
    },
}


class OpenAICompatGraderAdapter:
    def __init__(
        self,
        *,
        provider: str,
        api_key: str,
        base_url: str | None = None,
        default_model: str | None = None,
        timeout_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if provider not in PROVIDER_DEFAULTS:
            raise ValueError(f"Unsupported OpenAI-compatible provider: {provider}")
        spec = PROVIDER_DEFAULTS[provider]
        self.provider_name = provider
        self.provider_label = spec["label"]
        self.key_url = spec["key_url"]
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or spec["base_url"]).rstrip("/")
        self.default_model = (default_model or spec["default_model"]).strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout or self.timeout_seconds}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["verify"] = True
        return httpx.AsyncClient(**kwargs)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.provider_name == "openrouter":
            headers["HTTP-Referer"] = "http://localhost:3000"
            headers["X-Title"] = "IELTS Eats"
        return headers

    async def check_health(self) -> dict:
        return {
            "online": bool(self.api_key),
            "provider": self.provider_name,
            "base_url": self.base_url,
            "models": [self.default_model],
            "error": None if self.api_key else f"{self.provider_label} API key is not configured.",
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
                f"{self.provider_label} API key is missing. Add a free key from {self.key_url} in Settings.",
                provider=self.provider_name,
            )

        target_model = (model or self.default_model).strip()
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": target_model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        data = await self._post_chat(url, payload, target_model)

        if not isinstance(data, dict):
            raise AIProviderUnavailableError(
                f"{self.provider_label} returned unexpected response shape for '{target_model}'.",
                status_code=503,
                provider=self.provider_name,
            )

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise AIProviderUnavailableError(
                f"{self.provider_label} returned no choices for model '{target_model}'.",
                status_code=503,
                provider=self.provider_name,
            )
        msg = choices[0].get("message")
        content = (msg.get("content") if isinstance(msg, dict) else None) or ""
        try:
            return extract_json_block(str(content))
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                f"{self.provider_label} model '{target_model}' returned malformed JSON. Try again or switch model.",
                status_code=503,
                provider=self.provider_name,
            ) from exc

    async def _post_chat(self, url: str, payload: dict[str, Any], target_model: str) -> dict[str, Any]:
        try:
            async with self._client() as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
                # Some free OpenRouter upstream routes reject response_format; retry once without it
                if (
                    resp.status_code == 400
                    and "response_format" in payload
                    and "response_format" in (resp.text or "").lower()
                ):
                    fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
                    resp = await client.post(url, headers=self._headers(), json=fallback_payload)
                resp.raise_for_status()
                return resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderUnavailableError(
                f"{self.provider_label} request timed out after {int(self.timeout_seconds)}s. Please retry.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderUnavailableError(
                f"Cannot reach {self.provider_label} API at {self.base_url}. Check your internet connection.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            detail = _scrub_secret(_extract_openai_error(exc.response), self.api_key)
            if code in (401, 403):
                raise AIProviderAuthError(
                    f"{self.provider_label} rejected the API key (HTTP {code}): {detail}",
                    provider=self.provider_name,
                ) from exc
            if code == 429:
                raise AIProviderRateLimitError(
                    f"{self.provider_label} rate limit reached (HTTP 429): {detail}",
                    provider=self.provider_name,
                ) from exc
            raise AIProviderUnavailableError(
                f"{self.provider_label} returned HTTP {code} for '{target_model}': {detail}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderUnavailableError(
                f"{self.provider_label} transport error: {_scrub_secret(str(exc), self.api_key)[:200]}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                f"{self.provider_label} returned non-JSON response for '{target_model}'. Please retry.",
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


def _extract_openai_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:240]
        if isinstance(err, str):
            return err[:240]
    except Exception:
        pass
    return (resp.text or "Unknown upstream error")[:240]
