"""Pure deterministic acoustic & fluency analyzer for IELTS Speaking turns."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field


_SPEECH_WORD_RE = re.compile(r"[a-zA-Z0-9]+(?:['’][a-zA-Z0-9]+)*")


SINGLE_FILLERS = {"um", "uh", "er", "ah", "hmm", "like", "actually", "basically"}
PHRASE_FILLERS = ("you know", "sort of", "kind of", "i mean")


@dataclass(frozen=True)
class SpeechMetrics:
    word_count: int
    words_per_minute: float | None
    filler_count: int
    filler_breakdown: dict[str, int] = field(default_factory=dict)
    long_pause_count: int = 0
    max_pause_seconds: float = 0.0
    lexical_diversity_ratio: float = 0.0
    repetition_count: int = 0
    avg_word_confidence: float | None = None

    def to_dict(self) -> dict:
        return {
            "word_count": self.word_count,
            "words_per_minute": self.words_per_minute,
            "filler_count": self.filler_count,
            "filler_breakdown": self.filler_breakdown,
            "long_pause_count": self.long_pause_count,
            "max_pause_seconds": self.max_pause_seconds,
            "lexical_diversity_ratio": self.lexical_diversity_ratio,
            "repetition_count": self.repetition_count,
            "avg_word_confidence": self.avg_word_confidence,
        }


def analyze_speech(
    transcript: str,
    duration_seconds: float | None = None,
    word_timestamps: list[dict] | None = None,
) -> SpeechMetrics:
    """Compute objective, deterministic fluency metrics from transcript & timestamps."""
    cleaned = (transcript or "").strip()
    tokens = _SPEECH_WORD_RE.findall(cleaned.lower())
    word_count = len(tokens)

    # Words per minute
    wpm: float | None = None
    if (
        duration_seconds is not None
        and math.isfinite(duration_seconds)
        and duration_seconds > 0
        and word_count > 0
    ):
        wpm = round((word_count / duration_seconds) * 60.0, 1)

    # Filler detection (phrase fillers first, then single-word fillers)
    lowered = cleaned.lower()
    filler_breakdown: dict[str, int] = {}
    for phrase in PHRASE_FILLERS:
        matches = re.findall(rf"\b{re.escape(phrase)}\b", lowered)
        if matches:
            filler_breakdown[phrase] = len(matches)

    for tok in tokens:
        if tok in SINGLE_FILLERS:
            filler_breakdown[tok] = filler_breakdown.get(tok, 0) + 1

    filler_count = sum(filler_breakdown.values())

    # Immediate word repetition (e.g., "I I think", "the the")
    repetition_count = 0
    for i in range(1, len(tokens)):
        if tokens[i] == tokens[i - 1]:
            repetition_count += 1

    # Lexical diversity (Type-Token Ratio)
    lexical_diversity = round(len(set(tokens)) / word_count, 3) if word_count > 0 else 0.0

    # Long pauses (>1.5s) & word confidence from Whisper timestamps
    long_pause_count = 0
    max_pause = 0.0
    confidences: list[float] = []

    if word_timestamps:
        prev_end: float | None = None
        for item in word_timestamps:
            start = item.get("start")
            end = item.get("end")
            prob = item.get("probability")
            if isinstance(prob, (int, float)):
                confidences.append(float(prob))
            if prev_end is not None and isinstance(start, (int, float)):
                gap = max(0.0, float(start) - prev_end)
                if gap > max_pause:
                    max_pause = gap
                if gap >= 1.5:
                    long_pause_count += 1
            if isinstance(end, (int, float)):
                prev_end = float(end)

    avg_conf = round(sum(confidences) / len(confidences), 3) if confidences else None

    return SpeechMetrics(
        word_count=word_count,
        words_per_minute=wpm,
        filler_count=filler_count,
        filler_breakdown=filler_breakdown,
        long_pause_count=long_pause_count,
        max_pause_seconds=round(max_pause, 2),
        lexical_diversity_ratio=lexical_diversity,
        repetition_count=repetition_count,
        avg_word_confidence=avg_conf,
    )


_LEXICAL_UPGRADE_RULES: list[tuple[str, str]] = [
    ("very good", "'very good' -> 'exceptionally rewarding / second to none'"),
    ("very big", "'very big' -> 'substantial / formidable / far-reaching'"),
    ("a lot of", "'a lot of' -> 'a considerable number of / an abundance of'"),
    ("good for", "'good for' -> 'conducive to / highly beneficial for'"),
    ("bad for", "'bad for' -> 'detrimental to / counterproductive for'"),
    ("very important", "'very important' -> 'indispensable / of paramount importance'"),
    ("many people", "'many people' -> 'a growing segment of the public / numerous citizens'"),
    ("things", "'things' -> 'aspects / factors / daily commitments'"),
    ("nice", "'nice' -> 'inviting / refreshingly calm / well-crafted'"),
    ("hard to", "'hard to' -> 'notoriously challenging to / a tough nut to crack'"),
]

_COMPLEX_MARKERS = {
    "although",
    "whereas",
    "however",
    "nevertheless",
    "because",
    "while",
    "unless",
    "which",
    "who",
    "despite",
    "consequently",
    "furthermore",
}


def deterministic_speaking_fallback(
    *,
    part: int,
    question_text: str,
    transcript: str,
    metrics: dict,
    input_mode: str = "audio",
) -> dict:
    """Reproducible, non-random fallback evaluator when local Ollama is offline."""
    from app.domain.annotations import verify_line_annotations
    from app.domain.scoring import round_ielts_band

    wc = int(metrics.get("word_count", 0))
    wpm = metrics.get("words_per_minute")
    fillers = int(metrics.get("filler_count", 0))
    reps = int(metrics.get("repetition_count", 0))
    ttr = float(metrics.get("lexical_diversity_ratio", 0.0))

    lowered = transcript.lower()
    tokens = _SPEECH_WORD_RE.findall(lowered)
    sentences = [s.strip() for s in re.split(r"[.!?]+", transcript) if s.strip()]
    complex_hits = sum(1 for tok in tokens if tok in _COMPLEX_MARKERS)

    # Target minimum word count per IELTS Speaking part
    part_target = 120 if part == 2 else (45 if part == 3 else 25)
    length_ratio = min(1.0, wc / part_target)

    # 1. Fluency & Coherence (deterministic from real length, WPM, fillers, repetitions)
    fc = 5.0 + (2.0 * length_ratio)
    if wpm is not None and 115 <= wpm <= 165:
        fc += 0.5
    elif wpm is not None and (wpm < 85 or wpm > 195):
        fc -= 0.5
    if fillers >= 4:
        fc -= 0.5
    if reps >= 2:
        fc -= 0.5
    fc = round_ielts_band(min(8.0, max(4.0, fc)))

    # 2. Lexical Resource (deterministic from real TTR, average word length, Band 6 habits)
    avg_len = (sum(len(t) for t in tokens) / len(tokens)) if tokens else 0.0
    lr = 5.0 + (1.5 if ttr >= 0.65 else (1.0 if ttr >= 0.55 else 0.5))
    if avg_len >= 5.0:
        lr += 0.5
    if wc >= part_target:
        lr += 0.5
    lr = round_ielts_band(min(8.0, max(4.0, lr)))

    # 3. Grammatical Range & Accuracy (complex clause markers + basic surface checks)
    gra = 5.0 + (1.5 if complex_hits >= 2 else (1.0 if complex_hits == 1 else 0.5))
    if len(sentences) >= 2:
        gra += 0.5
    if reps >= 2:
        gra -= 0.5
    gra = round_ielts_band(min(8.0, max(4.0, gra)))

    # 4. Pronunciation / Delivery Estimate (honestly anchored to pacing/clarity; never fabricated)
    pron = round_ielts_band(min(7.5, max(4.5, (fc + 6.0) / 2.0)))

    # Lexical upgrades matched directly from the student's transcript (whole-word boundaries)
    matched_lexical_rules = [
        (phrase, msg)
        for phrase, msg in _LEXICAL_UPGRADE_RULES
        if re.search(rf"\b{re.escape(phrase)}\b", lowered)
    ]
    lexical_upgrades = [msg for _, msg in matched_lexical_rules][:4]
    if not lexical_upgrades:
        lexical_upgrades = [
            "Add natural spoken discourse markers (e.g., 'to be perfectly candid', 'having said that', 'in the long run').",
            "Pair key nouns with Band 8–9 collocations rather than single generic adjectives.",
        ]

    # Grammar diagnostics detected directly from the transcript
    grammar_corrections: list[str] = []
    if re.search(r"\bi\b", transcript):
        grammar_corrections.append("Capitalize the pronoun 'I' consistently across your response.")
    if reps > 0:
        grammar_corrections.append(
            f"Detected {reps} immediate word repetition(s); pause briefly to plan clauses instead of repeating words."
        )
    if complex_hits == 0:
        grammar_corrections.append(
            "Use subordinating linkers ('although', 'whereas', 'because', 'which') to show Band 7.5+ complex sentence range."
        )
    if wc < part_target:
        grammar_corrections.append(
            f"Part {part} answers benefit from fuller development ({wc} words spoken vs ~{part_target}+ word target)."
        )

    wpm_str = f"{wpm} WPM" if wpm is not None else "text input mode"
    feedback = (
        f"[Deterministic Offline Audit] You produced {wc} words ({wpm_str}) with {fillers} filler(s), "
        f"{reps} immediate repetition(s), and {round(ttr * 100)}% lexical diversity. "
        + (
            "Start local Ollama to enable full semantic Band 0–9 examiner critique and custom rewrites."
        )
    )

    pron_note = (
        "Deterministic offline fallback: estimated from measured WPM pacing and speech-recognition transcript clarity (Ollama offline; raw audio phonemes not analyzed)."
        if input_mode == "audio"
        else "Deterministic offline fallback (text mode): pronunciation cannot be heard; score reflects phrasing clarity only."
    )

    core_idea = transcript.strip().rstrip(".!?")
    if len(core_idea) > 1 and not re.match(r"^I(?:\b|['’])", core_idea):
        rendered_idea = core_idea[0].lower() + core_idea[1:]
    else:
        rendered_idea = core_idea
    suggested = (
        f"To be perfectly candid, {rendered_idea}. "
        "Having said that, looking at the broader picture, this really shapes my daily routine in the long run "
        "because it strikes a healthy balance between efficiency and personal enjoyment."
    )

    # Build strictly substring-verified inline annotations directly from transcript
    raw_line_candidates: list[dict[str, str]] = []
    for phrase, msg in matched_lexical_rules:
        alt = msg.split("->", 1)[1].strip().strip("'") if "->" in msg else msg
        raw_line_candidates.append(
            {
                "original_excerpt": phrase,
                "issue_type": "lexical",
                "explanation": "Basic Band 6 phrasing lowers Lexical Resource precision.",
                "suggested_fix": alt,
                "band9_alternative": alt,
            }
        )
    for filler_word in list(metrics.get("filler_breakdown", {}).keys())[:3]:
        raw_line_candidates.append(
            {
                "original_excerpt": filler_word,
                "issue_type": "coherence",
                "explanation": "Spoken hesitation filler breaks fluency rhythm.",
                "suggested_fix": "Pause briefly or use a natural discourse marker ('to be candid', 'in fact').",
                "band9_alternative": "To be perfectly candid,",
            }
        )
    rep_match = re.search(r"\b([a-zA-Z']+)\s+\1\b", transcript, flags=re.IGNORECASE)
    if rep_match:
        raw_line_candidates.append(
            {
                "original_excerpt": rep_match.group(0),
                "issue_type": "grammar",
                "explanation": "Immediate word repetition signals hesitation.",
                "suggested_fix": rep_match.group(1),
                "band9_alternative": rep_match.group(1),
            }
        )
    verified_lines = verify_line_annotations(transcript, raw_line_candidates)

    return {
        "fluency_coherence": fc,
        "lexical_resource": lr,
        "grammatical_range": gra,
        "pronunciation_estimated": pron,
        "feedback": feedback,
        "lexical_upgrades": lexical_upgrades,
        "grammar_corrections": grammar_corrections,
        "line_annotations": verified_lines,
        "pronunciation_note": pron_note,
        "suggested_answer": suggested,
        "band9_model_rewrite": suggested,
        "evaluation_mode": "deterministic_offline_fallback",
        "model_used": "deterministic_offline_fallback",
    }
