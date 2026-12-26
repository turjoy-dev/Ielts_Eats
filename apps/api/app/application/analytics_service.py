"""Real-Data Unified IELTS Analytics, Streak & Weak-Area Intelligence Engine (zero fake points)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import desc
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, defer, joinedload, load_only, selectinload

from app.domain.local_day import local_date, local_today
from app.domain.scoring import compute_overall_band, round_ielts_band
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.models import (
    ListeningAttempt,
    ListeningTest,
    ReadingAttempt,
    ReadingTest,
    SpeakingSession,
    SpeakingTopic,
    SpeakingTurn,
    StudyProfile,
    UserProfile,
    WritingPrompt,
    WritingSubmission,
)


def _date_iso(dt: datetime | None) -> str | None:
    return None if dt is None else local_date(dt).isoformat()


def _ts_iso(dt: datetime | None) -> str:
    if dt is None:
        return datetime.now(timezone.utc).isoformat()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def compute_consecutive_streak(active_dates: set[str], today: date | None = None) -> int:
    """Compute real consecutive active study days ending today (or yesterday if not yet studied today)."""
    if not active_dates:
        return 0
    cursor = today or local_today()
    if cursor.isoformat() not in active_dates:
        cursor = date.fromordinal(cursor.toordinal() - 1)
    streak = 0
    while cursor.isoformat() in active_dates:
        streak += 1
        cursor = date.fromordinal(cursor.toordinal() - 1)
    return streak


class AnalyticsService:
    def get_or_create_study_profile(self, db: Session) -> StudyProfile:
        sp = db.get(StudyProfile, 1)
        if sp:
            return sp
        up = db.get(UserProfile, 1)
        # The first page load sends several requests at once; whichever creates the row first wins.
        db.execute(
            insert(StudyProfile)
            .values(
                id=1,
                target_band=up.target_band if up else 7.5,
                exam_date=up.exam_date if up else None,
                daily_minutes=45,
                daily_goal_sessions=2,
            )
            .on_conflict_do_nothing()
        )
        db.commit()
        return db.get_one(StudyProfile, 1)

    def update_goal(
        self,
        db: Session,
        *,
        daily_goal_sessions: int | None = None,
        daily_minutes: int | None = None,
        target_band: float | None = None,
        exam_date: str | None = None,
    ) -> dict[str, Any]:
        sp = self.get_or_create_study_profile(db)
        if daily_goal_sessions is not None:
            sp.daily_goal_sessions = max(1, min(10, int(daily_goal_sessions)))
        if daily_minutes is not None:
            sp.daily_minutes = max(15, min(360, int(daily_minutes)))
        if target_band is not None:
            sp.target_band = round_ielts_band(target_band)
        if exam_date is not None:
            sp.exam_date = exam_date.strip() or None
        db.add(sp)

        # Keep UserProfile target_band/exam_date aligned
        up = db.get(UserProfile, 1)
        if up:
            if target_band is not None:
                up.target_band = sp.target_band
            if exam_date is not None:
                up.exam_date = sp.exam_date
            db.add(up)

        db.commit()
        db.refresh(sp)
        return {
            "target_band": sp.target_band,
            "exam_date": sp.exam_date,
            "daily_minutes": sp.daily_minutes,
            "daily_goal_sessions": sp.daily_goal_sessions,
        }

    def get_overview(self, db: Session, vocab_bank: VocabBank | None = None) -> dict[str, Any]:
        sp = self.get_or_create_study_profile(db)
        today_str = local_today().isoformat()

        # Essays, answer sheets and feedback are large and not shown here, so they are not read.
        reading_rows = (
            db.query(ReadingAttempt)
            .options(
                joinedload(ReadingAttempt.test).load_only(ReadingTest.id, ReadingTest.title),
                defer(ReadingAttempt.answers_json),
                defer(ReadingAttempt.results_json),
            )
            .order_by(desc(ReadingAttempt.created_at), desc(ReadingAttempt.id))
            .all()
        )
        listening_rows = (
            db.query(ListeningAttempt)
            .options(
                joinedload(ListeningAttempt.test).load_only(ListeningTest.id, ListeningTest.title),
                defer(ListeningAttempt.answers_json),
                defer(ListeningAttempt.results_json),
            )
            .order_by(desc(ListeningAttempt.created_at), desc(ListeningAttempt.id))
            .all()
        )
        writing_rows = (
            db.query(WritingSubmission)
            .options(
                joinedload(WritingSubmission.prompt).load_only(WritingPrompt.id, WritingPrompt.title),
                defer(WritingSubmission.essay_text),
                defer(WritingSubmission.summary_feedback),
                defer(WritingSubmission.strengths_json),
                defer(WritingSubmission.improvements_json),
                defer(WritingSubmission.annotations_json),
                defer(WritingSubmission.band8_rewrite),
            )
            .order_by(desc(WritingSubmission.created_at), desc(WritingSubmission.id))
            .all()
        )
        speaking_rows = (
            db.query(SpeakingSession)
            .options(
                joinedload(SpeakingSession.topic).load_only(SpeakingTopic.id, SpeakingTopic.title),
                selectinload(SpeakingSession.turns).load_only(SpeakingTurn.id, SpeakingTurn.session_id),
                defer(SpeakingSession.overall_feedback),
            )
            .filter(SpeakingSession.overall_band.is_not(None))
            .order_by(desc(SpeakingSession.created_at), desc(SpeakingSession.id))
            .all()
        )

        # 1. Per-module real metrics
        def _mod_summary(bands: list[float], criteria: dict[str, float] | None = None) -> dict[str, Any]:
            if not bands:
                return {
                    "attempts": 0,
                    "average_band": None,
                    "best_band": None,
                    "latest_band": None,
                    "criteria_averages": criteria or {},
                }
            return {
                "attempts": len(bands),
                "average_band": compute_overall_band(bands),
                "best_band": max(bands),
                "latest_band": bands[0],
                "criteria_averages": criteria or {},
            }

        w_criteria = {}
        if writing_rows:
            w_criteria = {
                "Task Achievement": compute_overall_band([r.task_achievement for r in writing_rows]),
                "Coherence & Cohesion": compute_overall_band([r.coherence_cohesion for r in writing_rows]),
                "Lexical Resource": compute_overall_band([r.lexical_resource for r in writing_rows]),
                "Grammatical Range": compute_overall_band([r.grammatical_range for r in writing_rows]),
            }

        s_criteria = {}
        if speaking_rows:
            fc_vals = [r.fluency_coherence for r in speaking_rows if r.fluency_coherence is not None]
            lr_vals = [r.lexical_resource for r in speaking_rows if r.lexical_resource is not None]
            gr_vals = [r.grammatical_range for r in speaking_rows if r.grammatical_range is not None]
            pr_vals = [r.pronunciation_estimated for r in speaking_rows if r.pronunciation_estimated is not None]
            if fc_vals:
                s_criteria["Fluency & Coherence"] = compute_overall_band(fc_vals)
            if lr_vals:
                s_criteria["Lexical Resource"] = compute_overall_band(lr_vals)
            if gr_vals:
                s_criteria["Grammatical Range"] = compute_overall_band(gr_vals)
            if pr_vals:
                s_criteria["Pronunciation (Est.)"] = compute_overall_band(pr_vals)

        modules = {
            "reading": _mod_summary([r.band_score for r in reading_rows if r.counts_toward_band]),
            "listening": _mod_summary([r.band_score for r in listening_rows if r.counts_toward_band]),
            "writing": _mod_summary([r.overall_band for r in writing_rows], w_criteria),
            "speaking": _mod_summary([float(r.overall_band) for r in speaking_rows if r.overall_band is not None], s_criteria),
        }

        latest_module_bands = [
            modules[m]["latest_band"]
            for m in ("listening", "reading", "writing", "speaking")
            if modules[m]["latest_band"] is not None
        ]
        overall_band = compute_overall_band(latest_module_bands) if latest_module_bands else None

        # 2. Chronological Band Trend (last 30 real attempts) + Recent Activity + Active Dates
        events: list[dict[str, Any]] = []
        active_dates: set[str] = set()
        today_sessions = 0
        today_seconds = 0

        for r in reading_rows:
            d = _date_iso(r.created_at)
            if d:
                active_dates.add(d)
                if d == today_str:
                    today_sessions += 1
                    today_seconds += max(300, r.time_spent_seconds or 0)
            events.append(
                {
                    "timestamp": _ts_iso(r.created_at),
                    "date": d or today_str,
                    "module": "reading",
                    "band": r.band_score if r.counts_toward_band else None,
                    "label": r.test.title if r.test else f"Reading Attempt #{r.id}",
                    "detail": f"{r.correct_count}/{r.total_questions} correct" + ("" if r.counts_toward_band else ", part practice"),
                    "report_id": None,
                    "href": "/reading",
                }
            )

        for r in listening_rows:
            d = _date_iso(r.created_at)
            if d:
                active_dates.add(d)
                if d == today_str:
                    today_sessions += 1
                    today_seconds += max(300, r.time_spent_seconds or 0)
            events.append(
                {
                    "timestamp": _ts_iso(r.created_at),
                    "date": d or today_str,
                    "module": "listening",
                    "band": r.band_score if r.counts_toward_band else None,
                    "label": r.test.title if r.test else f"Listening Attempt #{r.id}",
                    "detail": f"{r.correct_count}/{r.total_questions} correct" + ("" if r.counts_toward_band else ", part practice"),
                    "report_id": None,
                    "href": "/listening",
                }
            )

        for r in writing_rows:
            d = _date_iso(r.created_at)
            if d:
                active_dates.add(d)
                if d == today_str:
                    today_sessions += 1
                    today_seconds += max(600, r.time_spent_seconds or 0)
            events.append(
                {
                    "timestamp": _ts_iso(r.created_at),
                    "date": d or today_str,
                    "module": "writing",
                    "band": r.overall_band,
                    "label": r.prompt.title if r.prompt else f"Writing Essay #{r.id}",
                    "detail": f"{r.word_count} words",
                    "report_id": r.id,
                    "href": f"/writing?reportId={r.id}",
                }
            )

        for r in speaking_rows:
            d = _date_iso(r.created_at)
            if d:
                active_dates.add(d)
                if d == today_str:
                    today_sessions += 1
                    today_seconds += 600
            latest_turn_id = max(r.turns, key=lambda t: t.id).id if r.turns else None
            events.append(
                {
                    "timestamp": _ts_iso(r.created_at),
                    "date": d or today_str,
                    "module": "speaking",
                    "band": float(r.overall_band or 0.0),
                    "label": r.topic.title if r.topic else f"Speaking Session #{r.id}",
                    "detail": f"{len(r.turns)} turn(s)",
                    "report_id": latest_turn_id,
                    "href": f"/speaking?reportId={latest_turn_id}" if latest_turn_id else "/speaking",
                }
            )

        # Include real vocabulary progress from data/vocab.db
        vocab_summary = {
            "total_items": 0,
            "mastered_count": 0,
            "learning_count": 0,
            "due_reviews": 0,
            "tests_taken": 0,
        }
        if vocab_bank is not None:
            try:
                if hasattr(vocab_bank, "get_analytics_snapshot"):
                    v_snap = vocab_bank.get_analytics_snapshot()
                    vocab_summary = {
                        "total_items": v_snap["total_items"],
                        "mastered_count": v_snap["mastered_count"],
                        "learning_count": v_snap["learning_count"],
                        "due_reviews": v_snap["due_reviews"],
                        "tests_taken": v_snap["tests_taken"],
                    }
                    v_active_dates = v_snap.get("active_dates", [])
                else:
                    v_stats = vocab_bank.get_stats()
                    vocab_summary = {
                        "total_items": v_stats["total_items"],
                        "mastered_count": v_stats["mastered_count"],
                        "learning_count": v_stats["learning_count"],
                        "due_reviews": v_stats["due_reviews"],
                        "tests_taken": v_stats["tests_taken"],
                    }
                    v_active_dates = []
                for d_str in v_active_dates:
                    if d_str:
                        active_dates.add(d_str)
                        if d_str == today_str:
                            today_sessions += 1
                            today_seconds += 300
            except Exception:
                pass

        events.sort(key=lambda e: e["timestamp"])
        # Part practice is study activity, but it has no band.
        scored = [e for e in events if e["band"] is not None]
        band_trend = scored[-30:]
        recent_activity = list(reversed(events[-12:]))

        # 3. Auto-detect Weakest Area / Criterion
        weakest_area = self._detect_weakest_area(modules, target_band=sp.target_band)

        # 4. Streak & Daily Goal progress
        streak_days = compute_consecutive_streak(active_dates)
        goal_pct = min(100, int(round((today_sessions / max(1, sp.daily_goal_sessions)) * 100)))

        return {
            "overall_band": overall_band,
            "target_band": sp.target_band,
            "total_attempts": len(scored),
            "band_trend": band_trend,
            "modules": modules,
            "weakest_area": weakest_area,
            "streak": {
                "current_streak_days": streak_days,
                "active_days_total": len(active_dates),
                "today_completed_sessions": today_sessions,
                "today_minutes_est": round(today_seconds / 60),
                "daily_goal_sessions": sp.daily_goal_sessions,
                "daily_goal_minutes": sp.daily_minutes,
                "goal_progress_pct": goal_pct,
            },
            "vocab": vocab_summary,
            "recent_activity": recent_activity,
        }

    def _detect_weakest_area(self, modules: dict[str, dict[str, Any]], *, target_band: float) -> dict[str, Any]:
        href_map = {
            "reading": "/reading",
            "listening": "/listening",
            "writing": "/writing",
            "speaking": "/speaking",
        }
        tested = [
            (mod, info["average_band"], info["criteria_averages"])
            for mod, info in modules.items()
            if info["average_band"] is not None
        ]
        if not tested:
            return {
                "module": "reading",
                "criterion": "No attempts recorded yet",
                "current_band": None,
                "gap_to_target": None,
                "recommendation": "Complete one timed Reading or Listening diagnostic mock to unlock real weak-area targeting.",
                "href": "/reading?mode=part",
            }

        tested.sort(key=lambda x: x[1])
        weak_mod, weak_avg, weak_criteria = tested[0]

        weakest_crit_label = f"{weak_mod.title()} Overall"
        weakest_crit_band = weak_avg
        if weak_criteria:
            crit_name, crit_val = min(weak_criteria.items(), key=lambda kv: kv[1])
            weakest_crit_label = f"{weak_mod.title()} — {crit_name}"
            weakest_crit_band = crit_val

        gap = round(max(0.0, target_band - weakest_crit_band), 1)
        rec = (
            f"Focus next on {weakest_crit_label} (Band {weakest_crit_band:.1f}, {gap:.1f} below your {target_band:.1f} target)."
            if gap > 0
            else f"All tested areas meet your {target_band:.1f} target! Keep sharpening {weakest_crit_label} with timed full mocks."
        )
        return {
            "module": weak_mod,
            "criterion": weakest_crit_label,
            "current_band": weakest_crit_band,
            "gap_to_target": gap,
            "recommendation": rec,
            "href": href_map[weak_mod],
        }
