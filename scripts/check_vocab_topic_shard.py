"""Strict quality gate for a single Band 8-9 Vocabulary topic shard.

Usage:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\check_vocab_topic_shard.py environment_climate

Checks (all must pass, exit 0):
  * Valid JSON array with exactly 250 entries
  * Every entry passes validate_entry() from scripts/validate_vocab_db.py
  * entry_type == "word" and topic == <shard_topic>
  * cloze_sentence contains "____" and does NOT leak target term
  * 0 internal duplicates and 0 duplicates against all other shards/phrases in data/vocab/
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

from app.infrastructure.content.vocab_bank import VOCAB_SHARDS_DIR  # noqa: E402
from validate_vocab_db import validate_entry  # noqa: E402


def _collect_other_terms(exclude_path: Path) -> dict[str, str]:
    others: dict[str, str] = {}
    resolved_excl = exclude_path.resolve()
    for folder in (VOCAB_SHARDS_DIR / "topics", VOCAB_SHARDS_DIR / "phrases"):
        if not folder.exists():
            continue
        for sf in sorted(folder.glob("*.json")):
            if sf.resolve() == resolved_excl:
                continue
            try:
                raw = json.loads(sf.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw:
                        if isinstance(item, dict):
                            t = str(item.get("term", "")).strip().lower()
                            if t and t not in others:
                                others[t] = sf.stem
            except Exception:
                continue
    return others


def check_topic_shard(topic: str, expected_count: int = 250) -> list[str]:
    path = VOCAB_SHARDS_DIR / "topics" / f"{topic}.json"
    if not path.exists():
        return [f"{topic}.json: file missing"]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{topic}.json: invalid JSON ({exc})"]
    if not isinstance(raw, list):
        return [f"{topic}.json: root must be a JSON list"]

    errors: list[str] = []
    if len(raw) != expected_count:
        errors.append(f"{topic}.json: expected exactly {expected_count} words, found {len(raw)}")

    other_terms = _collect_other_terms(path)
    seen_local: dict[str, int] = {}

    for idx, item in enumerate(raw):
        errs = validate_entry(item, topic, idx)
        errors.extend(errs)
        if not isinstance(item, dict):
            continue
        if item.get("entry_type") != "word":
            errors.append(f"{topic}[{idx}]: entry_type must be 'word'")
        if item.get("topic") != topic:
            errors.append(f"{topic}[{idx}]: topic must be '{topic}', got '{item.get('topic')}'")
        term = str(item.get("term", "")).strip()
        term_norm = term.lower()
        if not term_norm:
            continue
        if term_norm in seen_local:
            errors.append(f"{topic}[{idx}] ({term}): duplicate within shard (first at index {seen_local[term_norm]})")
        else:
            seen_local[term_norm] = idx
        if term_norm in other_terms:
            errors.append(f"{topic}[{idx}] ({term}): duplicates existing term in '{other_terms[term_norm]}'")
        cloze = str(item.get("cloze_sentence", ""))
        if re.search(rf"\b{re.escape(term)}\b", cloze, re.IGNORECASE):
            errors.append(f"{topic}[{idx}] ({term}): cloze_sentence leaks target term")

    return errors


def main(argv: list[str]) -> int:
    if not argv:
        print("Usage: check_vocab_topic_shard.py <topic1> [topic2 ...]")
        return 1
    total_err = 0
    for topic in argv:
        errs = check_topic_shard(topic)
        if errs:
            total_err += len(errs)
            print(f"[FAIL] {topic}.json ({len(errs)} errors)")
            for e in errs[:40]:
                print(f"   - {e}")
            if len(errs) > 40:
                print(f"   ... and {len(errs) - 40} more errors")
        else:
            print(f"[PASS] {topic}.json (250 verified unique Band 8-9 words)")
    return 1 if total_err else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
