"""Comprehensive tests for the 1-3-7 Active Recall Vocabulary & Paragraph Course Engine."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.application.ports import AIProviderUnavailableError
from app.application.vocab_course_service import VocabCourseService
from app.infrastructure.content.vocab_bank import VOCAB_DB_PATH
from app.main import app
from app.presentation.routers.vocab_course import (
    get_vocab_course_grader,
    get_vocab_course_service,
)


class _OfflineGrader:
    async def check_health(self) -> dict:
        return {"online": False}

    def current_target(self):
        class _Adapter:
            async def check_health(self):
                return {"online": False}

        class _Target:
            provider = "ollama"
            provider_label = "Local Ollama"
            model = "gemma4:e4b"
            has_credentials = True
            adapter = _Adapter()

        return _Target()


class _MockCloudAIGrader:
    def __init__(self, fail_status: int | None = None):
        self.fail_status = fail_status

    def current_target(self):
        fail_status = self.fail_status

        class _Adapter:
            async def generate_json(self, *, model: str, system_prompt: str, user_prompt: str) -> dict:
                if fail_status is not None:
                    raise AIProviderUnavailableError("Invalid Gemini API key", status_code=fail_status)
                if "OPTIONLESS active-recall cloze" in system_prompt:
                    # Extract blank numbers requested
                    import re

                    nums = [int(m) for m in re.findall(r"___(\d+)___ =", user_prompt)]
                    mid = max(1, len(nums) // 2)
                    g1 = nums[:mid]
                    g2 = nums[mid:]
                    p1 = " ".join(f"Modern urban planners carefully assess ___{n}___ across long-term strategies." for n in g1)
                    p2 = " ".join(f"Empirical evidence demonstrates that ___{n}___ shapes sustainable public policy." for n in g2)
                    paras = [{"paragraph_index": 1, "text": p1}]
                    if g2:
                        paras.append({"paragraph_index": 2, "text": p2})
                    return {"paragraphs": paras}

                return {
                    "overall_score_0_100": 86,
                    "estimated_band": 8.0,
                    "grammar_score": 88,
                    "word_usage_results": [],
                    "grammar_corrections": [
                        {
                            "original": "rapidly grow",
                            "corrected": "expand rapidly",
                            "rule_explanation": "Prefer natural verb-adverb collocation in formal academic prose.",
                        }
                    ],
                    "band9_rewrite": "Governments must deploy coherent regulatory frameworks to mitigate long-term structural risks.",
                    "bangla_coach_tip": "আপনার বাক্য গঠন শক্তিশালী; Band 9 পেতে আরও সুনির্দিষ্ট academic collocation ব্যবহার করুন।",
                }

        class _Target:
            provider = "gemini"
            provider_label = "Google Gemini"
            model = "gemini-2.5-flash"
            has_credentials = True
            adapter = _Adapter()

        return _Target()


def _build_course_client(tmp_path: Path, grader=None) -> tuple[TestClient, VocabCourseService]:
    # Copy real seeded data/vocab.db into tmp_path so tests never mutate production data/vocab.db
    isolated_db = tmp_path / "vocab_course_test.db"
    shutil.copyfile(VOCAB_DB_PATH, isolated_db)
    svc = VocabCourseService(db_path=isolated_db)
    app.dependency_overrides[get_vocab_course_service] = lambda: svc
    app.dependency_overrides[get_vocab_course_grader] = lambda: (grader if grader is not None else _OfflineGrader())
    return TestClient(app), svc


def test_7_day_and_30_day_schedule_math_and_exact_137_recurrence(tmp_path: Path):
    client, _ = _build_course_client(tmp_path)
    try:
        # 1. 7-Day Sprint targeting 5000 words (honestly reports available_in_db without fabricating)
        r7 = client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.5, "duration_days": 7, "target_total_words": 5000},
        )
        assert r7.status_code == 200
        d7 = r7.json()
        assert d7["has_active_plan"] is True
        assert d7["available_in_db"] >= 500
        assert d7["plan"]["duration_days"] == 7
        assert d7["plan"]["target_total_words"] == 5000
        assert d7["plan"]["words_per_day"] == math.ceil(5000 / 7)
        assert d7["plan"]["assigned_total_words"] == min(5000, d7["available_in_db"])
        assert d7["plan"]["remaining_shards_needed"] == max(0, 5000 - d7["available_in_db"])

        sched7 = d7["schedule"]
        assert len(sched7) == 7
        # Day 1 & Day 2: no Day 3 or Day 7 review due
        assert sched7[0]["stage3_day3_source_day"] is None
        assert sched7[0]["stage4_day7_source_day"] is None
        assert sched7[1]["stage3_day3_source_day"] is None
        assert sched7[1]["stage4_day7_source_day"] is None
        # Day 3 pulls Day 1!
        assert sched7[2]["stage3_day3_source_day"] == 1
        assert sched7[2]["stage4_day7_source_day"] is None
        # Day 7 pulls Day 5 (Day 3 cycle) AND Day 1 (Day 7 cycle)!
        assert sched7[6]["stage3_day3_source_day"] == 5
        assert sched7[6]["stage4_day7_source_day"] == 1

        # 2. 30-Day Mastery Plan targeting 300 words (exact 10 words/day across 30 days)
        r30 = client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.0, "duration_days": 30, "target_total_words": 300},
        )
        assert r30.status_code == 200
        d30 = r30.json()
        assert d30["plan"]["duration_days"] == 30
        assert d30["plan"]["words_per_day"] == 10
        assert d30["plan"]["assigned_total_words"] == 300
        assert d30["plan"]["remaining_shards_needed"] == 0
        assert len(d30["schedule"]) == 30
        assert all(row["stage1_new_words_count"] == 10 for row in d30["schedule"])

        # Verify exact Day 3 (Day 10 -> Day 8) & Day 7 (Day 10 -> Day 4) recurrence
        assert d30["schedule"][9]["stage3_day3_source_day"] == 8
        assert d30["schedule"][9]["stage4_day7_source_day"] == 4

        # Verify review queue on Day 3 returns exact Day 1 words, and Day 7 returns exact Day 1 words
        day1_ids = {w["vocab_id"] for w in client.get("/api/vocab-course/day/1").json()["words"]}
        q_day3 = client.get("/api/vocab-course/day/3/review-queue").json()
        q_day7 = client.get("/api/vocab-course/day/7/review-queue").json()
        assert q_day3["day3"]["due"] is True
        assert q_day3["day3"]["source_day"] == 1
        assert {w["vocab_id"] for w in q_day3["day3"]["words"]} == day1_ids
        assert q_day3["day7"]["due"] is False

        assert q_day7["day7"]["due"] is True
        assert q_day7["day7"]["source_day"] == 1
        assert {w["vocab_id"] for w in q_day7["day7"]["words"]} == day1_ids
    finally:
        app.dependency_overrides.clear()


def test_optionless_cloze_zero_leaks_grading_and_missed_priority(tmp_path: Path):
    client, svc = _build_course_client(tmp_path)
    try:
        client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.0, "duration_days": 10, "target_total_words": 100},
        )
        day1 = client.get("/api/vocab-course/day/1").json()
        assert day1["total_words"] == 10

        # Generating Cloze before marking any word learned MUST fail honestly (HTTP 400)
        empty_gen = client.post("/api/vocab-course/day/1/cloze/generate", json={"set_count": 2})
        assert empty_gen.status_code == 400

        # Mark 6 Day-1 words as learned
        learned_subset = day1["words"][:6]
        learned_ids = [w["vocab_id"] for w in learned_subset]
        mark_res = client.post(
            "/api/vocab-course/day/1/learn",
            json={"vocab_ids": learned_ids, "learned": True},
        )
        assert mark_res.status_code == 200
        assert mark_res.json()["day_learned_count"] == 6

        # Generate Optionless 3-Paragraph Cloze Challenge
        gen_res = client.post(
            "/api/vocab-course/day/1/cloze/generate",
            json={"set_count": 3, "include_pos_hints": True},
        )
        assert gen_res.status_code == 200
        cloze = gen_res.json()
        assert cloze["optionless"] is True
        assert cloze["set_count"] == 3
        assert cloze["total_blanks"] == 6

        # STRICT ZERO OPTION LEAK CHECK: no options, choices, word_bank, expected_term, accepted_forms, or distractors!
        raw_payload_str = json.dumps(cloze).lower()
        for forbidden_key in ("expected_term", "accepted_forms", "distractors", "word_bank", "options", "choices"):
            assert forbidden_key not in raw_payload_str, f"Leaked forbidden key '{forbidden_key}' in optionless Cloze!"

        # Every blank marker ___1___..___6___ appears across paragraphs
        combined_text = " ".join(p["text"] for p in cloze["paragraphs"])
        for idx in range(1, 7):
            assert f"___{idx}___" in combined_text

        # Read server-side secret answer key from SQLite only for test verification
        with svc._connect() as conn:
            secret_row = conn.execute(
                "SELECT blanks_json FROM vocab_cloze_sets WHERE id = ?",
                (cloze["cloze_set_id"],),
            ).fetchone()
        secret_blanks = json.loads(secret_row["blanks_json"])

        # Submit 5 correct answers (testing case-insensitivity) + 1 intentionally wrong answer (blank #6)
        submitted_answers = {}
        for b in secret_blanks[:-1]:
            submitted_answers[str(b["index"])] = b["expected_term"].upper()
        missed_vocab_id = secret_blanks[-1]["vocab_id"]
        submitted_answers[str(secret_blanks[-1]["index"])] = "wrong_word_xyz"

        sub_res = client.post(
            "/api/vocab-course/day/1/cloze/submit",
            json={"cloze_set_id": cloze["cloze_set_id"], "answers": submitted_answers},
        )
        assert sub_res.status_code == 200
        graded = sub_res.json()
        assert graded["correct_count"] == 5
        assert graded["total_blanks"] == 6
        assert graded["score_0_100"] == round((5 / 6) * 100.0, 1)
        assert graded["missed_vocab_ids"] == [missed_vocab_id]
        assert all(item["bn_meaning"] for item in graded["results"])

        # Missed word MUST automatically bubble to top of Day 3 & Day 7 priority re-learn queues!
        q3 = client.get("/api/vocab-course/day/3/review-queue").json()
        q7 = client.get("/api/vocab-course/day/7/review-queue").json()
        assert q3["day3"]["priority_missed_count"] == 1
        assert q3["day3"]["words"][0]["vocab_id"] == missed_vocab_id
        assert q3["day3"]["words"][0]["priority_missed"] is True
        assert q7["day7"]["words"][0]["vocab_id"] == missed_vocab_id
    finally:
        app.dependency_overrides.clear()


def test_day3_and_day7_paragraph_evaluation_guards_offline_and_ai(tmp_path: Path):
    client, _ = _build_course_client(tmp_path, grader=_OfflineGrader())
    try:
        client.post(
            "/api/vocab-course/setup",
            json={"target_ielts_band": 8.0, "duration_days": 10, "target_total_words": 100},
        )
        day1_words = client.get("/api/vocab-course/day/1").json()["words"][:4]
        target_ids = [w["vocab_id"] for w in day1_words]
        used_terms = [w["term"] for w in day1_words[:2]]
        missing_terms = [w["term"] for w in day1_words[2:]]

        # 1. Reject <20 words honestly (HTTP 400)
        short_res = client.post(
            "/api/vocab-course/paragraph/evaluate",
            json={
                "day_number": 3,
                "review_cycle": "day3",
                "target_vocab_ids": target_ids,
                "user_paragraph": "Too short paragraph with only ten words right here.",
            },
        )
        assert short_res.status_code == 400
        assert "20 words" in short_res.json()["detail"]

        # 2. Offline deterministic evaluation audits EVERY target word + flags informal grammar + gives Bangla tip
        para = (
            f"Modern governments face a very big challenge because kids don't always understand how {used_terms[0]} "
            f"shapes urban policy over decades. Furthermore, careful research reveals that {used_terms[1]} "
            "can strengthen sustainable public institutions when cities invest consistently in education and infrastructure."
        )
        ev_res = client.post(
            "/api/vocab-course/paragraph/evaluate",
            json={
                "day_number": 3,
                "review_cycle": "day3",
                "target_vocab_ids": target_ids,
                "user_paragraph": para,
            },
        )
        assert ev_res.status_code == 200
        ev = ev_res.json()
        assert ev["evaluation_mode"] == "deterministic_offline_fallback"
        assert 0.0 <= ev["overall_score_0_100"] <= 100.0
        assert 4.0 <= ev["estimated_band"] <= 9.0
        assert 0.0 <= ev["grammar_score"] <= 100.0
        assert len(ev["word_usage_results"]) == 4

        status_by_term = {r["term"]: r["status"] for r in ev["word_usage_results"]}
        assert status_by_term[used_terms[0]] == "correct"
        assert status_by_term[used_terms[1]] == "correct"
        assert status_by_term[missing_terms[0]] == "missing"
        assert status_by_term[missing_terms[1]] == "missing"
        assert all(r["correct_usage_example"] for r in ev["word_usage_results"])
        assert len(ev["grammar_corrections"]) >= 2  # caught 'very big', 'kids', "don't"
        assert len(ev["band9_rewrite"]) >= 40
        assert any("\u0980" <= ch <= "\u09ff" for ch in ev["bangla_coach_tip"])

        # Verify Day 3 review flags persisted for correctly used words
        day1_after = client.get("/api/vocab-course/day/1").json()["words"]
        rev_map = {w["vocab_id"]: w["day3_reviewed"] for w in day1_after}
        assert rev_map[target_ids[0]] is True
        assert rev_map[target_ids[1]] is True
        assert rev_map[target_ids[2]] is False

        # 3. Switch to mocked Cloud AI provider -> verify AI Cloze + AI Day 7 Paragraph evaluation
        app.dependency_overrides[get_vocab_course_grader] = lambda: _MockCloudAIGrader()
        client.post("/api/vocab-course/day/1/learn", json={"vocab_ids": target_ids, "learned": True})
        ai_cloze = client.post("/api/vocab-course/day/1/cloze/generate", json={"set_count": 2})
        assert ai_cloze.status_code == 200
        assert "Google Gemini" in ai_cloze.json()["generation_mode"]

        ai_ev = client.post(
            "/api/vocab-course/paragraph/evaluate",
            json={
                "day_number": 7,
                "review_cycle": "day7",
                "target_vocab_ids": target_ids,
                "user_paragraph": para,
            },
        )
        assert ai_ev.status_code == 200
        ai_body = ai_ev.json()
        assert "Google Gemini" in ai_body["evaluation_mode"]
        assert ai_body["estimated_band"] == 8.0
        assert len(ai_body["word_usage_results"]) == 4

        # 4. Invalid cloud API key MUST surface honest HTTP 401 (never fake Band score!)
        app.dependency_overrides[get_vocab_course_grader] = lambda: _MockCloudAIGrader(fail_status=401)
        bad_key_res = client.post(
            "/api/vocab-course/paragraph/evaluate",
            json={
                "day_number": 7,
                "review_cycle": "day7",
                "target_vocab_ids": target_ids,
                "user_paragraph": para,
            },
        )
        assert bad_key_res.status_code == 401

        # Verify submission history persisted
        subs = client.get("/api/vocab-course/submissions").json()
        assert len(subs) == 2
    finally:
        app.dependency_overrides.clear()
