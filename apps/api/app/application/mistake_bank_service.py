"""Real-Data Smart Mistake Bank & Weak-Pattern Retry Engine (zero fake mistakes)."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.domain.grading import grade_objective_question
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.models import (
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    ResolvedMistake,
    SpeakingSession,
    SpeakingTopic,
    SpeakingTurn,
    WritingPrompt,
    WritingSubmission,
)


ALL_MODULES: tuple[str, ...] = ("reading", "listening", "writing", "speaking", "vocabulary")

_ERROR_BUCKET_MAP: dict[str, str] = {
    "grammar": "grammar",
    "grammatical": "grammar",
    "syntax": "grammar",
    "tense": "grammar",
    "punctuation": "grammar",
    "lexical": "lexical",
    "vocabulary": "lexical",
    "word choice": "lexical",
    "collocation": "lexical",
    "coherence": "coherence",
    "cohesion": "coherence",
    "fluency": "coherence",
    "structure": "coherence",
    "task": "task",
    "task response": "task",
    "task achievement": "task",
    "argument": "task",
    "pronunciation": "lexical",
}


def _utc_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _normalize_annotation_bucket(raw: str | None) -> str:
    low = (raw or "").strip().lower()
    if low in _ERROR_BUCKET_MAP:
        return _ERROR_BUCKET_MAP[low]
    for k, v in _ERROR_BUCKET_MAP.items():
        if k in low:
            return v
    return "grammar"


def _pattern_display_label(module: str, error_type: str) -> str:
    mod_label = "Vocab" if module == "vocabulary" else module.title()
    et = (error_type or "").strip()
    if et.upper() == et and len(et) <= 20:
        pretty = et.replace("_", " ")
    else:
        pretty = et.replace("_", " ").title()
    return f"{mod_label} {pretty}".strip()


def _blank_term_in_sentence(sentence: str, term: str) -> str:
    """Guarantee a vocab cloze prompt hides the target term with _____ for fair inline retry."""
    text = (sentence or "").strip()
    if "_____" in text or "____" in text:
        return text
    if text and term:
        pattern = re.compile(re.escape(term.strip()), re.IGNORECASE)
        if pattern.search(text):
            return pattern.sub("_____", text, count=1)
    return f"Complete the Band 8–9 term: _____ ({text})" if text else "Type the target Band 8–9 vocabulary item: _____"


class MistakeBankService:
    """Aggregates 100% real mistakes across Reading, Listening, Writing, Speaking & Vocabulary."""

    def _load_resolution_map(self, db: Session) -> dict[str, ResolvedMistake]:
        rows = db.query(ResolvedMistake).all()
        return {r.mistake_key: r for r in rows}

    def _collect_reading_mistakes(
        self,
        db: Session,
        res_map: dict[str, ResolvedMistake],
    ) -> list[dict[str, Any]]:
        attempts = (
            db.query(ReadingAttempt)
            .options(joinedload(ReadingAttempt.test))
            .order_by(desc(ReadingAttempt.created_at), desc(ReadingAttempt.id))
            .all()
        )
        # Cache question lookup per test_id (zero redundant parsing)
        q_lookup_by_test: dict[int, dict[str, dict[str, Any]]] = {}
        items: list[dict[str, Any]] = []

        for att in attempts:
            test: ReadingTest | None = att.test
            if test is not None and test.id not in q_lookup_by_test:
                q_map: dict[str, dict[str, Any]] = {}
                for p_idx, passage in enumerate(test.passages_json or [], start=1):
                    p_title = str(passage.get("title") or f"Passage {p_idx}")
                    for q in passage.get("questions") or []:
                        q_num = str(q.get("number", ""))
                        if q_num:
                            q_map[q_num] = {
                                "prompt": str(q.get("prompt") or q.get("statement") or q.get("question") or "").strip(),
                                "options": list(q.get("options") or []),
                                "context_label": p_title,
                                "explanation": str(q.get("explanation") or q.get("evidence") or "").strip(),
                            }
                q_lookup_by_test[test.id] = q_map

            q_map = q_lookup_by_test.get(att.test_id, {})
            test_title = test.title if test else f"Reading Test #{att.test_id}"
            created_iso = _utc_iso(att.created_at)

            for r in att.results_json or []:
                if r.get("is_correct"):
                    continue
                q_num = str(r.get("number", "")).strip()
                if not q_num:
                    continue
                m_key = f"reading_a{att.id}_q{q_num}"
                q_meta = q_map.get(q_num, {})
                q_type = str(r.get("type") or "FILL_BLANK").upper()
                accepted = [str(a) for a in (r.get("accepted_answers") or []) if str(a).strip()]
                explanation = str(r.get("explanation") or q_meta.get("explanation") or "").strip()
                res_row = res_map.get(m_key)
                is_resolved = bool(res_row and res_row.resolved_at is not None)

                items.append(
                    {
                        "mistake_key": m_key,
                        "module": "reading",
                        "error_type": q_type,
                        "error_label": _pattern_display_label("reading", q_type),
                        "title": test_title,
                        "context_label": q_meta.get("context_label") or "Academic Reading",
                        "question_number": int(q_num) if q_num.isdigit() else None,
                        "question_type": q_type,
                        "prompt": q_meta.get("prompt") or f"Question {q_num} ({q_type})",
                        "options": q_meta.get("options") or [],
                        "user_answer": str(r.get("user_answer") or ""),
                        "accepted_answers": accepted,
                        "explanation": explanation,
                        "original_excerpt": None,
                        "suggested_fix": None,
                        "band9_alternative": None,
                        "term": None,
                        "bn_meaning": None,
                        "en_meaning": None,
                        "collocations": [],
                        "retryable": True,
                        "resolved": is_resolved,
                        "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                        "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                        "practice_href": f"/reading?testId={att.test_id}",
                        "created_at": created_iso,
                    }
                )
        return items

    def _collect_listening_mistakes(
        self,
        db: Session,
        res_map: dict[str, ResolvedMistake],
    ) -> list[dict[str, Any]]:
        attempts = (
            db.query(ListeningAttempt)
            .options(joinedload(ListeningAttempt.test))
            .order_by(desc(ListeningAttempt.created_at), desc(ListeningAttempt.id))
            .all()
        )
        q_lookup_by_test: dict[int, dict[str, dict[str, Any]]] = {}
        items: list[dict[str, Any]] = []

        for att in attempts:
            test: ListeningTest | None = att.test
            if test is not None and test.id not in q_lookup_by_test:
                q_map: dict[str, dict[str, Any]] = {}
                for s_idx, sec in enumerate(test.sections_json or [], start=1):
                    part_num = sec.get("part") or s_idx
                    sec_title = str(sec.get("title") or f"Part {part_num}")
                    for q in sec.get("questions") or []:
                        q_num = str(q.get("number", ""))
                        if q_num:
                            q_map[q_num] = {
                                "prompt": str(q.get("prompt") or q.get("statement") or q.get("question") or "").strip(),
                                "options": list(q.get("options") or []),
                                "context_label": f"Part {part_num} • {sec_title}",
                                "explanation": str(q.get("explanation") or q.get("evidence") or "").strip(),
                            }
                q_lookup_by_test[test.id] = q_map

            q_map = q_lookup_by_test.get(att.test_id, {})
            test_title = test.title if test else f"Listening Test #{att.test_id}"
            created_iso = _utc_iso(att.created_at)

            for r in att.results_json or []:
                if r.get("is_correct"):
                    continue
                q_num = str(r.get("number", "")).strip()
                if not q_num:
                    continue
                m_key = f"listening_a{att.id}_q{q_num}"
                q_meta = q_map.get(q_num, {})
                q_type = str(r.get("type") or "FILL_BLANK").upper()
                accepted = [str(a) for a in (r.get("accepted_answers") or []) if str(a).strip()]
                explanation = str(r.get("explanation") or q_meta.get("explanation") or "").strip()
                res_row = res_map.get(m_key)
                is_resolved = bool(res_row and res_row.resolved_at is not None)
                part_fallback = f"Part {r.get('section')}" if r.get("section") else "Listening CBT"

                items.append(
                    {
                        "mistake_key": m_key,
                        "module": "listening",
                        "error_type": q_type,
                        "error_label": _pattern_display_label("listening", q_type),
                        "title": test_title,
                        "context_label": q_meta.get("context_label") or part_fallback,
                        "question_number": int(q_num) if q_num.isdigit() else None,
                        "question_type": q_type,
                        "prompt": q_meta.get("prompt") or f"Question {q_num} ({q_type})",
                        "options": q_meta.get("options") or [],
                        "user_answer": str(r.get("user_answer") or ""),
                        "accepted_answers": accepted,
                        "explanation": explanation,
                        "original_excerpt": None,
                        "suggested_fix": None,
                        "band9_alternative": None,
                        "term": None,
                        "bn_meaning": None,
                        "en_meaning": None,
                        "collocations": [],
                        "retryable": True,
                        "resolved": is_resolved,
                        "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                        "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                        "practice_href": f"/listening?testId={att.test_id}",
                        "created_at": created_iso,
                    }
                )
        return items

    def _collect_writing_mistakes(
        self,
        db: Session,
        res_map: dict[str, ResolvedMistake],
    ) -> list[dict[str, Any]]:
        subs = (
            db.query(WritingSubmission)
            .options(joinedload(WritingSubmission.prompt))
            .order_by(desc(WritingSubmission.created_at), desc(WritingSubmission.id))
            .all()
        )
        items: list[dict[str, Any]] = []
        for sub in subs:
            prompt: WritingPrompt | None = sub.prompt
            title = prompt.title if prompt else f"Writing Submission #{sub.id}"
            task_label = f"{prompt.task_type.replace('_', ' ')} • Band {sub.overall_band:.1f}" if prompt else f"Band {sub.overall_band:.1f}"
            created_iso = _utc_iso(sub.created_at)

            for idx, ann in enumerate(sub.annotations_json or []):
                if not isinstance(ann, dict):
                    continue
                orig = str(ann.get("original_excerpt") or ann.get("original") or "").strip()
                expl = str(ann.get("explanation") or ann.get("issue") or "").strip()
                fix = str(ann.get("suggested_fix") or ann.get("suggestion") or "").strip()
                band9 = str(ann.get("band9_alternative") or fix).strip()
                if not orig and not expl:
                    continue

                bucket = _normalize_annotation_bucket(ann.get("issue_type") or ann.get("category"))
                m_key = f"writing_s{sub.id}_i{idx}"
                res_row = res_map.get(m_key)
                is_resolved = bool(res_row and res_row.resolved_at is not None)

                items.append(
                    {
                        "mistake_key": m_key,
                        "module": "writing",
                        "error_type": bucket,
                        "error_label": _pattern_display_label("writing", bucket),
                        "title": title,
                        "context_label": task_label,
                        "question_number": None,
                        "question_type": bucket.upper(),
                        "prompt": prompt.prompt_text[:220] if prompt and prompt.prompt_text else title,
                        "options": [],
                        "user_answer": orig,
                        "accepted_answers": [fix] if fix else [],
                        "explanation": expl,
                        "original_excerpt": orig,
                        "suggested_fix": fix,
                        "band9_alternative": band9,
                        "term": None,
                        "bn_meaning": None,
                        "en_meaning": None,
                        "collocations": [],
                        "retryable": False,
                        "resolved": is_resolved,
                        "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                        "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                        "practice_href": f"/writing?promptId={sub.prompt_id}",
                        "created_at": created_iso,
                    }
                )
        return items

    def _collect_speaking_mistakes(
        self,
        db: Session,
        res_map: dict[str, ResolvedMistake],
    ) -> list[dict[str, Any]]:
        turns = (
            db.query(SpeakingTurn)
            .options(joinedload(SpeakingTurn.session).joinedload(SpeakingSession.topic))
            .order_by(desc(SpeakingTurn.created_at), desc(SpeakingTurn.id))
            .all()
        )
        items: list[dict[str, Any]] = []
        for turn in turns:
            session: SpeakingSession | None = turn.session
            topic: SpeakingTopic | None = session.topic if session else None
            title = topic.title if topic else f"Speaking Turn #{turn.id}"
            ctx_label = f"Part {turn.part} • Band {turn.overall_band:.1f}"
            created_iso = _utc_iso(turn.created_at)
            metrics = turn.metrics_json or {}
            line_anns = metrics.get("line_annotations") or []

            if isinstance(line_anns, list) and line_anns:
                for idx, ann in enumerate(line_anns):
                    if not isinstance(ann, dict):
                        continue
                    orig = str(ann.get("original_excerpt") or ann.get("original") or "").strip()
                    expl = str(ann.get("explanation") or ann.get("issue") or "").strip()
                    fix = str(ann.get("suggested_fix") or ann.get("suggestion") or "").strip()
                    band9 = str(ann.get("band9_alternative") or fix).strip()
                    if not orig and not expl:
                        continue

                    bucket = _normalize_annotation_bucket(ann.get("issue_type") or ann.get("category"))
                    m_key = f"speaking_t{turn.id}_i{idx}"
                    res_row = res_map.get(m_key)
                    is_resolved = bool(res_row and res_row.resolved_at is not None)

                    items.append(
                        {
                            "mistake_key": m_key,
                            "module": "speaking",
                            "error_type": bucket,
                            "error_label": _pattern_display_label("speaking", bucket),
                            "title": title,
                            "context_label": ctx_label,
                            "question_number": None,
                            "question_type": bucket.upper(),
                            "prompt": turn.question_text,
                            "options": [],
                            "user_answer": orig,
                            "accepted_answers": [fix] if fix else [],
                            "explanation": expl,
                            "original_excerpt": orig,
                            "suggested_fix": fix,
                            "band9_alternative": band9,
                            "term": None,
                            "bn_meaning": None,
                            "en_meaning": None,
                            "collocations": [],
                            "retryable": False,
                            "resolved": is_resolved,
                            "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                            "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                            "practice_href": f"/speaking?topicId={session.topic_id}" if session else "/speaking",
                            "created_at": created_iso,
                        }
                    )
            else:
                # Fallback to saved structured grammar_corrections if a turn had no line_annotations
                gcs = metrics.get("grammar_corrections") or []
                if isinstance(gcs, list):
                    for idx, gc in enumerate(gcs):
                        text = str(gc or "").strip()
                        if not text:
                            continue
                        m_key = f"speaking_t{turn.id}_gc{idx}"
                        res_row = res_map.get(m_key)
                        is_resolved = bool(res_row and res_row.resolved_at is not None)
                        items.append(
                            {
                                "mistake_key": m_key,
                                "module": "speaking",
                                "error_type": "grammar",
                                "error_label": _pattern_display_label("speaking", "grammar"),
                                "title": title,
                                "context_label": ctx_label,
                                "question_number": None,
                                "question_type": "GRAMMAR",
                                "prompt": turn.question_text,
                                "options": [],
                                "user_answer": turn.transcript[:160],
                                "accepted_answers": [text],
                                "explanation": "Grammar refinement flagged by Speaking Examiner.",
                                "original_excerpt": turn.transcript[:160],
                                "suggested_fix": text,
                                "band9_alternative": str(metrics.get("band9_model_rewrite") or text)[:260],
                                "term": None,
                                "bn_meaning": None,
                                "en_meaning": None,
                                "collocations": [],
                                "retryable": False,
                                "resolved": is_resolved,
                                "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                                "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                                "practice_href": f"/speaking?topicId={session.topic_id}" if session else "/speaking",
                                "created_at": created_iso,
                            }
                        )
        return items

    def _collect_vocab_mistakes(
        self,
        res_map: dict[str, ResolvedMistake],
        vocab_bank: VocabBank | None,
    ) -> list[dict[str, Any]]:
        if vocab_bank is None or not getattr(vocab_bank, "db_path", None) or not vocab_bank.db_path.exists():
            return []

        items: list[dict[str, Any]] = []
        conn = sqlite3.connect(vocab_bank.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "vocab_items" not in tables:
                return []

            missed_meta: dict[int, dict[str, Any]] = {}

            if "vocab_course_day_words" in tables:
                rows = conn.execute(
                    """
                    SELECT vocab_id, MAX(cloze_missed_count) AS missed_cnt, MIN(day_number) AS day_num
                    FROM vocab_course_day_words
                    WHERE cloze_missed_count > 0
                    GROUP BY vocab_id
                    """
                ).fetchall()
                for row in rows:
                    vid = int(row["vocab_id"])
                    missed_meta[vid] = {
                        "error_type": "cloze",
                        "cloze_missed_count": int(row["missed_cnt"] or 0),
                        "lapses": 0,
                        "day_number": int(row["day_num"] or 1),
                        "updated_at": None,
                    }

            if "user_vocab_progress" in tables:
                rows = conn.execute(
                    """
                    SELECT vocab_id, lapses, updated_at
                    FROM user_vocab_progress
                    WHERE lapses > 0
                    """
                ).fetchall()
                for row in rows:
                    vid = int(row["vocab_id"])
                    if vid in missed_meta:
                        missed_meta[vid]["lapses"] = int(row["lapses"] or 0)
                        missed_meta[vid]["updated_at"] = row["updated_at"]
                    else:
                        missed_meta[vid] = {
                            "error_type": "sm2_lapse",
                            "cloze_missed_count": 0,
                            "lapses": int(row["lapses"] or 0),
                            "day_number": None,
                            "updated_at": row["updated_at"],
                        }

            if not missed_meta:
                return []

            placeholders = ",".join("?" for _ in missed_meta)
            v_rows = conn.execute(
                f"""
                SELECT id, term, ipa, pos, band_level, topic, en_meaning, bn_meaning,
                       collocations_json, cloze_sentence, writing_example
                FROM vocab_items
                WHERE id IN ({placeholders})
                ORDER BY id ASC
                """,
                tuple(missed_meta.keys()),
            ).fetchall()

            for vr in v_rows:
                vid = int(vr["id"])
                meta = missed_meta[vid]
                term = str(vr["term"] or "").strip()
                if not term:
                    continue
                try:
                    collocations = json.loads(vr["collocations_json"] or "[]")
                    if not isinstance(collocations, list):
                        collocations = []
                except Exception:
                    collocations = []

                m_key = f"vocab_v{vid}"
                err_type = str(meta["error_type"])
                res_row = res_map.get(m_key)
                is_resolved = bool(res_row and res_row.resolved_at is not None)

                reasons: list[str] = []
                if meta["cloze_missed_count"] > 0:
                    reasons.append(f"Missed {meta['cloze_missed_count']}x in 1–3–7 Cloze")
                if meta["lapses"] > 0:
                    reasons.append(f"Lapsed {meta['lapses']}x in SM-2 Recall")
                ctx_label = " • ".join(reasons) or "Band 8–9 Vocabulary"
                cloze_prompt = _blank_term_in_sentence(str(vr["cloze_sentence"] or ""), term)

                items.append(
                    {
                        "mistake_key": m_key,
                        "module": "vocabulary",
                        "error_type": err_type,
                        "error_label": _pattern_display_label("vocabulary", err_type),
                        "title": f"{str(vr['topic'] or 'academic').replace('_', ' ').title()} ({vr['band_level']})",
                        "context_label": ctx_label,
                        "question_number": None,
                        "question_type": "CLOZE" if err_type == "cloze" else "SM2_LAPSE",
                        "prompt": cloze_prompt,
                        "options": [],
                        "user_answer": "",
                        "accepted_answers": [term],
                        "explanation": f"{vr['en_meaning']} — বাংলা: {vr['bn_meaning']}",
                        "original_excerpt": None,
                        "suggested_fix": term,
                        "band9_alternative": str(vr["writing_example"] or ""),
                        "term": term,
                        "bn_meaning": str(vr["bn_meaning"] or ""),
                        "en_meaning": str(vr["en_meaning"] or ""),
                        "collocations": [str(c) for c in collocations if str(c).strip()][:5],
                        "retryable": True,
                        "resolved": is_resolved,
                        "resolved_at": _utc_iso(res_row.resolved_at) if res_row else None,
                        "retry_attempts": int(res_row.retry_attempts) if res_row else 0,
                        "practice_href": "/vocab-course" if err_type == "cloze" else "/vocabulary",
                        "created_at": meta["updated_at"],
                    }
                )
        finally:
            conn.close()

        return items

    def _collect_all(
        self,
        db: Session,
        *,
        vocab_bank: VocabBank | None = None,
    ) -> list[dict[str, Any]]:
        res_map = self._load_resolution_map(db)
        all_items: list[dict[str, Any]] = []
        all_items.extend(self._collect_reading_mistakes(db, res_map))
        all_items.extend(self._collect_listening_mistakes(db, res_map))
        all_items.extend(self._collect_writing_mistakes(db, res_map))
        all_items.extend(self._collect_speaking_mistakes(db, res_map))
        all_items.extend(self._collect_vocab_mistakes(res_map, vocab_bank))
        # Sort newest first (items without created_at sort last deterministically by mistake_key)
        all_items.sort(key=lambda x: (x.get("created_at") or "", x["mistake_key"]), reverse=True)
        return all_items

    def list_mistakes(
        self,
        db: Session,
        *,
        vocab_bank: VocabBank | None = None,
        module: str | None = None,
        error_type: str | None = None,
        status: str = "open",
        limit: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        all_items = self._collect_all(db, vocab_bank=vocab_bank)

        open_by_mod = {m: 0 for m in ALL_MODULES}
        resolved_by_mod = {m: 0 for m in ALL_MODULES}
        pattern_counter: Counter[tuple[str, str]] = Counter()
        available_error_types: set[str] = set()

        for item in all_items:
            mod = item["module"]
            available_error_types.add(item["error_type"])
            if item["resolved"]:
                resolved_by_mod[mod] = resolved_by_mod.get(mod, 0) + 1
            else:
                open_by_mod[mod] = open_by_mod.get(mod, 0) + 1
                pattern_counter[(mod, item["error_type"])] += 1

        top_weak_patterns = [
            {
                "module": mod,
                "error_type": et,
                "label": _pattern_display_label(mod, et),
                "count": cnt,
            }
            for (mod, et), cnt in pattern_counter.most_common(6)
        ]

        mod_filter = (module or "all").strip().lower()
        et_filter = (error_type or "").strip().lower()
        st_filter = (status or "open").strip().lower()

        filtered: list[dict[str, Any]] = []
        for item in all_items:
            if mod_filter and mod_filter != "all" and item["module"] != mod_filter:
                continue
            if et_filter and item["error_type"].lower() != et_filter:
                continue
            if st_filter == "open" and item["resolved"]:
                continue
            if st_filter == "resolved" and not item["resolved"]:
                continue
            filtered.append(item)

        total_open = sum(open_by_mod.values())
        total_resolved = sum(resolved_by_mod.values())

        return {
            "total_mistakes": len(all_items),
            "total_open": total_open,
            "total_resolved": total_resolved,
            "counts_by_module": open_by_mod,
            "resolved_counts_by_module": resolved_by_mod,
            "top_weak_patterns": top_weak_patterns,
            "available_error_types": sorted(available_error_types),
            "filters": {
                "module": mod_filter or "all",
                "error_type": error_type or None,
                "status": st_filter,
            },
            "total_filtered": len(filtered),
            "items": filtered[offset:] if limit is None else filtered[offset : offset + limit],
        }

    def retry_mistake(
        self,
        db: Session,
        *,
        mistake_key: str,
        user_answer: str,
        vocab_bank: VocabBank | None = None,
    ) -> dict[str, Any]:
        all_items = self._collect_all(db, vocab_bank=vocab_bank)
        target = next((x for x in all_items if x["mistake_key"] == mistake_key), None)
        if target is None:
            raise ValueError(f"Mistake '{mistake_key}' not found.")
        if not target["retryable"]:
            raise ValueError("This mistake is an editorial annotation; use the resolve toggle after reviewing it.")

        q_type = target["question_type"] if target["module"] in ("reading", "listening") else "FILL_BLANK"
        is_correct = grade_objective_question(
            user_answer=user_answer,
            accepted_answers=target["accepted_answers"],
            question_type=q_type,
        )

        row = db.get(ResolvedMistake, mistake_key)
        now = datetime.now(timezone.utc)
        if row is None:
            row = ResolvedMistake(
                mistake_key=mistake_key,
                module=target["module"],
                resolved_at=now if is_correct else None,
                retry_attempts=1,
            )
        else:
            row.retry_attempts = int(row.retry_attempts or 0) + 1
            if is_correct:
                row.resolved_at = now
        db.add(row)
        db.commit()
        db.refresh(row)

        return {
            "mistake_key": mistake_key,
            "module": target["module"],
            "user_answer": user_answer.strip(),
            "is_correct": is_correct,
            "resolved": row.resolved_at is not None,
            "resolved_at": _utc_iso(row.resolved_at),
            "retry_attempts": row.retry_attempts,
            "accepted_answers": target["accepted_answers"],
            "explanation": target["explanation"],
            "band9_alternative": target["band9_alternative"],
        }

    def resolve_mistake(
        self,
        db: Session,
        *,
        mistake_key: str,
        resolved: bool | None = None,
        vocab_bank: VocabBank | None = None,
    ) -> dict[str, Any]:
        all_items = self._collect_all(db, vocab_bank=vocab_bank)
        target = next((x for x in all_items if x["mistake_key"] == mistake_key), None)
        if target is None:
            raise ValueError(f"Mistake '{mistake_key}' not found.")

        row = db.get(ResolvedMistake, mistake_key)
        currently_resolved = bool(row and row.resolved_at is not None)
        next_resolved = (not currently_resolved) if resolved is None else bool(resolved)
        now = datetime.now(timezone.utc)

        if row is None:
            row = ResolvedMistake(
                mistake_key=mistake_key,
                module=target["module"],
                resolved_at=now if next_resolved else None,
                retry_attempts=0,
            )
        else:
            row.resolved_at = now if next_resolved else None
        db.add(row)
        db.commit()
        db.refresh(row)

        return {
            "mistake_key": mistake_key,
            "module": target["module"],
            "resolved": row.resolved_at is not None,
            "resolved_at": _utc_iso(row.resolved_at),
            "retry_attempts": int(row.retry_attempts or 0),
        }
