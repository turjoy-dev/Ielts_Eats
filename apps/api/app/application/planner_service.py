"""Adaptive IELTS Study Roadmap & Daily Planner wired to live Analytics + SM-2 Vocabulary."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domain.local_day import local_today, utc_start_of
from app.application.analytics_service import AnalyticsService
from app.domain.scoring import compute_overall_band, round_ielts_band
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.models import (
    CheckpointMock,
    FullMockExam,
    ListeningAttempt,
    PlannerTask,
    ReadingAttempt,
    SpeakingSession,
    StudyPhase,
    WritingSubmission,
)


PHASE_MODULE_LINKS: dict[str, dict[str, str]] = {
    "listening": {"label": "Listening CBT", "href": "/listening"},
    "reading": {"label": "Reading CBT", "href": "/reading"},
    "writing": {"label": "Academic Writing", "href": "/writing"},
    "speaking": {"label": "Speaking Studio", "href": "/speaking"},
    "vocabulary": {"label": "1–3–7 Vocab & SM-2", "href": "/vocab-course"},
}

FOUR_MODULES: tuple[str, ...] = ("listening", "reading", "writing", "speaking")


MODULE_DRILLS: dict[str, dict[str, Any]] = {
    "reading": {
        "foundation": ("Reading Passage 1 Drill (TFNG & Scanning)", "Practice evidence-backed scanning with the phrase highlighter.", "/reading?mode=part", 20),
        "drill": ("Targeted Academic Reading Drill (20m)", "Focus on Matching Headings & Summary Completion accuracy.", "/reading?mode=part", 25),
        "timed": ("Full 40-Q Academic Reading Exam (60m)", "Simulate real CBT timing across Passages 1–3.", "/reading?mode=full", 60),
    },
    "listening": {
        "foundation": ("Listening Section 1–2 Audio Drill", "Train number/date/spelling precision with distractor traps.", "/listening?mode=part", 15),
        "drill": ("Listening Section 3–4 Academic Audio Drill", "Practice academic dialogue & lecture signposting.", "/listening?mode=part", 20),
        "timed": ("Full 40-Q Listening Exam (30m • 1-Play Lock)", "Complete all 4 sections under strict 1-play exam rules.", "/listening?mode=full", 30),
    },
    "writing": {
        "foundation": ("Writing Task 1 Structure & Overview Practice", "Write 150+ words summarizing key trends and comparisons.", "/writing", 25),
        "drill": ("Writing Task 2 Band 8+ Essay & Line Review", "Draft 250+ words and inspect every inline grammar/lexical fix.", "/writing", 40),
        "timed": ("Full 60-Min Writing Exam (Task 1 + Task 2)", "Manage 20m Task 1 + 40m Task 2 under countdown pressure.", "/writing?mode=full", 60),
    },
    "speaking": {
        "foundation": ("Speaking Part 1 Fluency Warmup", "Record 3 interview answers targeting 125–155 WPM with low fillers.", "/speaking", 15),
        "drill": ("Speaking Part 2 Cue Card (1m Prep + 2m Talk)", "Use the scratchpad & hit the 1:45 wrap-up cue cleanly.", "/speaking", 20),
        "timed": ("Full 3-Part AI Speaking Simulation (14m)", "Complete Parts 1, 2 & 3 back-to-back and study Band 9 rewrites.", "/speaking?mode=full", 20),
    },
}


def _utc_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


class PlannerService:
    def __init__(self, analytics: AnalyticsService | None = None):
        self.analytics = analytics or AnalyticsService()

    def get_profile(self, db: Session) -> dict[str, Any]:
        sp = self.analytics.get_or_create_study_profile(db)
        days_left = self._days_until_exam(sp.exam_date)
        return {
            "target_band": sp.target_band,
            "exam_date": sp.exam_date,
            "daily_minutes": sp.daily_minutes,
            "daily_goal_sessions": sp.daily_goal_sessions,
            "days_until_exam": days_left,
        }

    def update_profile(
        self,
        db: Session,
        *,
        target_band: float | None = None,
        exam_date: str | None = None,
        daily_minutes: int | None = None,
        daily_goal_sessions: int | None = None,
    ) -> dict[str, Any]:
        updated = self.analytics.update_goal(
            db,
            target_band=target_band,
            exam_date=exam_date,
            daily_minutes=daily_minutes,
            daily_goal_sessions=daily_goal_sessions,
        )
        return {
            **updated,
            "days_until_exam": self._days_until_exam(updated["exam_date"]),
        }

    def _days_until_exam(self, exam_date_str: str | None) -> int | None:
        if not exam_date_str:
            return None
        try:
            target = date.fromisoformat(exam_date_str[:10])
            delta = (target - local_today()).days
            return max(0, delta)
        except ValueError:
            return None

    def generate_roadmap(self, db: Session, vocab_bank: VocabBank | None = None) -> dict[str, Any]:
        """Build & persist an adaptive Week-by-Week IELTS Roadmap weighted by real Analytics weak areas."""
        sp = self.analytics.get_or_create_study_profile(db)
        overview = self.analytics.get_overview(db, vocab_bank=vocab_bank)
        today = local_today()

        days_left = self._days_until_exam(sp.exam_date)
        total_weeks = 4 if days_left is None else max(2, min(8, (days_left + 6) // 7))

        # Rank 4 IELTS modules from weakest/untested -> strongest
        mod_scores: list[tuple[str, float]] = []
        for mod in ("writing", "speaking", "reading", "listening"):
            avg = overview["modules"][mod]["average_band"]
            # Untested modules get priority (0.0) so baseline is established quickly
            mod_scores.append((mod, -1.0 if avg is None else float(avg)))
        mod_scores.sort(key=lambda x: x[1])
        ranked_mods = [m for m, _ in mod_scores]
        weakest = ranked_mods[0]
        second_weakest = ranked_mods[1]

        # Clear previous plan tasks so regenerated roadmap is clean and authoritative
        db.query(PlannerTask).delete()
        db.flush()

        due_vocab = overview["vocab"]["due_reviews"]
        created_tasks: list[PlannerTask] = []

        for week in range(1, total_weeks + 1):
            if week == 1:
                phase = "Foundation"
            elif week == total_weeks:
                phase = "Mock Sprint"
            elif week == total_weeks - 1 and total_weeks >= 3:
                phase = "Timed Full Modules"
            else:
                phase = "Targeted Drills"

            week_start = today + timedelta(days=(week - 1) * 7)

            # Day 0 of week: Active SM-2 Vocabulary session
            v_title = (
                f"Review {min(30, due_vocab)} Due Band 8–9 Vocabulary Cards (SM-2)"
                if week == 1 and due_vocab > 0
                else f"Week {week} Band 8–9 Vocabulary & Active Sentence Lab"
            )
            created_tasks.append(
                PlannerTask(
                    week_number=week,
                    phase=phase,
                    scheduled_date=week_start.isoformat(),
                    module="vocabulary",
                    title=v_title,
                    description="Complete spaced-repetition active recall and write 3 original Band 9 sentences.",
                    href="/vocabulary",
                    duration_minutes=min(20, sp.daily_minutes),
                )
            )

            # Weight weakest modules heavier across the week
            if phase == "Foundation":
                seq = [weakest, second_weakest, ranked_mods[2], ranked_mods[3]]
                tier = "foundation"
            elif phase == "Targeted Drills":
                seq = [weakest, second_weakest, weakest, ranked_mods[2]]
                tier = "drill"
            elif phase == "Timed Full Modules":
                seq = [weakest, second_weakest, ranked_mods[2], ranked_mods[3]]
                tier = "timed"
            else:  # Mock Sprint
                seq = [weakest, second_weakest]
                tier = "timed"

            for offset, mod in enumerate(seq):
                title, desc, href, mins = MODULE_DRILLS[mod][tier]
                sched = (week_start + timedelta(days=offset if offset < 6 else 5)).isoformat()
                created_tasks.append(
                    PlannerTask(
                        week_number=week,
                        phase=phase,
                        scheduled_date=sched,
                        module=mod,
                        title=title,
                        description=desc,
                        href=href,
                        duration_minutes=min(mins, max(20, sp.daily_minutes)),
                    )
                )

            # Weekly Full Mock Exam Milestone on Day 6 of each week
            created_tasks.append(
                PlannerTask(
                    week_number=week,
                    phase=phase,
                    scheduled_date=(week_start + timedelta(days=5)).isoformat(),
                    module="mock-exam",
                    title=f"Week {week} Milestone: Full 4-Module Mock Exam Scorecard",
                    description="Log all 4 module bands in the Mock Exam Hub and inspect your Official 0.5-Rounded Overall Band.",
                    href="/mock-exam",
                    duration_minutes=60,
                )
            )

        db.add_all(created_tasks)
        db.commit()
        return self._format_roadmap_response(
            profile={
                "target_band": sp.target_band,
                "exam_date": sp.exam_date,
                "daily_minutes": sp.daily_minutes,
                "daily_goal_sessions": sp.daily_goal_sessions,
                "days_until_exam": days_left,
            },
            tasks=created_tasks,
            due_vocab_count=int(due_vocab),
            today_str=today.isoformat(),
        )

    def get_today_and_roadmap(self, db: Session, vocab_bank: VocabBank | None = None) -> dict[str, Any]:
        profile = self.get_profile(db)
        tasks = (
            db.query(PlannerTask)
            .order_by(PlannerTask.week_number.asc(), PlannerTask.scheduled_date.asc(), PlannerTask.id.asc())
            .all()
        )
        today_str = local_today().isoformat()

        # Live due SM-2 vocab card count via lightweight indexed COUNT(*)
        due_vocab_count = 0
        if vocab_bank is not None:
            try:
                if hasattr(vocab_bank, "get_due_count"):
                    due_vocab_count = int(vocab_bank.get_due_count())
                else:
                    due_vocab_count = int(vocab_bank.get_stats().get("due_reviews", 0))
            except Exception:
                due_vocab_count = 0

        return self._format_roadmap_response(
            profile=profile,
            tasks=tasks,
            due_vocab_count=due_vocab_count,
            today_str=today_str,
        )

    def _format_roadmap_response(
        self,
        *,
        profile: dict[str, Any],
        tasks: list[PlannerTask],
        due_vocab_count: int,
        today_str: str,
    ) -> dict[str, Any]:

        def _serialize(t: PlannerTask) -> dict[str, Any]:
            return {
                "id": t.id,
                "week_number": t.week_number,
                "phase": t.phase,
                "scheduled_date": t.scheduled_date,
                "module": t.module,
                "title": t.title,
                "description": t.description,
                "href": t.href,
                "duration_minutes": t.duration_minutes,
                "completed": t.completed,
                "completed_at": _utc_iso(t.completed_at),
            }

        serialized = [_serialize(t) for t in tasks]
        today_tasks = [t for t in serialized if t["scheduled_date"] <= today_str and not t["completed"]]
        today_completed = [t for t in serialized if t["scheduled_date"] == today_str and t["completed"]]
        # Show all scheduled for today + any overdue uncompleted up to 5 items
        today_queue = (today_tasks + today_completed)[:6]
        if not today_queue and serialized:
            today_queue = [t for t in serialized if not t["completed"]][:4] or serialized[:4]

        # Group roadmap by week
        weeks_map: dict[int, dict[str, Any]] = {}
        for t in serialized:
            wk = t["week_number"]
            if wk not in weeks_map:
                weeks_map[wk] = {
                    "week_number": wk,
                    "phase": t["phase"],
                    "completed_count": 0,
                    "total_count": 0,
                    "tasks": [],
                }
            weeks_map[wk]["tasks"].append(t)
            weeks_map[wk]["total_count"] += 1
            if t["completed"]:
                weeks_map[wk]["completed_count"] += 1

        total_done = sum(1 for t in serialized if t["completed"])
        return {
            "profile": profile,
            "has_roadmap": len(serialized) > 0,
            "due_vocab_cards": due_vocab_count,
            "today_date": today_str,
            "today_tasks": today_queue,
            "roadmap_weeks": list(weeks_map.values()),
            "overall_progress": {
                "completed": total_done,
                "total": len(serialized),
                "pct": int(round((total_done / len(serialized)) * 100)) if serialized else 0,
            },
        }

    def toggle_task(self, db: Session, task_id: int) -> dict[str, Any]:
        task = db.get(PlannerTask, task_id)
        if not task:
            raise ValueError(f"Planner task {task_id} not found.")
        task.completed = not task.completed
        task.completed_at = datetime.now(timezone.utc) if task.completed else None
        db.add(task)
        db.commit()
        db.refresh(task)
        return {
            "id": task.id,
            "week_number": task.week_number,
            "phase": task.phase,
            "scheduled_date": task.scheduled_date,
            "module": task.module,
            "title": task.title,
            "description": task.description,
            "href": task.href,
            "duration_minutes": task.duration_minutes,
            "completed": task.completed,
            "completed_at": _utc_iso(task.completed_at),
        }

    # =========================================================================
    # CLOSED-LOOP DIAGNOSTIC -> PHASE-01 -> 2-WEEK CHECKPOINT AUTO-RECALIBRATION
    # =========================================================================

    def _resolve_diagnostic_and_current(self, db: Session) -> dict[str, Any]:
        """Compute honest diagnostic baseline and live current module bands from SQLite (zero fabrication)."""
        sp = self.analytics.get_or_create_study_profile(db)
        target_band = float(sp.target_band)

        latest_l = (
            db.query(ListeningAttempt.band_score)
            .filter(ListeningAttempt.counts_toward_band)
            .order_by(ListeningAttempt.created_at.desc(), ListeningAttempt.id.desc())
            .first()
        )
        latest_r = (
            db.query(ReadingAttempt.band_score)
            .filter(ReadingAttempt.counts_toward_band)
            .order_by(ReadingAttempt.created_at.desc(), ReadingAttempt.id.desc())
            .first()
        )
        latest_w = (
            db.query(WritingSubmission.overall_band)
            .order_by(WritingSubmission.created_at.desc(), WritingSubmission.id.desc())
            .first()
        )
        latest_s = (
            db.query(SpeakingSession.overall_band)
            .filter(SpeakingSession.overall_band.isnot(None))
            .order_by(SpeakingSession.created_at.desc(), SpeakingSession.id.desc())
            .first()
        )
        latest_by_mod: dict[str, float | None] = {
            "listening": float(latest_l[0]) if latest_l and latest_l[0] is not None else None,
            "reading": float(latest_r[0]) if latest_r and latest_r[0] is not None else None,
            "writing": float(latest_w[0]) if latest_w and latest_w[0] is not None else None,
            "speaking": float(latest_s[0]) if latest_s and latest_s[0] is not None else None,
        }

        diag_row = (
            db.query(CheckpointMock)
            .filter(CheckpointMock.checkpoint_type == "diagnostic")
            .order_by(CheckpointMock.created_at.asc(), CheckpointMock.id.asc())
            .first()
        )
        full_mock_row = (
            db.query(FullMockExam)
            .filter(
                FullMockExam.listening_band.isnot(None),
                FullMockExam.reading_band.isnot(None),
                FullMockExam.writing_band.isnot(None),
                FullMockExam.speaking_band.isnot(None),
            )
            .order_by(FullMockExam.created_at.asc(), FullMockExam.id.asc())
            .first()
        )

        if diag_row is not None:
            baseline_bands: dict[str, float | None] = {
                "listening": round_ielts_band(diag_row.listening_band),
                "reading": round_ielts_band(diag_row.reading_band),
                "writing": round_ielts_band(diag_row.writing_band),
                "speaking": round_ielts_band(diag_row.speaking_band),
                "overall": round_ielts_band(diag_row.overall_band),
            }
            diagnostic_status = "completed"
        elif full_mock_row is not None:
            l_b = round_ielts_band(full_mock_row.listening_band or 0.0)
            r_b = round_ielts_band(full_mock_row.reading_band or 0.0)
            w_b = round_ielts_band(full_mock_row.writing_band or 0.0)
            s_b = round_ielts_band(full_mock_row.speaking_band or 0.0)
            baseline_bands = {
                "listening": l_b,
                "reading": r_b,
                "writing": w_b,
                "speaking": s_b,
                "overall": compute_overall_band([l_b, r_b, w_b, s_b]),
            }
            diagnostic_status = "completed"
        elif all(latest_by_mod[m] is not None for m in FOUR_MODULES):
            l_b = round_ielts_band(latest_by_mod["listening"] or 0.0)
            r_b = round_ielts_band(latest_by_mod["reading"] or 0.0)
            w_b = round_ielts_band(latest_by_mod["writing"] or 0.0)
            s_b = round_ielts_band(latest_by_mod["speaking"] or 0.0)
            baseline_bands = {
                "listening": l_b,
                "reading": r_b,
                "writing": w_b,
                "speaking": s_b,
                "overall": compute_overall_band([l_b, r_b, w_b, s_b]),
            }
            diagnostic_status = "completed"
        else:
            baseline_bands = {
                "listening": latest_by_mod["listening"],
                "reading": latest_by_mod["reading"],
                "writing": latest_by_mod["writing"],
                "speaking": latest_by_mod["speaking"],
                "overall": None,
            }
            diagnostic_status = "pending"

        latest_cp = (
            db.query(CheckpointMock)
            .filter(CheckpointMock.checkpoint_type == "phase_checkpoint")
            .order_by(CheckpointMock.created_at.desc(), CheckpointMock.id.desc())
            .first()
        )
        if latest_cp is not None:
            current_bands: dict[str, float | None] = {
                "listening": round_ielts_band(latest_cp.listening_band),
                "reading": round_ielts_band(latest_cp.reading_band),
                "writing": round_ielts_band(latest_cp.writing_band),
                "speaking": round_ielts_band(latest_cp.speaking_band),
                "overall": round_ielts_band(latest_cp.overall_band),
            }
        else:
            current_bands = dict(baseline_bands)

        module_completion = {m: baseline_bands[m] is not None for m in FOUR_MODULES}
        band_gaps: dict[str, float | None] = {
            m: (round(max(0.0, target_band - float(current_bands[m])), 1) if current_bands[m] is not None else None)
            for m in FOUR_MODULES
        }
        overall_gap = (
            round(max(0.0, target_band - float(current_bands["overall"])), 1)
            if current_bands["overall"] is not None
            else None
        )

        return {
            "target_band": target_band,
            "diagnostic_status": diagnostic_status,
            "module_completion": module_completion,
            "baseline_bands": baseline_bands,
            "current_bands": current_bands,
            "band_gaps": band_gaps,
            "overall_gap": overall_gap,
            "diagnostic_row": diag_row,
        }

    def _count_self_practice_in_window(
        self,
        db: Session,
        *,
        start_date_str: str,
        end_date_str: str,
        vocab_bank: VocabBank | None = None,
    ) -> dict[str, int]:
        """Auto-credit real self-directed practices logged in SQLite within [start_date, end_date]."""
        # The window is whole local days; stored timestamps are UTC.
        start_naive = utc_start_of(date.fromisoformat(start_date_str[:10]))
        end_naive = utc_start_of(date.fromisoformat(end_date_str[:10]) + timedelta(days=1))

        def _count_model(model_cls) -> int:
            rows = db.query(model_cls.created_at).all()
            cnt = 0
            for (dt,) in rows:
                if dt is None:
                    continue
                norm = dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
                if start_naive <= norm < end_naive:
                    cnt += 1
            return cnt

        reading_cnt = _count_model(ReadingAttempt)
        listening_cnt = _count_model(ListeningAttempt)
        writing_cnt = _count_model(WritingSubmission)
        speaking_cnt = _count_model(SpeakingSession)

        vocab_cnt = 0
        if vocab_bank is not None and getattr(vocab_bank, "db_path", None) and vocab_bank.db_path.exists():
            start_iso = start_naive.isoformat()
            end_iso = end_naive.isoformat()
            try:
                conn = sqlite3.connect(vocab_bank.db_path, timeout=5.0)
                try:
                    tables = {
                        r[0]
                        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    if "vocab_test_sessions" in tables:
                        vocab_cnt += int(
                            conn.execute(
                                "SELECT COUNT(*) FROM vocab_test_sessions WHERE substr(created_at, 1, 19) >= ? AND substr(created_at, 1, 19) < ?",
                                (start_iso, end_iso),
                            ).fetchone()[0]
                        )
                    if "vocab_cloze_sets" in tables:
                        vocab_cnt += int(
                            conn.execute(
                                "SELECT COUNT(*) FROM vocab_cloze_sets WHERE status = 'submitted' AND substr(submitted_at, 1, 19) >= ? AND substr(submitted_at, 1, 19) < ?",
                                (start_iso, end_iso),
                            ).fetchone()[0]
                        )
                    if "vocab_paragraph_submissions" in tables:
                        vocab_cnt += int(
                            conn.execute(
                                "SELECT COUNT(*) FROM vocab_paragraph_submissions WHERE substr(created_at, 1, 19) >= ? AND substr(created_at, 1, 19) < ?",
                                (start_iso, end_iso),
                            ).fetchone()[0]
                        )
                    if vocab_cnt == 0 and "user_vocab_progress" in tables:
                        vocab_cnt += int(
                            conn.execute(
                                "SELECT COUNT(DISTINCT substr(updated_at, 1, 10)) FROM user_vocab_progress WHERE substr(updated_at, 1, 10) >= ? AND substr(updated_at, 1, 10) < ?",
                                (start_iso, end_iso),
                            ).fetchone()[0]
                        )
                finally:
                    conn.close()
            except Exception:
                vocab_cnt = 0

        return {
            "listening": listening_cnt,
            "reading": reading_cnt,
            "writing": writing_cnt,
            "speaking": speaking_cnt,
            "vocabulary": vocab_cnt,
        }

    def _compute_weighted_quotas(self, bands: dict[str, float | None]) -> tuple[list[str], dict[str, int]]:
        """Rank modules from weakest -> strongest and allocate 2x heavier weekly quotas to the 2 weakest."""
        tie_order = {"writing": 0, "speaking": 1, "reading": 2, "listening": 3}
        ranked = sorted(
            FOUR_MODULES,
            key=lambda m: (-1.0 if bands.get(m) is None else float(bands[m]), tie_order[m]),
        )
        focus_two = [ranked[0], ranked[1]]
        weekly_quotas = {
            ranked[0]: 4,
            ranked[1]: 4,
            ranked[2]: 2,
            ranked[3]: 2,
            "vocabulary": 5,
        }
        return focus_two, weekly_quotas

    async def _build_coach_note(
        self,
        *,
        phase_code: str,
        focus_modules: list[str],
        current_bands: dict[str, float | None],
        target_band: float,
        grader: Any | None = None,
    ) -> str:
        focus_readable = " & ".join(m.title() for m in focus_modules)
        band_summary = ", ".join(
            f"{m.title()}: {current_bands[m]:.1f}" if current_bands.get(m) is not None else f"{m.title()}: untested"
            for m in FOUR_MODULES
        )
        deterministic_note = (
            f"{phase_code} concentrates 67% of your core module reps on {focus_readable} "
            f"(your two largest gaps toward Band {target_band:.1f}; current snapshot: {band_summary}). "
            f"Complete at least 80% of your 2-week quotas or reach Day 14 to unlock your next Full Checkpoint Mock."
        )
        if grader is None:
            return deterministic_note
        try:
            if hasattr(grader, "current_target"):
                target = grader.current_target()
                if target.provider in ("gemini", "groq", "openrouter") and not target.has_credentials:
                    return deterministic_note
                if target.provider == "ollama":
                    health = await target.adapter.check_health()
                    if not health.get("online"):
                        return deterministic_note
            raw = await grader.generate_json(
                model="",
                system_prompt=(
                    "You are a senior IELTS Academic Coach. Write a concise, motivating 2-sentence phase coaching rationale. "
                    'Return ONLY JSON: {"coach_note": "..."}'
                ),
                user_prompt=(
                    f"Phase: {phase_code}\nTarget Band: {target_band:.1f}\n"
                    f"Current Bands: {band_summary}\nTop 2 Weak Focus Modules: {focus_readable}\n"
                    "Explain why these two modules get 4 sessions/week while stronger modules stay in maintenance (2/week)."
                ),
            )
            if isinstance(raw, dict) and isinstance(raw.get("coach_note"), str) and len(raw["coach_note"].strip()) >= 20:
                return raw["coach_note"].strip()[:420]
        except Exception:
            pass
        return deterministic_note

    async def _note_before_writing(self, db: Session, **note_args: Any) -> str:
        """Get the coach note with the database free: the AI can take minutes, and SQLite has one writer.

        Rows read before this call are stale afterwards, so callers read them again before saving.
        """
        db.rollback()
        return await self._build_coach_note(**note_args)

    def _serialize_phase(
        self,
        db: Session,
        phase: StudyPhase,
        *,
        today: date,
        vocab_bank: VocabBank | None = None,
    ) -> dict[str, Any]:
        start_d = date.fromisoformat(phase.start_date[:10])
        end_d = date.fromisoformat(phase.end_date[:10])
        days_elapsed = max(0, (today - start_d).days)
        current_week_num = 1 if days_elapsed < 7 else 2
        week_start = start_d if current_week_num == 1 else (start_d + timedelta(days=7))
        week_end = min(end_d, week_start + timedelta(days=6))

        weekly_quotas: dict[str, int] = {
            k: max(1, int(v))
            for k, v in (phase.weekly_quotas_json or {}).items()
            if k in PHASE_MODULE_LINKS
        }
        if not weekly_quotas:
            weekly_quotas = {"writing": 4, "speaking": 4, "reading": 2, "listening": 2, "vocabulary": 5}

        week_counts = self._count_self_practice_in_window(
            db,
            start_date_str=week_start.isoformat(),
            end_date_str=week_end.isoformat(),
            vocab_bank=vocab_bank,
        )
        phase_counts = self._count_self_practice_in_window(
            db,
            start_date_str=start_d.isoformat(),
            end_date_str=end_d.isoformat(),
            vocab_bank=vocab_bank,
        )

        phase_prescribed_total = 0
        phase_credited_total = 0
        module_progress: list[dict[str, Any]] = []
        focus_set = set(phase.focus_modules_json or [])

        for mod in ("writing", "speaking", "reading", "listening", "vocabulary"):
            weekly_target = int(weekly_quotas.get(mod, 2))
            phase_target = weekly_target * 2
            wk_done = int(week_counts.get(mod, 0))
            ph_done = int(phase_counts.get(mod, 0))
            phase_prescribed_total += phase_target
            phase_credited_total += min(ph_done, phase_target)
            module_progress.append(
                {
                    "module": mod,
                    "label": PHASE_MODULE_LINKS[mod]["label"],
                    "href": PHASE_MODULE_LINKS[mod]["href"],
                    "is_focus": mod in focus_set,
                    "weekly_prescribed": weekly_target,
                    "weekly_completed": wk_done,
                    "phase_prescribed": phase_target,
                    "phase_completed": ph_done,
                    "pct": int(round(min(100.0, (ph_done / max(1, phase_target)) * 100.0))),
                }
            )

        completion_pct = (
            int(round((phase_credited_total / max(1, phase_prescribed_total)) * 100.0))
            if phase_prescribed_total > 0
            else 0
        )

        checkpoint_due = completion_pct >= 80 or days_elapsed >= 14
        effective_status = phase.status
        if phase.status == "active" and checkpoint_due:
            phase.status = "checkpoint_due"
            effective_status = "checkpoint_due"
            db.add(phase)
            db.commit()

        return {
            "id": phase.id,
            "phase_number": phase.phase_number,
            "phase_code": phase.phase_code,
            "title": phase.title,
            "start_date": phase.start_date,
            "end_date": phase.end_date,
            "days_elapsed": days_elapsed,
            "current_week": current_week_num,
            "focus_modules": list(phase.focus_modules_json or []),
            "weekly_quotas": weekly_quotas,
            "coach_note": phase.coach_note,
            "status": effective_status,
            "completion_pct": completion_pct,
            "phase_completed_sessions": phase_credited_total,
            "phase_prescribed_sessions": phase_prescribed_total,
            "checkpoint_due": checkpoint_due if effective_status != "completed" else False,
            "module_progress": module_progress,
        }

    def get_phased_overview(
        self,
        db: Session,
        *,
        vocab_bank: VocabBank | None = None,
        today_override: date | None = None,
    ) -> dict[str, Any]:
        """Return complete Diagnostic -> Phased Coaching -> Checkpoint Growth overview."""
        today = today_override or local_today()
        diag = self._resolve_diagnostic_and_current(db)
        phases_rows = (
            db.query(StudyPhase)
            .order_by(StudyPhase.phase_number.asc(), StudyPhase.id.asc())
            .all()
        )
        serialized_phases = [
            self._serialize_phase(db, p, today=today, vocab_bank=vocab_bank)
            for p in phases_rows
        ]
        active_phase = next((p for p in serialized_phases if p["status"] in ("active", "checkpoint_due")), None)

        if active_phase is None:
            gate_status = "not_started"
            gate_reason = "Generate Phase-01 after completing (or starting) your Diagnostic Mock."
        elif active_phase["checkpoint_due"]:
            gate_status = "due_now"
            if active_phase["completion_pct"] >= 80:
                gate_reason = f"{active_phase['phase_code']} hit {active_phase['completion_pct']}% quota completion — ready for your Full 4-Module Checkpoint Mock!"
            else:
                gate_reason = f"14 days have elapsed in {active_phase['phase_code']} — take your Checkpoint Mock to auto-recalibrate your next phase!"
        else:
            gate_status = "in_progress"
            days_left = max(0, 14 - active_phase["days_elapsed"])
            gate_reason = f"{active_phase['completion_pct']}% completed ({days_left} day(s) until 2-week checkpoint; unlocks early at 80%)."

        cp_rows = (
            db.query(CheckpointMock)
            .order_by(CheckpointMock.created_at.asc(), CheckpointMock.id.asc())
            .all()
        )
        progress_history: list[dict[str, Any]] = []
        cp_counter = 0
        for cp in cp_rows:
            if cp.checkpoint_type == "diagnostic":
                label = "Diagnostic Baseline"
            else:
                cp_counter += 1
                label = f"Checkpoint #{cp_counter}"
            progress_history.append(
                {
                    "id": cp.id,
                    "phase_id": cp.phase_id,
                    "checkpoint_type": cp.checkpoint_type,
                    "label": label,
                    "listening_band": cp.listening_band,
                    "reading_band": cp.reading_band,
                    "writing_band": cp.writing_band,
                    "speaking_band": cp.speaking_band,
                    "overall_band": cp.overall_band,
                    "delta_vs_baseline": cp.delta_vs_baseline_json or {},
                    "created_at": _utc_iso(cp.created_at),
                }
            )
        if not any(h["checkpoint_type"] == "diagnostic" for h in progress_history) and diag["diagnostic_status"] == "completed":
            b = diag["baseline_bands"]
            progress_history.insert(
                0,
                {
                    "id": 0,
                    "phase_id": None,
                    "checkpoint_type": "diagnostic",
                    "label": "Diagnostic Baseline",
                    "listening_band": b["listening"],
                    "reading_band": b["reading"],
                    "writing_band": b["writing"],
                    "speaking_band": b["speaking"],
                    "overall_band": b["overall"],
                    "delta_vs_baseline": {"listening": 0.0, "reading": 0.0, "writing": 0.0, "speaking": 0.0, "overall": 0.0},
                    "created_at": None,
                },
            )

        return {
            "target_band": diag["target_band"],
            "diagnostic_status": diag["diagnostic_status"],
            "module_completion": diag["module_completion"],
            "baseline_bands": diag["baseline_bands"],
            "current_bands": diag["current_bands"],
            "band_gaps": diag["band_gaps"],
            "overall_gap": diag["overall_gap"],
            "active_phase": active_phase,
            "phases": serialized_phases,
            "checkpoint_gate": {
                "status": gate_status,
                "reason": gate_reason,
                "active_phase_id": active_phase["id"] if active_phase else None,
                "active_phase_code": active_phase["phase_code"] if active_phase else None,
            },
            "progress_history": progress_history,
        }

    def _active_phase_row(self, db: Session) -> StudyPhase | None:
        return (
            db.query(StudyPhase)
            .filter(StudyPhase.status.in_(("active", "checkpoint_due")))
            .order_by(StudyPhase.phase_number.desc())
            .first()
        )

    def _next_phase_number(self, db: Session) -> int:
        return int(db.query(func.max(StudyPhase.phase_number)).scalar() or 0) + 1

    async def generate_phased_plan(
        self,
        db: Session,
        *,
        vocab_bank: VocabBank | None = None,
        grader: Any | None = None,
        start_date_override: date | None = None,
    ) -> dict[str, Any]:
        """Generate (or recalibrate) the active 2-week StudyPhase heavily weighted toward the 2 weakest modules."""
        today = start_date_override or local_today()
        diag = self._resolve_diagnostic_and_current(db)
        focus_modules, weekly_quotas = self._compute_weighted_quotas(diag["current_bands"])
        active = self._active_phase_row(db)
        phase_num = active.phase_number if active is not None else self._next_phase_number(db)
        coach_note = await self._note_before_writing(
            db,
            phase_code=f"Phase-{phase_num:02d}",
            focus_modules=focus_modules,
            current_bands=diag["current_bands"],
            target_band=diag["target_band"],
            grader=grader,
        )

        diag = self._resolve_diagnostic_and_current(db)
        if diag["diagnostic_status"] == "completed" and diag["diagnostic_row"] is None:
            b = diag["baseline_bands"]
            db.add(
                CheckpointMock(
                    phase_id=None,
                    checkpoint_type="diagnostic",
                    listening_band=float(b["listening"]),
                    reading_band=float(b["reading"]),
                    writing_band=float(b["writing"]),
                    speaking_band=float(b["speaking"]),
                    overall_band=float(b["overall"]),
                    delta_vs_baseline_json={"listening": 0.0, "reading": 0.0, "writing": 0.0, "speaking": 0.0, "overall": 0.0},
                )
            )
            db.flush()

        existing_active = self._active_phase_row(db)
        if existing_active is not None:
            phase_num = existing_active.phase_number
            phase_code = f"Phase-{phase_num:02d}"
            existing_active.title = f"{phase_code}: {' & '.join(m.title() for m in focus_modules)} Acceleration"
            existing_active.start_date = today.isoformat()
            existing_active.end_date = (today + timedelta(days=13)).isoformat()
            existing_active.focus_modules_json = focus_modules
            existing_active.weekly_quotas_json = weekly_quotas
            existing_active.coach_note = coach_note
            existing_active.status = "active"
            db.add(existing_active)
        else:
            phase_num = self._next_phase_number(db)
            phase_code = f"Phase-{phase_num:02d}"
            db.add(
                StudyPhase(
                    phase_number=phase_num,
                    phase_code=phase_code,
                    title=f"{phase_code}: {' & '.join(m.title() for m in focus_modules)} Acceleration",
                    start_date=today.isoformat(),
                    end_date=(today + timedelta(days=13)).isoformat(),
                    focus_modules_json=focus_modules,
                    weekly_quotas_json=weekly_quotas,
                    coach_note=coach_note,
                    status="active",
                )
            )
        db.commit()
        return self.get_phased_overview(db, vocab_bank=vocab_bank, today_override=today)

    async def record_checkpoint_and_recalibrate(
        self,
        db: Session,
        *,
        listening_band: float,
        reading_band: float,
        writing_band: float,
        speaking_band: float,
        checkpoint_type: str | None = None,
        vocab_bank: VocabBank | None = None,
        grader: Any | None = None,
        today_override: date | None = None,
    ) -> dict[str, Any]:
        """Record a 4-module Full Mock as Diagnostic or Phase Checkpoint, compute deltas, and auto-recalibrate next phase."""
        today = today_override or local_today()
        l_b = round_ielts_band(listening_band)
        r_b = round_ielts_band(reading_band)
        w_b = round_ielts_band(writing_band)
        s_b = round_ielts_band(speaking_band)
        overall_b = compute_overall_band([l_b, r_b, w_b, s_b])
        new_bands: dict[str, float | None] = {
            "listening": l_b,
            "reading": r_b,
            "writing": w_b,
            "speaking": s_b,
            "overall": overall_b,
        }
        focus_modules, weekly_quotas = self._compute_weighted_quotas(new_bands)

        active_phase = self._active_phase_row(db)
        if checkpoint_type == "diagnostic" and active_phase is not None:
            upcoming_code = active_phase.phase_code
        else:
            upcoming_code = f"Phase-{self._next_phase_number(db):02d}"
        coach_note = await self._note_before_writing(
            db,
            phase_code=upcoming_code,
            focus_modules=focus_modules,
            current_bands=new_bands,
            target_band=float(self.analytics.get_or_create_study_profile(db).target_band),
            grader=grader,
        )

        diag = self._resolve_diagnostic_and_current(db)
        active_phase = self._active_phase_row(db)
        diag_row = diag["diagnostic_row"]

        is_diagnostic = (checkpoint_type == "diagnostic") or (diag_row is None and active_phase is None)

        if is_diagnostic:
            delta_map = {"listening": 0.0, "reading": 0.0, "writing": 0.0, "speaking": 0.0, "overall": 0.0}
            cp = CheckpointMock(
                phase_id=None,
                checkpoint_type="diagnostic",
                listening_band=l_b,
                reading_band=r_b,
                writing_band=w_b,
                speaking_band=s_b,
                overall_band=overall_b,
                delta_vs_baseline_json=delta_map,
            )
            db.add(cp)
            db.flush()
            recorded_phase_code = "Diagnostic"
        else:
            if diag_row is not None:
                base_l, base_r, base_w, base_s, base_o = (
                    diag_row.listening_band,
                    diag_row.reading_band,
                    diag_row.writing_band,
                    diag_row.speaking_band,
                    diag_row.overall_band,
                )
            elif diag["diagnostic_status"] == "completed":
                b = diag["baseline_bands"]
                base_l, base_r, base_w, base_s, base_o = (
                    float(b["listening"]),
                    float(b["reading"]),
                    float(b["writing"]),
                    float(b["speaking"]),
                    float(b["overall"]),
                )
                db.add(
                    CheckpointMock(
                        phase_id=None,
                        checkpoint_type="diagnostic",
                        listening_band=base_l,
                        reading_band=base_r,
                        writing_band=base_w,
                        speaking_band=base_s,
                        overall_band=base_o,
                        delta_vs_baseline_json={"listening": 0.0, "reading": 0.0, "writing": 0.0, "speaking": 0.0, "overall": 0.0},
                    )
                )
                db.flush()
            else:
                base_l, base_r, base_w, base_s, base_o = l_b, r_b, w_b, s_b, overall_b

            delta_map = {
                "listening": round(l_b - base_l, 1),
                "reading": round(r_b - base_r, 1),
                "writing": round(w_b - base_w, 1),
                "speaking": round(s_b - base_s, 1),
                "overall": round(overall_b - base_o, 1),
            }
            cp = CheckpointMock(
                phase_id=active_phase.id if active_phase else None,
                checkpoint_type="phase_checkpoint",
                listening_band=l_b,
                reading_band=r_b,
                writing_band=w_b,
                speaking_band=s_b,
                overall_band=overall_b,
                delta_vs_baseline_json=delta_map,
            )
            db.add(cp)
            recorded_phase_code = active_phase.phase_code if active_phase else "Checkpoint"
            if active_phase is not None:
                active_phase.status = "completed"
                db.add(active_phase)
            db.flush()

        db.add(
            FullMockExam(
                title=f"{recorded_phase_code} Mock Scorecard",
                exam_track="Academic",
                status="completed",
                listening_band=l_b,
                reading_band=r_b,
                writing_band=w_b,
                speaking_band=s_b,
                overall_band=overall_b,
            )
        )

        if is_diagnostic and active_phase is not None:
            next_code = active_phase.phase_code
            active_phase.title = f"{next_code}: {' & '.join(m.title() for m in focus_modules)} Acceleration"
            active_phase.start_date = today.isoformat()
            active_phase.end_date = (today + timedelta(days=13)).isoformat()
            active_phase.focus_modules_json = focus_modules
            active_phase.weekly_quotas_json = weekly_quotas
            active_phase.coach_note = coach_note
            active_phase.status = "active"
            next_phase = active_phase
        else:
            next_num = self._next_phase_number(db)
            next_code = f"Phase-{next_num:02d}"
            next_phase = StudyPhase(
                phase_number=next_num,
                phase_code=next_code,
                title=f"{next_code}: {' & '.join(m.title() for m in focus_modules)} Acceleration",
                start_date=today.isoformat(),
                end_date=(today + timedelta(days=13)).isoformat(),
                focus_modules_json=focus_modules,
                weekly_quotas_json=weekly_quotas,
                coach_note=coach_note,
                status="active",
            )
        db.add(next_phase)
        db.commit()
        db.refresh(cp)
        db.refresh(next_phase)

        overview = self.get_phased_overview(db, vocab_bank=vocab_bank, today_override=today)
        return {
            "recorded_checkpoint": {
                "id": cp.id,
                "phase_id": cp.phase_id,
                "checkpoint_type": cp.checkpoint_type,
                "listening_band": cp.listening_band,
                "reading_band": cp.reading_band,
                "writing_band": cp.writing_band,
                "speaking_band": cp.speaking_band,
                "overall_band": cp.overall_band,
                "delta_vs_baseline": cp.delta_vs_baseline_json,
                "created_at": _utc_iso(cp.created_at),
            },
            "recalibrated_phase": overview["active_phase"],
            "overview": overview,
        }
