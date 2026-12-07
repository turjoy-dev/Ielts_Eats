"""Automated QA Audit Script for IELTS Listening (All Sharded 2026 CD-IELTS Mocks) & Speaking Data Integrity."""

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

from _mock_gen_common import check_listening_authenticity  # noqa: E402
from app.domain.grading import grade_objective_question  # noqa: E402
from app.domain.scoring import listening_raw_to_band  # noqa: E402
from app.infrastructure.content.listening_loader import (  # noqa: E402
    LISTENING_MOCKS_DIR,
    LISTENING_PRACTICE_DIR,
    validate_listening_mock,
)
from app.infrastructure.content.speaking_loader import (  # noqa: E402
    SPEAKING_MOCKS_DIR,
    SPEAKING_PRACTICE_DIR,
    validate_speaking_mock,
)

FORBIDDEN = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
    re.compile(r"\bquestion_\d+\b", re.IGNORECASE),
]


def _check_placeholder(text: str, ctx: str, errors: list[str]) -> None:
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{ctx}: empty or non-string text")
        return
    for pat in FORBIDDEN:
        if pat.search(text):
            errors.append(f"{ctx}: forbidden placeholder '{pat.pattern}' found")


def audit_listening() -> tuple[dict, list[str]]:
    errors: list[str] = []
    mock_files = sorted(
        LISTENING_MOCKS_DIR.glob("mock_*.json"),
        key=lambda p: int(re.search(r"mock_(\d+)\.json$", p.name).group(1))
        if re.search(r"mock_(\d+)\.json$", p.name)
        else 9999,
    )
    practice_files = (
        sorted(
            LISTENING_PRACTICE_DIR.glob("practice_*.json"),
            key=lambda p: int(re.search(r"practice_(\d+)\.json$", p.name).group(1))
            if re.search(r"practice_(\d+)\.json$", p.name)
            else 9999,
        )
        if LISTENING_PRACTICE_DIR.exists()
        else []
    )
    if not mock_files:
        return {"full_mock_tests": 0, "practice_bank_tests": 0, "parts": 0, "questions": 0}, [
            f"No mock_XX.json files found in {LISTENING_MOCKS_DIR}"
        ]

    total_qs = 0
    total_parts = 0
    seen_slugs: dict[str, str] = {}
    seen_prompts: dict[str, str] = {}
    seen_scripts: dict[str, str] = {}
    cross_pool_overlaps = 0

    all_pool_files: list[tuple[str, Path]] = [
        *[("full_mock", p) for p in mock_files],
        *[("practice_bank", p) for p in practice_files],
    ]

    for expected_pool, path in all_pool_files:
        label = f"{expected_pool}/{path.name}"
        try:
            mock = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{label}: malformed JSON ({exc})")
            continue

        slug = str(mock.get("slug", path.stem)).strip()
        if slug in seen_slugs:
            errors.append(f"{label}: duplicate slug '{slug}' (already in {seen_slugs[slug]})")
        seen_slugs[slug] = label

        if expected_pool == "practice_bank":
            if mock.get("pool_type") != "practice_bank":
                errors.append(f"{label}: expected pool_type='practice_bank', got {mock.get('pool_type')!r}")
            if mock.get("difficulty_tier") != "hard_band9":
                errors.append(f"{label}: expected difficulty_tier='hard_band9', got {mock.get('difficulty_tier')!r}")

        mock_errs = validate_listening_mock(mock)
        errors.extend(f"{label}: {e}" for e in mock_errs)

        for sec in mock.get("sections_json", []):
            total_parts += 1
            if expected_pool == "practice_bank":
                errors.extend(
                    check_listening_authenticity(
                        sec,
                        part_num=int(sec.get("part", 1)),
                        ctx=f"{label} Part {sec.get('part')}",
                        difficulty_tier="hard_band9",
                    )
                )
            for turn in sec.get("script_turns", []):
                norm_t = str(turn.get("text", "")).strip().lower()
                if len(norm_t) >= 40:
                    if norm_t in seen_scripts:
                        other_lbl = seen_scripts[norm_t]
                        if not other_lbl.startswith(f"{expected_pool}/"):
                            cross_pool_overlaps += 1
                        errors.append(f"{label} Part {sec.get('part')}: duplicate script turn also in {other_lbl}")
                    else:
                        seen_scripts[norm_t] = label

            for q in sec.get("questions", []):
                total_qs += 1
                norm_p = str(q.get("prompt", "")).strip().lower()
                if norm_p in seen_prompts:
                    other_lbl = seen_prompts[norm_p]
                    if not other_lbl.startswith(f"{expected_pool}/"):
                        cross_pool_overlaps += 1
                    errors.append(
                        f"{label} Q{q.get('number')}: duplicate prompt across pools/tests ('{q.get('prompt')}', already in {other_lbl})"
                    )
                else:
                    seen_prompts[norm_p] = label

    # Verify official IELTS 40-Q Listening band conversion table
    expected_table = [(40, 9.0), (39, 9.0), (37, 8.5), (35, 8.0), (32, 7.5), (30, 7.0), (26, 6.5), (23, 6.0), (18, 5.5), (16, 5.0)]
    for raw, exp_band in expected_table:
        got = listening_raw_to_band(raw, 40)
        if got != exp_band:
            errors.append(f"Listening band table mismatch for {raw}/40: expected {exp_band}, got {got}")

    # Verify number-word & option-letter grading tolerances
    if not grade_objective_question("fifteen", ["15"], "FILL_BLANK"):
        errors.append("grading.py: number-word 'fifteen' does not match accepted answer ['15']")
    if not grade_objective_question("thirty-eight", ["38"], "FILL_BLANK"):
        errors.append("grading.py: number-word 'thirty-eight' does not match accepted answer ['38']")
    if not grade_objective_question("C", ["C", "C. Zone C (East Wing)"], "MAP_LABEL"):
        errors.append("grading.py: MAP_LABEL letter 'C' failed to match option")
    if not grade_objective_question("B", ["B", "B. Leaves a faint salty odor"], "MATCHING"):
        errors.append("grading.py: MATCHING letter 'B' failed to match option")

    return {
        "full_mock_tests": len(mock_files),
        "practice_bank_tests": len(practice_files),
        "parts": total_parts,
        "questions": total_qs,
        "unique_prompts": len(seen_prompts),
        "cross_pool_overlaps": cross_pool_overlaps,
    }, errors


