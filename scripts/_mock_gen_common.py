"""Shared Cambridge-grade authenticity checks, HTTP 429 exponential backoff,
per-mock checkpoint persistence, and cross-mock deduplication for the 50-mock generators.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, TypeVar

from app.application.ports import AIProviderUnavailableError

T = TypeVar("T")

_RETRY_AFTER_RE = re.compile(r"retry[-_\s]*after[:=\s]+(\d+(?:\.\d+)?)", re.IGNORECASE)
_DISTRACTOR_CUE_RE = re.compile(
    r"\b(actually|sorry|wait|originally|used to|changed|instead|rather than|no,|not\s+\w+\s+but|"
    r"revised|cancelled|canceled|moved from|switched|thought it was|mistake|correction|however)\b",
    re.IGNORECASE,
)
_CONTRACTION_RE = re.compile(
    r"\b(i'm|we're|you're|that's|it's|don't|doesn't|didn't|won't|can't|couldn't|isn't|aren't|"
    r"we'll|i'll|you'll|there's|let's|we've|i've|haven't)\b",
    re.IGNORECASE,
)
_SIGNPOST_RE = re.compile(
    r"\b(first|firstly|secondly|turning now|moving on|however|nevertheless|consequently|"
    r"furthermore|in contrast|to summarise|to summarize|finally|in conclusion|notably)\b",
    re.IGNORECASE,
)


def _parse_retry_after_value(raw: str) -> float | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        val = float(text)
        if math.isfinite(val) and val >= 0:
            return max(1.0, val)
        return None
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        if math.isfinite(delta):
            return max(1.0, delta)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def parse_retry_after_seconds(exc: Exception) -> float | None:
    """Extract Retry-After seconds (numeric or RFC-7231 HTTP-date) from an exception or response headers."""
    resp = getattr(exc, "response", None)
    if resp is not None and hasattr(resp, "headers"):
        ra = resp.headers.get("Retry-After") or resp.headers.get("retry-after")
        if ra:
            parsed = _parse_retry_after_value(str(ra))
            if parsed is not None:
                return parsed
    m = _RETRY_AFTER_RE.search(str(exc))
    if m:
        parsed = _parse_retry_after_value(m.group(1))
        if parsed is not None:
            return parsed
    return None


async def call_with_rate_limit_backoff(
    fn: Callable[[], Awaitable[T]],
    *,
    max_rate_retries: int = 5,
    base_delay: float = 2.0,
    max_delay: float = 60.0,
    label: str = "LLM call",
) -> T:
    """Execute an async LLM call with Retry-After-aware exponential backoff on HTTP 429 / 503."""
    safe_cap = max(1.0, float(max_delay))
    for attempt in range(max_rate_retries + 1):
        try:
            return await fn()
        except AIProviderUnavailableError as exc:
            status = getattr(exc, "status_code", 503)
            # Never retry 401/403 authentication errors
            if status not in (429, 503, 502, 504) or attempt >= max_rate_retries:
                raise
            retry_after = parse_retry_after_seconds(exc)
            raw_wait = retry_after if retry_after is not None else base_delay * (2**attempt)
            wait_s = min(safe_cap, raw_wait) + random.uniform(0.15, 0.75)
            print(f"  [BACKOFF] {label} hit HTTP {status}; sleeping {wait_s:.1f}s (retry {attempt + 1}/{max_rate_retries})...", flush=True)
            await asyncio.sleep(wait_s)
    raise RuntimeError(f"{label} exhausted rate-limit retries.")


# ---------------- PER-MOCK CHECKPOINT HELPERS ----------------


def checkpoint_path(output_dir: Path, mock_number: int) -> Path:
    return output_dir / f".checkpoint_mock_{mock_number:02d}.json"


def load_checkpoint(output_dir: Path, mock_number: int) -> dict[str, Any]:
    cp = checkpoint_path(output_dir, mock_number)
    if not cp.exists():
        return {}
    try:
        data = json.loads(cp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_checkpoint(output_dir: Path, mock_number: int, state: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    cp = checkpoint_path(output_dir, mock_number)
    tmp = cp.with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(cp)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def clear_checkpoint(output_dir: Path, mock_number: int) -> None:
    cp = checkpoint_path(output_dir, mock_number)
    if cp.exists():
        try:
            cp.unlink()
        except OSError:
            pass


# ---------------- CROSS-MOCK DEDUPLICATION ----------------


def collect_existing_listening_prompts(
    mocks_dir: Path,
    *,
    exclude_mock: int | None = None,
    extra_dirs: tuple[Path, ...] = (),
    exclude_file: Path | None = None,
) -> set[str]:
    """Collect every existing Listening question prompt across both Full Mock & Practice pools."""
    prompts: set[str] = set()
    scan_dirs: list[Path] = [mocks_dir, *extra_dirs]
    resolved_excl = exclude_file.resolve() if exclude_file else None
    for folder in scan_dirs:
        if not folder or not folder.exists():
            continue
        for pattern in ("mock_*.json", "practice_*.json"):
            for path in folder.glob(pattern):
                if resolved_excl is not None and path.resolve() == resolved_excl:
                    continue
                if exclude_mock is not None and folder == mocks_dir and resolved_excl is None:
                    m = re.search(r"(?:mock|practice)_(\d+)\.json$", path.name)
                    if m and int(m.group(1)) == exclude_mock:
                        continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    for sec in raw.get("sections_json", []):
                        for q in sec.get("questions", []):
                            p = str(q.get("prompt", "")).strip().lower()
                            if p:
                                prompts.add(p)
                except Exception:
                    continue
    return prompts


def collect_existing_reading_prompts(
    mocks_dir: Path,
    *,
    exclude_mock: int | None = None,
    extra_dirs: tuple[Path, ...] = (),
    exclude_file: Path | None = None,
) -> set[str]:
    """Collect every existing Reading question prompt across both Full Mock & Practice pools."""
    prompts: set[str] = set()
    scan_dirs: list[Path] = [mocks_dir, *extra_dirs]
    resolved_excl = exclude_file.resolve() if exclude_file else None
    for folder in scan_dirs:
        if not folder or not folder.exists():
            continue
        for pattern in ("mock_*.json", "practice_*.json"):
            for path in folder.glob(pattern):
                if resolved_excl is not None and path.resolve() == resolved_excl:
                    continue
                if exclude_mock is not None and folder == mocks_dir and resolved_excl is None:
                    m = re.search(r"(?:mock|practice)_(\d+)\.json$", path.name)
                    if m and int(m.group(1)) == exclude_mock:
                        continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    for passage in raw.get("passages_json", []):
                        for q in passage.get("questions", []):
                            p = str(q.get("prompt", "")).strip().lower()
                            if p:
                                prompts.add(p)
                except Exception:
                    continue
    return prompts


def collect_existing_writing_fingerprints(
    mocks_dir: Path,
    *,
    exclude_mock: int | None = None,
    extra_dirs: tuple[Path, ...] = (),
    exclude_file: Path | None = None,
) -> tuple[set[str], set[str]]:
    """Collect existing Writing Task 1 & Task 2 titles and prompts across both Full Mock & Practice pools."""
    titles: set[str] = set()
    prompts: set[str] = set()
    scan_dirs: list[Path] = [mocks_dir, *extra_dirs]
    resolved_excl = exclude_file.resolve() if exclude_file else None
    for folder in scan_dirs:
        if not folder or not folder.exists():
            continue
        for pattern in ("mock_*.json", "practice_*.json"):
            for path in folder.glob(pattern):
                if resolved_excl is not None and path.resolve() == resolved_excl:
                    continue
                if exclude_mock is not None and folder == mocks_dir and resolved_excl is None:
                    m = re.search(r"(?:mock|practice)_(\d+)\.json$", path.name)
                    if m and int(m.group(1)) == exclude_mock:
                        continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    for key in ("task1", "task2"):
                        item = raw.get(key) or {}
                        t = str(item.get("title", "")).strip().lower()
                        p = str(item.get("prompt_text", "")).strip().lower()
                        if t:
                            titles.add(t)
                        if p:
                            prompts.add(p)
                except Exception:
                    continue
    return titles, prompts


# ---------------- CAMBRIDGE-GRADE AUTHENTICITY CHECKS ----------------


def check_reading_paraphrase_authenticity(passage: dict[str, Any], *, ctx: str = "passage") -> list[str]:
    """Reject TFNG/YNNG statements that copy 8+ consecutive verbatim words from the passage."""
    errors: list[str] = []
    full_text = " ".join(str(p.get("text", "")) for p in passage.get("paragraphs", []))
    norm_passage = re.sub(r"[^a-z0-9\s]", " ", full_text.lower())
    norm_passage = re.sub(r"\s+", " ", norm_passage).strip()
    padded_passage = f" {norm_passage} "

    for q in passage.get("questions", []):
        qtype = str(q.get("type", "")).upper()
        if qtype not in ("TFNG", "YNNG"):
            continue
        q_norm = re.sub(r"[^a-z0-9\s]", " ", str(q.get("prompt", "")).lower())
        tokens = [t for t in q_norm.split() if t]
        if len(tokens) >= 8:
            for i in range(len(tokens) - 7):
                ngram = " ".join(tokens[i : i + 8])
                if f" {ngram} " in padded_passage:
                    errors.append(
                        f"{ctx} Q{q.get('number')}: {qtype} copies 8+ verbatim words from passage ('{ngram}') — paraphrase instead"
                    )
                    break
    return errors


def check_listening_authenticity(
    part_obj: dict[str, Any],
    *,
    part_num: int,
    ctx: str = "part",
    difficulty_tier: str = "standard",
) -> list[str]:
    """Verify distractor/self-correction cues & signposting in Listening scripts."""
    errors: list[str] = []
    transcript = " ".join(str(t.get("text", "")) for t in part_obj.get("script_turns", []))
    is_hard = str(difficulty_tier).strip().lower() == "hard_band9"
    if part_num in (1, 2, 3):
        cues = _DISTRACTOR_CUE_RE.findall(transcript)
        min_cues = 2 if is_hard else 1
        if len(cues) < min_cues:
            errors.append(
                f"{ctx}: Part {part_num} script has {len(cues)} distractor/self-correction cues (need >= {min_cues} for {difficulty_tier})"
            )
    if part_num == 4:
        signposts = _SIGNPOST_RE.findall(transcript)
        min_signposts = 3 if is_hard else 1
        if len(signposts) < min_signposts:
            errors.append(
                f"{ctx}: Part 4 academic lecture has {len(signposts)} discourse signposts (need >= {min_signposts} for {difficulty_tier})"
            )
    return errors


def check_writing_numeric_authenticity(chart: dict[str, Any], *, ctx: str = "task1") -> list[str]:
    """Ensure Task 1 numeric charts contain genuine trends/variance worth summarizing (no flat constants)."""
    errors: list[str] = []
    if not isinstance(chart, dict):
        return errors
    ctype = str(chart.get("type", "")).lower()
    if ctype in ("line_graph", "bar_chart"):
        for s in chart.get("series", []):
            vals = s.get("values") or []
            if len(vals) >= 3 and len(set(vals)) == 1:
                errors.append(f"{ctx}: series '{s.get('name')}' has flat identical values ({vals}) — include realistic trend/variance")
    return errors
