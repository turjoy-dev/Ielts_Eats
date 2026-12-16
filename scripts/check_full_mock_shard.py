"""Strict quality gate for hand-crafted Pool A Full Mock Listening & Reading shards.

Usage:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_full_mock_shard.py listening 9 10 11 12 13
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_full_mock_shard.py reading 9 10 11 12 13
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import (  # noqa: E402
    check_listening_authenticity,
    check_reading_paraphrase_authenticity,
    collect_existing_listening_prompts,
    collect_existing_reading_prompts,
)
from app.infrastructure.content.listening_loader import (  # noqa: E402
    LISTENING_MOCKS_DIR,
    LISTENING_PRACTICE_DIR,
    validate_listening_mock,
)
from app.infrastructure.content.reading_loader import (  # noqa: E402
    READING_MOCKS_DIR,
    READING_PRACTICE_DIR,
    mock_word_count,
    passage_word_count,
    validate_reading_mock,
)

L_MIN_WORDS = {1: 450, 2: 500, 3: 600, 4: 650}
L_REQUIRED_TYPES = {"FILL_BLANK", "MCQ", "MATCHING", "MAP_LABEL"}
R_REQUIRED_TYPES = {"TFNG", "YNNG", "MATCHING_HEADINGS", "MCQ", "FILL_BLANK"}
LETTER_RE = re.compile(r"^\s*([A-H])\s*[.)]")
ROMAN_RE = re.compile(r"^\s*([ivx]+)\s*[.)]", re.IGNORECASE)


def check_listening_full_mock(num: int) -> tuple[list[str], str]:
    path = LISTENING_MOCKS_DIR / f"mock_{num:02d}.json"
    if not path.exists():
        return [f"{path.name}: file missing"], ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{path.name}: invalid JSON ({exc})"], ""

    errs: list[str] = []
    ctx = path.name
    if data.get("pool_type") not in (None, "full_mock"):
        errs.append(f"{ctx}: pool_type must be 'full_mock'")
    if data.get("mock_number") != num:
        errs.append(f"{ctx}: mock_number must be {num}")
    if data.get("slug") != f"listening-full-mock-{num:02d}":
        errs.append(f"{ctx}: slug must be 'listening-full-mock-{num:02d}'")

    errs.extend(validate_listening_mock(data))
    sections = data.get("sections_json") or []
    types_seen: set[str] = set()
    wcs: list[int] = []
    for idx, sec in enumerate(sections, start=1):
        errs.extend(check_listening_authenticity(sec, part_num=idx, ctx=f"{ctx} P{idx}", difficulty_tier="standard"))
        w = sum(len(str(t.get("text", "")).split()) for t in sec.get("script_turns", []))
        wcs.append(w)
        if num >= 9 and w < L_MIN_WORDS[idx]:
            errs.append(f"{ctx} P{idx}: transcript only {w} words (minimum {L_MIN_WORDS[idx]})")
        for q in sec.get("questions", []):
            qt = str(q.get("type", "")).upper()
            types_seen.add(qt)
            if qt in {"MCQ", "MATCHING", "MAP_LABEL"}:
                letters = {m.group(1).upper() for o in q.get("options", []) if (m := LETTER_RE.match(str(o)))}
                key = str((q.get("accepted_answers") or [""])[0]).strip().upper()
                if key not in letters:
                    errs.append(f"{ctx} Q{q.get('number')}: key '{key}' not in options {sorted(letters)}")
    missing = L_REQUIRED_TYPES - types_seen
    if missing:
        errs.append(f"{ctx}: missing required question types {sorted(missing)}")

    others = collect_existing_listening_prompts(
        LISTENING_MOCKS_DIR, extra_dirs=(LISTENING_PRACTICE_DIR,), exclude_file=path
    )
    for sec in sections:
        for q in sec.get("questions", []):
            if str(q.get("prompt", "")).strip().lower() in others:
                errs.append(f"{ctx} Q{q.get('number')}: prompt duplicates another Listening test")

    return errs, f"words={'/'.join(str(x) for x in wcs)}"


def _other_reading_titles(exclude_path: Path) -> set[str]:
    titles: set[str] = set()
    excl = exclude_path.resolve()
    for folder in (READING_MOCKS_DIR, READING_PRACTICE_DIR):
        if not folder.exists():
            continue
        for pat in ("mock_*.json", "practice_*.json"):
            for fp in folder.glob(pat):
                if fp.resolve() == excl:
                    continue
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    if raw.get("title"):
                        titles.add(str(raw["title"]).strip().lower())
                    for p in raw.get("passages_json", []):
                        if p.get("title"):
                            titles.add(str(p["title"]).strip().lower())
                except Exception:
                    continue
    return titles


def check_reading_full_mock(num: int) -> tuple[list[str], str]:
    path = READING_MOCKS_DIR / f"mock_{num:02d}.json"
    if not path.exists():
        return [f"{path.name}: file missing"], ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{path.name}: invalid JSON ({exc})"], ""

    errs: list[str] = []
    ctx = path.name
    if data.get("pool_type") not in (None, "full_mock"):
        errs.append(f"{ctx}: pool_type must be 'full_mock'")
    if data.get("exam_track") != "Academic":
        errs.append(f"{ctx}: exam_track must be 'Academic'")
    if data.get("duration_minutes") != 60:
        errs.append(f"{ctx}: duration_minutes must be 60")
    if data.get("mock_number") != num:
        errs.append(f"{ctx}: mock_number must be {num}")
    if data.get("slug") != f"academic-full-mock-{num:02d}":
        errs.append(f"{ctx}: slug must be 'academic-full-mock-{num:02d}'")

    errs.extend(validate_reading_mock(data))
    passages = data.get("passages_json") or []
    types_seen: set[str] = set()
    wcs: list[int] = []
    for idx, p in enumerate(passages, start=1):
        wcs.append(passage_word_count(p))
        errs.extend(check_reading_paraphrase_authenticity(p, ctx=f"{ctx} P{idx}"))
        for q in p.get("questions", []):
            qt = str(q.get("type", "")).upper()
            types_seen.add(qt)
            opts = q.get("options") or []
            key = str((q.get("accepted_answers") or [""])[0]).strip()
            if qt == "MCQ":
                letters = {m.group(1).upper() for o in opts if (m := LETTER_RE.match(str(o)))}
                if key.upper() not in letters:
                    errs.append(f"{ctx} Q{q.get('number')}: MCQ key '{key}' not in {sorted(letters)}")
            elif qt == "MATCHING_HEADINGS":
                romans = {m.group(1).lower() for o in opts if (m := ROMAN_RE.match(str(o)))}
                if key.lower() not in romans:
                    errs.append(f"{ctx} Q{q.get('number')}: heading key '{key}' not in {sorted(romans)}")
            elif qt == "TFNG" and key.upper() not in {"TRUE", "FALSE", "NOT GIVEN"}:
                errs.append(f"{ctx} Q{q.get('number')}: invalid TFNG key '{key}'")
            elif qt == "YNNG" and key.upper() not in {"YES", "NO", "NOT GIVEN"}:
                errs.append(f"{ctx} Q{q.get('number')}: invalid YNNG key '{key}'")
    missing = R_REQUIRED_TYPES - types_seen
    if missing:
        errs.append(f"{ctx}: missing required question types {sorted(missing)}")

    others = collect_existing_reading_prompts(
        READING_MOCKS_DIR, extra_dirs=(READING_PRACTICE_DIR,), exclude_file=path
    )
    other_titles = _other_reading_titles(path)
    if str(data.get("title", "")).strip().lower() in other_titles:
        errs.append(f"{ctx}: title duplicates another Reading test")
    for p in passages:
        if str(p.get("title", "")).strip().lower() in other_titles:
            errs.append(f"{ctx} {p.get('id')}: passage title duplicates another Reading test")
        for q in p.get("questions", []):
            if str(q.get("prompt", "")).strip().lower() in others:
                errs.append(f"{ctx} Q{q.get('number')}: prompt duplicates another Reading test")

    return errs, f"total={mock_word_count(data)}w ({'/'.join(str(x) for x in wcs)})"


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("listening", "reading"):
        print("Usage: check_full_mock_shard.py <listening|reading> <num1> [num2 ...]")
        return 1
    mode = argv[0]
    nums = [int(a) for a in argv[1:]]
    fn = check_listening_full_mock if mode == "listening" else check_reading_full_mock
    total_err = 0
    for n in nums:
        errs, summary = fn(n)
        if errs:
            total_err += len(errs)
            print(f"[FAIL] {mode} mock_{n:02d}.json ({len(errs)} errors) {summary}")
            for e in errs:
                print(f"   - {e}")
        else:
            print(f"[PASS] {mode} mock_{n:02d}.json ({summary})")
    return 1 if total_err else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
