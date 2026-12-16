"""Strict quality gate for hand-crafted Academic Writing Hard Practice shards.

Usage:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_writing_practice_shard.py 11 12 13

Checks (all must pass, exit 0):
  * Metadata: pool_type=practice_bank, difficulty_tier=hard_band9, slug/mock_number consistent
  * validate_writing_mock (Task 1 & Task 2 schema, all 6 visual types at hard_band9 rigor, no <img>)
  * check_writing_numeric_authenticity (genuine trends/variance, no flat constants)
  * Zero duplicate slugs, titles, or prompt_texts across ALL Writing mocks + practice shards
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import check_writing_numeric_authenticity, collect_existing_writing_fingerprints  # noqa: E402
from app.infrastructure.content.writing_loader import (  # noqa: E402
    WRITING_MOCKS_DIR,
    WRITING_PRACTICE_DIR,
    validate_writing_mock,
)


def _collect_other_slugs(exclude_path: Path) -> set[str]:
    slugs: set[str] = set()
    resolved_excl = exclude_path.resolve()
    for folder in (WRITING_MOCKS_DIR, WRITING_PRACTICE_DIR):
        if not folder.exists():
            continue
        for pat in ("mock_*.json", "practice_*.json"):
            for fp in folder.glob(pat):
                if fp.resolve() == resolved_excl:
                    continue
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    for s in (
                        raw.get("slug"),
                        (raw.get("task1") or {}).get("slug"),
                        (raw.get("task2") or {}).get("slug"),
                    ):
                        if s:
                            slugs.add(str(s).strip().lower())
                except Exception:
                    continue
    return slugs


def check_shard(num: int) -> tuple[list[str], str]:
    path = WRITING_PRACTICE_DIR / f"practice_{num:02d}.json"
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
    if data.get("slug") != f"writing-hard-practice-{num:02d}":
        errs.append(f"{ctx}: slug must be 'writing-hard-practice-{num:02d}'")

    errs.extend(validate_writing_mock(data))
    t1 = data.get("task1") or {}
    t2 = data.get("task2") or {}
    chart = t1.get("chart_data_json")
    if isinstance(chart, dict):
        errs.extend(check_writing_numeric_authenticity(chart, ctx=f"{ctx}.task1"))

    other_titles, other_prompts = collect_existing_writing_fingerprints(
        WRITING_MOCKS_DIR, extra_dirs=(WRITING_PRACTICE_DIR,), exclude_file=path
    )
    other_slugs = _collect_other_slugs(path)
    for key, obj in (("task1", t1), ("task2", t2)):
        s = str(obj.get("slug", "")).strip().lower()
        t = str(obj.get("title", "")).strip().lower()
        p = str(obj.get("prompt_text", "")).strip().lower()
        if s in other_slugs:
            errs.append(f"{ctx}.{key}: slug '{s}' duplicates another Writing shard")
        if t in other_titles:
            errs.append(f"{ctx}.{key}: title duplicates another Writing shard")
        if p in other_prompts:
            errs.append(f"{ctx}.{key}: prompt_text duplicates another Writing shard")

    vtype = chart.get("type", "?") if isinstance(chart, dict) else "?"
    t2cat = t2.get("category", "?")
    return errs, f"T1:{vtype} | T2:{t2cat}"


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
