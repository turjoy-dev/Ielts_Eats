"""Strict automated quality validator gate for generated & imported IELTS tests."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.grading import normalize_answer


PLACEHOLDER_RE = re.compile(
    r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder|coming soon|insert here|sample text)\b",
    re.IGNORECASE,
)
RAW_IMG_RE = re.compile(r"<img\b|!\[[^\]]*\]\(", re.IGNORECASE)
VALID_OBJECTIVE_TYPES = {"TFNG", "YNNG", "MCQ", "FILL_BLANK", "MATCHING_HEADINGS", "SHORT_ANSWER"}


@dataclass(frozen=True)
class ValidationReport:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "stats": self.stats,
        }


def _answer_in_source_text(accepted_answers: list[str], source_text: str) -> bool:
    """Verify at least one accepted answer appears verbatim (or number-normalized) in source text."""
    lower_src = source_text.lower()
    norm_src = normalize_answer(source_text)
    for ans in accepted_answers:
        raw = str(ans).strip().lower()
        if not raw:
            continue
        if raw in lower_src:
            return True
        norm_ans = normalize_answer(raw)
        if norm_ans and norm_ans in norm_src:
            return True
    return False


def validate_generated_test(
    module: str,
    data: dict[str, Any],
    *,
    strict_academic_length: bool = False,
    existing_speaking_questions: set[str] | None = None,
) -> ValidationReport:
    """Validate any Reading, Listening, Writing, or Speaking test before saving to question_bank.db."""
    mod = (module or "").strip().lower()
    if not isinstance(data, dict):
        return ValidationReport(valid=False, errors=["Test payload must be a JSON object."])

    if mod == "reading":
        return _validate_reading(data, strict_academic_length=strict_academic_length)
    if mod == "listening":
        return _validate_listening(data)
    if mod == "writing":
        return _validate_writing(data)
    if mod == "speaking":
        return _validate_speaking(data, existing_questions=existing_speaking_questions or set())
    return ValidationReport(valid=False, errors=[f"Unsupported module '{module}'."])


def _validate_reading(data: dict[str, Any], *, strict_academic_length: bool) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    title = str(data.get("title", "")).strip()
    if len(title) < 4 or PLACEHOLDER_RE.search(title):
        errors.append("Reading test title is missing or contains placeholder text.")

    passages = data.get("passages")
    if not isinstance(passages, list) or len(passages) not in (1, 3):
        errors.append(
            f"Reading test must contain 1 passage (Part Drill) or 3 passages (Full Exam); found {len(passages) if isinstance(passages, list) else 0}."
        )
        return ValidationReport(valid=False, errors=errors)

    seen_prompts: set[str] = set()
    q_numbers: list[int] = []
    total_words = 0

    for p_idx, p in enumerate(passages, start=1):
        if not isinstance(p, dict):
            errors.append(f"Passage {p_idx} is not a valid object.")
            continue
        paras = p.get("paragraphs")
        if not isinstance(paras, list) or len(paras) < 1:
            errors.append(f"Passage {p_idx}: must contain labeled paragraphs (A-F).")
            continue

        labels = [str(pr.get("label", "")).strip() for pr in paras if isinstance(pr, dict)]
        if len(labels) != len(paras) or len(set(labels)) != len(labels) or not all(labels):
            errors.append(f"Passage {p_idx}: paragraph labels must be unique and non-empty.")
        if any(not str(pr.get("text", "")).strip() for pr in paras if isinstance(pr, dict)):
            errors.append(f"Passage {p_idx}: every paragraph must contain non-empty text.")

        full_text = " ".join(str(pr.get("text", "")).strip() for pr in paras if isinstance(pr, dict))
        wc = len(re.findall(r"\b[\w'-]+\b", full_text))
        total_words += wc

        if PLACEHOLDER_RE.search(full_text) or RAW_IMG_RE.search(full_text):
            errors.append(f"Passage {p_idx}: placeholder or broken image tag detected.")
        if strict_academic_length:
            if len(paras) < 5:
                errors.append(f"Passage {p_idx}: academic open-source passage requires at least 5 paragraphs (A-F); found {len(paras)}.")
            if wc < 550:
                errors.append(f"Passage {p_idx}: too short ({wc} words; academic IELTS passages require 700-950 words, min 550).")
        elif wc < 40:
            errors.append(f"Passage {p_idx}: passage text too short ({wc} words; minimum 40 words).")
        elif wc < 550:
            warnings.append(f"Passage {p_idx}: short study drill ({wc} words; full IELTS Academic passages are 700-950 words).")

        questions = p.get("questions")
        if not isinstance(questions, list) or len(questions) < 1:
            errors.append(f"Passage {p_idx}: must contain at least 1 question.")
            continue

        for q in questions:
            if not isinstance(q, dict):
                errors.append(f"Passage {p_idx}: malformed question object.")
                continue
            num = q.get("number")
            if isinstance(num, bool) or not isinstance(num, int) or num < 1:
                errors.append(f"Passage {p_idx}: question missing positive integer 'number'.")
            else:
                q_numbers.append(num)

            qtype = str(q.get("type", "")).upper()
            if qtype not in VALID_OBJECTIVE_TYPES:
                errors.append(f"Reading Q{num}: invalid question type '{qtype}'.")

            prompt = str(q.get("prompt", "")).strip()
            if len(prompt) < 8 or PLACEHOLDER_RE.search(prompt):
                errors.append(f"Reading Q{num}: prompt is too short or contains placeholder text.")
            norm_p = prompt.lower()
            if norm_p in seen_prompts:
                errors.append(f"Reading Q{num}: duplicate question prompt detected.")
            seen_prompts.add(norm_p)

            acc = q.get("accepted_answers")
            if not isinstance(acc, list) or not acc or not all(str(a).strip() for a in acc):
                errors.append(f"Reading Q{num}: accepted_answers must be a non-empty list.")
                acc = []

            expl = str(q.get("explanation", "")).strip()
            if len(expl) < 8 or PLACEHOLDER_RE.search(expl):
                errors.append(f"Reading Q{num}: missing or placeholder paragraph explanation.")

            if qtype in {"TFNG", "YNNG", "MCQ", "MATCHING_HEADINGS"} and not q.get("options"):
                errors.append(f"Reading Q{num}: '{qtype}' requires non-empty options.")

            if qtype == "FILL_BLANK" and acc and not _answer_in_source_text(acc, full_text):
                errors.append(f"Reading Q{num}: FILL_BLANK answer {acc} does not appear verbatim in Passage {p_idx}.")

    expected_seq = list(range(1, len(q_numbers) + 1))
    if q_numbers != expected_seq:
        errors.append(f"Reading question numbering must be exact 1..{len(q_numbers)}; got {q_numbers[:8]}.")
    if len(passages) == 3 and len(q_numbers) != 40:
        warnings.append(f"3-passage Reading test has {len(q_numbers)} questions (official full exam has 40).")

    return ValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        stats={"passages": len(passages), "questions": len(q_numbers), "word_count": total_words},
    )


def _validate_listening(data: dict[str, Any]) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    title = str(data.get("title", "")).strip()
    if len(title) < 4 or PLACEHOLDER_RE.search(title):
        errors.append("Listening test title is missing or contains placeholder text.")

    sections = data.get("sections")
    if not isinstance(sections, list) or len(sections) not in (1, 4):
        errors.append(
            f"Listening test must contain 1 section (Section Drill) or 4 sections (Full Exam); found {len(sections) if isinstance(sections, list) else 0}."
        )
        return ValidationReport(valid=False, errors=errors)

    seen_prompts: set[str] = set()
    q_numbers: list[int] = []
    total_turns = 0

    for s_idx, sec in enumerate(sections, start=1):
        if not isinstance(sec, dict):
            errors.append(f"Section {s_idx}: invalid section object.")
            continue
        part = sec.get("part")
        if part not in (1, 2, 3, 4):
            errors.append(f"Section {s_idx}: 'part' must be 1, 2, 3, or 4.")

        turns = sec.get("script_turns")
        if not isinstance(turns, list) or len(turns) < 1:
            errors.append(f"Section {s_idx}: script_turns must be non-empty.")
            continue

        speakers = set()
        turn_texts: list[str] = []
        for t_i, turn in enumerate(turns, start=1):
            spk = str(turn.get("speaker", "")).strip() if isinstance(turn, dict) else ""
            txt = str(turn.get("text", "")).strip() if isinstance(turn, dict) else ""
            if not spk or not txt:
                errors.append(f"Section {s_idx} turn {t_i}: missing speaker or text.")
                continue
            if PLACEHOLDER_RE.search(txt):
                errors.append(f"Section {s_idx} turn {t_i}: placeholder detected in script.")
            speakers.add(spk)
            turn_texts.append(txt)
            total_turns += 1

        if part in (1, 3) and len(speakers) < 2:
            warnings.append(f"Section {part}: IELTS Sections 1 & 3 are typically 2+ speaker dialogues (found {len(speakers)} speaker).")

        script_full = " ".join(turn_texts)
        questions = sec.get("questions")
        if not isinstance(questions, list) or len(questions) < 1:
            errors.append(f"Section {s_idx}: must contain at least 1 question.")
            continue

        for q in questions:
            if not isinstance(q, dict):
                errors.append(f"Section {s_idx}: malformed question object.")
                continue
            num = q.get("number")
            if isinstance(num, bool) or not isinstance(num, int) or num < 1:
                errors.append(f"Section {s_idx}: question missing positive integer 'number'.")
            else:
                q_numbers.append(num)

            qtype = str(q.get("type", "")).upper()
            if qtype not in VALID_OBJECTIVE_TYPES:
                errors.append(f"Listening Q{num}: invalid question type '{qtype}'.")

            prompt = str(q.get("prompt", "")).strip()
            if len(prompt) < 8 or PLACEHOLDER_RE.search(prompt):
                errors.append(f"Listening Q{num}: prompt too short or placeholder.")
            if prompt.lower() in seen_prompts:
                errors.append(f"Listening Q{num}: duplicate question prompt.")
            seen_prompts.add(prompt.lower())

            acc = q.get("accepted_answers")
            if not isinstance(acc, list) or not acc or not all(str(a).strip() for a in acc):
                errors.append(f"Listening Q{num}: missing accepted_answers.")
                acc = []

            expl = str(q.get("explanation", "")).strip()
            if len(expl) < 6 or PLACEHOLDER_RE.search(expl):
                errors.append(f"Listening Q{num}: missing transcript explanation.")

            if qtype in {"TFNG", "YNNG", "MCQ", "MATCHING_HEADINGS"} and not q.get("options"):
                errors.append(f"Listening Q{num}: '{qtype}' requires non-empty options.")

            if qtype == "FILL_BLANK" and acc and not _answer_in_source_text(acc, script_full):
                errors.append(f"Listening Q{num}: FILL_BLANK answer {acc} does not appear in Section {s_idx} transcript.")

    expected_seq = list(range(1, len(q_numbers) + 1))
    if q_numbers != expected_seq:
        errors.append(f"Listening question numbering must be exact 1..{len(q_numbers)}; got {q_numbers[:8]}.")

    return ValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        stats={"sections": len(sections), "questions": len(q_numbers), "script_turns": total_turns},
    )


def _validate_writing(data: dict[str, Any]) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    task_type = str(data.get("task_type", "")).upper()
    exam_track = str(data.get("exam_track", "Academic"))
    title = str(data.get("title", "")).strip()
    prompt_text = str(data.get("prompt_text", "")).strip()

    if task_type not in ("TASK_1", "TASK_2"):
        errors.append("Writing task_type must be 'TASK_1' or 'TASK_2'.")
    if exam_track not in ("Academic", "General"):
        errors.append("Writing exam_track must be 'Academic' or 'General'.")
    if len(title) < 4 or PLACEHOLDER_RE.search(title):
        errors.append("Writing prompt title is missing or contains placeholder text.")
    if len(prompt_text) < 30 or PLACEHOLDER_RE.search(prompt_text) or RAW_IMG_RE.search(prompt_text):
        errors.append("Writing prompt_text is too short, contains placeholders, or has broken image tags.")

    if task_type == "TASK_1":
        chart = data.get("chart_data")
        if exam_track == "Academic":
            if not isinstance(chart, dict):
                errors.append("Academic Writing Task 1 requires structured non-empty chart_data (table or process).")
            elif chart.get("type") == "table":
                cols = chart.get("columns", [])
                rows = chart.get("rows", [])
                if not chart.get("caption") or len(cols) < 2 or len(rows) < 2:
                    errors.append("Academic Task 1 table must have caption, >=2 columns, and >=2 rows.")
                else:
                    for idx, r in enumerate(rows):
                        if not isinstance(r, list) or len(r) != len(cols) or not all(str(c).strip() for c in r):
                            errors.append(f"Academic Task 1 table row {idx + 1} has mismatched columns or blank cells.")
            elif chart.get("type") == "process":
                steps = chart.get("steps", [])
                if not chart.get("caption") or len(steps) < 4 or not all(str(s).strip() for s in steps):
                    errors.append("Academic Task 1 process diagram requires caption and >=4 non-empty steps.")
            else:
                errors.append(f"Unsupported Task 1 chart_data type '{chart.get('type')}'.")
        else:
            bullets = [ln for ln in prompt_text.splitlines() if ln.strip().startswith("-")]
            if len(bullets) < 3:
                errors.append("General Training Task 1 letter must include at least 3 bullet points ('- ...').")

    return ValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        stats={"task_type": task_type, "exam_track": exam_track},
    )


def _validate_speaking(data: dict[str, Any], *, existing_questions: set[str]) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    title = str(data.get("title", "")).strip()
    if len(title) < 3 or PLACEHOLDER_RE.search(title):
        errors.append("Speaking topic title is missing or contains placeholder text.")

    p1 = data.get("part1_questions")
    p2 = data.get("part2_cue_card")
    p3 = data.get("part3_questions")

    if not isinstance(p1, list) or len(p1) < 2:
        errors.append("Speaking Part 1 must contain at least 2 questions (recommended 3).")
        p1 = []
    if not isinstance(p3, list) or len(p3) < 2:
        errors.append("Speaking Part 3 must contain at least 2 follow-up questions (recommended 3).")
        p3 = []
    if not isinstance(p2, dict):
        errors.append("Speaking Part 2 cue card is missing.")
        p2 = {}
    else:
        prompt = str(p2.get("prompt", "")).strip()
        bullets = p2.get("bullets")
        if len(prompt) < 12 or PLACEHOLDER_RE.search(prompt):
            errors.append("Speaking Part 2 cue card prompt is missing or placeholder.")
        if not isinstance(bullets, list) or len(bullets) != 4 or not all(str(b).strip() for b in bullets):
            errors.append("Speaking Part 2 cue card must have exact 4 non-empty bullet points.")

    all_qs = [str(q).strip() for q in p1] + ([str(p2.get("prompt", "")).strip()] if p2.get("prompt") else []) + [str(q).strip() for q in p3]
    seen_local: set[str] = set()
    for q in all_qs:
        if len(q) < 8 or PLACEHOLDER_RE.search(q):
            errors.append(f"Speaking question too short or placeholder: '{q[:40]}'")
            continue
        norm = q.lower()
        if norm in seen_local:
            errors.append(f"Duplicate Speaking question within topic set: '{q[:50]}'")
        seen_local.add(norm)
        if norm in existing_questions:
            errors.append(f"Duplicate Speaking question already exists in bank: '{q[:50]}'")

    return ValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        stats={"part1": len(p1), "part2_bullets": len(p2.get("bullets", [])) if isinstance(p2, dict) else 0, "part3": len(p3)},
    )
