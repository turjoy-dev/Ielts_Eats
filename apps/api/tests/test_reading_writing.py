"""Dedicated FastAPI QA integration tests for IELTS Reading CBT & Writing modules."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import AIProviderUnavailableError
from app.application.writing_service import WritingService
from app.infrastructure.content.reading_bank import READING_BANK
from app.infrastructure.content.reading_loader import load_reading_mocks, mock_word_count, validate_reading_mock
from app.infrastructure.db import Base, get_db
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_writing_service


class _UnreachableWritingGrader:
    async def check_health(self) -> dict:
        return {"online": False, "models": [], "error": "unreachable"}

    async def grade_writing(self, **kwargs):
        raise AIProviderUnavailableError("AI provider unreachable", status_code=503)

    async def grade_speaking_turn(self, **kwargs):
        raise AIProviderUnavailableError("AI provider unreachable", status_code=503)


def _build_client() -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    seed_database(db)
    db.close()

    def override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_writing_service] = lambda: WritingService(grader=_UnreachableWritingGrader())
    return TestClient(app)


def test_reading_40q_cbt_normalization_decimal_safety_and_band_scoring():
    client = _build_client()
    try:
        tests = client.get("/api/reading/tests").json()
        assert len(tests) >= 5
        assert tests[0]["passage_count"] == 3
        assert tests[0]["question_count"] == 40
        assert tests[0]["completed"] is False
        assert tests[0]["best_band"] is None

        detail = client.get(f"/api/reading/tests/{tests[0]['id']}").json()
        assert len(detail["passages"]) == 3
        for p in detail["passages"]:
            for q in p["questions"]:
                assert "accepted_answers" not in q

        # Passage 1 test with T/F/NG shorthand + decimal check (24 must NOT match 2.4)
        p1_answers = {
            "1": "f",
            "2": "t",
            "3": "ng",
            "4": "TRUE",
            "5": "not_given",
            "6": "24",  # must be marked WRONG (key is 2.4)
            "7": "forty",  # number-word matches 40
            "8": "brake",
            "9": "silt",
            "10": "basketball",
            "11": "b",
            "12": "D",
            "13": "B",
        }
        p1_res = client.post(
            f"/api/reading/tests/{tests[0]['id']}/submit",
            json={"answers": p1_answers, "time_spent_seconds": 900, "part_index": 0},
        )
        assert p1_res.status_code == 200
        p1_body = p1_res.json()
        assert p1_body["total_questions"] == 13
        assert p1_body["correct_count"] == 12
        q6 = next(r for r in p1_body["results"] if r["number"] == 6)
        assert q6["is_correct"] is False

        # Full 40-question submission using exact keys + IELTS variants (ten/10, fibre/fiber, 2/2.0)
        full_answers: dict[str, str] = {}
        for passage in READING_BANK[0]["passages_json"]:
            for q in passage["questions"]:
                full_answers[str(q["number"])] = q["accepted_answers"][0]
        full_answers["16"] = "ten"
        full_answers["35"] = "fibre"
        full_answers["36"] = "2"

        full_res = client.post(
            f"/api/reading/tests/{tests[0]['id']}/submit",
            json={"answers": full_answers, "time_spent_seconds": 3000, "part_index": None},
        )
        assert full_res.status_code == 200
        full_body = full_res.json()
        assert full_body["total_questions"] == 40
        assert full_body["correct_count"] == 40
        assert full_body["band_score"] == 9.0

        # Verify Best Band badge & completion checkmark update immediately after submit
        tests_after = client.get("/api/reading/tests").json()
        assert tests_after[0]["completed"] is True
        assert tests_after[0]["best_band"] == 9.0
        assert tests_after[0]["attempts_count"] >= 2
    finally:
        app.dependency_overrides.clear()


def test_writing_rejects_short_essay_and_uses_reproducible_offline_fallback():
    client = _build_client()
    try:
        prompts = client.get("/api/writing/prompts").json()
        assert len(prompts) >= 30
        task1 = [p for p in prompts if p["task_type"] == "TASK_1"]
        task2 = [p for p in prompts if p["task_type"] == "TASK_2"]
        assert len(task1) >= 15
        assert len(task2) >= 15

        # 1. Trivial / <30 word essay -> HTTP 400 (zero fake scores)
        short_resp = client.post(
            "/api/writing/evaluate",
            json={
                "prompt_id": task2[0]["id"],
                "essay_text": "Artificial intelligence is very good for people and jobs today.",
                "time_spent_seconds": 30,
            },
        )
        assert short_resp.status_code == 400
        assert "30 words" in short_resp.json()["detail"]

        # 2. Under-length (<250w) Task 2 essay when AI is unreachable -> deterministic fallback + TA cap <= 5.5
        under_essay = (
            "Artificial intelligence has a very big impact on modern workplaces and kids growing up today. "
            "However, many workers fear automation will eliminate routine roles quickly.\n\n"
            "Furthermore, governments must invest in retraining programs so citizens can adapt effectively "
            "to technological change rather than falling behind in a rapidly shifting economy."
        )
        r1 = client.post(
            "/api/writing/evaluate",
            json={"prompt_id": task2[0]["id"], "essay_text": under_essay, "time_spent_seconds": 600},
        )
        r2 = client.post(
            "/api/writing/evaluate",
            json={"prompt_id": task2[0]["id"], "essay_text": under_essay, "time_spent_seconds": 600},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        d2 = r2.json()
        # Reproducible (zero randomness)
        assert d1["scores"] == d2["scores"]
        assert d1["evaluation_mode"] == "deterministic_offline_fallback"
        assert d1["under_length"] is True
        assert d1["scores"]["task_achievement"] <= 5.5
        assert len(d1["paragraph_feedback"]) >= 20
        assert len(d1["band8_rewrite"]) >= 50
        # Detected informal lexical upgrades ('very big', 'kids')
        originals = {a["original"].lower() for a in d1["annotations"]}
        assert "very big" in originals or "kids" in originals
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_reading_50_mock_generator_cli_syllabus_retry_and_loader(tmp_path: Path):
    """Verify the 50-mock Reading CLI 150-topic syllabus, passage retry, word-count gate & loader."""
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "generate_50_reading_mocks.py"
    spec = importlib.util.spec_from_file_location("gen_50_reading_cli", script_path)
    assert spec and spec.loader
    cli_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)

    assert len(cli_mod.SYLLABUS_50) == 50
    all_topics = [
        t
        for bp in cli_mod.SYLLABUS_50
        for t in (bp.passage1_topic, bp.passage2_topic, bp.passage3_topic)
    ]
    assert len(all_topics) == 150
    assert len(set(t.lower() for t in all_topics)) == 150

    para_base = (
        "Recent interdisciplinary investigations combining satellite spectroscopy, archival field logs, "
        "and controlled laboratory measurements have reshaped how historians and environmental scientists "
        "interpret long-term resilience across complex systems. By comparing regional baseline metrics "
        "against independent archaeological and instrumental datasets, research teams demonstrate that "
        "adaptive local institutions consistently outperform rigid centralized blueprints whenever sudden "
        "climatic volatility, resource scarcity, or demographic restructuring disrupts established equilibria. "
        "Moreover, longitudinal monitoring reveals that transparent feedback loops allow practitioners to "
        "calibrate technical interventions incrementally without triggering unintended ecological or social cascades. "
        "Across multiple continents, calibrated evidence highlights the durable balance between physical "
        "constraints, material ingenuity, and institutional stewardship over successive generations of change. "
        "Peer-reviewed syntheses published across leading scientific journals corroborate these empirical trends "
        "through multi-decade archival records and transparent cross-regional methodology."
    )

    class _MockReadingLLM:
        def __init__(self):
            self.calls: dict[int, int] = {}

        async def generate_json(self, *, model: str, system_prompt: str, user_prompt: str) -> dict:
            for p_idx, (q_start, q_count) in {1: (1, 13), 2: (14, 13), 3: (27, 14)}.items():
                if f"Passage {p_idx} Topic:" in user_prompt:
                    self.calls[p_idx] = self.calls.get(p_idx, 0) + 1
                    # Force Passage 1 Attempt 1 to fail validation (too short) to prove auto-retry!
                    if p_idx == 1 and self.calls[p_idx] == 1:
                        return {
                            "id": "p1",
                            "title": "Passage 1: Too Short Draft",
                            "paragraphs": [{"label": "A", "text": "Way too short."}],
                            "questions": [],
                        }
                    tokens = [f"keyword{p_idx}{chr(97 + i)}" for i in range(6)]
                    paras = [
                        {
                            "label": chr(65 + i),
                            "text": f"{para_base} Field site {tokens[i]} provided verified evidence for passage {p_idx} paragraph {chr(65 + i)}.",
                        }
                        for i in range(6)
                    ]
                    questions = []
                    for off in range(q_count):
                        q_num = q_start + off
                        if off < 5:
                            questions.append(
                                {
                                    "number": q_num,
                                    "type": "FILL_BLANK",
                                    "prompt": f"Passage {p_idx} site #{q_num} recorded verified evidence at ______. (ONE WORD ONLY)",
                                    "options": [],
                                    "accepted_answers": [tokens[off]],
                                    "explanation": f"Paragraph {chr(65 + off)} explicitly mentions {tokens[off]}.",
                                }
                            )
                        elif off < 10:
                            q_type = "YNNG" if p_idx == 3 else "TFNG"
                            opts = ["YES", "NO", "NOT GIVEN"] if q_type == "YNNG" else ["TRUE", "FALSE", "NOT GIVEN"]
                            questions.append(
                                {
                                    "number": q_num,
                                    "type": q_type,
                                    "prompt": f"Passage {p_idx} statement #{q_num} asserts adaptive local institutions outperform rigid blueprints.",
                                    "options": opts,
                                    "accepted_answers": [opts[0]],
                                    "explanation": "Paragraph A directly confirms adaptive local institutions outperform rigid blueprints.",
                                }
                            )
                        else:
                            questions.append(
                                {
                                    "number": q_num,
                                    "type": "MCQ",
                                    "prompt": f"Passage {p_idx} analysis #{q_num}: What enables practitioners to calibrate interventions?",
                                    "options": [
                                        "A. Transparent feedback loops",
                                        "B. Unverified assumptions",
                                        "C. Rigid centralized mandates",
                                    ],
                                    "accepted_answers": ["A", "A. Transparent feedback loops"],
                                    "explanation": "Paragraph B states transparent feedback loops allow incremental calibration.",
                                }
                            )
                    return {
                        "id": f"p{p_idx}",
                        "title": f"Passage {p_idx}: Verified Academic Passage (Q{q_start}–{q_start + q_count - 1})",
                        "paragraphs": paras,
                        "questions": questions,
                    }
            raise AssertionError(f"Unexpected prompt: {user_prompt}")

    llm = _MockReadingLLM()
    bp6 = cli_mod.SYLLABUS_50[5]  # Mock 06
    mock_obj = await cli_mod.generate_single_reading_mock(
        grader=llm,
        model="mock-model",
        bp=bp6,
        output_dir=tmp_path,
        ground_open_source=False,
        max_retries=3,
    )
    assert llm.calls[1] == 2  # Proves Passage 1 failed Attempt 1 and auto-repaired on Attempt 2
    assert (tmp_path / "mock_06.json").exists()
    assert 2150 <= mock_word_count(mock_obj) <= 2750
    assert validate_reading_mock(mock_obj, enforce_2026_word_range=True) == []

    loaded = load_reading_mocks(mocks_dir=tmp_path, strict=True)
    assert len(loaded) == 1
    assert loaded[0]["slug"] == "academic-full-mock-06"
    assert sum(len(p["questions"]) for p in loaded[0]["passages_json"]) == 40


def test_writing_paired_mocks_api_and_weighted_scoring():
    """Verify paired 2026 Academic Writing mocks API, all 6 visual types, 1/3+2/3 weighting, and Best Band updates."""
    from app.domain.scoring import compute_weighted_writing_band
    from app.infrastructure.content.writing_loader import VALID_TASK1_VISUAL_TYPES, VALID_TASK2_CATEGORIES

    client = _build_client()
    try:
        mocks = client.get("/api/writing/mocks").json()
        assert len(mocks) >= 15
        assert {m["visual_type"] for m in mocks} == VALID_TASK1_VISUAL_TYPES
        assert {m["task2_category"] for m in mocks} == VALID_TASK2_CATEGORIES

        m1 = mocks[0]
        assert m1["duration_minutes"] == 60
        assert m1["task1"]["task_type"] == "TASK_1"
        assert m1["task2"]["task_type"] == "TASK_2"
        assert m1["completed"] is False

        # Reject short paired submission with 400
        short_pair = client.post(
            "/api/writing/evaluate-pair",
            json={
                "task1_prompt_id": m1["task1"]["id"],
                "task1_essay": "Too short.",
                "task2_prompt_id": m1["task2"]["id"],
                "task2_essay": "Also too short.",
                "time_spent_seconds": 60,
            },
        )
        assert short_pair.status_code == 400

        t1_essay = (
            "The line graph compares daily commuter transport choices in Metro Northfield between 2000 and 2025. "
            "Overall, private car usage declined steadily over the twenty-five-year period, whereas metro rail and "
            "cycling expanded substantially to become central pillars of urban mobility.\n\n"
            "In 2000, private vehicles accounted for 62 percent of all daily journeys, far surpassing metro rail at "
            "18 percent and bus rapid transit at 15 percent. By 2025, however, car usage had dropped nearly in half "
            "to 35 percent, allowing metro rail to overtake it at 39 percent. Meanwhile, cycling and e-bike usage "
            "almost tripled from 5 percent to 14 percent, while bus transit edged slightly downward to 12 percent."
        )
        t2_essay = (
            "Traffic congestion represents one of the most persistent infrastructure dilemmas confronting modern "
            "metropolitan areas. Although some policymakers contend that governments should allocate transport budgets "
            "exclusively to rail and bus networks rather than widening roads, I largely agree with prioritizing public "
            "transit while still recognizing the necessity of targeted road maintenance.\n\n"
            "Investing heavily in high-capacity rail corridors and dedicated bus lanes delivers superior passenger "
            "throughput per square meter of urban land. Widening highways frequently induces additional private vehicle "
            "demand, causing newly constructed lanes to saturate within years while worsening air quality. Conversely, "
            "reliable electric transit reduces commuting times, lowers carbon emissions, and connects outer districts "
            "equitably to employment centers.\n\n"
            "Nevertheless, an absolute ban on road spending would be impractical because emergency vehicles, freight "
            "logistics, and rural commuters still rely on safe arterial corridors. Therefore, governments should direct "
            "the vast majority of capital expenditure toward integrated public transport while funding essential safety "
            "upgrades on existing road networks."
        )
        pair_res = client.post(
            "/api/writing/evaluate-pair",
            json={
                "task1_prompt_id": m1["task1"]["id"],
                "task1_essay": t1_essay,
                "task2_prompt_id": m1["task2"]["id"],
                "task2_essay": t2_essay,
                "time_spent_seconds": 3300,
            },
        )
        assert pair_res.status_code == 200
        body = pair_res.json()
        expected_weighted = compute_weighted_writing_band(body["task1_band"], body["task2_band"])
        assert body["overall_band"] == expected_weighted
        assert body["task1"]["scores"]["overall_band"] == body["task1_band"]
        assert body["task2"]["scores"]["overall_band"] == body["task2_band"]

        # Verify GET /api/writing/mocks immediately reflects completion & weighted Best Band
        mocks_after = client.get("/api/writing/mocks").json()
        m1_after = next(x for x in mocks_after if x["slug"] == m1["slug"])
        assert m1_after["completed"] is True
        assert m1_after["best_band"] == expected_weighted
        assert m1_after["attempts_count"] >= 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_writing_50_mock_generator_cli_syllabus_retry_and_loader(tmp_path: Path):
    """Verify the 50-mock Writing CLI syllabus, validation auto-retry, and strict shard loader."""
    from app.infrastructure.content.writing_loader import (
        VALID_TASK1_VISUAL_TYPES,
        VALID_TASK2_CATEGORIES,
        load_writing_mocks,
        validate_writing_mock,
    )

    script_path = Path(__file__).resolve().parents[3] / "scripts" / "generate_50_writing_mocks.py"
    spec = importlib.util.spec_from_file_location("gen_50_writing_cli", script_path)
    assert spec and spec.loader
    cli_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)

    cli_mod._verify_syllabus_invariants()
    assert len(cli_mod.WRITING_SYLLABUS_50) == 50
    assert {b.task1_visual_type for b in cli_mod.WRITING_SYLLABUS_50} == VALID_TASK1_VISUAL_TYPES
    assert {b.task2_category for b in cli_mod.WRITING_SYLLABUS_50} == VALID_TASK2_CATEGORIES

    bp20 = cli_mod.WRITING_SYLLABUS_50[19]  # Mock 20 (pie_chart + Two-Part Question)
    assert bp20.task1_visual_type == "pie_chart"

    calls = {"n": 0}

    async def _mock_llm(_prompt: str) -> dict:
        calls["n"] += 1
        if calls["n"] == 1:
            # Force Attempt 1 to fail validation (pie slices sum to 50% instead of 100%)
            return {
                "mock_number": 20,
                "slug": "writing-academic-mock-20",
                "title": "Academic Writing Mock 20: Bad Pie Draft",
                "task1": {
                    "slug": "t1-m20-bad",
                    "title": "Bad Pie Draft",
                    "prompt_text": "The two pie charts compare household spending across income groups in 2025. Summarize the main features.\n\nWrite at least 150 words.",
                    "chart_data_json": {
                        "type": "pie_chart",
                        "caption": "Household Spending (%)",
                        "charts": [{"title": "Low", "slices": [{"label": "Rent", "value": 30}, {"label": "Food", "value": 20}]}],
                    },
                },
                "task2": {
                    "slug": "t2-m20-bad",
                    "title": "Personal Debt",
                    "prompt_text": "Personal debt among young adults is rising quickly. Why is this happening, and should schools teach personal finance?\n\nWrite at least 250 words.",
                },
            }
        # Attempt 2 returns a strictly valid paired mock
        return {
            "mock_number": 20,
            "slug": "writing-academic-mock-20",
            "title": "Academic Writing Mock 20: Household Spending & Financial Literacy",
            "task1": {
                "slug": "t1-m20-household-spending-pies",
                "title": "Household Expenditure Breakdown by Income Bracket (2025)",
                "prompt_text": "The two pie charts compare average household expenditure across five major categories for lower-income and higher-income brackets in 2025. Summarize the information by selecting and reporting the main features, and make comparisons where relevant.\n\nWrite at least 150 words.",
                "chart_data_json": {
                    "type": "pie_chart",
                    "caption": "Average Household Expenditure Share by Category (%), 2025",
                    "charts": [
                        {
                            "title": "Lower-Income Households",
                            "slices": [
                                {"label": "Housing", "value": 42},
                                {"label": "Food & Groceries", "value": 24},
                                {"label": "Transport", "value": 15},
                                {"label": "Utilities & Health", "value": 13},
                                {"label": "Leisure & Savings", "value": 6},
                            ],
                        },
                        {
                            "title": "Higher-Income Households",
                            "slices": [
                                {"label": "Housing", "value": 26},
                                {"label": "Food & Groceries", "value": 14},
                                {"label": "Transport", "value": 16},
                                {"label": "Utilities & Health", "value": 12},
                                {"label": "Leisure & Savings", "value": 32},
                            ],
                        },
                    ],
                },
            },
            "task2": {
                "slug": "t2-m20-financial-literacy-debt",
                "title": "Rising Youth Debt & School Financial Education",
                "prompt_text": "Personal consumer debt among young adults has increased sharply in many countries over the past decade. Why is this trend occurring, and should secondary schools make practical financial literacy a mandatory subject?\n\nWrite at least 250 words.",
            },
        }

    generated = await cli_mod.generate_single_writing_mock(bp20, llm_call=_mock_llm, max_retries=2)
    assert calls["n"] == 2  # Proves Attempt 1 failed pie-sum check and Attempt 2 auto-repaired!
    assert validate_writing_mock(generated) == []

    out_path = tmp_path / "mock_20.json"
    out_path.write_text(json.dumps(generated, indent=2), encoding="utf-8")
    loaded = load_writing_mocks(mocks_dir=tmp_path, strict=True)
    assert len(loaded) == 1
    assert loaded[0]["slug"] == "writing-academic-mock-20"
    assert loaded[0]["task1"]["chart_data_json"]["type"] == "pie_chart"
