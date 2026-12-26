"""Unit tests for pure IELTS domain rules (scoring, acoustics, objective grading)."""

from app.domain.acoustics import analyze_speech
from app.domain.grading import grade_objective_question, normalize_answer
from app.domain.scoring import (
    academic_reading_raw_to_band,
    compute_overall_band,
    compute_weighted_writing_band,
    listening_raw_to_band,
    round_ielts_band,
)


def test_official_ielts_band_rounding():
    assert round_ielts_band(6.25) == 6.5
    assert round_ielts_band(6.75) == 7.0
    assert round_ielts_band(6.1) == 6.0
    assert round_ielts_band(6.6) == 6.5
    assert round_ielts_band(9.8) == 9.0
    assert round_ielts_band(-1.0) == 0.0


def test_compute_overall_band():
    # (6.5 + 6.5 + 6.0 + 7.0) / 4 = 6.5
    assert compute_overall_band([6.5, 6.5, 6.0, 7.0]) == 6.5
    # (7.0 + 7.0 + 6.5 + 6.5) / 4 = 6.75 -> 7.0
    assert compute_overall_band([7.0, 7.0, 6.5, 6.5]) == 7.0
    # (6.5 + 6.0 + 6.0 + 6.5) / 4 = 6.25 -> 6.5
    assert compute_overall_band([6.5, 6.0, 6.0, 6.5]) == 6.5


def test_compute_weighted_writing_band():
    # Official 2026 IELTS Writing weighting: (Task1 + 2 * Task2) / 3 rounded to nearest 0.5
    assert compute_weighted_writing_band(6.0, 7.0) == 6.5  # 20/3 = 6.666 -> 6.5
    assert compute_weighted_writing_band(6.5, 7.0) == 7.0  # 20.5/3 = 6.833 -> 7.0
    assert compute_weighted_writing_band(6.0, 7.5) == 7.0  # 21/3 = 7.0
    assert compute_weighted_writing_band(7.0, 6.0) == 6.5  # 19/3 = 6.333 -> 6.5
    assert compute_weighted_writing_band(7.5, 8.0) == 8.0  # 23.5/3 = 7.833 -> 8.0
    assert compute_weighted_writing_band(5.5, 6.5) == 6.0  # 18.5/3 = 6.166 -> 6.0


def test_reading_and_listening_band_tables():
    assert academic_reading_raw_to_band(39, 40) == 9.0
    assert academic_reading_raw_to_band(30, 40) == 7.0
    assert academic_reading_raw_to_band(23, 40) == 6.0
    assert academic_reading_raw_to_band(0, 40) == 0.0
    assert listening_raw_to_band(35, 40) == 8.0
    assert listening_raw_to_band(32, 40) == 7.5
    # Scaled mini-test: 10/13 ≈ 31/40 -> Band 7.0
    assert academic_reading_raw_to_band(10, 13) == 7.0


def test_acoustic_speech_analyzer():
    transcript = "Um I think like technology is is very useful, you know, in daily life."
    timestamps = [
        {"word": "Um", "start": 0.0, "end": 0.3, "probability": 0.85},
        {"word": "I", "start": 2.1, "end": 2.3, "probability": 0.95},  # 1.8s pause!
        {"word": "think", "start": 2.4, "end": 2.8, "probability": 0.92},
    ]
    metrics = analyze_speech(transcript, duration_seconds=6.0, word_timestamps=timestamps)
    assert metrics.word_count == 14
    assert metrics.words_per_minute == 140.0
    assert metrics.filler_count >= 3  # um, like, you know
    assert metrics.repetition_count == 1  # "is is"
    assert metrics.long_pause_count == 1
    assert metrics.max_pause_seconds == 1.8
    assert metrics.avg_word_confidence is not None and 0.85 <= metrics.avg_word_confidence <= 0.95


def test_objective_question_grading_and_uk_us_spelling():
    assert normalize_answer("  Colour! ") == "color"
    assert grade_objective_question("false", ["FALSE"], "TFNG") is True
    assert grade_objective_question("NG", ["NOT GIVEN"], "TFNG") is True
    assert grade_objective_question("centre", ["center"], "FILL_BLANK") is True
    assert grade_objective_question("fifteen", ["15"], "FILL_BLANK") is True
    assert grade_objective_question("thirty-eight", ["38"], "FILL_BLANK") is True
    assert grade_objective_question("£38", ["38"], "FILL_BLANK") is True
    assert grade_objective_question("a padlock", ["padlock"], "FILL_BLANK") is True
    assert grade_objective_question("4.30", ["4:30"], "FILL_BLANK") is True
    assert grade_objective_question("1,400", ["1400"], "FILL_BLANK") is True
    assert grade_objective_question("", ["TRUE"], "TFNG") is False


def test_a_time_written_with_a_dot_matches_a_time_key_even_on_the_hour():
    from app.domain.grading import grade_objective_question

    for typed, key in (("7.00", "7:00"), ("7:00", "7.00"), ("4.30", "4:30"), ("7.00 pm", "7:00 pm")):
        assert grade_objective_question(typed, [key]), (typed, key)
    for typed, key in (("7.50", "7:00"), ("7", "7:30"), ("35", "3.5")):
        assert not grade_objective_question(typed, [key]), (typed, key)
