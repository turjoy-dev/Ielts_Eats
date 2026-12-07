"""Local study file parser (.json, .txt, .md, optional .pdf via pypdf) for personal IELTS offline practice."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


MAX_IMPORT_FILE_BYTES = 5 * 1024 * 1024  # 5 MB upload ceiling
ALLOWED_IMPORT_EXTENSIONS = {".json", ".txt", ".md", ".pdf"}
VALID_IMPORT_MODULES = {"reading", "listening", "writing", "speaking"}


def sanitize_upload_filename(filename: str | None, *, default: str = "study_upload.txt") -> str:
    """Strip any directory/path-traversal segments and control characters from an uploaded filename."""
    raw = (filename or "").replace("\x00", "").strip()
    if not raw:
        return default
    # Strip both POSIX and Windows directory prefixes
    name = PureWindowsPath(PurePosixPath(raw).name).name
    # Remove any remaining path traversal tokens or unsafe characters
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "", name).strip().lstrip(".")
    if not name or name in {".", ".."}:
        return default
    return name[:180]


def extract_text_from_upload(filename: str, content_bytes: bytes) -> tuple[str, str]:
    """Decode uploaded study file into (extension, text). Never silently returns blank PDFs."""
    safe_name = sanitize_upload_filename(filename, default="upload.txt")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_IMPORT_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed formats: .json, .txt, .md, .pdf.")

    if not content_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(content_bytes) > MAX_IMPORT_FILE_BYTES:
        raise ValueError(
            f"Uploaded file exceeds maximum allowed size of {MAX_IMPORT_FILE_BYTES // (1024 * 1024)} MB."
        )

    if ext == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
        except ImportError as exc:
            raise ValueError(
                "PDF parsing requires the optional 'pypdf' package (run: pip install pypdf in apps/api/.venv), "
                "or convert/upload your study notes as .txt, .md, or .json."
            ) from exc
        try:
            reader = PdfReader(io.BytesIO(content_bytes))
            pages = [(p.extract_text() or "").strip() for p in reader.pages]
        except Exception as exc:
            raise ValueError(f"Uploaded PDF is corrupted, encrypted, or unreadable: {exc}") from exc
        text = "\n\n".join(p for p in pages if p).strip()
        if not text:
            raise ValueError("Uploaded PDF contained no selectable text (scanned image PDFs are not supported).")
        return ext, text

    try:
        text = content_bytes.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        text = content_bytes.decode("latin-1", errors="replace").strip()

    if not text:
        raise ValueError("Uploaded file is empty.")
    return ext, text


def parse_local_study_file(
    *,
    module: str,
    filename: str,
    content_bytes: bytes,
    title_override: str | None = None,
) -> dict[str, Any]:
    """Normalize a local .json / .txt / .md / .pdf file into the exact module schema."""
    mod = (module or "").strip().lower()
    if mod not in VALID_IMPORT_MODULES:
        raise ValueError(f"Unsupported module '{module}'. Choose reading, listening, writing, or speaking.")

    safe_name = sanitize_upload_filename(filename, default="study_upload.txt")
    ext, text = extract_text_from_upload(safe_name, content_bytes)

    if ext == ".json":
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON syntax in '{safe_name}': {exc.msg} (line {exc.lineno}).") from exc
        if not isinstance(parsed, dict):
            raise ValueError("JSON root must be an object matching the target module schema.")
        if title_override and title_override.strip():
            parsed["title"] = title_override.strip()
        return parsed

    default_title = (title_override or Path(safe_name).stem.replace("_", " ").replace("-", " ").title()).strip()

    if mod == "reading":
        return _parse_reading_text(text, default_title)
    if mod == "listening":
        return _parse_listening_text(text, default_title)
    if mod == "writing":
        return _parse_writing_text(text, default_title)
    return _parse_speaking_text(text, default_title)


def _extract_q_blocks(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Split body text from optional 'Q1: ... | Answer: ... | Explanation: ...' lines."""
    lines = text.splitlines()
    body_lines: list[str] = []
    questions: list[dict[str, Any]] = []
    q_re = re.compile(r"^Q(\d+)\s*[:.)-]\s*(.+)$", re.IGNORECASE)

    current_q: dict[str, Any] | None = None
    for ln in lines:
        s = ln.strip()
        m = q_re.match(s)
        if m:
            if current_q:
                questions.append(current_q)
            current_q = {
                "number": int(m.group(1)),
                "type": "FILL_BLANK",
                "prompt": m.group(2).strip(),
                "options": [],
                "accepted_answers": [],
                "explanation": "Derived from user-imported study passage.",
            }
            continue
        if current_q is not None:
            if re.match(r"^Type\s*:", s, re.IGNORECASE):
                current_q["type"] = s.split(":", 1)[1].strip().upper()
            elif re.match(r"^Options\s*:", s, re.IGNORECASE):
                current_q["options"] = [o.strip() for o in s.split(":", 1)[1].split("|") if o.strip()]
            elif re.match(r"^Answer(s)?\s*:", s, re.IGNORECASE):
                current_q["accepted_answers"] = [a.strip() for a in s.split(":", 1)[1].split("|") if a.strip()]
            elif re.match(r"^Explanation\s*:", s, re.IGNORECASE):
                current_q["explanation"] = s.split(":", 1)[1].strip()
            continue
        body_lines.append(ln)

    if current_q:
        questions.append(current_q)

    # Renumber sequentially 1..N
    for idx, q in enumerate(questions, start=1):
        q["number"] = idx
        if q["type"] == "TFNG" and not q["options"]:
            q["options"] = ["TRUE", "FALSE", "NOT GIVEN"]
        elif q["type"] == "YNNG" and not q["options"]:
            q["options"] = ["YES", "NO", "NOT GIVEN"]

    return "\n".join(body_lines).strip(), questions


