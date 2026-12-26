"""Application use-cases for AI Writing evaluation & history."""

from __future__ import annotations

import re
from sqlalchemy.orm import Session

from app.application.ports import AIProviderUnavailableError, LLMGraderPort
from app.domain.annotations import verify_line_annotations
from app.domain.scoring import compute_overall_band, compute_weighted_writing_band
from app.domain.writing_fallback import deterministic_writing_fallback
from app.infrastructure.llm_factory import provider_display_label
from app.infrastructure.models import UserProfile, WritingPrompt, WritingSubmission


MIN_SUBMISSION_WORDS = 30


class WritingValidationError(ValueError):
    """Raised when a Writing submission fails minimum exam validity rules (e.g., <30 words)."""


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", text or ""))


class WritingService:
    def __init__(self, grader: LLMGraderPort):
        self.grader = grader

    async def evaluate_and_save(
        self,
        db: Session,
        *,
        prompt_id: int,
        essay_text: str,
        time_spent_seconds: int = 0,
        model_override: str | None = None,
    ) -> dict:
        result = await self._evaluate(
            db,
            prompt_id=prompt_id,
            essay_text=essay_text,
            time_spent_seconds=time_spent_seconds,
            model_override=model_override,
        )
        db.add(result["submission"])
        db.commit()
        db.refresh(result["submission"])
        return result

    async def _evaluate(
        self,
        db: Session,
        *,
        prompt_id: int,
        essay_text: str,
        time_spent_seconds: int,
        model_override: str | None,
    ) -> dict:
        """Grade one essay. The returned submission is not saved yet."""
        prompt = db.get(WritingPrompt, prompt_id)
        if not prompt:
            raise ValueError(f"Writing prompt {prompt_id} not found.")

        word_count = count_words(essay_text)
        if word_count < MIN_SUBMISSION_WORDS:
            raise WritingValidationError(
                f"Essay too short to grade honestly ({word_count} words). "
                f"Write at least {MIN_SUBMISSION_WORDS} words before evaluating "
                f"(official IELTS target: {prompt.min_words}+ words)."
            )

        profile = db.get(UserProfile, 1)
        if hasattr(self.grader, "current_target"):
            target = self.grader.current_target(model_override=model_override)
            model = target.model
            default_provider = target.provider
        else:
            model = model_override or (profile.ollama_model if profile else "gemma4:e4b")
            default_provider = "ollama"

        evaluation_mode = ""
        failover_events: list[str] = []
        try:
            grade = await self.grader.grade_writing(
                task_type=prompt.task_type,
                prompt_text=prompt.prompt_text,
                essay_text=essay_text,
                word_count=word_count,
                min_words=prompt.min_words,
                model=model,
            )
            provider_used = grade.provider_used or default_provider
            provider_label = provider_display_label(provider_used)
            actual_model = grade.model_used or model
            failover_events = list(getattr(grade, "failover_events", []) or [])
            evaluation_mode = f"{provider_label} ({actual_model})"
        except AIProviderUnavailableError as exc:
            # Propagate invalid API keys (401/403) and rate limits (429) honestly
            if exc.status_code in (401, 403, 429):
                raise
            # Transparent, reproducible deterministic offline fallback when all providers are unreachable (503)
            failover_events = list(getattr(exc, "failover_events", []) or [])
            grade, evaluation_mode = deterministic_writing_fallback(
                task_type=prompt.task_type,
                prompt_text=prompt.prompt_text,
                essay_text=essay_text,
                word_count=word_count,
                min_words=prompt.min_words,
            )
            provider_used = "deterministic_offline"
            provider_label = "Deterministic Offline Fallback"
            actual_model = grade.model_used

        overall = compute_overall_band(
            [
                grade.task_achievement,
                grade.coherence_cohesion,
                grade.lexical_resource,
                grade.grammatical_range,
            ]
        )

        # Ensure all line_annotations are strictly verified verbatim substrings of the user's real essay
        raw_lines = [
            {
                "original_excerpt": la.original_excerpt,
                "issue_type": la.issue_type,
                "explanation": la.explanation,
                "suggested_fix": la.suggested_fix,
                "band9_alternative": la.band9_alternative,
            }
            for la in getattr(grade, "line_annotations", [])
        ] or [
            {
                "original_excerpt": a.original,
                "issue_type": a.category,
                "explanation": a.issue,
                "suggested_fix": a.suggestion,
                "band9_alternative": a.suggestion,
            }
            for a in grade.annotations
        ]
        verified_lines = verify_line_annotations(essay_text, raw_lines)
        band9_rewrite = (getattr(grade, "band9_model_rewrite", "") or grade.band8_rewrite).strip()

        # Persist both legacy annotation fields and enriched line_annotations cleanly
        persisted_annotations = [
            {
                "original": a.original,
                "issue": a.issue,
                "suggestion": a.suggestion,
                "category": a.category,
            }
            for a in grade.annotations
        ]
        if verified_lines:
            # Attach structured line_annotations metadata onto matching legacy annotations without cross-contamination
            legacy_by_orig: dict[str, dict] = {}
            for item in persisted_annotations:
                key = str(item.get("original") or "").strip().lower()
                if key and key not in legacy_by_orig:
                    legacy_by_orig[key] = item
            for v in verified_lines:
                v_key = v["original_excerpt"].strip().lower()
                if v_key in legacy_by_orig:
                    legacy_by_orig[v_key].update(v)
                else:
                    persisted_annotations.append(
                        {
                            "original": v["original_excerpt"],
                            "issue": v["explanation"],
                            "suggestion": v["suggested_fix"],
                            "category": v["issue_type"].title(),
                            **v,
                        }
                    )

        submission = WritingSubmission(
            prompt_id=prompt.id,
            essay_text=essay_text.strip(),
            word_count=word_count,
            time_spent_seconds=max(0, int(time_spent_seconds)),
            task_achievement=grade.task_achievement,
            coherence_cohesion=grade.coherence_cohesion,
            lexical_resource=grade.lexical_resource,
            grammatical_range=grade.grammatical_range,
            overall_band=overall,
            summary_feedback=grade.summary_feedback,
            strengths_json=grade.strengths,
            improvements_json=grade.improvements,
            annotations_json=persisted_annotations,
            band8_rewrite=band9_rewrite,
            model_used=actual_model,
        )
        return {
            "submission": submission,
            "provider_used": provider_used,
            "provider_label": provider_label,
            "evaluation_mode": evaluation_mode,
            "failover_events": failover_events,
            "paragraph_feedback": grade.paragraph_feedback,
            "line_annotations": verified_lines,
            "band9_model_rewrite": band9_rewrite,
            "min_words": prompt.min_words,
            "under_length": word_count < prompt.min_words,
        }

    async def evaluate_paired_exam(
        self,
        db: Session,
        *,
        task1_prompt_id: int,
        task1_essay: str,
        task2_prompt_id: int,
        task2_essay: str,
        time_spent_seconds: int = 0,
        model_override: str | None = None,
    ) -> dict:
        """Evaluate both Academic Writing Task 1 and Task 2 together using official 1/3 + 2/3 weighting."""
        t1_words = count_words(task1_essay)
        t2_words = count_words(task2_essay)
        if t1_words < MIN_SUBMISSION_WORDS:
            raise WritingValidationError(
                f"Task 1 response too short ({t1_words} words). Write at least {MIN_SUBMISSION_WORDS} words (target 150+)."
            )
        if t2_words < MIN_SUBMISSION_WORDS:
            raise WritingValidationError(
                f"Task 2 essay too short ({t2_words} words). Write at least {MIN_SUBMISSION_WORDS} words (target 250+)."
            )

        if not db.get(WritingPrompt, task1_prompt_id):
            raise ValueError(f"Writing prompt {task1_prompt_id} not found.")
        if not db.get(WritingPrompt, task2_prompt_id):
            raise ValueError(f"Writing prompt {task2_prompt_id} not found.")

        safe_time = max(0, int(time_spent_seconds))
        t1_time = safe_time // 3
        t2_time = safe_time - t1_time

        t1_res = await self._evaluate(
            db,
            prompt_id=task1_prompt_id,
            essay_text=task1_essay,
            time_spent_seconds=t1_time,
            model_override=model_override,
        )
        t2_res = await self._evaluate(
            db,
            prompt_id=task2_prompt_id,
            essay_text=task2_essay,
            time_spent_seconds=t2_time,
            model_override=model_override,
        )
        # Saved together: if either task can't be graded, a retry must not leave extra copies of the other.
        submissions = [t1_res["submission"], t2_res["submission"]]
        db.add_all(submissions)
        db.commit()
        for submission in submissions:
            db.refresh(submission)
        t1_band = float(t1_res["submission"].overall_band)
        t2_band = float(t2_res["submission"].overall_band)
        weighted_overall = compute_weighted_writing_band(t1_band, t2_band)
        return {
            "overall_band": weighted_overall,
            "task1_band": t1_band,
            "task2_band": t2_band,
            "formula": "round_to_0.5((Task1 + 2 * Task2) / 3)",
            "task1": t1_res,
            "task2": t2_res,
        }
