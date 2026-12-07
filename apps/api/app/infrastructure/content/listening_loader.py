"""Sharded 2026 CD-IELTS Listening Loader & Strict Validator.

Supports two strictly separated, zero-overlap pools:
- Pool A (`full_mock`): `data/mocks/listening/mock_01..50.json`
- Pool B (`practice_bank`): `data/practice/listening/practice_01..50.json`
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.domain.grading import grade_objective_question, normalize_answer
from app.infrastructure.content.listening_bank import LISTENING_BANK


LISTENING_MOCKS_DIR = DATA_DIR / "mocks" / "listening"
LISTENING_PRACTICE_DIR = DATA_DIR / "practice" / "listening"

VALID_POOL_TYPES = {"full_mock", "practice_bank"}
VALID_DIFFICULTY_TIERS = {"standard", "hard_band9"}
VALID_QUESTION_TYPES = {"FILL_BLANK", "MCQ", "MATCHING", "MAP_LABEL", "SHORT_ANSWER"}
EXPECTED_MIN_SPEAKERS = {1: 2, 2: 1, 3: 2, 4: 1}
FORBIDDEN_PATTERNS = (
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
    re.compile(r"\bquestion_\d+\b", re.IGNORECASE),
    re.compile(r"\.\.\.\s*$"),
)
WORD_LIMIT_RE = re.compile(
    r"(ONE WORD|TWO WORDS|THREE WORDS|NO MORE THAN|A NUMBER|ONE NUMBER|ONE LETTER|LETTERS|DIGITS)",
    re.IGNORECASE,
)


def _has_forbidden_text(text: str) -> str | None:
    if not isinstance(text, str) or not text.strip():
        return "empty or non-string text"
    for pat in FORBIDDEN_PATTERNS:
        if pat.search(text):
            return f"forbidden placeholder pattern '{pat.pattern}'"
    return None


def _answer_in_transcript(accepted: list[str], transcript: str) -> bool:
    """Verify at least one accepted answer is grounded in the Part transcript (grading.py-aware)."""
    raw_low = transcript.lower()
    raw_no_comma = raw_low.replace(",", "")
    norm_tr = normalize_answer(transcript)
    norm_tr_compact = norm_tr.replace(" ", "")

    for ans in accepted:
        a_str = str(ans).strip()
        if not a_str:
            continue
        a_low = a_str.lower()
        if a_low in raw_low or a_low.replace(",", "") in raw_no_comma:
            return True
        a_norm = normalize_answer(a_str)
        if a_norm and (a_norm in norm_tr or a_norm.replace(" ", "") in norm_tr_compact):
            return True
    return False


def validate_listening_part(section: dict[str, Any], *, expected_part: int | None = None, slug: str = "mock") -> list[str]:
    """Validate a single 2026 CD-IELTS Listening Part (10 questions, speakers, transcript evidence)."""
    errors: list[str] = []
    part = section.get("part")
    if expected_part is not None and part != expected_part:
        errors.append(f"{slug}: expected part={expected_part}, got {part}")
    elif part not in (1, 2, 3, 4):
        errors.append(f"{slug}: invalid part number {part}")

    for field in ("title", "context"):
        bad = _has_forbidden_text(str(section.get(field, "")))
        if bad:
            errors.append(f"{slug} Part {part} {field}: {bad}")

    turns = section.get("script_turns")
    if not isinstance(turns, list) or len(turns) < 4:
        errors.append(f"{slug} Part {part}: must have at least 4 script_turns")
        turns = []

    speakers = {str(t.get("speaker", "")).strip() for t in turns if isinstance(t, dict) and str(t.get("speaker", "")).strip()}
    min_spk = EXPECTED_MIN_SPEAKERS.get(int(part) if isinstance(part, int) else 1, 1)
    if len(speakers) < min_spk:
        errors.append(f"{slug} Part {part}: expected >= {min_spk} distinct speakers, found {len(speakers)}")

    script_blob = " ".join(str(t.get("text", "")) for t in turns if isinstance(t, dict))
    bad_script = _has_forbidden_text(script_blob)
    if bad_script:
        errors.append(f"{slug} Part {part} transcript: {bad_script}")

    questions = section.get("questions")
    if not isinstance(questions, list) or len(questions) != 10:
        errors.append(f"{slug} Part {part}: expected exactly 10 questions, found {len(questions) if isinstance(questions, list) else 0}")
        questions = []

    expected_start = (int(part) - 1) * 10 + 1 if isinstance(part, int) and 1 <= part <= 4 else 1
    seen_prompts: set[str] = set()
    q_nums: list[int] = []

    for q in questions:
        if not isinstance(q, dict):
            errors.append(f"{slug} Part {part}: question is not an object")
            continue
        num = q.get("number")
        q_nums.append(num)
        qtype = str(q.get("type", "")).strip().upper()
        prompt = str(q.get("prompt", "")).strip()
        expl = str(q.get("explanation", "")).strip()
        options = q.get("options") if isinstance(q.get("options"), list) else []
        accepted = q.get("accepted_answers") if isinstance(q.get("accepted_answers"), list) else []

        if qtype not in VALID_QUESTION_TYPES:
            errors.append(f"{slug} Q{num}: unsupported question type '{qtype}'")

        bad_p = _has_forbidden_text(prompt)
        if bad_p:
            errors.append(f"{slug} Q{num} prompt: {bad_p}")
        elif prompt.lower() in seen_prompts:
            errors.append(f"{slug} Q{num}: duplicate prompt inside Part {part}")
        else:
            seen_prompts.add(prompt.lower())

        bad_e = _has_forbidden_text(expl)
        if bad_e:
            errors.append(f"{slug} Q{num} explanation: {bad_e}")

        if not accepted or any(not str(a).strip() for a in accepted):
            errors.append(f"{slug} Q{num}: accepted_answers cannot be empty")
            continue

        if not grade_objective_question(str(accepted[0]).lower(), [str(a) for a in accepted], qtype):
            errors.append(f"{slug} Q{num}: grade_objective_question failed for primary answer '{accepted[0]}'")

        if qtype in {"MCQ", "MATCHING", "MAP_LABEL"}:
            if len(options) < 3:
                errors.append(f"{slug} Q{num} ({qtype}): must provide at least 3 options")
        if qtype == "FILL_BLANK":
            if not WORD_LIMIT_RE.search(prompt):
                errors.append(f"{slug} Q{num}: FILL_BLANK missing explicit IELTS word/number limit")
            if not _answer_in_transcript([str(a) for a in accepted], script_blob):
                errors.append(f"{slug} Q{num}: FILL_BLANK accepted_answers {accepted} not grounded in Part {part} transcript")

    expected_nums = list(range(expected_start, expected_start + 10))
    if isinstance(part, int) and 1 <= part <= 4 and q_nums != expected_nums:
        errors.append(f"{slug} Part {part}: question numbers must be {expected_nums[0]}..{expected_nums[-1]}, got {q_nums}")

    return errors


def validate_listening_mock(mock_data: dict[str, Any]) -> list[str]:
    """Validate a complete 40-question 2026 CD-IELTS Listening Mock Test."""
    errors: list[str] = []
    slug = str(mock_data.get("slug", "")).strip()
    title = str(mock_data.get("title", "")).strip()
    if not slug:
        errors.append("Listening mock missing slug")
    bad_t = _has_forbidden_text(title)
    if bad_t:
        errors.append(f"{slug or 'mock'} title: {bad_t}")

    pool_type = mock_data.get("pool_type")
    if pool_type is not None and str(pool_type).strip() not in VALID_POOL_TYPES:
        errors.append(f"{slug or 'mock'}: invalid pool_type '{pool_type}' (expected one of {sorted(VALID_POOL_TYPES)})")

    diff_tier = mock_data.get("difficulty_tier")
    if diff_tier is not None and str(diff_tier).strip() not in VALID_DIFFICULTY_TIERS:
        errors.append(
            f"{slug or 'mock'}: invalid difficulty_tier '{diff_tier}' (expected one of {sorted(VALID_DIFFICULTY_TIERS)})"
        )

    sections = mock_data.get("sections_json")
    if not isinstance(sections, list) or len(sections) != 4:
        errors.append(f"{slug or 'mock'}: expected exactly 4 parts (Part 1-4), got {len(sections) if isinstance(sections, list) else 0}")
        return errors

    for idx, sec in enumerate(sections, start=1):
        errors.extend(validate_listening_part(sec, expected_part=idx, slug=slug or f"mock-{idx}"))

    # Check zero duplicate prompts across all 40 questions in the mock
    all_prompts = [
        str(q.get("prompt", "")).strip().lower()
        for sec in sections
        for q in (sec.get("questions") or [])
        if isinstance(q, dict)
    ]
    if len(all_prompts) != len(set(all_prompts)):
        errors.append(f"{slug}: duplicate question prompts detected across Parts 1-4")

    return errors


def _shard_sort_key(path: Path) -> tuple[int, str]:
    m = re.search(r"(?:mock|practice)_(\d+)\.json$", path.name)
    return (int(m.group(1)) if m else 9999, path.name)


# Backward-compatible alias
_mock_sort_key = _shard_sort_key


def _load_listening_pool(
    target_dir: Path,
    *,
    glob_pattern: str,
    default_pool_type: str,
    default_difficulty_tier: str,
    source_prefix: str,
    strict: bool = False,
) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    if target_dir.exists():
        for path in sorted(target_dir.glob(glob_pattern), key=_shard_sort_key):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                if strict:
                    raise ValueError(f"{path.name}: malformed JSON ({exc})") from exc
                continue

            errs = validate_listening_mock(raw)
            if errs:
                if strict:
                    raise ValueError(f"{path.name} failed validation: {'; '.join(errs[:5])}")
                continue

            slug = str(raw["slug"]).strip()
            if slug in seen_slugs:
                if strict:
                    raise ValueError(f"{path.name}: duplicate slug '{slug}'")
                continue
            seen_slugs.add(slug)

            raw_pool = str(raw.get("pool_type") or default_pool_type).strip()
            pool_type = raw_pool if raw_pool in VALID_POOL_TYPES else default_pool_type
            raw_diff = str(raw.get("difficulty_tier") or default_difficulty_tier).strip()
            difficulty_tier = raw_diff if raw_diff in VALID_DIFFICULTY_TIERS else default_difficulty_tier

            item = {
                "slug": slug,
                "title": str(raw["title"]).strip(),
                "duration_minutes": int(raw.get("duration_minutes", 30)),
                "pool_type": pool_type,
                "difficulty_tier": difficulty_tier,
                "sections_json": raw["sections_json"],
                "_source_file": f"{source_prefix}/{path.name}",
            }
            loaded.append(item)

    return loaded


def load_listening_mocks(
    mocks_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate all Pool A (`full_mock`) Listening mocks (`data/mocks/listening/mock_01..50.json`).

    Falls back to static LISTENING_BANK only if no validated shard files exist yet.
    """
    target_dir = mocks_dir or LISTENING_MOCKS_DIR
    loaded = _load_listening_pool(
        target_dir,
        glob_pattern="mock_*.json",
        default_pool_type="full_mock",
        default_difficulty_tier="standard",
        source_prefix="local://data/mocks/listening",
        strict=strict,
    )
    if loaded:
        return loaded

    # Safe fallback to static built-in Mock 01 if shard directory has not been initialized
    return [
        {
            "slug": item["slug"],
            "title": item["title"],
            "duration_minutes": int(item.get("duration_minutes", 30)),
            "pool_type": "full_mock",
            "difficulty_tier": "standard",
            "sections_json": item["sections_json"],
            "_source_file": "local://listening_bank.py",
        }
        for item in LISTENING_BANK
    ]


def load_listening_practice(
    practice_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate all Pool B (`practice_bank`) Hard-Mode Listening tests (`data/practice/listening/practice_01..50.json`)."""
    target_dir = practice_dir or LISTENING_PRACTICE_DIR
    return _load_listening_pool(
        target_dir,
        glob_pattern="practice_*.json",
        default_pool_type="practice_bank",
        default_difficulty_tier="hard_band9",
        source_prefix="local://data/practice/listening",
        strict=strict,
    )


def load_all_listening_tests(
    *,
    mocks_dir: Path | None = None,
    practice_dir: Path | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Return all validated Listening tests across Pool A (`full_mock`) and Pool B (`practice_bank`)."""
    return [
        *load_listening_mocks(mocks_dir=mocks_dir, strict=strict),
        *load_listening_practice(practice_dir=practice_dir, strict=strict),
    ]
