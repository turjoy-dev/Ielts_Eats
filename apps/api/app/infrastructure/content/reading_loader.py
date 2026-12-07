"""Sharded 2026 CD-IELTS Academic Reading Mock Loader & Strict Validator (data/mocks/reading/mock_01..50.json)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.domain.grading import grade_objective_question, normalize_answer
from app.infrastructure.content.reading_bank import READING_BANK


READING_MOCKS_DIR = DATA_DIR / "mocks" / "reading"

VALID_READING_TYPES = {"TFNG", "YNNG", "MCQ", "MATCHING_HEADINGS", "FILL_BLANK", "SHORT_ANSWER"}
FORBIDDEN_PATTERNS = (
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
    re.compile(r"\bcoming soon\b", re.IGNORECASE),
    re.compile(r"\bquestion_\d+\b", re.IGNORECASE),
    re.compile(r"\.\.\.\s*$"),
)
WORD_LIMIT_RE = re.compile(
    r"(ONE WORD|TWO WORDS|THREE WORDS|NO MORE THAN|A NUMBER|ONE NUMBER|NUMBER OR WORD|WORD OR NUMBER|ONE LETTER|LETTERS|DIGITS)",
    re.IGNORECASE,
)
PARA_REF_RE = re.compile(r"\bParagraph\s+[A-G]\b", re.IGNORECASE)


def _has_forbidden_text(text: str) -> str | None:
    if not isinstance(text, str) or not text.strip():
        return "empty or non-string text"
    for pat in FORBIDDEN_PATTERNS:
        if pat.search(text):
            return f"forbidden placeholder pattern '{pat.pattern}'"
    return None


def _answer_in_passage(accepted: list[str], passage_text: str) -> bool:
    """Verify at least one accepted FILL_BLANK answer appears verbatim in its passage text."""
    raw_low = passage_text.lower()
    raw_no_comma = raw_low.replace(",", "")
    norm_text = normalize_answer(passage_text)

    for ans in accepted:
        a_str = str(ans).strip()
        if not a_str:
            continue
        a_low = a_str.lower()
        if a_low in raw_low or a_low.replace(",", "") in raw_no_comma:
            return True
        a_norm = normalize_answer(a_str)
        if a_norm and a_norm in norm_text:
            return True
    return False


def passage_word_count(passage: dict[str, Any]) -> int:
    paras = passage.get("paragraphs") or []
    return sum(len(str(p.get("text", "")).split()) for p in paras if isinstance(p, dict))


def mock_word_count(mock_data: dict[str, Any]) -> int:
    passages = mock_data.get("passages_json") or []
    return sum(passage_word_count(p) for p in passages if isinstance(p, dict))


def validate_reading_passage(
    passage: dict[str, Any],
    *,
    expected_start: int | None = None,
    expected_count: int | None = None,
    min_words: int = 320,
    max_words: int = 1100,
    slug: str = "reading-mock",
) -> list[str]:
    """Validate one Academic Reading passage (paragraphs A-F/G, word count, verbatim FILL_BLANK, citations)."""
    errors: list[str] = []
    pid = str(passage.get("id", "")).strip() or "p?"
    bad_title = _has_forbidden_text(str(passage.get("title", "")))
    if bad_title:
        errors.append(f"{slug} {pid} title: {bad_title}")

    paras = passage.get("paragraphs")
    if not isinstance(paras, list) or len(paras) < 6:
        errors.append(f"{slug} {pid}: expected >= 6 labeled paragraphs (A-F), got {len(paras) if isinstance(paras, list) else 0}")
        paras = []

    labels = [str(p.get("label", "")).strip().upper() for p in paras if isinstance(p, dict)]
    expected_labels = [chr(ord("A") + i) for i in range(len(labels))]
    if labels != expected_labels or not labels:
        errors.append(f"{slug} {pid}: paragraph labels must be contiguous A..{expected_labels[-1] if expected_labels else 'F'}, got {labels}")

    full_text = " ".join(str(p.get("text", "")) for p in paras if isinstance(p, dict))
    wc = len(full_text.split())
    if wc < min_words:
        errors.append(f"{slug} {pid}: passage too short ({wc} words < {min_words} min)")
    if wc > max_words:
        errors.append(f"{slug} {pid}: passage too long ({wc} words > {max_words} max)")
    bad_body = _has_forbidden_text(full_text)
    if bad_body:
        errors.append(f"{slug} {pid} text: {bad_body}")

    questions = passage.get("questions")
    if not isinstance(questions, list) or not questions:
        errors.append(f"{slug} {pid}: missing questions list")
        return errors

    if expected_count is not None and len(questions) != expected_count:
        errors.append(f"{slug} {pid}: expected {expected_count} questions, found {len(questions)}")

    seen_prompts: set[str] = set()
    q_nums: list[int] = []

    for q in questions:
        if not isinstance(q, dict):
            errors.append(f"{slug} {pid}: question is not an object")
            continue
        num = q.get("number")
        q_nums.append(num)
        qtype = str(q.get("type", "")).strip().upper()
        prompt = str(q.get("prompt", "")).strip()
        expl = str(q.get("explanation", "")).strip()
        options = q.get("options") if isinstance(q.get("options"), list) else []
        accepted = q.get("accepted_answers") if isinstance(q.get("accepted_answers"), list) else []

        if qtype not in VALID_READING_TYPES:
            errors.append(f"{slug} Q{num}: invalid question type '{qtype}'")

        bad_p = _has_forbidden_text(prompt)
        if bad_p or len(prompt) < 12:
            errors.append(f"{slug} Q{num} prompt: {bad_p or 'too short'}")
        elif prompt.lower() in seen_prompts:
            errors.append(f"{slug} Q{num}: duplicate prompt inside {pid}")
        else:
            seen_prompts.add(prompt.lower())

        bad_e = _has_forbidden_text(expl)
        if bad_e or not PARA_REF_RE.search(expl):
            errors.append(f"{slug} Q{num} explanation: missing valid Paragraph citation (e.g. 'Paragraph C')")

        if not accepted or any(not str(a).strip() for a in accepted):
            errors.append(f"{slug} Q{num}: accepted_answers cannot be empty")
            continue

        if not grade_objective_question(str(accepted[0]).lower(), [str(a) for a in accepted], qtype):
            errors.append(f"{slug} Q{num}: grade_objective_question failed on primary answer '{accepted[0]}'")

        if qtype in {"TFNG", "YNNG", "MCQ", "MATCHING_HEADINGS"} and len(options) < 3:
            errors.append(f"{slug} Q{num} ({qtype}): must provide >= 3 options")

        if qtype == "FILL_BLANK":
            if not WORD_LIMIT_RE.search(prompt):
                errors.append(f"{slug} Q{num}: FILL_BLANK missing explicit IELTS word/number limit")
            if not _answer_in_passage([str(a) for a in accepted], full_text):
                errors.append(f"{slug} Q{num}: FILL_BLANK answer {accepted} not found verbatim in passage {pid}")

    if expected_start is not None and expected_count is not None:
        exp_seq = list(range(expected_start, expected_start + expected_count))
        if q_nums != exp_seq:
            errors.append(f"{slug} {pid}: question numbers must be {exp_seq[0]}..{exp_seq[-1]}, got {q_nums}")

    return errors


def validate_reading_mock(
    mock_data: dict[str, Any],
    *,
    enforce_2026_word_range: bool | None = None,
) -> list[str]:
    """Validate a complete 40-question 2026 CD-IELTS Academic Reading Mock Test."""
    errors: list[str] = []
    slug = str(mock_data.get("slug", "")).strip()
    title = str(mock_data.get("title", "")).strip()
    if not slug:
        errors.append("Reading mock missing slug")
    bad_t = _has_forbidden_text(title)
    if bad_t:
        errors.append(f"{slug or 'mock'} title: {bad_t}")

    passages = mock_data.get("passages_json")
    if not isinstance(passages, list) or len(passages) != 3:
        errors.append(f"{slug or 'mock'}: expected exactly 3 passages, got {len(passages) if isinstance(passages, list) else 0}")
        return errors

    # Enforce official 2,150-2,750 total words on all new mocks (Mock 02..50), while preserving baseline Mock 01 compatibility
    strict_wc = (slug != "academic-full-mock-01") if enforce_2026_word_range is None else enforce_2026_word_range
    per_passage_min = 680 if strict_wc else 320

    q_counts = [len(p.get("questions", [])) for p in passages if isinstance(p, dict)]
    if tuple(q_counts) not in {(13, 13, 14), (13, 14, 13)}:
        errors.append(f"{slug}: passage question split must be (13, 13, 14) or (13, 14, 13), got {tuple(q_counts)}")

    cursor = 1
    for p, cnt in zip(passages, q_counts):
        errors.extend(
            validate_reading_passage(
                p,
                expected_start=cursor,
                expected_count=cnt,
                min_words=per_passage_min,
                slug=slug or "reading-mock",
            )
        )
        cursor += cnt

    total_wc = mock_word_count(mock_data)
    if strict_wc and not (2150 <= total_wc <= 2750):
        errors.append(f"{slug}: total word count {total_wc} outside official 2026 CD-IELTS range (2150-2750)")

    all_nums = [
        q.get("number")
        for p in passages
        if isinstance(p, dict)
        for q in (p.get("questions") or [])
        if isinstance(q, dict)
    ]
    if all_nums != list(range(1, 41)):
        errors.append(f"{slug}: expected exact Q1..Q40, got {len(all_nums)} items")

    all_prompts = [
        str(q.get("prompt", "")).strip().lower()
        for p in passages
        if isinstance(p, dict)
        for q in (p.get("questions") or [])
        if isinstance(q, dict)
    ]
    if len(all_prompts) != len(set(all_prompts)):
        errors.append(f"{slug}: duplicate question prompts detected across Passages 1-3")

    return errors


def _mock_sort_key(path: Path) -> tuple[int, str]:
    m = re.search(r"mock_(\d+)\.json$", path.name)
    return (int(m.group(1)) if m else 9999, path.name)


def load_reading_mocks(
    mocks_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate all sharded Academic Reading mocks (`data/mocks/reading/mock_01..50.json`)."""
    target_dir = mocks_dir or READING_MOCKS_DIR
    loaded: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    if target_dir.exists():
        for path in sorted(target_dir.glob("mock_*.json"), key=_mock_sort_key):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                if strict:
                    raise ValueError(f"{path.name}: malformed JSON ({exc})") from exc
                continue

            errs = validate_reading_mock(raw)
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

            loaded.append(
                {
                    "slug": slug,
                    "title": str(raw["title"]).strip(),
                    "exam_track": str(raw.get("exam_track", "Academic")).strip(),
                    "duration_minutes": int(raw.get("duration_minutes", 60)),
                    "passages_json": raw["passages_json"],
                    "_source_file": f"local://data/mocks/reading/{path.name}",
                }
            )

    if loaded:
        return loaded

    return [
        {
            "slug": item["slug"],
            "title": item["title"],
            "exam_track": item.get("exam_track", "Academic"),
            "duration_minutes": int(item.get("duration_minutes", 60)),
            "passages_json": item["passages_json"],
            "_source_file": "local://reading_bank.py",
        }
        for item in READING_BANK
    ]