def audit_speaking() -> tuple[dict, list[str]]:
    errors: list[str] = []
    shard_files = sorted(
        SPEAKING_MOCKS_DIR.glob("mock_*.json"),
        key=lambda p: int(re.search(r"mock_(\d+)\.json$", p.name).group(1))
        if re.search(r"mock_(\d+)\.json$", p.name)
        else 9999,
    )
    practice_files = (
        sorted(
            SPEAKING_PRACTICE_DIR.glob("practice_*.json"),
            key=lambda p: int(re.search(r"practice_(\d+)\.json$", p.name).group(1))
            if re.search(r"practice_(\d+)\.json$", p.name)
            else 9999,
        )
        if SPEAKING_PRACTICE_DIR.exists()
        else []
    )
    if len(shard_files) != 50:
        errors.append(f"SPEAKING_MOCKS_DIR: expected 50 Speaking mock shards, found {len(shard_files)}")

    seen_slugs: dict[str, str] = {}
    seen_questions: dict[str, str] = {}
    cross_pool_overlaps = 0
    p1_count = 0
    p2_count = 0
    p2_round_count = 0
    p3_count = 0

    all_pool_files: list[tuple[str, Path]] = [
        *[("full_mock", p) for p in shard_files],
        *[("practice_bank", p) for p in practice_files],
    ]

    for expected_pool, path in all_pool_files:
        label = f"{expected_pool}/{path.name}"
        try:
            t = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{label}: malformed JSON ({exc})")
            continue

        slug = str(t.get("slug", path.stem)).strip()
        if slug in seen_slugs:
            errors.append(f"{label}: duplicate slug '{slug}' (already in {seen_slugs[slug]})")
        seen_slugs[slug] = label

        if expected_pool == "practice_bank":
            if t.get("pool_type") != "practice_bank":
                errors.append(f"{label}: expected pool_type='practice_bank', got {t.get('pool_type')!r}")
            if t.get("difficulty_tier") != "hard_band9":
                errors.append(f"{label}: expected difficulty_tier='hard_band9', got {t.get('difficulty_tier')!r}")

        mock_errs = validate_speaking_mock(t)
        errors.extend(f"{label}: {e}" for e in mock_errs)

        p1 = t.get("part1_questions_json", [])
        p2 = t.get("part2_cue_card_json", {})
        p3 = t.get("part3_questions_json", [])
        rounding = p2.get("rounding_off_questions", []) if isinstance(p2, dict) else []

        def _record_q(text: str, part_label: str) -> None:
            nonlocal cross_pool_overlaps
            _check_placeholder(text, f"{label} {part_label}", errors)
            norm = str(text).strip().lower()
            if norm in seen_questions:
                other = seen_questions[norm]
                if not other.startswith(f"{expected_pool}/"):
                    cross_pool_overlaps += 1
                errors.append(f"{label}: duplicate {part_label} question '{text}' (already in {other})")
            else:
                seen_questions[norm] = label

        for q in p1:
            p1_count += 1
            _record_q(q, "Part 1")

        p2_prompt = p2.get("prompt", "") if isinstance(p2, dict) else ""
        p2_bullets = p2.get("bullets", []) if isinstance(p2, dict) else []
        for b in p2_bullets:
            _check_placeholder(b, f"{label} Part 2 bullet", errors)
        _record_q(p2_prompt, "Part 2 prompt")
        p2_count += 1

        for rq in rounding:
            p2_round_count += 1
            _record_q(rq, "Part 2 rounding-off")

        for q in p3:
            p3_count += 1
            _record_q(q, "Part 3")

    return {
        "full_mock_topics": len(shard_files),
        "practice_bank_topics": len(practice_files),
        "part1_questions": p1_count,
        "part2_cue_cards": p2_count,
        "part2_rounding_off": p2_round_count,
        "part3_questions": p3_count,
        "total_unique_questions": len(seen_questions),
        "cross_pool_overlaps": cross_pool_overlaps,
    }, errors


def main() -> int:
    l_stats, l_errs = audit_listening()
    s_stats, s_errs = audit_speaking()

    print("\n" + "=" * 72)
    print("IELTS LISTENING (2026 CD-IELTS SHARDS) & SPEAKING AUTOMATED QA AUDIT")
    print("=" * 72)
    print(f"Listening: {l_stats} | Errors: {len(l_errs)}")
    print(f"Speaking : {s_stats} | Errors: {len(s_errs)}")
    print("-" * 72)

    all_errs = [*l_errs, *s_errs]
    if all_errs:
        print("AUDIT ISSUES DETECTED:")
        for e in all_errs:
            print(f"  - {e}")
        print("=" * 72 + "\n")
        return 1

    print("ALL LISTENING & SPEAKING DATA INTEGRITY CHECKS PASSED (0 ERRORS).")
    print("=" * 72 + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
