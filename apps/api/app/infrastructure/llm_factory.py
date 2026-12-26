"""Dynamic Runtime Multi-Provider LLM Factory & Secure Local AI Settings Store."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx

from app.application.ports import (
    AIProviderAuthError,
    AIProviderRateLimitError,
    AIProviderUnavailableError,
    LLMGraderPort,
    SpeakingGradeResult,
    WritingGradeResult,
)
from app.config import AI_SETTINGS_PATH, settings
from app.infrastructure.gemini_adapter import GeminiGraderAdapter
from app.infrastructure.ollama_adapter import OllamaGraderAdapter
from app.infrastructure.openai_compat_adapter import OpenAICompatGraderAdapter


SUPPORTED_PROVIDERS = ("gemini", "groq", "openrouter", "ollama")
DEFAULT_FAILOVER_ORDER = list(SUPPORTED_PROVIDERS)


def normalize_failover_order(order: list[str] | tuple[str, ...] | None) -> list[str]:
    """Return a deduplicated, valid list of all 4 supported providers in priority order."""
    seen: list[str] = []
    if order:
        for item in order:
            p = str(item or "").strip().lower()
            if p in SUPPORTED_PROVIDERS and p not in seen:
                seen.append(p)
    for p in SUPPORTED_PROVIDERS:
        if p not in seen:
            seen.append(p)
    return seen

PROVIDER_SPECS: dict[str, dict[str, Any]] = {
    "gemini": {
        "id": "gemini",
        "label": "Google Gemini",
        "tagline": "Free — Best for Bangla + IELTS",
        "default_model": "gemini-2.5-flash",
        "requires_api_key": True,
        "key_url": "https://aistudio.google.com/apikey",
        "key_domain": "aistudio.google.com",
        "presets": [
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash",
        ],
    },
    "groq": {
        "id": "groq",
        "label": "Groq",
        "tagline": "Free — Ultra-Fast",
        "default_model": "llama-3.3-70b-versatile",
        "requires_api_key": True,
        "key_url": "https://console.groq.com/keys",
        "key_domain": "console.groq.com",
        "presets": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "mixtral-8x7b-32768",
        ],
    },
    "openrouter": {
        "id": "openrouter",
        "label": "OpenRouter",
        "tagline": "Free Models",
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "requires_api_key": True,
        "key_url": "https://openrouter.ai/keys",
        "key_domain": "openrouter.ai",
        "presets": [
            "meta-llama/llama-3.3-70b-instruct:free",
            "google/gemma-3-27b-it:free",
            "qwen/qwen3-32b:free",
        ],
    },
    "ollama": {
        "id": "ollama",
        "label": "Local Ollama",
        "tagline": "Offline Desktop Mode",
        "default_model": "gemma4:e4b",
        "requires_api_key": False,
        "key_url": None,
        "key_domain": None,
        "presets": [
            "gemma4:e4b",
            "qwen2.5:7b",
            "llama3.1:8b",
        ],
    },
}


def mask_api_key(key: str | None) -> str | None:
    """Mask an API key for safe API responses (e.g., AIza...8f3Q). Never leaks raw keys."""
    clean = (key or "").strip()
    if not clean:
        return None
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def provider_display_label(provider: str) -> str:
    spec = PROVIDER_SPECS.get(provider)
    return spec["label"] if spec else provider


class AISettingsStore:
    """Persists multi-provider AI config & keys locally in gitignored data/ai_settings.json."""

    def __init__(self, settings_path: Path | None = None):
        self.settings_path = settings_path or AI_SETTINGS_PATH

    def _env_defaults(self) -> dict[str, Any]:
        env_provider = (os.getenv("AI_PROVIDER") or settings.ai_provider or "ollama").strip().lower()
        if env_provider not in SUPPORTED_PROVIDERS:
            env_provider = "ollama"
        return {
            "active_provider": env_provider,
            "ollama_base_url": (os.getenv("OLLAMA_BASE_URL") or settings.ollama_base_url).strip(),
            "auto_failover_enabled": True,
            "failover_order": list(DEFAULT_FAILOVER_ORDER),
            "providers": {
                "gemini": {
                    "model": (os.getenv("GEMINI_MODEL") or settings.gemini_model).strip(),
                    "api_key": (os.getenv("GEMINI_API_KEY") or settings.gemini_api_key).strip(),
                },
                "groq": {
                    "model": (os.getenv("GROQ_MODEL") or settings.groq_model).strip(),
                    "api_key": (os.getenv("GROQ_API_KEY") or settings.groq_api_key).strip(),
                },
                "openrouter": {
                    "model": (os.getenv("OPENROUTER_MODEL") or settings.openrouter_model).strip(),
                    "api_key": (os.getenv("OPENROUTER_API_KEY") or settings.openrouter_api_key).strip(),
                },
                "ollama": {
                    "model": settings.default_ollama_model,
                    "api_key": "",
                },
            },
        }

    def load_raw(self) -> dict[str, Any]:
        """Load persisted settings merged over environment defaults (internal use only)."""
        merged = self._env_defaults()
        if not self.settings_path.exists():
            return merged
        try:
            persisted = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except Exception:
            return merged

        if not isinstance(persisted, dict):
            return merged

        prov = str(persisted.get("active_provider", "")).strip().lower()
        if prov in SUPPORTED_PROVIDERS:
            merged["active_provider"] = prov

        if persisted.get("ollama_base_url"):
            merged["ollama_base_url"] = str(persisted["ollama_base_url"]).strip()

        if isinstance(persisted.get("auto_failover_enabled"), bool):
            merged["auto_failover_enabled"] = persisted["auto_failover_enabled"]

        if isinstance(persisted.get("failover_order"), list):
            merged["failover_order"] = normalize_failover_order(persisted["failover_order"])

        p_map = persisted.get("providers")
        if isinstance(p_map, dict):
            for p_id in SUPPORTED_PROVIDERS:
                entry = p_map.get(p_id)
                if not isinstance(entry, dict):
                    continue
                if entry.get("model"):
                    merged["providers"][p_id]["model"] = str(entry["model"]).strip()
                if entry.get("api_key_cleared"):
                    merged["providers"][p_id]["api_key"] = ""
                    merged["providers"][p_id]["api_key_cleared"] = True
                elif entry.get("api_key"):
                    merged["providers"][p_id]["api_key"] = str(entry["api_key"]).strip()
                    merged["providers"][p_id]["api_key_cleared"] = False
        return merged

    def _save_raw(self, data: dict[str, Any]) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.settings_path.with_name(f".{self.settings_path.name}.{os.getpid()}.tmp")
        try:
            tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp_path, self.settings_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def _providers_with_saved_key(self) -> set[str]:
        try:
            providers = json.loads(self.settings_path.read_text(encoding="utf-8"))["providers"]
            return {p_id for p_id, entry in providers.items() if entry.get("api_key")}
        except Exception:
            return set()

    def get_public_settings(self) -> dict[str, Any]:
        """Return safe settings payload with has_api_key + masked_api_key (never raw keys)."""
        raw = self.load_raw()
        active_provider = raw["active_provider"]
        active_model = raw["providers"][active_provider]["model"]

        providers_public: dict[str, Any] = {}
        for p_id in SUPPORTED_PROVIDERS:
            spec = PROVIDER_SPECS[p_id]
            p_raw = raw["providers"][p_id]
            key = p_raw.get("api_key", "")
            providers_public[p_id] = {
                "id": p_id,
                "label": spec["label"],
                "tagline": spec["tagline"],
                "model": p_raw.get("model") or spec["default_model"],
                "default_model": spec["default_model"],
                "requires_api_key": spec["requires_api_key"],
                "has_api_key": bool(key),
                "masked_api_key": mask_api_key(key),
                "key_url": spec["key_url"],
                "key_domain": spec["key_domain"],
                "presets": spec["presets"],
                **({"base_url": raw["ollama_base_url"]} if p_id == "ollama" else {}),
            }

        return {
            "active_provider": active_provider,
            "active_provider_label": provider_display_label(active_provider),
            "active_model": active_model,
            "ollama_base_url": raw["ollama_base_url"],
            "auto_failover_enabled": bool(raw.get("auto_failover_enabled", True)),
            "failover_order": normalize_failover_order(raw.get("failover_order")),
            "providers": providers_public,
        }

    def update_settings(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        ollama_base_url: str | None = None,
        clear_api_key: bool = False,
        auto_failover_enabled: bool | None = None,
        failover_order: list[str] | None = None,
    ) -> dict[str, Any]:
        raw = self.load_raw()

        if provider is not None and provider.strip():
            prov = provider.strip().lower()
            if prov not in SUPPORTED_PROVIDERS:
                raise ValueError(
                    f"Unsupported AI provider '{provider}'. Choose one of: {', '.join(SUPPORTED_PROVIDERS)}."
                )
            raw["active_provider"] = prov
        else:
            prov = raw["active_provider"]

        if model is not None and model.strip():
            raw["providers"][prov]["model"] = model.strip()

        # Preserve existing saved key when api_key is omitted or blank unless clear_api_key=True
        if clear_api_key:
            raw["providers"][prov]["api_key"] = ""
            raw["providers"][prov]["api_key_cleared"] = True
        elif api_key is not None and api_key.strip():
            raw["providers"][prov]["api_key"] = api_key.strip()
            raw["providers"][prov]["api_key_cleared"] = False

        if ollama_base_url is not None and ollama_base_url.strip():
            raw["ollama_base_url"] = ollama_base_url.strip().rstrip("/")

        if auto_failover_enabled is not None:
            raw["auto_failover_enabled"] = bool(auto_failover_enabled)

        if failover_order is not None:
            invalid = [str(p) for p in failover_order if str(p or "").strip().lower() not in SUPPORTED_PROVIDERS]
            if invalid:
                raise ValueError(
                    f"Unsupported provider(s) in failover_order: {', '.join(invalid)}. "
                    f"Allowed: {', '.join(SUPPORTED_PROVIDERS)}."
                )
            raw["failover_order"] = normalize_failover_order(failover_order)

        # Keys from `.env` stay in `.env`: only keys typed into the app are written to its settings file.
        kept = self._providers_with_saved_key()
        if api_key is not None and api_key.strip():
            kept.add(prov)
        for p_id, entry in raw["providers"].items():
            if p_id not in kept and not entry.get("api_key_cleared"):
                entry.pop("api_key", None)

        self._save_raw(raw)
        return self.get_public_settings()


@dataclass(frozen=True)
class ResolvedLLM:
    provider: str
    provider_label: str
    model: str
    adapter: LLMGraderPort
    has_credentials: bool


class LLMFactory:
    """Resolves the active LLM adapter dynamically per request with zero restart needed."""

    def __init__(
        self,
        store: AISettingsStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.store = store or AISettingsStore()
        self._transport = transport

    def resolve(
        self,
        *,
        provider_override: str | None = None,
        model_override: str | None = None,
        api_key_override: str | None = None,
        ollama_base_url_override: str | None = None,
    ) -> ResolvedLLM:
        raw = self.store.load_raw()
        prov = (provider_override or raw["active_provider"]).strip().lower()
        if prov not in SUPPORTED_PROVIDERS:
            prov = "ollama"

        p_cfg = raw["providers"][prov]
        model = (model_override or p_cfg.get("model") or PROVIDER_SPECS[prov]["default_model"]).strip()
        api_key = (
            api_key_override.strip()
            if api_key_override is not None and api_key_override.strip()
            else p_cfg.get("api_key", "")
        )
        base_url = (ollama_base_url_override or raw["ollama_base_url"]).strip()

        if prov == "gemini":
            adapter: LLMGraderPort = GeminiGraderAdapter(
                api_key=api_key,
                default_model=model,
                transport=self._transport,
            )
            has_creds = bool(api_key)
        elif prov in ("groq", "openrouter"):
            adapter = OpenAICompatGraderAdapter(
                provider=prov,
                api_key=api_key,
                default_model=model,
                transport=self._transport,
            )
            has_creds = bool(api_key)
        else:
            adapter = OllamaGraderAdapter(
                base_url=base_url,
                transport=self._transport,
            )
            has_creds = True

        return ResolvedLLM(
            provider=prov,
            provider_label=provider_display_label(prov),
            model=model,
            adapter=adapter,
            has_credentials=has_creds,
        )


# The longest one grading request may take across all providers, and the pause before a retry.
AI_DEADLINE_SECONDS = 180.0
RETRY_DELAY_SECONDS = 1.5


class FailoverLLMAdapter:
    """Zero-cost Auto-Failover LLM wrapper implementing LLMGraderPort.

    Starts with the active primary provider. When `auto_failover_enabled=True`,
    seamlessly fails over across configured providers in `failover_order` on
    HTTP 429 rate limits, HTTP 503/timeouts, or 401 auth errors when a valid
    fallback exists—recording every transition transparently in `failover_events`.
    """

    def __init__(self, factory: LLMFactory):
        self.factory = factory

    def _build_chain(self, model_override: str | None = None) -> tuple[bool, list[ResolvedLLM], list[str]]:
        raw = self.factory.store.load_raw()
        enabled = bool(raw.get("auto_failover_enabled", True))
        order = normalize_failover_order(raw.get("failover_order"))

        primary = self.factory.resolve(model_override=model_override)
        if not enabled:
            return False, [primary], []

        chain: list[ResolvedLLM] = [primary]
        skipped: list[str] = []
        for prov in order:
            if prov == primary.provider:
                continue
            cand = self.factory.resolve(provider_override=prov)
            if PROVIDER_SPECS[prov]["requires_api_key"] and not cand.has_credentials:
                skipped.append(f"{prov}:skipped(no_api_key)")
                continue
            chain.append(cand)
        return True, chain, skipped

    async def _run_with_failover(
        self,
        *,
        model_override: str | None,
        call_fn,
    ) -> tuple[Any, ResolvedLLM, list[str]]:
        enabled, chain, skipped = self._build_chain(model_override=model_override)
        failures: list[tuple[ResolvedLLM, AIProviderUnavailableError]] = []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + AI_DEADLINE_SECONDS

        async def attempt(cand: ResolvedLLM):
            try:
                return await asyncio.wait_for(call_fn(cand), max(0.001, deadline - loop.time()))
            except asyncio.TimeoutError:
                raise AIProviderUnavailableError(
                    f"{cand.provider_label} did not answer in time.", provider=cand.provider, retryable=False
                ) from None

        for idx, cand in enumerate(chain):
            # If primary is an unconfigured cloud provider and failover has configured backups, skip cleanly
            if idx == 0 and enabled and len(chain) > 1 and PROVIDER_SPECS[cand.provider]["requires_api_key"] and not cand.has_credentials:
                failures.append(
                    (
                        cand,
                        AIProviderAuthError(
                            f"{cand.provider_label} API key is missing.",
                            provider=cand.provider,
                        ),
                    )
                )
                continue
            try:
                try:
                    result = await attempt(cand)
                except AIProviderUnavailableError as exc:
                    # With no other provider to move to, a brief hiccup is worth one more try.
                    if len(chain) > 1 or not exc.retryable or int(exc.status_code) != 503:
                        raise
                    await asyncio.sleep(RETRY_DELAY_SECONDS)
                    result = await attempt(cand)
                events: list[str] = []
                if failures:
                    fail_trace = " -> ".join(
                        f"{f_cand.provider}:{int(getattr(f_err, 'status_code', 503))}"
                        for f_cand, f_err in failures
                    )
                    events.append(f"{fail_trace} -> {cand.provider}:200")
                return result, cand, events
            except AIProviderUnavailableError as exc:
                failures.append((cand, exc))
                if not enabled:
                    exc.failover_events = [f"{cand.provider}:{int(getattr(exc, 'status_code', 503))}"]
                    raise

        # All providers in the chain failed — re-raise honestly without faking AI output
        events = [
            f"{f_cand.provider}:{int(getattr(f_err, 'status_code', 503))}"
            for f_cand, f_err in failures
        ] + skipped
        primary_cand, primary_err = failures[0]
        primary_code = int(getattr(primary_err, "status_code", 503))
        if isinstance(primary_err, AIProviderAuthError) or primary_code == 401:
            raise AIProviderAuthError(
                f"{primary_err} (Failover chain exhausted: {', '.join(events)})" if len(failures) > 1 else str(primary_err),
                provider=primary_cand.provider,
                failover_events=events,
            ) from primary_err
        if isinstance(primary_err, AIProviderRateLimitError) or primary_code == 429:
            raise AIProviderRateLimitError(
                f"{primary_err} (Failover chain exhausted: {', '.join(events)})" if len(failures) > 1 else str(primary_err),
                provider=primary_cand.provider,
                failover_events=events,
            ) from primary_err
        raise AIProviderUnavailableError(
            f"All configured AI providers failed ({', '.join(events)}): {primary_err}",
            status_code=503,
            provider=primary_cand.provider,
            retryable=False,
            failover_events=events,
        ) from primary_err

    async def check_health(self) -> dict:
        resolved = self.factory.resolve()
        status = await resolved.adapter.check_health()
        return {
            **status,
            "provider": resolved.provider,
            "provider_label": resolved.provider_label,
            "active_model": resolved.model,
        }

    async def generate_json_with_meta(
        self,
        *,
        model: str = "",
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        data, used, events = await self._run_with_failover(
            model_override=model or None,
            call_fn=lambda c: c.adapter.generate_json(
                model=c.model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            ),
        )
        return data, {
            "provider_used": used.provider,
            "provider_label": used.provider_label,
            "model_used": used.model,
            "failover_events": events,
        }

    async def generate_json(
        self,
        *,
        model: str = "",
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]:
        data, _meta = await self.generate_json_with_meta(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        return data

    async def test_connection(self, *, model: str = "") -> dict[str, Any]:
        resolved = self.factory.resolve(model_override=model or None)
        return await resolved.adapter.test_connection(model=resolved.model)

    async def test_failover_chain(self) -> dict[str, Any]:
        """Ping every configured provider in priority order and report live status & latency."""
        raw = self.factory.store.load_raw()
        enabled = bool(raw.get("auto_failover_enabled", True))
        active = raw["active_provider"]
        order = normalize_failover_order(raw.get("failover_order"))
        ordered_chain = [active] + [p for p in order if p != active]

        results: list[dict[str, Any]] = []
        ready_count = 0
        for idx, prov in enumerate(ordered_chain):
            cand = self.factory.resolve(provider_override=prov)
            is_primary = idx == 0
            if PROVIDER_SPECS[prov]["requires_api_key"] and not cand.has_credentials:
                results.append(
                    {
                        "provider": prov,
                        "provider_label": cand.provider_label,
                        "model": cand.model,
                        "is_primary": is_primary,
                        "configured": False,
                        "ok": False,
                        "status": "not_configured",
                        "status_code": 0,
                        "latency_ms": 0,
                        "error_detail": "No API key saved (skipped during failover).",
                    }
                )
                continue
            ping = await cand.adapter.test_connection(model=cand.model)
            ok = bool(ping.get("ok"))
            if ok:
                ready_count += 1
            results.append(
                {
                    "provider": prov,
                    "provider_label": cand.provider_label,
                    "model": cand.model,
                    "is_primary": is_primary,
                    "configured": True,
                    "ok": ok,
                    "status": "ready" if ok else "error",
                    "status_code": int(ping.get("status_code", 200 if ok else 503)),
                    "latency_ms": int(ping.get("latency_ms", 0)),
                    "error_detail": ping.get("error_detail"),
                }
            )
        return {
            "auto_failover_enabled": enabled,
            "active_provider": active,
            "failover_order": order,
            "ready_providers": ready_count,
            "total_configured": sum(1 for r in results if r["configured"]),
            "results": results,
        }

    async def grade_writing(
        self,
        *,
        task_type: str,
        prompt_text: str,
        essay_text: str,
        word_count: int,
        min_words: int,
        model: str = "",
    ) -> WritingGradeResult:
        grade, used, events = await self._run_with_failover(
            model_override=model or None,
            call_fn=lambda c: c.adapter.grade_writing(
                task_type=task_type,
                prompt_text=prompt_text,
                essay_text=essay_text,
                word_count=word_count,
                min_words=min_words,
                model=c.model,
            ),
        )
        return replace(
            grade,
            provider_used=grade.provider_used or used.provider,
            model_used=grade.model_used or used.model,
            failover_events=events,
        )

    async def grade_speaking_turn(
        self,
        *,
        part: int,
        question_text: str,
        transcript: str,
        metrics: dict,
        model: str = "",
    ) -> SpeakingGradeResult:
        grade, used, events = await self._run_with_failover(
            model_override=model or None,
            call_fn=lambda c: c.adapter.grade_speaking_turn(
                part=part,
                question_text=question_text,
                transcript=transcript,
                metrics=metrics,
                model=c.model,
            ),
        )
        return replace(
            grade,
            provider_used=grade.provider_used or used.provider,
            model_used=grade.model_used or used.model,
            failover_events=events,
        )


class DynamicLLMGrader:
    """LLMGraderPort facade that resolves the current active provider + auto-failover chain on every call."""

    def __init__(self, factory: LLMFactory):
        self.factory = factory
        self.failover = FailoverLLMAdapter(factory=factory)

    def current_target(self, model_override: str | None = None) -> ResolvedLLM:
        return self.factory.resolve(model_override=model_override)

    async def check_health(self) -> dict:
        return await self.failover.check_health()

    async def generate_json_with_meta(
        self,
        *,
        model: str = "",
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return await self.failover.generate_json_with_meta(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )

    async def generate_json(
        self,
        *,
        model: str = "",
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]:
        return await self.failover.generate_json(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )

    async def _generate_json(self, model: str, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Backward-compatible helper for callers expecting _generate_json."""
        return await self.generate_json(model=model, system_prompt=system_prompt, user_prompt=user_prompt)

    async def test_connection(
        self,
        *,
        model: str = "",
        provider: str | None = None,
        api_key: str | None = None,
        ollama_base_url: str | None = None,
    ) -> dict[str, Any]:
        resolved = self.factory.resolve(
            provider_override=provider,
            model_override=model or None,
            api_key_override=api_key,
            ollama_base_url_override=ollama_base_url,
        )
        return await resolved.adapter.test_connection(model=resolved.model)

    async def test_failover_chain(self) -> dict[str, Any]:
        return await self.failover.test_failover_chain()

    async def grade_writing(
        self,
        *,
        task_type: str,
        prompt_text: str,
        essay_text: str,
        word_count: int,
        min_words: int,
        model: str = "",
    ) -> WritingGradeResult:
        return await self.failover.grade_writing(
            task_type=task_type,
            prompt_text=prompt_text,
            essay_text=essay_text,
            word_count=word_count,
            min_words=min_words,
            model=model,
        )

    async def grade_speaking_turn(
        self,
        *,
        part: int,
        question_text: str,
        transcript: str,
        metrics: dict,
        model: str = "",
    ) -> SpeakingGradeResult:
        return await self.failover.grade_speaking_turn(
            part=part,
            question_text=question_text,
            transcript=transcript,
            metrics=metrics,
            model=model,
        )


_default_store = AISettingsStore()
_default_factory = LLMFactory(store=_default_store)
_default_grader = DynamicLLMGrader(factory=_default_factory)


def get_ai_settings_store() -> AISettingsStore:
    return _default_store


def get_llm_factory() -> LLMFactory:
    return _default_factory


def get_dynamic_grader() -> DynamicLLMGrader:
    return _default_grader
