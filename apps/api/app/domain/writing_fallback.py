"""Pure, reproducible deterministic offline Writing evaluator (zero random numbers)."""

from __future__ import annotations

import re

from app.application.ports import LineAnnotation, WritingAnnotation, WritingGradeResult
from app.domain.annotations import verify_line_annotations
from app.domain.scoring import round_ielts_band


_COHESIVE_MARKERS = {
    "however",
    "furthermore",
    "moreover",
    "consequently",
    "nevertheless",
    "nonetheless",
    "whereas",
    "although",
    "overall",
    "conversely",
    "therefore",
    "additionally",
    "specifically",
    "ultimately",
    "meanwhile",
    "subsequently",
}

_ACADEMIC_VOCAB = {
    "significant",
    "substantial",
    "consequently",
    "mitigate",
    "exacerbate",
    "sustainable",
    "infrastructure",
    "demographic",
    "proportion",
    "fluctuate",
    "predominantly",
    "notably",
    "comparatively",
    "inevitable",
    "policy",
    "policies",
    "investment",
    "economic",
    "environmental",
    "productivity",
    "efficiency",
    "disparity",
    "allocation",
    "phenomenon",
    "implementation",
    "incentive",
    "regulatory",
    "contemporary",
}

_LEXICAL_UPGRADE_RULES: list[tuple[str, str, str]] = [
    (r"\bvery\s+good\b", "remarkably effective", "Informal intensifier — replace with precise academic collocation."),
    (r"\bvery\s+big\b", "substantial / considerable", "Avoid 'very big' in IELTS Academic Writing."),
    (r"\bvery\s+important\b", "pivotal / paramount", "Overused basic modifier — elevate to Band 8–9 lexis."),
    (r"\ba\s+lot\s+of\b", "a substantial proportion of / numerous", "Informal quantifier — prefer formal academic quantifiers."),
    (r"\bkids\b", "children / adolescents", "Colloquial register — use formal noun in Academic tasks."),
    (r"\bthings\b", "factors / aspects / phenomena", "Vague noun — specify the exact concept."),
    (r"\bstuff\b", "materials / commodities / elements", "Overly casual vocabulary lowers Lexical Resource."),
    (r"\bget\s+better\b", "improve markedly / ameliorate", "Basic phrasal verb — upgrade to precise academic verb."),
    (r"\bgo\s+up\b", "increase steadily / surge", "Informal trend verb — use formal Task 1/2 trend verbs."),
    (r"\bgo\s+down\b", "decline gradually / plummet", "Informal trend verb — use precise quantitative verbs."),
]

_CONTRACTION_RE = re.compile(r"\b(don't|can't|won't|isn't|aren't|doesn't|didn't|it's|that's|there's)\b", re.IGNORECASE)


