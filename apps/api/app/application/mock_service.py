"""Deterministic Reading & Listening CBT grading + Dashboard & Study Plan service."""

from __future__ import annotations

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.domain.grading import grade_objective_question
from app.domain.scoring import (
    academic_reading_raw_to_band,
    compute_overall_band,
    listening_raw_to_band,
    round_ielts_band,
)
from app.infrastructure.models import (
    FullMockExam,
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    UserProfile,
    WritingSubmission,
)


def _require_an_answer(results: list[dict]) -> None:
    if not any(r["user_answer"] for r in results):
        raise ValueError("Answer at least one question before you submit.")


class MockTestService:
    def grade_reading(
        self,
        db: Session,
        *,
        test_id: int,
        answers: dict[str, str],
        time_spent_seconds: int = 0,
        part_index: int | None = None,
    ) -> ReadingAttempt:
        test = db.get(ReadingTest, test_id)
        if not test:
            raise ValueError(f"Reading test {test_id} not found.")

        passages = test.passages_json
        if part_index is not None:
            if part_index < 0 or part_index >= len(passages):
                raise ValueError(f"Invalid reading passage index {part_index}.")
            passages = [passages[part_index]]

        results: list[dict] = []
        correct = 0
        total = 0

        for passage in passages:
            for q in passage.get("questions", []):
                total += 1
                q_num = str(q["number"])
                user_ans = str(answers.get(q_num, "")).strip()
                accepted = q.get("accepted_answers", [])
                is_correct = grade_objective_question(user_ans, accepted, q.get("type", "FILL_BLANK"))
                if is_correct:
                    correct += 1
                results.append(
                    {
                        "number": q["number"],
                        "type": q.get("type", "FILL_BLANK"),
                        "user_answer": user_ans,
                        "accepted_answers": accepted,
                        "is_correct": is_correct,
                        "explanation": q.get("explanation", ""),
                    }
                )

        _require_an_answer(results)
        band = academic_reading_raw_to_band(correct, total)
        attempt = ReadingAttempt(
            test_id=test.id,
            answers_json=answers,
            results_json=results,
            correct_count=correct,
            total_questions=total,
            band_score=band,
            counts_toward_band=part_index is None,
            time_spent_seconds=max(0, int(time_spent_seconds)),
        )
        db.add(attempt)
        db.commit()
        db.refresh(attempt)
        return attempt

    def grade_listening(
        self,
        db: Session,
        *,
        test_id: int,
        answers: dict[str, str],
        time_spent_seconds: int = 0,
        part_index: int | None = None,
    ) -> ListeningAttempt:
        test = db.get(ListeningTest, test_id)
        if not test:
            raise ValueError(f"Listening test {test_id} not found.")

        sections = test.sections_json
        if part_index is not None:
            if part_index < 0 or part_index >= len(sections):
                raise ValueError(f"Invalid listening section index {part_index}.")
            sections = [sections[part_index]]

        results: list[dict] = []
        correct = 0
        total = 0

        for section in sections:
            for q in section.get("questions", []):
                total += 1
                q_num = str(q["number"])
                user_ans = str(answers.get(q_num, "")).strip()
                accepted = q.get("accepted_answers", [])
                is_correct = grade_objective_question(user_ans, accepted, q.get("type", "FILL_BLANK"))
                if is_correct:
                    correct += 1
                results.append(
                    {
                        "number": q["number"],
                        "section": section.get("part"),
                        "type": q.get("type", "FILL_BLANK"),
                        "user_answer": user_ans,
                        "accepted_answers": accepted,
                        "is_correct": is_correct,
                        "explanation": q.get("explanation", ""),
                    }
                )

        _require_an_answer(results)
        band = listening_raw_to_band(correct, total)
        attempt = ListeningAttempt(
            test_id=test.id,
            answers_json=answers,
            results_json=results,
            correct_count=correct,
            total_questions=total,
            band_score=band,
            counts_toward_band=part_index is None,
            time_spent_seconds=max(0, int(time_spent_seconds)),
        )
        db.add(attempt)
        db.commit()
        db.refresh(attempt)
        return attempt

    def create_or_update_full_mock(
        self,
        db: Session,
        *,
        exam_id: int | None = None,
        title: str = "Full 4-Module IELTS Mock Exam",
        exam_track: str = "Academic",
        listening_band: float | None = None,
        reading_band: float | None = None,
        writing_band: float | None = None,
        speaking_band: float | None = None,
    ) -> FullMockExam:
        exam = db.get(FullMockExam, exam_id) if exam_id is not None else FullMockExam(title=title, exam_track=exam_track)
        if not exam:
            raise ValueError(f"Full mock exam {exam_id} not found.")
        if listening_band is not None:
            exam.listening_band = round_ielts_band(listening_band)
        if reading_band is not None:
            exam.reading_band = round_ielts_band(reading_band)
        if writing_band is not None:
            exam.writing_band = round_ielts_band(writing_band)
        if speaking_band is not None:
            exam.speaking_band = round_ielts_band(speaking_band)

        scores = [
            s
            for s in [exam.listening_band, exam.reading_band, exam.writing_band, exam.speaking_band]
            if s is not None
        ]
        if scores:
            exam.overall_band = compute_overall_band(scores)
        if len(scores) == 4:
            exam.status = "completed"
        db.add(exam)
        db.commit()
        db.refresh(exam)
        return exam

    def build_dashboard(self, db: Session) -> dict:
        profile = db.get(UserProfile, 1)
        if not profile:
            profile = UserProfile(
                id=1,
                name="IELTS Candidate",
                exam_type="Academic",
                target_band=7.5,
                ollama_model="gemma4:e4b",
            )
            db.add(profile)
            db.commit()
            db.refresh(profile)

        latest_writing_band = db.scalar(
            select(WritingSubmission.overall_band)
            .order_by(desc(WritingSubmission.created_at), desc(WritingSubmission.id))
            .limit(1)
        )
        latest_speaking_band = db.scalar(
            select(SpeakingSession.overall_band)
            .where(SpeakingSession.overall_band.is_not(None))
            .order_by(desc(SpeakingSession.created_at), desc(SpeakingSession.id))
            .limit(1)
        )
        latest_reading_band = db.scalar(
            select(ReadingAttempt.band_score)
            .where(ReadingAttempt.counts_toward_band)
            .order_by(desc(ReadingAttempt.created_at), desc(ReadingAttempt.id))
            .limit(1)
        )
        latest_listening_band = db.scalar(
            select(ListeningAttempt.band_score)
            .where(ListeningAttempt.counts_toward_band)
            .order_by(desc(ListeningAttempt.created_at), desc(ListeningAttempt.id))
            .limit(1)
        )

        module_bands = {
            "writing": latest_writing_band,
            "speaking": latest_speaking_band,
            "reading": latest_reading_band,
            "listening": latest_listening_band,
        }
        available_scores = [v for v in module_bands.values() if v is not None]
        estimated_overall = compute_overall_band(available_scores) if available_scores else None

        # Build honest, targeted daily study recommendations based on weakest or untested modules
        study_plan: list[dict] = []
        target = profile.target_band
        for mod, href, label in [
            ("speaking", "/speaking", "AI Speaking Studio"),
            ("writing", "/writing", "AI Writing Lab"),
            ("reading", "/reading", "Reading CBT Mock"),
            ("listening", "/listening", "Listening CBT Mock"),
        ]:
            score = module_bands[mod]
            if score is None:
                study_plan.append(
                    {
                        "module": mod,
                        "priority": "High",
                        "title": f"Take your baseline {label}",
                        "reason": "No recorded band yet — establish your starting score.",
                        "href": href,
                    }
                )
            elif score < target:
                gap = round(target - score, 1)
                study_plan.append(
                    {
                        "module": mod,
                        "priority": "High" if gap >= 1.0 else "Medium",
                        "title": f"Raise {mod.title()} from Band {score:.1f} toward {target:.1f}",
                        "reason": f"Currently {gap:.1f} bands below your target ({target:.1f}).",
                        "href": href,
                    }
                )
            else:
                study_plan.append(
                    {
                        "module": mod,
                        "priority": "Maintain",
                        "title": f"Maintain {mod.title()} strength (Band {score:.1f})",
                        "reason": "At or above target band — run 1 timed drill every 3 days.",
                        "href": href,
                    }
                )

        return {
            "profile": {
                "name": profile.name,
                "exam_type": profile.exam_type,
                "target_band": profile.target_band,
                "exam_date": profile.exam_date,
                "ollama_model": profile.ollama_model,
            },
            "module_bands": module_bands,
            "estimated_overall": estimated_overall,
            "counts": {
                "writing": int(db.scalar(select(func.count(WritingSubmission.id))) or 0),
                "speaking": int(db.scalar(select(func.count(SpeakingSession.id))) or 0),
                "reading": int(db.scalar(select(func.count(ReadingAttempt.id))) or 0),
                "listening": int(db.scalar(select(func.count(ListeningAttempt.id))) or 0),
            },
            "study_plan": study_plan,
        }
