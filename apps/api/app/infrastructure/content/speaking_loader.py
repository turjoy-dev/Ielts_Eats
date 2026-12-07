"""Sharded 2026 Official IELTS Speaking Mock Loader & Strict Validator.

Loads and validates all 50 complete 3-part Speaking Mock Sets (`data/mocks/speaking/mock_01.json..mock_50.json`):
- Part 1 (4-5 min): 4-5 natural interview questions across 2 familiar topic frames
- Part 2 (3-4 min): 1 Cue Card with topic prompt, exact 4 bullets, 60s prep + 120s speak,
  and 1-2 brief rounding-off questions
- Part 3 (4-5 min): 4-5 deeper analytical discussion questions thematically linked to Part 2
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.infrastructure.content.speaking_bank import SPEAKING_BANK


SPEAKING_MOCKS_DIR = DATA_DIR / "mocks" / "speaking"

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
    """Strictly validate one 2026 3-part IELTS Speaking Mock Set."""
    errors: list[str] = []
    slug = str(mock.get("slug", "")).strip()
    if not slug:
        errors.append("Speaking mock missing slug")
    ctx = slug or "speaking-mock"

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
        if not isinstance(rounding, list) or not (1 <= len(rounding) <= 2):
            errors.append(
                f"{ctx}.part2: must include 1-2 rounding_off_questions (found {len(rounding) if isinstance(rounding, list) else 0})"
            )
        else:
            for i, rq in enumerate(rounding, start=1):
                errors.extend(_check_text(rq, f"{ctx}.part2.rounding_off[{i}]", min_len=10))

        if int(p2.get("prep_seconds", 0)) != 60 or int(p2.get("speak_seconds", 0)) != 120:
            errors.append(f"{ctx}.part2: prep_seconds must be 60 and speak_seconds must be 120")

    if not isinstance(p3, list) or not (4 <= len(p3) <= 5):
        errors.append(f"{ctx}: Part 3 must have 4-5 analytical questions (found {len(p3) if isinstance(p3, list) else 0})")
    else:
        for i, q in enumerate(p3, start=1):
            errors.extend(_check_text(q, f"{ctx}.part3[{i}]", min_len=15))

    return errors


def _mock_sort_key(path: Path) -> tuple[int, str]:
    m = re.search(r"mock_(\d+)\.json$", path.name)
    return (int(m.group(1)) if m else 9999, path.name)


def load_speaking_mocks(
    mocks_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load all validated Speaking mock shards (`data/mocks/speaking/mock_01..50.json`), falling back to SPEAKING_BANK if empty."""
    target_dir = mocks_dir or SPEAKING_MOCKS_DIR
    loaded: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    seen_questions: set[str] = set()

    if target_dir.exists():
        for path in sorted(target_dir.glob("mock_*.json"), key=_mock_sort_key):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                if strict:
                    raise ValueError(f"{path.name}: malformed JSON ({exc})") from exc
                continue

            errs = validate_speaking_mock(raw)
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

            p2 = raw["part2_cue_card_json"]
            q_list = [
                *raw["part1_questions_json"],
                p2["prompt"],
                *(p2.get("rounding_off_questions") or []),
                *raw["part3_questions_json"],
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

            copy_item = dict(raw)
            copy_item["_source_file"] = f"local://data/mocks/speaking/{path.name}"
            loaded.append(copy_item)

    if loaded:
        return loaded

    # Fallback to baseline static bank if no shards exist yet
    return [dict(item, _source_file="local://speaking_bank.py") for item in SPEAKING_BANK]