def deterministic_writing_fallback(
    *,
    task_type: str,
    prompt_text: str,
    essay_text: str,
    word_count: int,
    min_words: int,
) -> tuple[WritingGradeResult, str]:
    """Reproducibly grade an IELTS essay offline when no LLM provider is reachable."""
    cleaned = (essay_text or "").strip()
    words = re.findall(r"[a-zA-Z0-9]+(?:['’-][a-zA-Z0-9]+)*", cleaned.lower())
    unique_words = set(words)
    ttr = len(unique_words) / max(1, len(words))
    avg_word_len = sum(len(w) for w in words) / max(1, len(words))

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+|\n+", cleaned) if p.strip()]
    sentences = [s.strip() for s in re.split(r"[.!?]+", cleaned) if len(s.strip().split()) >= 2]
    avg_sent_len = len(words) / max(1, len(sentences))

    cohesive_hits = sum(1 for w in words if w in _COHESIVE_MARKERS)
    academic_hits = sum(1 for w in unique_words if w in _ACADEMIC_VOCAB)
    long_words = sum(1 for w in unique_words if len(w) >= 8)

    # 1. Task Achievement / Task Response (strict under-length cap)
    length_ratio = word_count / max(1, min_words)
    if length_ratio < 0.6:
        ta_raw = 4.5
    elif length_ratio < 1.0:
        ta_raw = 5.0 if length_ratio < 0.85 else 5.5
    else:
        ta_raw = 6.5
        if len(paragraphs) >= (3 if task_type == "TASK_1" else 4):
            ta_raw += 0.5
        if word_count >= int(min_words * 1.15) and cohesive_hits >= 2:
            ta_raw += 0.5
    ta = round_ielts_band(ta_raw)
    if word_count < min_words:
        ta = min(ta, 5.5)

    # 2. Coherence & Cohesion
    cc_raw = 5.5
    if len(paragraphs) >= 3:
        cc_raw += 0.5
    if len(paragraphs) >= 4:
        cc_raw += 0.5
    if cohesive_hits >= 2:
        cc_raw += 0.5
    if cohesive_hits >= 5 and len(paragraphs) >= 3:
        cc_raw += 0.5
    if len(paragraphs) <= 1 and word_count >= 120:
        cc_raw -= 0.5
    cc = round_ielts_band(min(8.0, cc_raw))

    # 3. Lexical Resource
    lr_raw = 5.5
    if ttr >= 0.48:
        lr_raw += 0.5
    if ttr >= 0.58 and avg_word_len >= 5.0:
        lr_raw += 0.5
    if academic_hits >= 3 or long_words >= 12:
        lr_raw += 0.5
    if academic_hits >= 6 and long_words >= 20:
        lr_raw += 0.5
    lr = round_ielts_band(min(8.0, lr_raw))

    # 4. Grammatical Range & Accuracy
    gra_raw = 5.5
    if 14.0 <= avg_sent_len <= 26.0:
        gra_raw += 1.0
    elif 10.0 <= avg_sent_len < 14.0:
        gra_raw += 0.5
    complex_markers = len(re.findall(r"\b(although|whereas|while|which|whose|despite|unless|provided that)\b", cleaned, re.IGNORECASE))
    if complex_markers >= 2:
        gra_raw += 0.5
    if complex_markers >= 4:
        gra_raw += 0.5

    annotations: list[WritingAnnotation] = []
    # Lexical upgrade detection
    for pattern, replacement, issue in _LEXICAL_UPGRADE_RULES:
        m = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if m:
            annotations.append(
                WritingAnnotation(
                    original=m.group(0),
                    issue=issue,
                    suggestion=replacement,
                    category="Vocabulary",
                )
            )
            if len(annotations) >= 4:
                break

    # Grammar / register checks
    if re.search(r"(?<![A-Za-z0-9])i(?=(?:\s|$|[.,!?;:]|['’](?:m|ve|ll|d)\b))", cleaned):
        gra_raw -= 0.5
        annotations.append(
            WritingAnnotation(
                original="lowercase 'i'",
                issue="First-person pronoun must always be capitalized.",
                suggestion="Capitalize 'I' throughout.",
                category="Grammar",
            )
        )
    contraction_match = _CONTRACTION_RE.search(cleaned)
    if contraction_match:
        annotations.append(
            WritingAnnotation(
                original=contraction_match.group(0),
                issue="Contractions lower formal academic tone in IELTS essays/reports.",
                suggestion="Write out the full uncontracted form (e.g., 'do not', 'cannot', 'it is').",
                category="Grammar",
            )
        )
    if avg_sent_len > 32.0:
        gra_raw -= 0.5
        annotations.append(
            WritingAnnotation(
                original=f"Average sentence length ({avg_sent_len:.1f} words)",
                issue="Overly long run-on sentences reduce clarity and punctuation accuracy.",
                suggestion="Break complex chains into balanced 16–24 word sentences using clear subordination.",
                category="Grammar",
            )
        )

    gra = round_ielts_band(max(4.0, min(8.0, gra_raw)))

    # Paragraph structure feedback
    target_paras = "3–4 paragraphs (Introduction, Overview, and 1–2 Body Data paragraphs)" if task_type == "TASK_1" else "4–5 paragraphs (Introduction with clear thesis, 2 Body paragraphs with examples, and Conclusion)"
    if len(paragraphs) <= 1:
        para_fb = f"Single block detected (1 paragraph). Split your response into {target_paras} to earn Band 7+ in Coherence & Cohesion."
    elif len(paragraphs) < (3 if task_type == "TASK_1" else 4):
        para_fb = f"{len(paragraphs)} paragraphs detected. Expand into {target_paras} so each central idea has its own clear topic sentence."
    else:
        para_fb = f"Good visual paragraphing ({len(paragraphs)} paragraphs detected). Ensure each body paragraph opens with a clear topic sentence and links directly back to the prompt."

    strengths: list[str] = []
    improvements: list[str] = []

    if word_count >= min_words:
        strengths.append(f"Meets official IELTS length target ({word_count} / {min_words} words).")
    else:
        improvements.append(
            f"Under-length penalty active ({word_count} / {min_words} words): expand by at least {min_words - word_count} words to lift Task Achievement above Band 5.5."
        )

    if len(paragraphs) >= (3 if task_type == "TASK_1" else 4):
        strengths.append(f"Clear multi-paragraph organization ({len(paragraphs)} paragraphs).")
    else:
        improvements.append(f"Restructure into {target_paras}.")

    if cohesive_hits >= 2:
        strengths.append(f"Uses explicit academic linking devices ({cohesive_hits} cohesive markers detected).")
    else:
        improvements.append("Integrate higher-band discourse markers (e.g., 'consequently', 'whereas', 'nevertheless') to connect arguments smoothly.")

    if academic_hits >= 3 or ttr >= 0.52:
        strengths.append(f"Solid lexical variety ({int(ttr * 100)}% unique-word ratio, {long_words} advanced-length terms).")
    else:
        improvements.append("Reduce word repetition by using precise Band 8–9 synonyms and academic collocations.")

    if complex_markers < 2:
        improvements.append("Add complex grammatical structures (concessive 'although/whereas' clauses, relative clauses, and passive voice where appropriate).")

    if not strengths:
        strengths.append("Attempted to address the prompt directly with recognizable English syntax.")

    if not annotations:
        annotations.append(
            WritingAnnotation(
                original="General lexical & syntactic density",
                issue="Offline heuristic check cannot inspect nuanced semantic collocations deeply.",
                suggestion="Connect a free Gemini/Groq/OpenRouter key or local Ollama in Settings for line-by-line semantic rewrites.",
                category="Task",
            )
        )

    # Tailored Band 8.5-9.0 structural upgrade sample (non-random, derived from prompt & task type)
    prompt_lines = [ln.strip() for ln in (prompt_text or "").splitlines() if ln.strip()]
    topic_hint = prompt_lines[0][:180] if prompt_lines else "the given IELTS topic"
    if task_type == "TASK_1":
        band8_rewrite = (
            f"Overall, the visual data regarding \"{topic_hint}\" reveals a pronounced structural shift across the observed categories. "
            "Most notably, the leading category expanded substantially over the timeframe, whereas traditional alternatives experienced a steady, measurable decline. "
            "Examining the figures in closer detail, the disparity between the highest and lowest proportions widened considerably, underscoring a clear long-term divergence. "
            "(Deterministic offline structural model — configure free Gemini/Groq in Settings for a full custom rewrite of your exact draft.)"
        )
    else:
        band8_rewrite = (
            f"Regarding the debate that \"{topic_hint}\", a balanced assessment indicates that while immediate practical pressures warrant attention, sustainable long-term policy requires addressing underlying structural causes. "
            "Proponents of targeted intervention rightly emphasize measurable efficiency gains; nevertheless, without equitable implementation and public accountability, short-term reforms frequently yield unintended disparities. "
            "Consequently, combining evidence-based regulation with long-term investment represents the most resilient path forward. "
            "(Deterministic offline structural model — configure free Gemini/Groq in Settings for a full custom rewrite of your exact essay.)"
        )

    summary = (
        f"[Deterministic Offline Fallback — AI provider unreachable] Evaluated {word_count} words across {len(paragraphs)} paragraph(s) "
        f"({len(sentences)} sentences, {int(ttr * 100)}% lexical diversity, {cohesive_hits} cohesive linkers). "
        + (
            f"Task Achievement was strictly capped at Band {ta:.1f} because the essay is under the {min_words}-word IELTS minimum."
            if word_count < min_words
            else f"Length target met ({word_count}/{min_words} words); connect free Gemini/Groq/OpenRouter or start Ollama in Settings for deep semantic AI feedback."
        )
    )

    # Build strictly substring-verified line annotations from real matches in essay_text
    raw_line_candidates: list[dict[str, str]] = []
    for a in annotations:
        raw_line_candidates.append(
            {
                "original_excerpt": a.original,
                "issue_type": a.category,
                "explanation": a.issue,
                "suggested_fix": a.suggestion,
                "band9_alternative": a.suggestion,
            }
        )
    # Also detect long unpunctuated clause or repetitive sentence opener verbatim
    for sent in sentences:
        if len(sent.split()) > 34:
            raw_line_candidates.append(
                {
                    "original_excerpt": sent[:120],
                    "issue_type": "coherence",
                    "explanation": "Very long sentence (>34 words) reduces readability and clause control.",
                    "suggested_fix": "Split into two crisp sentences connected with a logical transition.",
                    "band9_alternative": "Break into a concise main claim followed by a supporting concessive clause.",
                }
            )
            break
    verified_lines = verify_line_annotations(essay_text, raw_line_candidates)

    grade = WritingGradeResult(
        task_achievement=ta,
        coherence_cohesion=cc,
        lexical_resource=lr,
        grammatical_range=gra,
        summary_feedback=summary,
        strengths=strengths[:5],
        improvements=improvements[:5],
        annotations=annotations[:8],
        line_annotations=[LineAnnotation(**la) for la in verified_lines],
        band8_rewrite=band8_rewrite,
        band9_model_rewrite=band8_rewrite,
        paragraph_feedback=para_fb,
        model_used="deterministic-writing-rubric-v1",
        provider_used="deterministic_offline",
    )
    return grade, "deterministic_offline_fallback"