def _parse_reading_text(text: str, title: str) -> dict[str, Any]:
    body, questions = _extract_q_blocks(text)
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", body) if p.strip()]
    paragraphs: list[dict[str, str]] = []
    for idx, p in enumerate(raw_paras[:12]):
        label = chr(ord("A") + idx)
        cleaned = re.sub(r"^(\[?[A-Z]\]?|Paragraph\s+[A-Z])\s*[:.)-]*\s*", "", p, flags=re.IGNORECASE).strip()
        if cleaned:
            paragraphs.append({"label": label, "text": cleaned})

    return {
        "title": title,
        "exam_track": "Academic",
        "duration_minutes": 20,
        "passages": [
            {
                "id": "p1",
                "title": f"Passage 1: {title}",
                "paragraphs": paragraphs,
                "questions": questions,
            }
        ],
    }


def _parse_listening_text(text: str, title: str) -> dict[str, Any]:
    body, questions = _extract_q_blocks(text)
    turns: list[dict[str, str]] = []
    spk_re = re.compile(r"^([A-Za-z][A-Za-z0-9 ._-]{0,30}):\s*(.+)$")
    for ln in body.splitlines():
        s = ln.strip()
        if not s:
            continue
        m = spk_re.match(s)
        if m:
            turns.append({"speaker": m.group(1).strip(), "text": m.group(2).strip()})
        elif turns:
            turns[-1]["text"] += " " + s
        else:
            turns.append({"speaker": "Narrator", "text": s})

    return {
        "title": title,
        "duration_minutes": 10,
        "sections": [
            {
                "part": 1,
                "title": f"Section 1: {title}",
                "context": f"You will hear a recording about {title}.",
                "script_turns": turns,
                "questions": questions,
            }
        ],
    }


def _parse_writing_text(text: str, title: str) -> dict[str, Any]:
    lines = [ln.rstrip() for ln in text.splitlines()]
    # Detect markdown table inside .md/.txt for Academic Task 1
    table_lines = [ln.strip() for ln in lines if ln.strip().startswith("|") and ln.strip().endswith("|")]
    chart_data: dict[str, Any] | None = None
    non_table_lines = [ln for ln in lines if ln.strip() not in table_lines]

    if len(table_lines) >= 3:
        parsed_rows = []
        for tl in table_lines:
            cells = [c.strip() for c in tl.strip("|").split("|")]
            if all(re.fullmatch(r"[-:\s]+", c) for c in cells):
                continue
            parsed_rows.append(cells)
        if len(parsed_rows) >= 3:
            chart_data = {
                "type": "table",
                "caption": title,
                "columns": parsed_rows[0],
                "rows": parsed_rows[1:],
            }

    prompt_body = "\n".join(non_table_lines).strip()
    is_task1 = bool(chart_data) or "150 words" in prompt_body.lower() or len([l for l in non_table_lines if l.strip().startswith("-")]) >= 3
    exam_track = "General" if (is_task1 and not chart_data) else "Academic"

    return {
        "task_type": "TASK_1" if is_task1 else "TASK_2",
        "exam_track": exam_track,
        "category": "Table Comparison" if chart_data else ("Letter" if exam_track == "General" else "Essay"),
        "title": title,
        "prompt_text": prompt_body,
        "chart_data": chart_data,
        "min_words": 150 if is_task1 else 250,
        "recommended_minutes": 20 if is_task1 else 40,
    }


def _parse_speaking_text(text: str, title: str) -> dict[str, Any]:
    p1: list[str] = []
    p2_prompt = ""
    p2_bullets: list[str] = []
    p3: list[str] = []
    section = 1

    for raw_ln in text.splitlines():
        s = raw_ln.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("part 1") or low.startswith("# part 1"):
            section = 1
            continue
        if low.startswith("part 2") or low.startswith("# part 2"):
            section = 2
            continue
        if low.startswith("part 3") or low.startswith("# part 3"):
            section = 3
            continue

        cleaned = re.sub(r"^[-*•\d.)]+\s*", "", s).strip()
        if section == 1:
            p1.append(cleaned)
        elif section == 2:
            if not p2_prompt and not s.startswith(("-", "*", "•")):
                p2_prompt = cleaned
            else:
                p2_bullets.append(cleaned)
        else:
            p3.append(cleaned)

    return {
        "title": title,
        "category": "Custom Study Topic",
        "difficulty": "Band 7-8",
        "part1_questions": p1,
        "part2_cue_card": {
            "prompt": p2_prompt,
            "bullets": p2_bullets[:4],
            "prep_seconds": 60,
            "speak_seconds": 120,
        },
        "part3_questions": p3,
    }
