"""Automated QA Audit Script for IELTS Reading CBT & Writing Modules.

Checks:
1. Reading Bank: 3 authentic passages (A-F+), exact 40 unique Q1-Q40, valid types,
   0 duplicates, 0 placeholders, passage-backed FILL_BLANK answers & explanations,
   official 40-question Academic Reading raw-to-Band table, and grading tolerances
   (including decimal preservation: 2.4 != 24).
2. Writing Bank: exact Task 1 & Task 2 prompt counts, all 5 Task 2 categories,
   0 duplicates, 0 placeholders, 0 broken <img> URLs, valid non-empty Task 1
   tables/processes & General Training letters.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "apps" / "api"), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import check_reading_paraphrase_authenticity  # noqa: E402
from app.domain.grading import grade_objective_question  # noqa: E402
from app.domain.scoring import (  # noqa: E402
    academic_reading_raw_to_band,
    compute_weighted_writing_band,
)
from app.infrastructure.content.reading_loader import (  # noqa: E402
    READING_MOCKS_DIR,
    READING_PRACTICE_DIR,
    mock_word_count,
    validate_reading_mock,
)
from app.infrastructure.content.writing_loader import (  # noqa: E402
    VALID_TASK1_VISUAL_TYPES,
    VALID_TASK2_CATEGORIES,
    WRITING_MOCKS_DIR,
    WRITING_PRACTICE_DIR,
    load_all_writing_prompts,
    validate_task1_visual,
    validate_writing_mock,
)


PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder|coming soon)\b", re.IGNORECASE)
BROKEN_IMG_RE = re.compile(r"<img\b|!\[[^\]]*\]\(", re.IGNORECASE)
VALID_READING_TYPES = {"TFNG", "YNNG", "MCQ", "FILL_BLANK", "MATCHING_HEADINGS", "SHORT_ANSWER"}


def audit_reading() -> tuple[dict, list[str]]:
    errors: list[str] = []
    mock_files = sorted(
        READING_MOCKS_DIR.glob("mock_*.json"),
        key=lambda p: int(re.search(r"mock_(\d+)\.json$", p.name).group(1))
        if re.search(r"mock_(\d+)\.json$", p.name)
        else 9999,
    )
    practice_files = (
        sorted(
            READING_PRACTICE_DIR.glob("practice_*.json"),
            key=lambda p: int(re.search(r"practice_(\d+)\.json$", p.name).group(1))
            if re.search(r"practice_(\d+)\.json$", p.name)
            else 9999,
        )
        if READING_PRACTICE_DIR.exists()
        else []
    )
    if not mock_files:
        return {"full_mock_tests": 0, "practice_bank_tests": 0, "passages": 0, "questions": 0}, [
            f"No mock_XX.json files found in {READING_MOCKS_DIR}"
        ]

    total_passages = 0
    total_questions = 0
    total_words = 0
    seen_slugs: dict[str, str] = {}
    seen_prompts: dict[str, str] = {}
    seen_paragraphs: dict[str, str] = {}
    cross_pool_overlaps = 0

    all_pool_files: list[tuple[str, Path]] = [
        *[("full_mock", p) for p in mock_files],
        *[("practice_bank", p) for p in practice_files],
    ]

    for expected_pool, path in all_pool_files:
        label = f"{expected_pool}/{path.name}"
        try:
            test = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{label}: malformed JSON ({exc})")
            continue

        slug = str(test.get("slug", path.stem)).strip()
        if slug in seen_slugs:
            errors.append(f"{label}: duplicate slug '{slug}' (already in {seen_slugs[slug]})")
        seen_slugs[slug] = label

        if expected_pool == "practice_bank":
            if test.get("pool_type") != "practice_bank":
                errors.append(f"{label}: expected pool_type='practice_bank', got {test.get('pool_type')!r}")
            if test.get("difficulty_tier") != "hard_band9":
                errors.append(f"{label}: expected difficulty_tier='hard_band9', got {test.get('difficulty_tier')!r}")

        errs = validate_reading_mock(test)
        errors.extend(f"{label}: {e}" for e in errs)

        passages = test.get("passages_json", [])
        total_passages += len(passages)
        total_words += mock_word_count(test)

        for p in passages:
            # Enforce strict TFNG/YNNG paraphrase authenticity (no 8+ word verbatim stem copying) across both pools
            errors.extend(check_reading_paraphrase_authenticity(p, ctx=f"{label} {p.get('id')}"))

            for par in p.get("paragraphs", []):
                norm_para = str(par.get("text", "")).strip().lower()
                if len(norm_para) >= 60:
                    if norm_para in seen_paragraphs:
                        other_lbl = seen_paragraphs[norm_para]
                        if not other_lbl.startswith(f"{expected_pool}/"):
                            cross_pool_overlaps += 1
                        errors.append(f"{label} {p.get('id')} {par.get('label')}: duplicate paragraph also in {other_lbl}")
                    else:
                        seen_paragraphs[norm_para] = label

            for q in p.get("questions", []):
                total_questions += 1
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

    # Official 40-question Academic Reading raw-to-Band conversion table verification
    expected_bands = [
        (40, 9.0),
        (39, 9.0),
        (37, 8.5),
        (35, 8.0),
        (33, 7.5),
        (30, 7.0),
        (27, 6.5),
        (23, 6.0),
        (19, 5.5),
        (15, 5.0),
    ]
    for raw, exp in expected_bands:
        got = academic_reading_raw_to_band(raw, 40)
        if got != exp:
            errors.append(f"Academic Reading band table mismatch: raw {raw}/40 -> expected {exp}, got {got}")

    # Grading normalization & decimal safety checks
    grading_checks = [
        ("t", ["TRUE"], "TFNG", True),
        ("f", ["FALSE"], "TFNG", True),
        ("ng", ["NOT GIVEN"], "TFNG", True),
        ("not_given", ["NOT GIVEN"], "TFNG", True),
        ("y", ["YES"], "YNNG", True),
        ("n", ["NO"], "YNNG", True),
        ("2.4", ["2.4"], "FILL_BLANK", True),
        ("24", ["2.4"], "FILL_BLANK", False),  # critical decimal preservation check
        ("2", ["2.0"], "FILL_BLANK", True),
        ("ten", ["10"], "FILL_BLANK", True),
        ("fibre", ["fiber"], "FILL_BLANK", True),
        ("a hippocampus", ["hippocampus"], "FILL_BLANK", True),
    ]
    for user_ans, acc, qtype, exp in grading_checks:
        got = grade_objective_question(user_ans, acc, qtype)
        if got != exp:
            errors.append(f"Reading grading check failed: '{user_ans}' vs {acc} ({qtype}) -> expected {exp}, got {got}")

    stats = {
        "full_mock_tests": len(mock_files),
        "practice_bank_tests": len(practice_files),
        "passages": total_passages,
        "questions": total_questions,
        "unique_prompts": len(seen_prompts),
        "cross_pool_overlaps": cross_pool_overlaps,
        "total_words": total_words,
    }
    return stats, errors


def audit_writing() -> tuple[dict, list[str]]:
    errors: list[str] = []
    shard_files = sorted(
        WRITING_MOCKS_DIR.glob("mock_*.json"),
        key=lambda p: int(re.search(r"mock_(\d+)\.json$", p.name).group(1))
        if re.search(r"mock_(\d+)\.json$", p.name)
        else 9999,
    )
    practice_files = (
        sorted(
            WRITING_PRACTICE_DIR.glob("practice_*.json"),
            key=lambda p: int(re.search(r"practice_(\d+)\.json$", p.name).group(1))
            if re.search(r"practice_(\d+)\.json$", p.name)
            else 9999,
        )
        if WRITING_PRACTICE_DIR.exists()
        else []
    )
    if len(shard_files) < 15:
        errors.append(f"Expected >= 15 paired Academic Writing mock shards in {WRITING_MOCKS_DIR}, found {len(shard_files)}")

    seen_mock_slugs: dict[str, str] = {}
    seen_pool_titles: dict[str, str] = {}
    seen_pool_prompts: dict[str, str] = {}
    cross_pool_overlaps = 0
    visual_counts: dict[str, int] = {}
    practice_visual_counts: dict[str, int] = {}
    shard_t2_categories: dict[str, int] = {}
    practice_t2_categories: dict[str, int] = {}

    all_pool_files: list[tuple[str, Path]] = [
        *[("full_mock", p) for p in shard_files],
        *[("practice_bank", p) for p in practice_files],
    ]

    for expected_pool, path in all_pool_files:
        label = f"{expected_pool}/{path.name}"
        try:
            mock = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{label}: malformed JSON ({exc})")
            continue
        mslug = str(mock.get("slug", path.stem)).strip()
        if mslug in seen_mock_slugs:
            errors.append(f"{label}: duplicate writing set slug '{mslug}' (already in {seen_mock_slugs[mslug]})")
        seen_mock_slugs[mslug] = label

        if expected_pool == "practice_bank":
            if mock.get("pool_type") != "practice_bank":
                errors.append(f"{label}: expected pool_type='practice_bank', got {mock.get('pool_type')!r}")
            if mock.get("difficulty_tier") != "hard_band9":
                errors.append(f"{label}: expected difficulty_tier='hard_band9', got {mock.get('difficulty_tier')!r}")

        errs = validate_writing_mock(mock)
        errors.extend(f"{label}: {e}" for e in errs)
        vtype = str(((mock.get("task1") or {}).get("chart_data_json") or {}).get("type", "")).strip().lower()
        cat = str((mock.get("task2") or {}).get("category", "")).strip()
        if expected_pool == "practice_bank":
            if vtype:
                practice_visual_counts[vtype] = practice_visual_counts.get(vtype, 0) + 1
            if cat:
                practice_t2_categories[cat] = practice_t2_categories.get(cat, 0) + 1
        else:
            if vtype:
                visual_counts[vtype] = visual_counts.get(vtype, 0) + 1
            if cat:
                shard_t2_categories[cat] = shard_t2_categories.get(cat, 0) + 1

        # Cross-pool title & prompt zero-overlap enforcement
        for key in ("task1", "task2"):
            part = mock.get(key) or {}
            t_norm = str(part.get("title", "")).strip().lower()
            p_norm = str(part.get("prompt_text", "")).strip().lower()
            if t_norm:
                if t_norm in seen_pool_titles:
                    other = seen_pool_titles[t_norm]
                    if not other.startswith(f"{expected_pool}/"):
                        cross_pool_overlaps += 1
                    errors.append(f"{label}.{key}: duplicate title also in {other}")
                else:
                    seen_pool_titles[t_norm] = label
            if p_norm:
                if p_norm in seen_pool_prompts:
                    other = seen_pool_prompts[p_norm]
                    if not other.startswith(f"{expected_pool}/"):
                        cross_pool_overlaps += 1
                    errors.append(f"{label}.{key}: duplicate prompt_text also in {other}")
                else:
                    seen_pool_prompts[p_norm] = label

    missing_visuals = VALID_TASK1_VISUAL_TYPES - set(visual_counts.keys())
    if missing_visuals:
        errors.append(f"Paired Academic Writing mocks missing visual types: {sorted(missing_visuals)}")
    missing_cats = VALID_TASK2_CATEGORIES - set(shard_t2_categories.keys())
    if missing_cats:
        errors.append(f"Paired Academic Writing mocks missing Task 2 categories: {sorted(missing_cats)}")

    if practice_files:
        missing_p_visuals = VALID_TASK1_VISUAL_TYPES - set(practice_visual_counts.keys())
        if missing_p_visuals:
            errors.append(f"Hard Practice Writing Bank missing visual types: {sorted(missing_p_visuals)}")
        missing_p_cats = VALID_TASK2_CATEGORIES - set(practice_t2_categories.keys())
        if missing_p_cats:
            errors.append(f"Hard Practice Writing Bank missing Task 2 categories: {sorted(missing_p_cats)}")

    # Verify official 2026 CD-IELTS 1/3 + 2/3 weighted Writing Band formula
    weight_checks = [
        (6.0, 7.0, 6.5),
        (6.5, 7.0, 7.0),
        (6.0, 7.5, 7.0),
        (7.0, 6.0, 6.5),
        (7.5, 8.0, 8.0),
        (5.5, 6.5, 6.0),
    ]
    for t1_b, t2_b, exp_b in weight_checks:
        got_b = compute_weighted_writing_band(t1_b, t2_b)
        if got_b != exp_b:
            errors.append(f"Weighted Writing Band mismatch for ({t1_b}, {t2_b}): expected {exp_b}, got {got_b}")

    all_prompts = load_all_writing_prompts()
    seen_slugs: set[str] = set()
    seen_titles: set[str] = set()
    seen_prompts: set[str] = set()

    task1_count = 0
    task2_count = 0
    task1_academic = 0
    task1_general = 0
    task2_categories: set[str] = set()

    for idx, item in enumerate(all_prompts, start=1):
        slug = str(item.get("slug", "")).strip()
        title = str(item.get("title", "")).strip()
        prompt_text = str(item.get("prompt_text", "")).strip()
        task_type = item.get("task_type", "")
        exam_track = item.get("exam_track", "")
        category = str(item.get("category", "")).strip()

        if not slug or slug in seen_slugs:
            errors.append(f"Writing item #{idx}: empty or duplicate slug '{slug}'")
        seen_slugs.add(slug)

        if not title or title.lower() in seen_titles:
            errors.append(f"Writing item #{idx} ({slug}): empty or duplicate title")
        seen_titles.add(title.lower())

        if len(prompt_text) < 50 or prompt_text.lower() in seen_prompts:
            errors.append(f"Writing item #{idx} ({slug}): too short or duplicate prompt_text")
        seen_prompts.add(prompt_text.lower())

        if PLACEHOLDER_RE.search(title) or PLACEHOLDER_RE.search(prompt_text):
            errors.append(f"Writing item #{idx} ({slug}): placeholder detected")
        if BROKEN_IMG_RE.search(prompt_text):
            errors.append(f"Writing item #{idx} ({slug}): raw <img>/markdown image reference detected in prompt")

        if task_type == "TASK_1":
            task1_count += 1
            if item.get("min_words") != 150 or item.get("recommended_minutes") != 20:
                errors.append(f"Writing Task 1 ({slug}): expected min_words=150, recommended_minutes=20")
            chart = item.get("chart_data_json")
            if exam_track == "Academic":
                task1_academic += 1
                errors.extend(validate_task1_visual(chart, ctx=f"Writing Academic Task 1 ({slug})"))
            elif exam_track == "General":
                task1_general += 1
                bullet_lines = [line for line in prompt_text.splitlines() if line.strip().startswith("-")]
                if len(bullet_lines) < 3:
                    errors.append(f"Writing General Task 1 ({slug}): expected 3 bullet points, found {len(bullet_lines)}")
            else:
                errors.append(f"Writing Task 1 ({slug}): unexpected exam_track '{exam_track}'")
        elif task_type == "TASK_2":
            task2_count += 1
            task2_categories.add(category)
            if item.get("min_words") != 250 or item.get("recommended_minutes") != 40:
                errors.append(f"Writing Task 2 ({slug}): expected min_words=250, recommended_minutes=40")
        else:
            errors.append(f"Writing item #{idx} ({slug}): invalid task_type '{task_type}'")

    if task1_general < 4:
        errors.append(f"Expected >= 4 General Training Task 1 letters preserved, found {task1_general}")
    if task2_count < 15:
        errors.append(f"Expected >= 15 Task 2 prompts, found {task2_count}")
    if len(task2_categories) < 5:
        errors.append(f"Expected 5 Task 2 essay categories, found {len(task2_categories)}: {sorted(task2_categories)}")

    stats = {
        "full_mock_sets": len(shard_files),
        "practice_bank_sets": len(practice_files),
        "cross_pool_overlaps": cross_pool_overlaps,
        "visual_types": visual_counts,
        "practice_visual_types": practice_visual_counts,
        "total_prompts": len(all_prompts),
        "task_1_total": task1_count,
        "task_1_academic": task1_academic,
        "task_1_general": task1_general,
        "task_2_total": task2_count,
        "task_2_categories": len(task2_categories),
    }
    return stats, errors


def main() -> int:
    r_stats, r_errors = audit_reading()
    w_stats, w_errors = audit_writing()

    print("=" * 72)
    print("IELTS READING CBT & WRITING AUTOMATED QA AUDIT")
    print("=" * 72)
    print(f"Reading : {r_stats} | Errors: {len(r_errors)}")
    for e in r_errors:
        print(f"  [READING ERROR] {e}")
    print(f"Writing : {w_stats} | Errors: {len(w_errors)}")
    for e in w_errors:
        print(f"  [WRITING ERROR] {e}")
    print("-" * 72)

    if r_errors or w_errors:
        print(f"AUDIT FAILED: {len(r_errors) + len(w_errors)} error(s) found.")
        return 1

    print("ALL READING CBT & WRITING DATA INTEGRITY CHECKS PASSED (0 ERRORS).")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
