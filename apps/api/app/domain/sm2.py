"""Pure SuperMemo SM-2 spaced repetition & deterministic lexical production analyzer."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class SM2Result:
    status: str  # new | learning | review | mastered
    ease_factor: float
    interval_days: int
    repetitions: int
    lapses: int
    next_review_at: str
    last_recall_score: int


def compute_sm2(
    *,
    quality: int,
    ease_factor: float = 2.5,
    interval_days: int = 0,
    repetitions: int = 0,
    lapses: int = 0,
    now: datetime | None = None,
) -> SM2Result:
    """Apply standard SuperMemo SM-2 spaced repetition algorithm (quality 0..5)."""
    q = max(0, min(5, int(quality)))
    raw_ef = float(ease_factor) if ease_factor is not None else 2.5
    ef = 2.5 if (not math.isfinite(raw_ef) or raw_ef <= 0) else max(1.3, raw_ef)
    reps = max(0, int(repetitions))
    cur_interval = max(0, int(interval_days))
    cur_lapses = max(0, int(lapses))
    if now is None:
        ts = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        ts = now.replace(tzinfo=timezone.utc)
    else:
        ts = now.astimezone(timezone.utc)

    if q < 3:
        # Failed recall: reset repetitions and schedule soon
        reps = 0
        cur_lapses += 1
        new_interval = 1
        status = "learning"
    else:
        if reps == 0:
            new_interval = 1
        elif reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(cur_interval * ef))
        reps += 1
        if new_interval >= 21 and reps >= 4:
            status = "mastered"
        elif reps >= 2:
            status = "review"
        else:
            status = "learning"

    # Update ease factor per official SM-2 formula (minimum floor 1.3)
    ef = ef + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    ef = round(max(1.3, ef), 3)

    next_dt = ts + timedelta(days=new_interval)
    return SM2Result(
        status=status,
        ease_factor=ef,
        interval_days=new_interval,
        repetitions=reps,
        lapses=cur_lapses,
        next_review_at=next_dt.isoformat(),
        last_recall_score=q,
    )


def estimate_vocab_band(correct: int, total: int) -> float:
    """Deterministic IELTS lexical band estimate from test accuracy."""
    if total <= 0:
        return 0.0
    ratio = max(0.0, min(1.0, correct / total))
    if ratio >= 0.95:
        return 9.0
    if ratio >= 0.88:
        return 8.5
    if ratio >= 0.80:
        return 8.0
    if ratio >= 0.70:
        return 7.5
    if ratio >= 0.60:
        return 7.0
    if ratio >= 0.50:
        return 6.5
    if ratio >= 0.40:
        return 6.0
    if ratio >= 0.25:
        return 5.5
    return 5.0


def deterministic_active_check(
    *,
    term: str,
    pos: str,
    collocations: list[str],
    writing_example: str,
    bn_meaning: str,
    user_sentence: str,
) -> dict:
    """Honest, transparent deterministic check when local LLM is offline."""
    sentence = (user_sentence or "").strip()
    words = re.findall(r"[a-zA-Z0-9]+(?:['’-][a-zA-Z0-9]+)*", sentence)
    word_count = len(words)
    lowered = sentence.lower()
    target_lower = (term or "").strip().lower()

    # Check exact or basic inflected stem match (e.g. mitigate -> mitigates/mitigated/mitigating)
    if target_lower:
        stem = target_lower[:-1] if len(target_lower) > 5 and target_lower.endswith("e") else target_lower
        exact_used = re.search(rf"\b{re.escape(target_lower)}\b", lowered) is not None
        inflected_used = (
            exact_used
            or re.search(rf"\b{re.escape(stem)}(?:s|es|ed|d|ing|ly|ness|tion|ity)?\b", lowered) is not None
        )
    else:
        exact_used = False
        inflected_used = False

    matched_collocations = [c for c in collocations if c and c.strip() and c.strip().lower() in lowered]
    has_terminal_punct = sentence.endswith((".", "!", "?"))
    starts_capital = bool(sentence) and sentence[0].isupper()

    issues: list[str] = []
    strengths: list[str] = []

    if not inflected_used:
        issues.append(f"Target term '{term}' was not detected in your sentence.")
    else:
        strengths.append(f"Used target term '{term}' directly in context.")

    if word_count < 8:
        issues.append("Sentence is too short (<8 words) to demonstrate Band 8+ lexical control.")
    elif word_count >= 12:
        strengths.append(f"Good sentence depth ({word_count} words) suitable for IELTS Band 8+ context.")

    if matched_collocations:
        strengths.append(f"Natural collocation matched: {', '.join(matched_collocations)}.")
    elif collocations:
        issues.append(f"Try pairing '{term}' with a Band 8–9 collocation such as '{collocations[0]}'.")

    if not starts_capital or not has_terminal_punct:
        issues.append("Check sentence mechanics: start with a capital letter and end with punctuation.")

    score = 5.0
    if inflected_used:
        score += 1.5
    if word_count >= 10:
        score += 0.5
    if matched_collocations:
        score += 1.0
    if starts_capital and has_terminal_punct:
        score += 0.5
    score = min(8.5, score) if inflected_used else 4.5

    return {
        "evaluation_mode": "deterministic_fallback",
        "term_used": inflected_used,
        "matched_collocations": matched_collocations,
        "word_count": word_count,
        "estimated_usage_band": score,
        "strengths": strengths,
        "issues": issues,
        "band9_polish": writing_example,
        "bn_tip": f"‘{term}’ ({bn_meaning}) শব্দটি সাধারণত {pos} হিসেবে ব্যবহৃত হয়। Band 8–9 পেতে '{collocations[0] if collocations else term}'-এর মতো স্বাভাবিক কলোকেশন ব্যবহার করুন।",
    }
