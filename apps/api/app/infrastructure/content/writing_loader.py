"""Sharded 2026 CD-IELTS Academic Writing Mock Loader & Strict Visual/Schema Validator.

Loads paired Academic Writing Mock Sets (`data/mocks/writing/mock_01.json..mock_50.json`),
where each mock contains 1 Academic Task 1 (6 official native visual types) + 1 Academic Task 2
(5 official essay categories), while preserving General Training letters from `writing_bank.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import DATA_DIR
from app.infrastructure.content.writing_bank import WRITING_BANK


WRITING_MOCKS_DIR = DATA_DIR / "mocks" / "writing"

VALID_TASK1_VISUAL_TYPES = {
    "line_graph",
    "bar_chart",
    "pie_chart",
    "table",
    "process",
    "map_comparison",
}

VALID_TASK2_CATEGORIES = {
    "Opinion (Agree/Disagree)",
    "Discussion (Both Views)",
    "Advantages & Disadvantages",
    "Problem & Solution",
    "Two-Part Question",
}

FORBIDDEN_RE = re.compile(r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder|coming soon)\b|\.\.\.\s*$", re.IGNORECASE)
IMG_TAG_RE = re.compile(r"<img\b|!\[[^\]]*\]\(", re.IGNORECASE)


def _check_text(text: Any, label: str, *, min_len: int = 4) -> list[str]:
    if not isinstance(text, str) or len(text.strip()) < min_len:
        return [f"{label}: missing or shorter than {min_len} chars"]
    errs: list[str] = []
    if FORBIDDEN_RE.search(text):
        errs.append(f"{label}: placeholder text detected")
    if IMG_TAG_RE.search(text):
        errs.append(f"{label}: raw <img> or markdown image URL forbidden (use structured JSON visual)")
    return errs


def validate_task1_visual(chart: Any, *, ctx: str = "task1") -> list[str]:
    """Validate structured JSON for all 6 official Academic Writing Task 1 visual types."""
    if not isinstance(chart, dict):
        return [f"{ctx}: chart_data must be a JSON object"]
    ctype = str(chart.get("type", "")).strip().lower()
    if ctype not in VALID_TASK1_VISUAL_TYPES:
        return [f"{ctx}: unsupported visual type '{ctype}' (expected one of {sorted(VALID_TASK1_VISUAL_TYPES)})"]

    errors: list[str] = []
    errors.extend(_check_text(chart.get("caption"), f"{ctx}.caption", min_len=6))

    if ctype == "table":
        cols = chart.get("columns")
        rows = chart.get("rows")
        if not isinstance(cols, list) or len(cols) < 2:
            errors.append(f"{ctx}.table: needs >= 2 columns")
        if not isinstance(rows, list) or len(rows) < 2:
            errors.append(f"{ctx}.table: needs >= 2 rows")
        elif isinstance(cols, list):
            for idx, r in enumerate(rows):
                if not isinstance(r, list) or len(r) != len(cols) or any(not str(c).strip() for c in r):
                    errors.append(f"{ctx}.table: row {idx} mismatched column count or blank cell")

    elif ctype == "line_graph":
        x_labels = chart.get("x_labels")
        series = chart.get("series")
        if not isinstance(x_labels, list) or len(x_labels) < 3:
            errors.append(f"{ctx}.line_graph: needs >= 3 x_labels")
        if not isinstance(series, list) or len(series) < 2:
            errors.append(f"{ctx}.line_graph: needs >= 2 series")
        elif isinstance(x_labels, list):
            for s in series:
                if not isinstance(s, dict) or not str(s.get("name", "")).strip():
                    errors.append(f"{ctx}.line_graph: series missing name")
                    continue
                vals = s.get("values")
                if not isinstance(vals, list) or len(vals) != len(x_labels) or not all(isinstance(v, (int, float)) for v in vals):
                    errors.append(f"{ctx}.line_graph: series '{s.get('name')}' values must be numeric and match x_labels length")

    elif ctype == "bar_chart":
        cats = chart.get("categories")
        series = chart.get("series")
        if not isinstance(cats, list) or len(cats) < 3:
            errors.append(f"{ctx}.bar_chart: needs >= 3 categories")
        if not isinstance(series, list) or len(series) < 1:
            errors.append(f"{ctx}.bar_chart: needs >= 1 numeric series")
        elif isinstance(cats, list):
            for s in series:
                if not isinstance(s, dict) or not str(s.get("name", "")).strip():
                    errors.append(f"{ctx}.bar_chart: series missing name")
                    continue
                vals = s.get("values")
                if not isinstance(vals, list) or len(vals) != len(cats) or not all(isinstance(v, (int, float)) for v in vals):
                    errors.append(f"{ctx}.bar_chart: series '{s.get('name')}' values must match categories length")

    elif ctype == "pie_chart":
        charts = chart.get("charts")
        if not isinstance(charts, list) or len(charts) < 1:
            errors.append(f"{ctx}.pie_chart: needs >= 1 pie chart object in 'charts'")
        else:
            for c_idx, pc in enumerate(charts):
                if not isinstance(pc, dict) or not str(pc.get("title", "")).strip():
                    errors.append(f"{ctx}.pie_chart[{c_idx}]: missing title")
                    continue
                slices = pc.get("slices")
                if not isinstance(slices, list) or len(slices) < 3:
                    errors.append(f"{ctx}.pie_chart[{c_idx}]: needs >= 3 slices")
                    continue
                total = 0.0
                for sl in slices:
                    if not isinstance(sl, dict) or not str(sl.get("label", "")).strip() or not isinstance(sl.get("value"), (int, float)) or sl["value"] <= 0:
                        errors.append(f"{ctx}.pie_chart[{c_idx}]: invalid slice {sl}")
                    else:
                        total += float(sl["value"])
                if not (98.0 <= total <= 102.0):
                    errors.append(f"{ctx}.pie_chart[{c_idx}]: slice values sum to {total:.1f}% (expected ~100%)")

    elif ctype == "process":
        steps = chart.get("steps")
        if not isinstance(steps, list) or len(steps) < 4:
            errors.append(f"{ctx}.process: needs >= 4 sequential steps")
        else:
            for idx, st in enumerate(steps):
                errors.extend(_check_text(st, f"{ctx}.process.steps[{idx}]", min_len=8))

    elif ctype == "map_comparison":
        if not str(chart.get("before_year", "")).strip() or not str(chart.get("after_year", "")).strip():
            errors.append(f"{ctx}.map_comparison: missing before_year or after_year")
        zones = chart.get("zones")
        if not isinstance(zones, list) or len(zones) < 4:
            errors.append(f"{ctx}.map_comparison: needs >= 4 map zones")
        else:
            for idx, z in enumerate(zones):
                if not isinstance(z, dict):
                    errors.append(f"{ctx}.map_comparison.zones[{idx}]: must be an object")
                    continue
                for fld in ("position", "before", "after"):
                    errors.extend(_check_text(z.get(fld), f"{ctx}.map_comparison.zones[{idx}].{fld}", min_len=3))

    return errors


def validate_writing_mock(mock_data: dict[str, Any]) -> list[str]:
    """Validate one paired Academic Writing Mock Set (Task 1 + Task 2)."""
    errors: list[str] = []
    slug = str(mock_data.get("slug", "")).strip()
    if not slug:
        errors.append("Writing mock missing slug")
    errors.extend(_check_text(mock_data.get("title"), f"{slug or 'mock'}.title", min_len=6))

    t1 = mock_data.get("task1")
    t2 = mock_data.get("task2")
    if not isinstance(t1, dict) or not isinstance(t2, dict):
        errors.append(f"{slug or 'mock'}: must include both 'task1' and 'task2' objects")
        return errors

    # Task 1 Academic checks
    if t1.get("task_type") != "TASK_1" or t1.get("exam_track") != "Academic":
        errors.append(f"{slug}.task1: must have task_type='TASK_1' and exam_track='Academic'")
    if int(t1.get("min_words", 0)) != 150 or int(t1.get("recommended_minutes", 0)) != 20:
        errors.append(f"{slug}.task1: must have min_words=150 and recommended_minutes=20")
    errors.extend(_check_text(t1.get("slug"), f"{slug}.task1.slug", min_len=4))
    errors.extend(_check_text(t1.get("title"), f"{slug}.task1.title", min_len=6))
    errors.extend(_check_text(t1.get("prompt_text"), f"{slug}.task1.prompt_text", min_len=50))
    errors.extend(validate_task1_visual(t1.get("chart_data_json"), ctx=f"{slug}.task1"))

    # Task 2 Academic checks
    if t2.get("task_type") != "TASK_2" or t2.get("exam_track") != "Academic":
        errors.append(f"{slug}.task2: must have task_type='TASK_2' and exam_track='Academic'")
    if int(t2.get("min_words", 0)) != 250 or int(t2.get("recommended_minutes", 0)) != 40:
        errors.append(f"{slug}.task2: must have min_words=250 and recommended_minutes=40")
    if str(t2.get("category", "")).strip() not in VALID_TASK2_CATEGORIES:
        errors.append(f"{slug}.task2: invalid category '{t2.get('category')}'")
    errors.extend(_check_text(t2.get("slug"), f"{slug}.task2.slug", min_len=4))
    errors.extend(_check_text(t2.get("title"), f"{slug}.task2.title", min_len=6))
    errors.extend(_check_text(t2.get("prompt_text"), f"{slug}.task2.prompt_text", min_len=50))

    return errors


def _mock_sort_key(path: Path) -> tuple[int, str]:
    m = re.search(r"mock_(\d+)\.json$", path.name)
    return (int(m.group(1)) if m else 9999, path.name)


def load_writing_mocks(
    mocks_dir: Path | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate all paired Academic Writing mock shards (`data/mocks/writing/mock_01..50.json`)."""
    target_dir = mocks_dir or WRITING_MOCKS_DIR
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

            errs = validate_writing_mock(raw)
            if errs:
                if strict:
                    raise ValueError(f"{path.name} failed validation: {'; '.join(errs[:5])}")
                continue

            slug = str(raw["slug"]).strip()
            if slug in seen_slugs:
                if strict:
                    raise ValueError(f"{path.name}: duplicate mock slug '{slug}'")
                continue
            seen_slugs.add(slug)

            raw_copy = dict(raw)
            raw_copy["_source_file"] = f"local://data/mocks/writing/{path.name}"
            loaded.append(raw_copy)

    return loaded


def load_all_writing_prompts(mocks_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return unified Writing prompts: all validated paired Academic mocks + General Training practice prompts."""
    prompts: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    for mock in load_writing_mocks(mocks_dir=mocks_dir):
        src_file = mock.get("_source_file", "local://data/mocks/writing/")
        for key in ("task2", "task1"):
            item = dict(mock[key])
            slug = str(item["slug"]).strip()
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            item["_source_file"] = src_file
            prompts.append(item)

    # Preserve General Training letters & any static baseline prompts not already covered by shards
    for item in WRITING_BANK:
        slug = str(item["slug"]).strip()
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        copy_item = dict(item)
        copy_item["_source_file"] = "local://writing_bank.py"
        prompts.append(copy_item)

    return prompts
