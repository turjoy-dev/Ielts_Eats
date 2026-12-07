"""Strict substring-verified line-by-line examiner annotation utilities (zero invented quotes)."""

from __future__ import annotations

import re
from typing import Any


VALID_ISSUE_TYPES = {"grammar", "lexical", "coherence", "task"}

_CATEGORY_MAP = {
    "grammar": "grammar",
    "grammatical": "grammar",
    "syntax": "grammar",
    "punctuation": "grammar",
    "vocabulary": "lexical",
    "lexical": "lexical",
    "word choice": "lexical",
    "register": "lexical",
    "coherence": "coherence",
    "cohesion": "coherence",
    "fluency": "coherence",
    "filler": "coherence",
    "task": "task",
    "task achievement": "task",
    "task response": "task",
}


def normalize_issue_type(raw_type: str | None) -> str:
    low = (raw_type or "").strip().lower()
    if low in VALID_ISSUE_TYPES:
        return low
    for key, mapped in _CATEGORY_MAP.items():
        if key in low:
            return mapped
    return "grammar"


_OUTER_QUOTES = "\"'`\u2018\u2019\u201c\u201d"


def _build_flexible_pattern(clean: str) -> str:
    """Build a word-boundary-aware regex matching straight/smart quotes, dashes, and whitespace verbatim."""
    parts: list[str] = []
    i = 0
    n = len(clean)
    while i < n:
        ch = clean[i]
        if ch.isspace():
            parts.append(r"\s+")
            while i < n and clean[i].isspace():
                i += 1
            continue
        if ch in ("'", "\u2018", "\u2019"):
            parts.append(r"['\u2018\u2019]")
        elif ch in ('"', "\u201c", "\u201d"):
            parts.append(r'["\u201c\u201d]')
        elif ch in ("-", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015"):
            parts.append(r"[-\u2010-\u2015]")
        else:
            parts.append(re.escape(ch))
        i += 1

    body = "".join(parts)
    prefix = r"\b" if clean[0].isalnum() else ""
    suffix = r"\b" if clean[-1].isalnum() else ""
    return f"{prefix}{body}{suffix}"


def find_exact_excerpt_span(
    source_text: str,
    candidate: str,
    *,
    start_from: int = 0,
) -> tuple[int, int, str] | None:
    """Return (start, end, exact_verbatim_substring) in source_text, or None if not present."""
    if not source_text or not candidate:
        return None
    clean = candidate.strip().strip(_OUTER_QUOTES).strip()
    if len(clean) < 2 or not any(ch.isalnum() for ch in clean):
        return None

    search_start = max(0, int(start_from))
    prefix = r"\b" if clean[0].isalnum() else ""
    suffix = r"\b" if clean[-1].isalnum() else ""
    exact_pattern = f"{prefix}{re.escape(clean)}{suffix}"

    # 1. Exact case-sensitive match at word boundaries
    m = re.search(exact_pattern, source_text[search_start:])
    if m:
        s = search_start + m.start()
        e = search_start + m.end()
        return s, e, source_text[s:e]

    # 2. Case-insensitive match at word boundaries
    m = re.search(exact_pattern, source_text[search_start:], flags=re.IGNORECASE)
    if m:
        s = search_start + m.start()
        e = search_start + m.end()
        return s, e, source_text[s:e]

    # 3. Typography-tolerant match (smart quotes/apostrophes/dashes/whitespace) returning verbatim slice
    flex_pattern = _build_flexible_pattern(clean)
    m = re.search(flex_pattern, source_text[search_start:], flags=re.IGNORECASE)
    if m:
        s = search_start + m.start()
        e = search_start + m.end()
        return s, e, source_text[s:e]

    return None


def find_exact_excerpt(source_text: str, candidate: str) -> str | None:
    """Return the exact verbatim substring from source_text matching candidate, or None if not present."""
    span = find_exact_excerpt_span(source_text, candidate)
    return span[2] if span is not None else None


def verify_line_annotations(
    source_text: str,
    raw_items: list[dict[str, Any]],
    *,
    max_items: int = 8,
) -> list[dict[str, str]]:
    """Filter & normalize annotations so EVERY original_excerpt exists verbatim in source_text."""
    if not source_text or not raw_items:
        return []
    verified: list[dict[str, str]] = []
    seen_excerpts: set[str] = set()

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        candidate = str(item.get("original_excerpt") or item.get("original") or "").strip()
        span = find_exact_excerpt_span(source_text, candidate)
        if not span:
            continue
        _, _, exact = span
        norm_key = exact.lower()
        if norm_key in seen_excerpts:
            continue
        seen_excerpts.add(norm_key)

        issue_type = normalize_issue_type(str(item.get("issue_type") or item.get("category") or "grammar"))
        explanation = str(item.get("explanation") or item.get("issue") or "Improves precision and IELTS band clarity.").strip()
        suggested_fix = str(item.get("suggested_fix") or item.get("suggestion") or exact).strip()
        band9_alt = str(item.get("band9_alternative") or suggested_fix).strip()

        verified.append(
            {
                "original_excerpt": exact,
                "issue_type": issue_type,
                "explanation": explanation,
                "suggested_fix": suggested_fix,
                "band9_alternative": band9_alt,
            }
        )
        if len(verified) >= max_items:
            break

    return verified
