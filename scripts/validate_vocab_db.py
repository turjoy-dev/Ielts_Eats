"""Strict IELTS Vocabulary Shard Validator & SQLite Compiler (`data/vocab.db`)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.infrastructure.content.vocab_bank import (  # noqa: E402
    PHRASE_PACKS_5,
    TOPICS_20,
    VOCAB_DB_PATH,
    VOCAB_SHARDS_DIR,
    VocabBank,
)

REQUIRED_FIELDS = {
    "entry_type",
    "term",
    "ipa",
    "pos",
    "band_level",
    "module_focus",
    "topic",
    "en_meaning",
    "bn_meaning",
    "band6_equivalent",
    "collocations",
    "writing_example",
    "speaking_example",
    "cloze_sentence",
    "distractors",
}

ALLOWED_ENTRY_TYPES = {"word", "phrase"}
ALLOWED_BAND_LEVELS = {"Band 8", "Band 8.5", "Band 9"}
ALLOWED_MODULE_FOCUS = {"writing", "speaking", "both"}
ALLOWED_TOPICS = set(TOPICS_20) | set(PHRASE_PACKS_5)

BANGLA_RE = re.compile(r"[\u0980-\u09FF]")
FORBIDDEN_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bword_\d+\b", re.IGNORECASE),
    re.compile(r"\bexample_\d*\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
    re.compile(r"\.\.\."),
]


def _has_forbidden(value: str) -> str | None:
    for pat in FORBIDDEN_PATTERNS:
        if pat.search(value):
            return pat.pattern
    return None


def validate_entry(item: dict, shard_name: str, index: int) -> list[str]:
    errors: list[str] = []
    if not isinstance(item, dict):
        return [f"{shard_name}[{index}]: entry must be a JSON object"]

    missing = REQUIRED_FIELDS - set(item.keys())
    if missing:
        errors.append(f"{shard_name}[{index}]: missing fields {sorted(missing)}")
        return errors

    for key in (
        "entry_type",
        "term",
        "ipa",
        "pos",
        "band_level",
        "module_focus",
        "topic",
        "en_meaning",
        "bn_meaning",
        "band6_equivalent",
        "writing_example",
        "speaking_example",
        "cloze_sentence",
    ):
        val = item.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{shard_name}[{index}]: '{key}' must be a non-empty string")
            continue
        bad = _has_forbidden(val)
        if bad:
            errors.append(f"{shard_name}[{index}]: '{key}' contains forbidden pattern '{bad}'")

    if item.get("entry_type") not in ALLOWED_ENTRY_TYPES:
        errors.append(f"{shard_name}[{index}]: invalid entry_type '{item.get('entry_type')}'")
    if item.get("band_level") not in ALLOWED_BAND_LEVELS:
        errors.append(f"{shard_name}[{index}]: invalid band_level '{item.get('band_level')}'")
    if item.get("module_focus") not in ALLOWED_MODULE_FOCUS:
        errors.append(f"{shard_name}[{index}]: invalid module_focus '{item.get('module_focus')}'")
    if item.get("topic") not in ALLOWED_TOPICS:
        errors.append(f"{shard_name}[{index}]: invalid topic '{item.get('topic')}'")

    bn = str(item.get("bn_meaning", ""))
    if not BANGLA_RE.search(bn):
        errors.append(f"{shard_name}[{index}] ({item.get('term')}): bn_meaning lacks valid Bengali Unicode")

    cloze = str(item.get("cloze_sentence", ""))
    if "____" not in cloze:
        errors.append(f"{shard_name}[{index}] ({item.get('term')}): cloze_sentence must contain '____'")

    colls = item.get("collocations")
    if not isinstance(colls, list) or not (2 <= len(colls) <= 4) or any(not isinstance(c, str) or not c.strip() for c in colls):
        errors.append(f"{shard_name}[{index}] ({item.get('term')}): collocations must have 2-4 non-empty strings")

    dists = item.get("distractors")
    term_norm = str(item.get("term", "")).strip().lower()
    if not isinstance(dists, list) or len(dists) != 3 or any(not isinstance(d, str) or not d.strip() for d in dists):
        errors.append(f"{shard_name}[{index}] ({item.get('term')}): distractors must have exactly 3 non-empty strings")
    else:
        norm_dists = [d.strip().lower() for d in dists]
        if len(set(norm_dists)) != 3:
            errors.append(f"{shard_name}[{index}] ({item.get('term')}): distractors must be 3 unique strings")
        if term_norm in norm_dists:
            errors.append(f"{shard_name}[{index}] ({item.get('term')}): distractors must NOT include term")

    return errors


def validate_and_compile(shards_dir: Path = VOCAB_SHARDS_DIR, db_path: Path = VOCAB_DB_PATH) -> int:
    topics_dir = shards_dir / "topics"
    phrases_dir = shards_dir / "phrases"
    shard_files = sorted(topics_dir.glob("*.json")) + sorted(phrases_dir.glob("*.json"))

    if not shard_files:
        print(f"ERROR: No JSON shards found under {shards_dir}")
        return 1

    seen_terms: dict[str, str] = {}
    all_valid_items: list[dict] = []
    total_errors = 0
    total_duplicates = 0
    summary_rows: list[tuple[str, str, int, int, int]] = []
    all_error_messages: list[str] = []

    for sf in shard_files:
        shard_label = sf.stem
        kind = "phrase" if sf.parent.name == "phrases" else "word"
        shard_dups = 0
        shard_errs = 0
        shard_valid = 0

        try:
            raw = json.loads(sf.read_text(encoding="utf-8"))
        except Exception as exc:
            all_error_messages.append(f"{sf.name}: JSON parse error: {exc}")
            total_errors += 1
            summary_rows.append((shard_label, kind, 0, 0, 1))
            continue

        if not isinstance(raw, list):
            all_error_messages.append(f"{sf.name}: top-level JSON must be an array")
            total_errors += 1
            summary_rows.append((shard_label, kind, 0, 0, 1))
            continue

        for idx, entry in enumerate(raw):
            errs = validate_entry(entry, sf.name, idx)
            if errs:
                shard_errs += len(errs)
                total_errors += len(errs)
                all_error_messages.extend(errs)
                continue

            norm = entry["term"].strip().lower()
            if norm in seen_terms:
                shard_dups += 1
                total_duplicates += 1
                all_error_messages.append(
                    f"{sf.name}[{idx}]: duplicate term '{entry['term']}' (already in {seen_terms[norm]})"
                )
                continue

            seen_terms[norm] = sf.name
            all_valid_items.append(entry)
            shard_valid += 1

        summary_rows.append((shard_label, kind, shard_valid, shard_dups, shard_errs))

    print("\n" + "=" * 78)
    print(f"{'Topic / Phrase Pack':<32} | {'Type':<7} | {'Verified':>8} | {'Dups':>5} | {'Errors':>6}")
    print("-" * 78)
    for label, kind, valid_cnt, dup_cnt, err_cnt in summary_rows:
        print(f"{label:<32} | {kind:<7} | {valid_cnt:>8} | {dup_cnt:>5} | {err_cnt:>6}")
    print("-" * 78)

    word_total = sum(1 for x in all_valid_items if x["entry_type"] == "word")
    phrase_total = sum(1 for x in all_valid_items if x["entry_type"] == "phrase")
    print(
        f"{'TOTAL':<32} | {'all':<7} | {len(all_valid_items):>8} | {total_duplicates:>5} | {total_errors:>6}"
    )
    print(f"Breakdown: {word_total} verified words (target 5,000) | {phrase_total} verified phrases (target 250)")
    print("=" * 78 + "\n")

    if all_error_messages:
        print("VALIDATION FAILURES (showing up to 30):")
        for msg in all_error_messages[:30]:
            print(f"  - {msg}")
        return 1

    # Compile cleanly into SQLite
    bank = VocabBank(db_path=db_path)
    written = bank.upsert_items(all_valid_items)
    print(f"SUCCESS: Compiled {written} globally unique items into {db_path} with 0 errors and 0 duplicates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(validate_and_compile())
