"""Strict quality gate for a single hand-crafted Listening Hard Practice shard.

Usage:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_listening_practice_shard.py 6 7

Checks (all must pass, exit 0):
  * validate_listening_mock (schema, 4 parts x 10 Qs, numbering, transcript-grounded FILL_BLANK keys)
  * check_listening_authenticity at hard_band9 (self-correction cues P1-3, signposts P4)
  * MCQ / MATCHING / MAP_LABEL: primary key is a letter that exists in options
  * Per-test type coverage: FILL_BLANK, MCQ, MATCHING and MAP_LABEL all present
  * Minimum transcript length per Part (hard-mode density)
  * Zero duplicate prompts against every other Listening mock + practice shard (cross-pool)
  * Metadata: pool_type=practice_bank, difficulty_tier=hard_band9, slug/mock_number consistent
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

from _mock_gen_common import check_listening_authenticity, collect_existing_listening_prompts  # noqa: E402
from app.infrastructure.content.listening_loader import (  # noqa: E402
    LISTENING_MOCKS_DIR,
    LISTENING_PRACTICE_DIR,
    validate_listening_mock,
)

# Exam-realistic density for hand-crafted shards from #06 onward (legacy #01-#05 are reported as warnings only).
MIN_WORDS = {1: 450, 2: 500, 3: 600, 4: 650}
STRICT_LENGTH_FROM = 6
REQUIRED_TYPES = {"FILL_BLANK", "MCQ", "MATCHING", "MAP_LABEL"}
LETTER_RE = re.compile(r"^\s*([A-H])\s*[.)]")


def check_shard(num: int) -> list[str]:
    path = LISTENING_PRACTICE_DIR / f"practice_{num:02d}.json"
    if not path.exists():
        return [f"{path.name}: file missing"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{path.name}: invalid JSON ({exc})"]

    errs: list[str] = []
    ctx = path.name
    if data.get("pool_type") != "practice_bank":
        errs.append(f"{ctx}: pool_type must be 'practice_bank'")
    if data.get("difficulty_tier") != "hard_band9":
        errs.append(f"{ctx}: difficulty_tier must be 'hard_band9'")
    if data.get("mock_number") != num:
        errs.append(f"{ctx}: mock_number must be {num}")
    if data.get("slug") != f"listening-hard-practice-{num:02d}":
        errs.append(f"{ctx}: slug must be 'listening-hard-practice-{num:02d}'")

    errs.extend(validate_listening_mock(data))
    sections = data.get("sections_json") or []
    types_seen: set[str] = set()
    for idx, sec in enumerate(sections, start=1):
        errs.extend(check_listening_authenticity(sec, part_num=idx, ctx=f"{ctx} P{idx}", difficulty_tier="hard_band9"))
        words = sum(len(str(t.get("text", "")).split()) for t in sec.get("script_turns", []))
        if words < MIN_WORDS[idx] and num < STRICT_LENGTH_FROM:
            print(f"   [warn] {ctx} P{idx}: legacy transcript {words} words (< {MIN_WORDS[idx]})")
        elif words < MIN_WORDS[idx]:
            errs.append(f"{ctx} P{idx}: transcript only {words} words (hard-mode minimum {MIN_WORDS[idx]})")
        for q in sec.get("questions", []):
            qtype = str(q.get("type", "")).upper()
            types_seen.add(qtype)
            if qtype in {"MCQ", "MATCHING", "MAP_LABEL"}:
                letters = {m.group(1) for o in q.get("options", []) if (m := LETTER_RE.match(str(o)))}
                key = str((q.get("accepted_answers") or [""])[0]).strip().upper()
                if key not in letters:
                    errs.append(f"{ctx} Q{q.get('number')}: primary key '{key}' not among option letters {sorted(letters)}")
    missing = REQUIRED_TYPES - types_seen
    if missing:
        errs.append(f"{ctx}: missing question types {sorted(missing)}")

    others = collect_existing_listening_prompts(
        LISTENING_MOCKS_DIR, extra_dirs=(LISTENING_PRACTICE_DIR,), exclude_file=path
    )
    for sec in sections:
        for q in sec.get("questions", []):
            p = str(q.get("prompt", "")).strip().lower()
            if p in others:
                errs.append(f"{ctx} Q{q.get('number')}: prompt duplicates another Listening shard")
    return errs


def main(argv: list[str]) -> int:
    nums = [int(a) for a in argv] or list(range(1, 51))
    total_err = 0
    for n in nums:
        errs = check_shard(n)
        if errs:
            total_err += len(errs)
            print(f"[FAIL] practice_{n:02d}.json ({len(errs)} errors)")
            for e in errs:
                print(f"   - {e}")
        else:
            print(f"[PASS] practice_{n:02d}.json")
    return 1 if total_err else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
