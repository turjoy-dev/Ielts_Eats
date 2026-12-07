"""Pure IELTS scoring & band conversion rules (zero framework dependencies)."""

from __future__ import annotations

import math
from typing import Iterable


def round_ielts_band(score: float) -> float:
    """Round any raw band score to the official IELTS 0.5-band scale.

    Official IELTS rounding rule:
    - Scores ending in .25 round UP to .5
    - Scores ending in .75 round UP to the next whole band
    - Clamped strictly to [0.0, 9.0]
    """
    val = float(score)
    if math.isnan(val):
        return 0.0
    clamped = max(0.0, min(9.0, val))
    # Multiply by 2, use half-up rounding, then divide by 2
    doubled = clamped * 2.0
    rounded = math.floor(doubled + 0.5 + 1e-9) / 2.0
    return min(9.0, max(0.0, rounded))


def compute_overall_band(criterion_scores: Iterable[float]) -> float:
    """Compute official IELTS overall band from criterion or module scores."""
    scores = [float(s) for s in criterion_scores]
    if not scores or any(math.isnan(s) for s in scores):
        return 0.0
    mean = sum(scores) / len(scores)
    return round_ielts_band(mean)


def compute_weighted_writing_band(task1_band: float, task2_band: float) -> float:
    """Compute official 2026 IELTS Writing Overall Band: 1/3 Task 1 + 2/3 Task 2, rounded to nearest 0.5."""
    t1_raw = float(task1_band)
    t2_raw = float(task2_band)
    if math.isnan(t1_raw) or math.isnan(t2_raw):
        return 0.0
    t1 = max(0.0, min(9.0, t1_raw))
    t2 = max(0.0, min(9.0, t2_raw))
    weighted = (t1 + 2.0 * t2) / 3.0
    return round_ielts_band(weighted)


def _scale_to_40(correct: int, total: int) -> int:
    if total <= 0:
        return 0
    clamped = max(0, min(correct, total))
    if total == 40:
        return clamped
    return int(round((clamped / total) * 40))


# Official Academic Reading 40-question conversion thresholds (min_correct, band)
_ACADEMIC_READING_TABLE: list[tuple[int, float]] = [
    (39, 9.0),
    (37, 8.5),
    (35, 8.0),
    (33, 7.5),
    (30, 7.0),
    (27, 6.5),
    (23, 6.0),
    (19, 5.5),
    (15, 5.0),
    (13, 4.5),
    (10, 4.0),
    (8, 3.5),
    (6, 3.0),
    (4, 2.5),
    (1, 2.0),
]

# Official Listening 40-question conversion thresholds (min_correct, band)
_LISTENING_TABLE: list[tuple[int, float]] = [
    (39, 9.0),
    (37, 8.5),
    (35, 8.0),
    (32, 7.5),
    (30, 7.0),
    (26, 6.5),
    (23, 6.0),
    (18, 5.5),
    (16, 5.0),
    (13, 4.5),
    (10, 4.0),
    (8, 3.5),
    (6, 3.0),
    (4, 2.5),
    (1, 2.0),
]


def academic_reading_raw_to_band(correct: int, total: int = 40) -> float:
    """Convert raw Academic Reading score to official IELTS Band (0.0-9.0)."""
    scaled = _scale_to_40(correct, total)
    for threshold, band in _ACADEMIC_READING_TABLE:
        if scaled >= threshold:
            return band
    return 0.0


def listening_raw_to_band(correct: int, total: int = 40) -> float:
    """Convert raw Listening score to official IELTS Band (0.0-9.0)."""
    scaled = _scale_to_40(correct, total)
    for threshold, band in _LISTENING_TABLE:
        if scaled >= threshold:
            return band
    return 0.0
