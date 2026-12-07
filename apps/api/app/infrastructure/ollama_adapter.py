"""Concrete Ollama local LLM adapter with strict JSON validation and retry."""

from __future__ import annotations

import json
import time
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
from app.config import settings
from app.infrastructure.llm_prompts import (
    PING_SYSTEM_PROMPT,
    PING_USER_PROMPT,
    build_speaking_prompts,
    build_writing_prompts,
    extract_json_block,
    parse_speaking_grade,
    parse_writing_grade,
)


# Backward-compatible alias for callers importing _extract_json_block directly
_extract_json_block = extract_json_block


class OllamaGraderAdapter:
    provider_name = "ollama"
    provider_label = "Local Ollama"

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"timeout": timeout or self.timeout_seconds}
        if "127.0.0.1" in self.base_url or "localhost" in self.base_url:
            kwargs["trust_env"] = False
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["verify"] = True
        return httpx.AsyncClient(**kwargs)

    async def check_health(self) -> dict:
        try:
            async with self._client(timeout=4.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                payload = resp.json()
                models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
                return {
                    "online": True,
                    "base_url": self.base_url,
                    "models": models,
                    "error": None,
                }
        except Exception as exc:
            return {
                "online": False,
                "base_url": self.base_url,
                "models": [],
                "error": f"Ollama not reachable at {self.base_url}: {exc}",
            }

    async def _generate_json(self, model: str, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        model_lc = (model or "").lower()
        if any(tag in model_lc for tag in ("gemma4", "qwen3", "deepseek-r1", "qwq")):
            payload["think"] = False
        try:
            async with self._client() as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError("Unexpected non-object payload from Ollama.")
                msg = data.get("message")
                content = (msg.get("content") if isinstance(msg, dict) else None) or ""
                return extract_json_block(str(content))
        except httpx.TimeoutException as exc:
            raise AIProviderUnavailableError(
                f"Local Ollama timed out at {self.base_url} for model '{model}'.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderUnavailableError(
                f"Cannot connect to local Ollama at {self.base_url}. Start Ollama or switch to a free cloud provider in Settings.",
                status_code=503,
                provider=self.provider_name,
                retryable=False,
            ) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            detail = (exc.response.text or "Unknown Ollama error")[:240]
            if code in (401, 403):
                raise AIProviderAuthError(
                    f"Ollama rejected credentials (HTTP {code}) for model '{model}': {detail}",
                    provider=self.provider_name,
                ) from exc
            if code == 429:
                raise AIProviderRateLimitError(
                    f"Ollama rate limit reached (HTTP 429) for model '{model}': {detail}",
                    provider=self.provider_name,
                ) from exc
            raise AIProviderUnavailableError(
                f"Ollama returned HTTP {code} for model '{model}': {detail}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderUnavailableError(
                f"Local Ollama transport error at {self.base_url}: {str(exc)[:200]}",
                status_code=503,
                provider=self.provider_name,
            ) from exc
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                f"Local model '{model}' returned malformed JSON. Try submitting again or switching models.",
                status_code=503,
                provider=self.provider_name,
            ) from exc

    async def generate_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]:
        return await self._generate_json(model, system_prompt, user_prompt)

    async def test_connection(self, *, model: str) -> dict[str, Any]:
        target_model = (model or settings.default_ollama_model).strip()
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
                    "error_detail": f"Unexpected ping response from Ollama: {res}",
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
                raw = await self._generate_json(model, system_prompt, user_prompt)
                return parse_writing_grade(
                    raw,
                    word_count=word_count,
                    min_words=min_words,
                    model=model,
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
        raise AIProviderUnavailableError(str(last_err), status_code=503, provider=self.provider_name)

    async def grade_speaking_turn(
        self,
        *,
        part: int,
        question_text: str,
        transcript: str,
        metrics: dict,
        model: str,
    ) -> SpeakingGradeResult:
        system_prompt, user_prompt, pron_note = build_speaking_prompts(
            part=part,
            question_text=question_text,
            transcript=transcript,
            metrics=metrics,
        )
        last_err: Exception | None = None
        for _ in range(2):
            try:
                raw = await self._generate_json(model, system_prompt, user_prompt)
                return parse_speaking_grade(
                    raw,
                    pron_note=pron_note,
                    model=model,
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
        raise AIProviderUnavailableError(str(last_err), status_code=503, provider=self.provider_name)
