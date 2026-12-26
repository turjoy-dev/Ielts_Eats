"""Question Bank Factory: Open-License Academic Builder, Local File Importer & Strict Validator Gate."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.application.ports import AIProviderAuthError, AIProviderRateLimitError, AIProviderUnavailableError
from app.domain.question_validator import ValidationReport, validate_generated_test
from app.infrastructure.llm_factory import get_dynamic_grader
from app.infrastructure.local_file_parser import parse_local_study_file, sanitize_upload_filename
from app.infrastructure.models import (
    FullMockExam,
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    SpeakingTopic,
    UserProfile,
    WritingPrompt,
    WritingSubmission,
)
from app.infrastructure.open_sources import (
    OpenSourceFetchError,
    fetch_arxiv_abstracts,
    fetch_wikipedia_article,
    fetch_world_bank_dataset,
)
from app.infrastructure.question_bank_store import QuestionBankStore, get_question_bank_store


def _slugify(text: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "custom"
    return f"{base}-{uuid4().hex[:6]}"


class ValidationFailedError(ValueError):
    """Raised when a generated or imported test fails the strict quality validator gate."""

    def __init__(self, report: ValidationReport):
        msg = "; ".join(report.errors[:5]) or "Test failed IELTS quality validation."
        super().__init__(msg)
        self.report = report


# -------- Strict Import Schemas (Backward-Compatible with /api/factory/import) --------


class _ImportQuestion(BaseModel):
    number: int = Field(ge=1)
    type: str = Field(pattern="^(TFNG|YNNG|MCQ|FILL_BLANK|MATCHING_HEADINGS|SHORT_ANSWER)$")
    prompt: str = Field(min_length=5)
    options: list[str] = Field(default_factory=list)
    accepted_answers: list[str] = Field(min_length=1)
    explanation: str = Field(min_length=3)


class _ImportReadingPassage(BaseModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    paragraphs: list[dict[str, str]] = Field(min_length=1)
    questions: list[_ImportQuestion] = Field(min_length=1)


class ImportReadingTestSchema(BaseModel):
    title: str = Field(min_length=4)
    exam_track: str = Field(default="Academic", pattern="^(Academic|General)$")
    duration_minutes: int = Field(default=60, ge=5, le=120)
    passages: list[_ImportReadingPassage] = Field(min_length=1)


class _ImportListeningSection(BaseModel):
    part: int = Field(ge=1, le=4)
    title: str = Field(min_length=3)
    context: str = Field(min_length=5)
    script_turns: list[dict[str, str]] = Field(min_length=1)
    questions: list[_ImportQuestion] = Field(min_length=1)


class ImportListeningTestSchema(BaseModel):
    title: str = Field(min_length=4)
    duration_minutes: int = Field(default=30, ge=5, le=90)
    sections: list[_ImportListeningSection] = Field(min_length=1)


class ImportWritingPromptSchema(BaseModel):
    task_type: str = Field(pattern="^(TASK_1|TASK_2)$")
    exam_track: str = Field(default="Academic", pattern="^(Academic|General)$")
    category: str = Field(min_length=2)
    title: str = Field(min_length=4)
    prompt_text: str = Field(min_length=20)
    chart_data: dict | None = None
    min_words: int = Field(default=250, ge=100, le=500)
    recommended_minutes: int = Field(default=40, ge=15, le=60)


class ImportSpeakingTopicSchema(BaseModel):
    title: str = Field(min_length=3)
    category: str = Field(min_length=2)
    difficulty: str = Field(default="Band 7-8")
    part1_questions: list[str] = Field(min_length=2)
    part2_cue_card: dict[str, Any]
    part3_questions: list[str] = Field(min_length=2)


class ContentFactoryService:
    def __init__(
        self,
        ollama: Any | None = None,
        qb_store: QuestionBankStore | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.ollama = ollama or get_dynamic_grader()
        self.qb_store = qb_store or get_question_bank_store()
        self.http_transport = http_transport

    def sync_app_db_ids(self, db: Session) -> None:
        """Keep question_bank.db app_db_id links aligned with SQLAlchemy CBT tables."""
        mapping = {
            "reading": {r.slug: r.id for r in db.query(ReadingTest.slug, ReadingTest.id).all()},
            "listening": {r.slug: r.id for r in db.query(ListeningTest.slug, ListeningTest.id).all()},
            "writing": {r.slug: r.id for r in db.query(WritingPrompt.slug, WritingPrompt.id).all()},
            "speaking": {r.slug: r.id for r in db.query(SpeakingTopic.slug, SpeakingTopic.id).all()},
        }
        self.qb_store.attach_app_db_ids(mapping)

    def get_inventory_stats(self, db: Session) -> dict:
        w_all = db.query(WritingPrompt).all()
        s_all = db.query(SpeakingTopic).all()
        r_all = db.query(ReadingTest).all()
        l_all = db.query(ListeningTest).all()
        fm_all = db.query(FullMockExam).all()

        r_q_counts = [sum(len(p.get("questions", [])) for p in t.passages_json) for t in r_all]
        l_q_counts = [sum(len(s.get("questions", [])) for s in t.sections_json) for t in l_all]

        return {
            "writing": {
                "total_prompts": len(w_all),
                "task_1_count": sum(1 for x in w_all if x.task_type == "TASK_1"),
                "task_2_count": sum(1 for x in w_all if x.task_type == "TASK_2"),
            },
            "speaking": {
                "total_topics": len(s_all),
                "part1_questions": sum(len(x.part1_questions_json) for x in s_all),
                "part2_cue_cards": len(s_all),
                "part3_questions": sum(len(x.part3_questions_json) for x in s_all),
            },
            "reading": {
                "total_tests": len(r_all),
                "full_40q_tests": sum(1 for c in r_q_counts if c >= 40),
                "total_passages": sum(len(t.passages_json) for t in r_all),
                "total_questions": sum(r_q_counts),
            },
            "listening": {
                "total_tests": len(l_all),
                "full_40q_tests": sum(1 for c in l_q_counts if c >= 40),
                "total_sections": sum(len(t.sections_json) for t in l_all),
                "total_questions": sum(l_q_counts),
            },
            "full_mock_exams_taken": len(fm_all),
            "mock_bundles_count": len(self.qb_store.list_bundles()),
        }

    def _persist_validated(
        self,
        db: Session,
        *,
        module: str,
        data: dict[str, Any],
        source_type: str,
        source_attribution: str,
        source_url: str = "",
        fetched_at: str | None = None,
        content_sha256: str | None = None,
        difficulty: str = "Band 7-8",
        strict_academic_length: bool = False,
    ) -> dict[str, Any]:
        mod = module.lower()
        existing_sp = self.qb_store.get_existing_speaking_questions() if mod == "speaking" else None
        report = validate_generated_test(
            mod,
            data,
            strict_academic_length=strict_academic_length,
            existing_speaking_questions=existing_sp,
        )
        if not report.valid:
            raise ValidationFailedError(report)

        resolved_fetched_at = (fetched_at or "").strip() or datetime.now(timezone.utc).isoformat()
        resolved_checksum = (content_sha256 or "").strip() or hashlib.sha256(
            json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        try:
            if mod == "reading":
                parsed = ImportReadingTestSchema.model_validate(data)
                slug = _slugify(parsed.title)
                row = ReadingTest(
                    slug=slug,
                    title=parsed.title,
                    exam_track=parsed.exam_track,
                    duration_minutes=parsed.duration_minutes,
                    passages_json=[p.model_dump() for p in parsed.passages],
                )
                db.add(row)
                db.flush()
                try:
                    bank_rec = self.qb_store.save_item(
                        module="reading",
                        slug=slug,
                        data=parsed.model_dump(),
                        source_type=source_type,
                        source_attribution=source_attribution,
                        source_url=source_url,
                        fetched_at=resolved_fetched_at,
                        content_sha256=resolved_checksum,
                        difficulty=difficulty,
                        app_db_id=row.id,
                    )
                except Exception:
                    db.rollback()
                    raise
                db.commit()
                db.refresh(row)
                q_count = sum(len(p.questions) for p in parsed.passages)
                return {
                    "id": row.id,
                    "bank_id": bank_rec["bank_id"],
                    "module": "reading",
                    "title": row.title,
                    "questions_imported": q_count,
                    "source_type": source_type,
                    "source_attribution": source_attribution,
                    "source_url": bank_rec["source_url"],
                    "fetched_at": bank_rec["fetched_at"],
                    "content_sha256": bank_rec["content_sha256"],
                    "difficulty": difficulty,
                    "validation": report.to_dict(),
                }

            if mod == "listening":
                parsed = ImportListeningTestSchema.model_validate(data)
                slug = _slugify(parsed.title)
                row = ListeningTest(
                    slug=slug,
                    title=parsed.title,
                    duration_minutes=parsed.duration_minutes,
                    sections_json=[s.model_dump() for s in parsed.sections],
                )
                db.add(row)
                db.flush()
                try:
                    bank_rec = self.qb_store.save_item(
                        module="listening",
                        slug=slug,
                        data=parsed.model_dump(),
                        source_type=source_type,
                        source_attribution=source_attribution,
                        source_url=source_url,
                        fetched_at=resolved_fetched_at,
                        content_sha256=resolved_checksum,
                        difficulty=difficulty,
                        app_db_id=row.id,
                    )
                except Exception:
                    db.rollback()
                    raise
                db.commit()
                db.refresh(row)
                q_count = sum(len(s.questions) for s in parsed.sections)
                return {
                    "id": row.id,
                    "bank_id": bank_rec["bank_id"],
                    "module": "listening",
                    "title": row.title,
                    "questions_imported": q_count,
                    "source_type": source_type,
                    "source_attribution": source_attribution,
                    "source_url": bank_rec["source_url"],
                    "fetched_at": bank_rec["fetched_at"],
                    "content_sha256": bank_rec["content_sha256"],
                    "difficulty": difficulty,
                    "validation": report.to_dict(),
                }

            if mod == "writing":
                parsed = ImportWritingPromptSchema.model_validate(data)
                slug = _slugify(parsed.title)
                row = WritingPrompt(
                    slug=slug,
                    task_type=parsed.task_type,
                    exam_track=parsed.exam_track,
                    category=parsed.category,
                    title=parsed.title,
                    prompt_text=parsed.prompt_text,
                    chart_data_json=parsed.chart_data,
                    min_words=parsed.min_words,
                    recommended_minutes=parsed.recommended_minutes,
                )
                db.add(row)
                db.flush()
                try:
                    bank_rec = self.qb_store.save_item(
                        module="writing",
                        slug=slug,
                        data=parsed.model_dump(),
                        source_type=source_type,
                        source_attribution=source_attribution,
                        source_url=source_url,
                        fetched_at=resolved_fetched_at,
                        content_sha256=resolved_checksum,
                        difficulty=difficulty,
                        app_db_id=row.id,
                    )
                except Exception:
                    db.rollback()
                    raise
                db.commit()
                db.refresh(row)
                return {
                    "id": row.id,
                    "bank_id": bank_rec["bank_id"],
                    "module": "writing",
                    "title": row.title,
                    "questions_imported": 1,
                    "source_type": source_type,
                    "source_attribution": source_attribution,
                    "source_url": bank_rec["source_url"],
                    "fetched_at": bank_rec["fetched_at"],
                    "content_sha256": bank_rec["content_sha256"],
                    "difficulty": difficulty,
                    "validation": report.to_dict(),
                }

            if mod == "speaking":
                parsed = ImportSpeakingTopicSchema.model_validate(data)
                slug = _slugify(parsed.title)
                row = SpeakingTopic(
                    slug=slug,
                    title=parsed.title,
                    category=parsed.category,
                    difficulty=difficulty,
                    part1_questions_json=parsed.part1_questions,
                    part2_cue_card_json=parsed.part2_cue_card,
                    part3_questions_json=parsed.part3_questions,
                )
                db.add(row)
                db.flush()
                try:
                    bank_rec = self.qb_store.save_item(
                        module="speaking",
                        slug=slug,
                        data=parsed.model_dump(),
                        source_type=source_type,
                        source_attribution=source_attribution,
                        source_url=source_url,
                        fetched_at=resolved_fetched_at,
                        content_sha256=resolved_checksum,
                        difficulty=difficulty,
                        app_db_id=row.id,
                    )
                except Exception:
                    db.rollback()
                    raise
                db.commit()
                db.refresh(row)
                q_count = len(parsed.part1_questions) + 1 + len(parsed.part3_questions)
                return {
                    "id": row.id,
                    "bank_id": bank_rec["bank_id"],
                    "module": "speaking",
                    "title": row.title,
                    "questions_imported": q_count,
                    "source_type": source_type,
                    "source_attribution": source_attribution,
                    "source_url": bank_rec["source_url"],
                    "fetched_at": bank_rec["fetched_at"],
                    "content_sha256": bank_rec["content_sha256"],
                    "difficulty": difficulty,
                    "validation": report.to_dict(),
                }
        except ValidationError as exc:
            raise ValueError(f"Invalid {mod} JSON format: {exc.errors()[0]['msg']}") from exc

        raise ValueError(f"Unsupported module '{module}'. Choose reading, listening, writing, or speaking.")

    def import_content(
        self,
        db: Session,
        *,
        module: str,
        data: dict[str, Any],
        source_attribution: str = "User JSON Import",
        difficulty: str = "Band 7-8",
    ) -> dict:
        return self._persist_validated(
            db,
            module=module,
            data=data,
            source_type="user_import",
            source_attribution=source_attribution,
            difficulty=difficulty,
            strict_academic_length=False,
        )

    def import_local_file(
        self,
        db: Session,
        *,
        module: str,
        filename: str,
        content_bytes: bytes,
        title_override: str | None = None,
        difficulty: str = "Band 7-8",
        preview_only: bool = False,
    ) -> dict[str, Any]:
        safe_filename = sanitize_upload_filename(filename, default="study_upload.txt")
        parsed_data = parse_local_study_file(
            module=module,
            filename=safe_filename,
            content_bytes=content_bytes,
            title_override=title_override,
        )
        mod = module.strip().lower()
        existing_sp = self.qb_store.get_existing_speaking_questions() if mod == "speaking" else None
        report = validate_generated_test(
            mod,
            parsed_data,
            strict_academic_length=False,
            existing_speaking_questions=existing_sp,
        )
        if preview_only:
            return {
                "preview_only": True,
                "module": mod,
                "filename": safe_filename,
                "validation": report.to_dict(),
                "parsed_preview": parsed_data,
                "saved": None,
            }

        if not report.valid:
            raise ValidationFailedError(report)

        saved = self._persist_validated(
            db,
            module=mod,
            data=parsed_data,
            source_type="user_import",
            source_attribution=f"Local Study File: {safe_filename}",
            source_url=f"local-upload://{safe_filename}",
            content_sha256=hashlib.sha256(content_bytes).hexdigest(),
            difficulty=difficulty,
            strict_academic_length=False,
        )
        return {
            "preview_only": False,
            "module": mod,
            "filename": safe_filename,
            "validation": report.to_dict(),
            "parsed_preview": parsed_data,
            "saved": saved,
        }

    async def build_from_open_source(
        self,
        db: Session,
        *,
        module: str,
        topic: str,
        source: str = "auto",
        difficulty: str = "Band 7-8",
        writing_task_type: str = "TASK_1",
        listening_section_part: int = 1,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        """Build an authentic, validated Cambridge-grade IELTS item from open-license public APIs."""
        mod = module.strip().lower()
        clean_topic = topic.strip()
        if len(clean_topic) < 2:
            raise ValueError("Topic must be at least 2 characters.")

        profile = db.get(UserProfile, 1)
        if hasattr(self.ollama, "current_target"):
            model = self.ollama.current_target(model_override=model_override).model
        else:
            model = model_override or (profile.ollama_model if profile else "gemma4:e4b")
        db.rollback()  # the website and the AI can take minutes: wait without a database connection

        # 1. WRITING TASK 1 (World Bank Open Data real numeric time series)
        if mod == "writing" and writing_task_type.upper() == "TASK_1":
            wb = await fetch_world_bank_dataset(clean_topic, transport=self.http_transport)
            prompt_payload = {
                "task_type": "TASK_1",
                "exam_track": "Academic",
                "category": "Real-Data Trend Table",
                "title": wb["title"],
                "prompt_text": (
                    f"The table below presents official World Bank statistics on {wb['title']} across five countries. "
                    "Summarize the information by selecting and reporting the main features, and make comparisons where relevant.\n\n"
                    "Write at least 150 words."
                ),
                "chart_data": {
                    "type": "table",
                    "caption": wb["caption"],
                    "columns": wb["columns"],
                    "rows": wb["rows"],
                },
                "min_words": 150,
                "recommended_minutes": 20,
            }
            return self._persist_validated(
                db,
                module="writing",
                data=prompt_payload,
                source_type="open_academic_api",
                source_attribution=wb["attribution"],
                source_url=wb["url"],
                fetched_at=wb["fetched_at"],
                content_sha256=wb["content_sha256"],
                difficulty=difficulty,
            )

        # 2. Fetch open-license academic grounding text (Wikipedia CC-BY-SA or arXiv OA)
        src_choice = source.strip().lower()
        if src_choice == "arxiv":
            src_doc = await fetch_arxiv_abstracts(clean_topic, transport=self.http_transport)
        elif src_choice == "wikipedia":
            src_doc = await fetch_wikipedia_article(clean_topic, transport=self.http_transport)
        else:
            try:
                src_doc = await fetch_wikipedia_article(clean_topic, transport=self.http_transport)
            except OpenSourceFetchError:
                src_doc = await fetch_arxiv_abstracts(clean_topic, transport=self.http_transport)

        if mod == "reading":
            sys_p = (
                f"You are a senior Cambridge IELTS Academic Reading test author ({difficulty}). "
                "Using the verified open-license source material below, write a completely original, rigorous "
                "750-900 word Academic Reading passage divided into 6 labeled paragraphs (A, B, C, D, E, F) "
                "with authentic academic terminology and 10 exam-realistic questions (Q1-Q10) mixing TFNG, "
                "MATCHING_HEADINGS, MCQ, and FILL_BLANK. CRITICAL RULES:\n"
                "- Every FILL_BLANK accepted_answers value MUST appear VERBATIM inside the passage text.\n"
                "- Every explanation MUST cite the exact Paragraph letter (e.g. 'Paragraph C states...').\n"
                "- Zero placeholders. Return ONLY valid JSON:\n"
                '{"title":"Academic Reading: ...","exam_track":"Academic","duration_minutes":20,'
                '"passages":[{"id":"p1","title":"Passage 1: ...",'
                '"paragraphs":[{"label":"A","text":"..."},{"label":"B","text":"..."},{"label":"C","text":"..."},'
                '{"label":"D","text":"..."},{"label":"E","text":"..."},{"label":"F","text":"..."}],'
                '"questions":[{"number":1,"type":"TFNG","prompt":"...","options":["TRUE","FALSE","NOT GIVEN"],'
                '"accepted_answers":["TRUE"],"explanation":"Paragraph A states..."}]}]}'
            )
            user_p = f"Topic: {clean_topic}\nSource Attribution: {src_doc['attribution']}\n\nSOURCE EXTRACT:\n{src_doc['extract']}"
            raw = await self._generate_and_validate_with_retry(
                module="reading",
                model=model,
                sys_p=sys_p,
                user_p=user_p,
                strict_academic_length=True,
            )
            return self._persist_validated(
                db,
                module="reading",
                data=raw,
                source_type="open_academic_api",
                source_attribution=src_doc["attribution"],
                source_url=src_doc["url"],
                fetched_at=src_doc["fetched_at"],
                content_sha256=src_doc["content_sha256"],
                difficulty=difficulty,
                strict_academic_length=True,
            )

        if mod == "listening":
            part_num = listening_section_part if listening_section_part in (1, 2, 3, 4) else 1
            part_desc = {
                1: "Section 1 everyday social dialogue (2 speakers, include 2 classic IELTS self-correction distractor traps on numbers/dates/names)",
                2: "Section 2 everyday monologue (1 speaker, guided tour or facility briefing with schedule/fee distractors)",
                3: "Section 3 academic seminar discussion (2-3 speakers: tutor + students debating research methodology & corrections)",
                4: "Section 4 academic university lecture (1 lecturer presenting structured signposted findings)",
            }[part_num]
            sys_p = (
                f"You are a senior Cambridge IELTS Listening author ({difficulty}). "
                f"Create an authentic {part_desc} grounded in the real-world facts below, with 8-10 exam questions (Q1..N) "
                "mixing FILL_BLANK (explicit word limits like 'ONE WORD AND/OR A NUMBER') and MCQ. CRITICAL RULES:\n"
                "- Include genuine IELTS distractor traps where a speaker mentions an option/number then corrects it.\n"
                "- Every FILL_BLANK accepted_answers value MUST appear VERBATIM inside script_turns.\n"
                "- Return ONLY valid JSON:\n"
                '{"title":"Listening Practice: ...","duration_minutes":10,'
                f'"sections":[{{"part":{part_num},"title":"Section {part_num}: ...","context":"You will hear...",'
                '"script_turns":[{"speaker":"...","text":"..."}],'
                '"questions":[{"number":1,"type":"FILL_BLANK","prompt":"... (ONE WORD ONLY)","options":[],'
                '"accepted_answers":["..."],"explanation":"Speaker states..."}]}]}'
            )
            user_p = f"Topic: {clean_topic}\nSource Reference: {src_doc['title']}\n\nFACTS:\n{src_doc['extract'][:3500]}"
            raw = await self._generate_and_validate_with_retry(
                module="listening",
                model=model,
                sys_p=sys_p,
                user_p=user_p,
            )
            return self._persist_validated(
                db,
                module="listening",
                data=raw,
                source_type="open_academic_api",
                source_attribution=src_doc["attribution"],
                source_url=src_doc["url"],
                fetched_at=src_doc["fetched_at"],
                content_sha256=src_doc["content_sha256"],
                difficulty=difficulty,
            )

        if mod == "writing":
            sys_p = (
                f"You are a senior Cambridge IELTS Writing Task 2 author ({difficulty}). "
                "Grounded in the real-world academic context below, write a nuanced, original Academic Task 2 essay prompt. "
                "Return ONLY valid JSON:\n"
                '{"task_type":"TASK_2","exam_track":"Academic","category":"Discussion (Both Views)",'
                '"title":"...","prompt_text":"...\\n\\nWrite at least 250 words.","chart_data":null,'
                '"min_words":250,"recommended_minutes":40}'
            )
            user_p = f"Topic: {clean_topic}\nContext: {src_doc['extract'][:2500]}"
            raw = await self._generate_and_validate_with_retry(module="writing", model=model, sys_p=sys_p, user_p=user_p)
            return self._persist_validated(
                db,
                module="writing",
                data=raw,
                source_type="open_academic_api",
                source_attribution=src_doc["attribution"],
                source_url=src_doc["url"],
                fetched_at=src_doc["fetched_at"],
                content_sha256=src_doc["content_sha256"],
                difficulty=difficulty,
            )

        if mod == "speaking":
            sys_p = (
                f"You are a senior Cambridge IELTS Speaking Examiner ({difficulty}). "
                "Create a 100% original 3-part Speaking topic set (Part 1: 3 natural questions, "
                "Part 2: Cue Card with exact 4 bullet points, Part 3: 3 abstract discussion questions) grounded in the theme below. "
                "Return ONLY valid JSON:\n"
                '{"title":"...","category":"...","difficulty":"Band 7-8",'
                '"part1_questions":["q1","q2","q3"],'
                '"part2_cue_card":{"prompt":"Describe ...","bullets":["b1","b2","b3","b4"],"prep_seconds":60,"speak_seconds":120},'
                '"part3_questions":["q1","q2","q3"]}'
            )
            user_p = f"Topic: {clean_topic}\nContext: {src_doc['extract'][:2000]}"
            existing_sp = self.qb_store.get_existing_speaking_questions()
            raw = await self._generate_and_validate_with_retry(
                module="speaking",
                model=model,
                sys_p=sys_p,
                user_p=user_p,
                existing_speaking_questions=existing_sp,
            )
            return self._persist_validated(
                db,
                module="speaking",
                data=raw,
                source_type="open_academic_api",
                source_attribution=src_doc["attribution"],
                source_url=src_doc["url"],
                fetched_at=src_doc["fetched_at"],
                content_sha256=src_doc["content_sha256"],
                difficulty=difficulty,
            )

        raise ValueError(f"Unsupported module '{module}'.")

    async def _generate_and_validate_with_retry(
        self,
        *,
        module: str,
        model: str,
        sys_p: str,
        user_p: str,
        strict_academic_length: bool = False,
        existing_speaking_questions: set[str] | None = None,
    ) -> dict[str, Any]:
        last_report: ValidationReport | None = None
        prompt_to_send = user_p
        for _ in range(2):
            try:
                raw = await self.ollama._generate_json(model, sys_p, prompt_to_send)
            except (AIProviderAuthError, AIProviderRateLimitError):
                raise
            report = validate_generated_test(
                module,
                raw,
                strict_academic_length=strict_academic_length,
                existing_speaking_questions=existing_speaking_questions,
            )
            if report.valid:
                return raw
            last_report = report
            prompt_to_send = (
                f"{user_p}\n\nPREVIOUS OUTPUT FAILED STRICT VALIDATION — FIX ALL ERRORS BELOW:\n"
                + "\n".join(f"- {e}" for e in report.errors)
            )
        raise ValidationFailedError(last_report or ValidationReport(valid=False, errors=["Validation failed."]))

    async def generate_with_ollama(
        self,
        db: Session,
        *,
        module: str,
        theme: str,
        model_override: str | None = None,
    ) -> dict:
        """Backward-compatible wrapper for /api/factory/generate."""
        profile = db.get(UserProfile, 1)
        if hasattr(self.ollama, "current_target"):
            model = self.ollama.current_target(model_override=model_override).model
        else:
            model = model_override or (profile.ollama_model if profile else "gemma4:e4b")
        db.rollback()  # the AI can take minutes: wait without a database connection
        mod = module.lower()

        if mod == "speaking":
            sys_p = (
                "Create a 100% original IELTS Speaking topic set (Parts 1, 2, 3). Return ONLY valid JSON:\n"
                '{"title":"...","category":"...","difficulty":"Band 7-8",'
                '"part1_questions":["q1","q2","q3"],'
                '"part2_cue_card":{"prompt":"Describe ...","bullets":["b1","b2","b3","b4"],"prep_seconds":60,"speak_seconds":120},'
                '"part3_questions":["q1","q2","q3"]}'
            )
            raw = await self.ollama._generate_json(model, sys_p, f"Theme: {theme}")
            return self._persist_validated(
                db, module="speaking", data=raw, source_type="open_academic_api", source_attribution=f"AI Generated ({model})"
            )

        if mod == "writing":
            sys_p = (
                "Create a 100% original IELTS Writing Task 2 Academic essay prompt. Return ONLY valid JSON:\n"
                '{"task_type":"TASK_2","exam_track":"Academic","category":"Discussion (Both Views)",'
                '"title":"...","prompt_text":"...\\n\\nWrite at least 250 words.","chart_data":null,'
                '"min_words":250,"recommended_minutes":40}'
            )
            raw = await self.ollama._generate_json(model, sys_p, f"Theme: {theme}")
            return self._persist_validated(
                db, module="writing", data=raw, source_type="open_academic_api", source_attribution=f"AI Generated ({model})"
            )

        if mod == "reading":
            sys_p = (
                "Create a 100% original IELTS Academic Reading passage (4 paragraphs A-D, ~450 words total) "
                "with 6 verified exam questions (mix of TFNG, FILL_BLANK, MCQ). Every answer MUST be directly "
                "supported by the passage text. Return ONLY valid JSON:\n"
                '{"title":"Academic Reading Drill: ...","exam_track":"Academic","duration_minutes":20,'
                '"passages":[{"id":"p1","title":"Passage 1: ...",'
                '"paragraphs":[{"label":"A","text":"..."},{"label":"B","text":"..."},{"label":"C","text":"..."},{"label":"D","text":"..."}],'
                '"questions":[{"number":1,"type":"TFNG","prompt":"...","options":["TRUE","FALSE","NOT GIVEN"],"accepted_answers":["TRUE"],"explanation":"Paragraph A states..."}]}]}'
            )
            raw = await self.ollama._generate_json(model, sys_p, f"Academic Topic: {theme}")
            return self._persist_validated(
                db, module="reading", data=raw, source_type="open_academic_api", source_attribution=f"AI Generated ({model})"
            )

        if mod == "listening":
            sys_p = (
                "Create a 100% original IELTS Listening Section (multi-turn dialogue or lecture script + 6 verified "
                "questions: FILL_BLANK and MCQ). Every answer MUST appear explicitly in script_turns. Return ONLY valid JSON:\n"
                '{"title":"Listening Practice: ...","duration_minutes":10,'
                '"sections":[{"part":1,"title":"Section 1: ...","context":"You will hear...",'
                '"script_turns":[{"speaker":"Host","text":"..."},{"speaker":"Guest","text":"..."}],'
                '"questions":[{"number":1,"type":"FILL_BLANK","prompt":"...","options":[],"accepted_answers":["..."],"explanation":"..."}]}]}'
            )
            raw = await self.ollama._generate_json(model, sys_p, f"Listening Scenario: {theme}")
            return self._persist_validated(
                db, module="listening", data=raw, source_type="open_academic_api", source_attribution=f"AI Generated ({model})"
            )

        raise ValueError(f"Unsupported generator module '{module}'.")

    def delete_bank_item(self, db: Session, *, module: str, item_id: int) -> dict[str, Any]:
        mod = (module or "").strip().lower()
        model_map: dict[str, tuple[Any, Any, Any]] = {
            "reading": (ReadingTest, ReadingAttempt, ReadingAttempt.test_id),
            "listening": (ListeningTest, ListeningAttempt, ListeningAttempt.test_id),
            "writing": (WritingPrompt, WritingSubmission, WritingSubmission.prompt_id),
            "speaking": (SpeakingTopic, SpeakingSession, SpeakingSession.topic_id),
        }
        entry = model_map.get(mod)
        if entry is None:
            raise ValueError(f"Unsupported module '{module}'.")
        orm_cls, dep_cls, dep_fk_col = entry

        # Inspect target metadata before deleting from question_bank.db so dependent exam history is protected
        items_for_mod = self.qb_store.list_items(module=mod).get(mod, [])
        target_meta = next((it for it in items_for_mod if int(it["id"]) == int(item_id)), None)
        if target_meta is None:
            raise KeyError(f"{module} item {item_id} not found.")
        if target_meta.get("source_type") == "built_in":
            raise ValueError("Built-in IELTS Eats bank items cannot be deleted.")

        row = db.query(orm_cls).filter(orm_cls.slug == target_meta["slug"]).first()
        if row is not None:
            dep_count = db.query(dep_cls).filter(dep_fk_col == row.id).count()
            if dep_count > 0:
                raise ValueError(
                    f"Cannot delete '{target_meta['title']}' because {dep_count} recorded exam attempt(s) reference it."
                )

        deleted = self.qb_store.delete_item(mod, item_id)
        if row is not None:
            db.delete(row)
            db.commit()
        return deleted
