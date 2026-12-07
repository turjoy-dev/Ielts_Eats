"""Sharded 2026 Official IELTS Speaking Dual-Pool Loader & Strict Validator.

Maintains two strictly separated, zero-overlap 3-part Speaking pools:
- Pool A (`full_mock`): `data/mocks/speaking/mock_01.json..mock_50.json`
  50 complete 3-part Speaking Mock Sets reserved for Full 4-Module Mock Exams (`/mock-exam`).
- Pool B (`practice_bank`): `data/practice/speaking/practice_01.json..practice_50.json`
  50 completely separate Band 8.5-9.0 Hard-Mode Stress-Test Speaking sets (0 shared questions
  globally across all 100 Speaking sets).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.infrastructure.content.speaking_bank import SPEAKING_BANK


SPEAKING_MOCKS_DIR = DATA_DIR / "mocks" / "speaking"
SPEAKING_PRACTICE_DIR = DATA_DIR / "practice" / "speaking"

VALID_SPEAKING_POOLS = ("full_mock", "practice_bank")
VALID_DIFFICULTY_TIERS = ("standard", "hard_band9")

FORBIDDEN_RE = re.compile(
    r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder|coming soon|question_\d+)\b|\.\.\.\s*$",
    re.IGNORECASE,
)


def _check_text(value: Any, label: str, *, min_len: int = 8) -> list[str]:
    if not isinstance(value, str) or len(value.strip()) < min_len:
        return [f"{label}: missing or shorter than {min_len} chars"]
    if FORBIDDEN_RE.search(value):
        return [f"{label}: forbidden placeholder text detected"]
    return []


def validate_speaking_mock(mock: dict[str, Any]) -> list[str]:
    """Strictly validate one 2026 3-part IELTS Speaking Set for either pool."""
    errors: list[str] = []
    slug = str(mock.get("slug", "")).strip()
    if not slug:
        errors.append("Speaking mock missing slug")
    ctx = slug or "speaking-mock"

    pool_type = str(mock.get("pool_type", "full_mock")).strip().lower()
    if pool_type not in VALID_SPEAKING_POOLS:
        errors.append(f"{ctx}: invalid pool_type '{pool_type}' (expected {VALID_SPEAKING_POOLS})")
    difficulty_tier = str(mock.get("difficulty_tier", "standard")).strip().lower()
    if difficulty_tier not in VALID_DIFFICULTY_TIERS:
        errors.append(f"{ctx}: invalid difficulty_tier '{difficulty_tier}' (expected {VALID_DIFFICULTY_TIERS})")

    is_hard = difficulty_tier == "hard_band9"

    errors.extend(_check_text(mock.get("title"), f"{ctx}.title", min_len=4))
    errors.extend(_check_text(mock.get("category"), f"{ctx}.category", min_len=3))

    p1 = mock.get("part1_questions_json")
    p2 = mock.get("part2_cue_card_json")
    p3 = mock.get("part3_questions_json")

    if not isinstance(p1, list) or not (4 <= len(p1) <= 5):
        errors.append(f"{ctx}: Part 1 must have 4-5 interview questions (found {len(p1) if isinstance(p1, list) else 0})")
    else:
        for i, q in enumerate(p1, start=1):
            errors.extend(_check_text(q, f"{ctx}.part1[{i}]", min_len=12))

    if not isinstance(p2, dict):
        errors.append(f"{ctx}: part2_cue_card_json must be an object")
    else:
        errors.extend(_check_text(p2.get("prompt"), f"{ctx}.part2.prompt", min_len=15))
        bullets = p2.get("bullets")
        if not isinstance(bullets, list) or len(bullets) != 4:
            errors.append(f"{ctx}.part2: must have exact 4 structured bullets (found {len(bullets) if isinstance(bullets, list) else 0})")
        else:
            for i, b in enumerate(bullets, start=1):
                errors.extend(_check_text(b, f"{ctx}.part2.bullets[{i}]", min_len=8))

        rounding = p2.get("rounding_off_questions")
        min_rounding = 2 if is_hard else 1
        if not isinstance(rounding, list) or not (min_rounding <= len(rounding) <= 2):
            errors.append(
                f"{ctx}.part2: must include {min_rounding}-2 rounding_off_questions (found {len(rounding) if isinstance(rounding, list) else 0})"
            )
        else:
            for i, rq in enumerate(rounding, start=1):
                errors.extend(_check_text(rq, f"{ctx}.part2.rounding_off[{i}]", min_len=10))

        if int(p2.get("prep_seconds", 0)) != 60 or int(p2.get("speak_seconds", 0)) != 120:
            errors.append(f"{ctx}.part2: prep_seconds must be 60 and speak_seconds must be 120")

    min_p3 = 5 if is_hard else 4
    if not isinstance(p3, list) or not (min_p3 <= len(p3) <= 5):
        errors.append(f"{ctx}: Part 3 must have {min_p3}-5 analytical questions (found {len(p3) if isinstance(p3, list) else 0})")
    else:
        for i, q in enumerate(p3, start=1):
            errors.extend(_check_text(q, f"{ctx}.part3[{i}]", min_len=18 if is_hard else 15))

    return errors


def _shard_sort_key(path: Path) -> tuple[int, str]:
    m = re.search(r"(?:mock|practice)_(\d+)\.json$", path.name)
    return (int(m.group(1)) if m else 9999, path.name)


def _load_pool_dir(
    target_dir: Path,
    *,
    glob_pattern: str,
    default_pool: str,
    default_difficulty: str,
    source_prefix: str,
    strict: bool = False,
) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    seen_questions: set[str] = set()

    if target_dir.exists():
        for path in sorted(target_dir.glob(glob_pattern), key=_shard_sort_key):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                if strict:
                    raise ValueError(f"{path.name}: malformed JSON ({exc})") from exc
                continue

            copy_item = dict(raw)
            copy_item.setdefault("pool_type", default_pool)
            copy_item.setdefault("difficulty_tier", default_difficulty)
            if default_difficulty == "hard_band9":
                copy_item.setdefault("difficulty", "Band 8.5-9.0")
            else:
                copy_item.setdefault("difficulty", "Band 7.0-8.5")

            errs = validate_speaking_mock(copy_item)
            if errs:
                if strict:
                    raise ValueError(f"{path.name} failed validation: {'; '.join(errs[:5])}")
                continue

            slug = str(copy_item["slug"]).strip()
            if slug in seen_slugs:
                if strict:
                    raise ValueError(f"{path.name}: duplicate slug '{slug}'")
                continue
            seen_slugs.add(slug)

            p2 = copy_item["part2_cue_card_json"]
            q_list = [
                *copy_item["part1_questions_json"],
                p2["prompt"],
                *(p2.get("rounding_off_questions") or []),
                *copy_item["part3_questions_json"],
            ]
            dup_err = None
            for q in q_list:
                norm = str(q).strip().lower()
                if norm in seen_questions:
                    dup_err = f"{path.name}: duplicate speaking question '{q}'"
                    break
                seen_questions.add(norm)
            if dup_err:
                if strict:
                    raise ValueError(dup_err)
                continue

            copy_item["_source_file"] = f"{source_prefix}/{path.name}"
            loaded.append(copy_item)

    return loaded


def load_speaking_practice(
    practice_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate all Hard-Mode Practice Speaking sets (`data/practice/speaking/practice_01..50.json`)."""
    return _load_pool_dir(
        practice_dir or SPEAKING_PRACTICE_DIR,
        glob_pattern="practice_*.json",
        default_pool="practice_bank",
        default_difficulty="hard_band9",
        source_prefix="local://data/practice/speaking",
        strict=strict,
    )


def load_speaking_mocks(
    mocks_dir: Path | None = None,
    *,
    strict: bool = False,
    pool: str = "full_mock",
    practice_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Load validated Speaking sets for the requested pool (`full_mock` | `practice_bank` | `all`)."""
    norm_pool = str(pool or "full_mock").strip().lower()
    if norm_pool == "practice_bank":
        return load_speaking_practice(practice_dir=practice_dir or mocks_dir, strict=strict)

    full_mocks = _load_pool_dir(
        mocks_dir or SPEAKING_MOCKS_DIR,
        glob_pattern="mock_*.json",
        default_pool="full_mock",
        default_difficulty="standard",
        source_prefix="local://data/mocks/speaking",
        strict=strict,
    )
    if not full_mocks:
        full_mocks = [
            dict(
                item,
                pool_type="full_mock",
                difficulty_tier="standard",
                _source_file="local://speaking_bank.py",
            )
            for item in SPEAKING_BANK
        ]

    if norm_pool == "all":
        practice_sets = load_speaking_practice(practice_dir=practice_dir, strict=strict)
        return [*full_mocks, *practice_sets]
    return full_mocks
