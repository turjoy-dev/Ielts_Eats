"""Strict quality gate for hand-crafted Academic Reading Hard Practice shards.

Usage:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_reading_practice_shard.py 6 7

Checks (all must pass, exit 0):
  * Metadata: pool_type=practice_bank, difficulty_tier=hard_band9, slug/mock_number consistent
  * validate_reading_mock (3 passages, 2,400-2,850 words total, 740-1,050 per passage,
    exact 40 Qs, verbatim FILL_BLANK keys, explicit word limits, Paragraph A-G citations)
  * check_reading_paraphrase_authenticity (zero 8+ consecutive verbatim word copies in TFNG/YNNG)
  * Full question type coverage per test: TFNG, YNNG, MATCHING_HEADINGS, MCQ, FILL_BLANK
  * Option-key alignment for MCQ, MATCHING_HEADINGS, TFNG, YNNG
  * Zero duplicate prompts or passage titles across ALL Reading mocks + practice shards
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

from _mock_gen_common import check_reading_paraphrase_authenticity, collect_existing_reading_prompts  # noqa: E402
from app.infrastructure.content.reading_loader import (  # noqa: E402
    READING_MOCKS_DIR,
    READING_PRACTICE_DIR,
    mock_word_count,
    passage_word_count,
    validate_reading_mock,
)

REQUIRED_TYPES = {"TFNG", "YNNG", "MATCHING_HEADINGS", "MCQ", "FILL_BLANK"}
MCQ_LETTER_RE = re.compile(r"^\s*([A-F])\s*[.)]")
ROMAN_RE = re.compile(r"^\s*([ivx]+)\s*[.)]", re.IGNORECASE)


def _collect_other_titles(exclude_path: Path) -> set[str]:
    titles: set[str] = set()
    resolved_excl = exclude_path.resolve()
    for folder in (READING_MOCKS_DIR, READING_PRACTICE_DIR):
        if not folder.exists():
            continue
        for pat in ("mock_*.json", "practice_*.json"):
            for fp in folder.glob(pat):
                if fp.resolve() == resolved_excl:
                    continue
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    t = str(raw.get("title", "")).strip().lower()
                    if t:
                        titles.add(t)
                    for p in raw.get("passages_json", []):
                        pt = str(p.get("title", "")).strip().lower()
                        if pt:
                            titles.add(pt)
                except Exception:
                    continue
    return titles


def check_shard(num: int) -> tuple[list[str], str]:
    path = READING_PRACTICE_DIR / f"practice_{num:02d}.json"
    if not path.exists():
        return [f"{path.name}: file missing"], ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{path.name}: invalid JSON ({exc})"], ""

    errs: list[str] = []
    ctx = path.name
    if data.get("pool_type") != "practice_bank":
        errs.append(f"{ctx}: pool_type must be 'practice_bank'")
    if data.get("difficulty_tier") != "hard_band9":
        errs.append(f"{ctx}: difficulty_tier must be 'hard_band9'")
    if data.get("exam_track") != "Academic":
        errs.append(f"{ctx}: exam_track must be 'Academic'")
    if data.get("duration_minutes") != 60:
        errs.append(f"{ctx}: duration_minutes must be 60")
    if data.get("mock_number") != num:
        errs.append(f"{ctx}: mock_number must be {num}")
    if data.get("slug") != f"academic-hard-practice-{num:02d}":
        errs.append(f"{ctx}: slug must be 'academic-hard-practice-{num:02d}'")

    errs.extend(validate_reading_mock(data))

    passages = data.get("passages_json") or []
    types_seen: set[str] = set()
    p_wcs: list[int] = []
    for idx, p in enumerate(passages, start=1):
        p_wcs.append(passage_word_count(p))
        errs.extend(check_reading_paraphrase_authenticity(p, ctx=f"{ctx} P{idx}"))
        for q in p.get("questions", []):
            qtype = str(q.get("type", "")).upper()
            types_seen.add(qtype)
            opts = q.get("options") or []
            key = str((q.get("accepted_answers") or [""])[0]).strip()
            if qtype == "MCQ":
                letters = {m.group(1).upper() for o in opts if (m := MCQ_LETTER_RE.match(str(o)))}
                if key.upper() not in letters:
                    errs.append(f"{ctx} Q{q.get('number')}: MCQ key '{key}' not in option letters {sorted(letters)}")
            elif qtype == "MATCHING_HEADINGS":
                romans = {m.group(1).lower() for o in opts if (m := ROMAN_RE.match(str(o)))}
                if key.lower() not in romans:
                    errs.append(f"{ctx} Q{q.get('number')}: MATCHING_HEADINGS key '{key}' not in roman options {sorted(romans)}")
            elif qtype == "TFNG":
                if key.upper() not in {"TRUE", "FALSE", "NOT GIVEN"}:
                    errs.append(f"{ctx} Q{q.get('number')}: TFNG key '{key}' must be TRUE/FALSE/NOT GIVEN")
            elif qtype == "YNNG":
                if key.upper() not in {"YES", "NO", "NOT GIVEN"}:
                    errs.append(f"{ctx} Q{q.get('number')}: YNNG key '{key}' must be YES/NO/NOT GIVEN")

    missing = REQUIRED_TYPES - types_seen
    if missing:
        errs.append(f"{ctx}: missing required question types {sorted(missing)}")

    other_prompts = collect_existing_reading_prompts(
        READING_MOCKS_DIR, extra_dirs=(READING_PRACTICE_DIR,), exclude_file=path
    )
    other_titles = _collect_other_titles(path)
    if str(data.get("title", "")).strip().lower() in other_titles:
        errs.append(f"{ctx}: test title duplicates another Reading test")
    for p in passages:
        if str(p.get("title", "")).strip().lower() in other_titles:
            errs.append(f"{ctx} {p.get('id')}: passage title duplicates another Reading test")
        for q in p.get("questions", []):
            pr = str(q.get("prompt", "")).strip().lower()
            if pr in other_prompts:
                errs.append(f"{ctx} Q{q.get('number')}: prompt duplicates another Reading test")

    summary = f"total={mock_word_count(data)}w ({'/'.join(str(w) for w in p_wcs)})"
    return errs, summary


def main(argv: list[str]) -> int:
    nums = [int(a) for a in argv] or list(range(1, 51))
    total_err = 0
    for n in nums:
        errs, summary = check_shard(n)
        if errs:
            total_err += len(errs)
            print(f"[FAIL] practice_{n:02d}.json ({len(errs)} errors) {summary}")
            for e in errs:
                print(f"   - {e}")
        else:
            print(f"[PASS] practice_{n:02d}.json ({summary})")
    return 1 if total_err else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
