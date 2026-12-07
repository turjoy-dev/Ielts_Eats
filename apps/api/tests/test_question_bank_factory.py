"""Unit & integration tests for Unified Question Bank, Open-Source Academic Builder, File Importer & Mock Bundles."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.content_factory import ContentFactoryService
from app.domain.question_validator import validate_generated_test
from app.infrastructure.db import Base, get_db
from app.infrastructure.open_sources import fetch_arxiv_abstracts, fetch_wikipedia_article, fetch_world_bank_dataset
from app.infrastructure.question_bank_store import QuestionBankStore
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_factory_service, get_qb_store


ACADEMIC_PARA = (
    "Modern urban climatologists have documented pronounced thermal disparities between dense metropolitan cores "
    "and surrounding vegetated hinterlands across temperate and subtropical regions worldwide. Impermeable asphalt "
    "roadways, dark bituminous roofing membranes, canyon-like high-rise geometry, and anthropogenic waste heat emitted "
    "by air-conditioning compressors collectively elevate nocturnal air temperatures by three to five degrees Celsius "
    "relative to adjacent rural pastures and agricultural watersheds. Researchers deploying calibrated satellite thermal "
    "radiometers alongside ground-level meteorological stations confirm that high-albedo reflective pavements, restored "
    "riparian corridors, and multi-layered deciduous street canopies measurably reduce peak summer surface heat flux "
    "while simultaneously lowering municipal electricity demand during prolonged heatwaves."
)


class _StubAcademicLLM:
    async def _generate_json(self, model: str, sys_p: str, user_p: str) -> dict:
        if "Academic Reading" in sys_p:
            return {
                "title": "Academic Reading: Urban Heat Island Mitigation",
                "exam_track": "Academic",
                "duration_minutes": 20,
                "passages": [
                    {
                        "id": "p1",
                        "title": "Passage 1: Urban Heat Island Mitigation",
                        "paragraphs": [
                            {"label": "A", "text": ACADEMIC_PARA + " Initial baseline measurements focused on downtown transit corridors and concrete plazas."},
                            {"label": "B", "text": ACADEMIC_PARA + " High-albedo coatings bounce solar radiation back into the upper atmosphere before absorption."},
                            {"label": "C", "text": ACADEMIC_PARA + " Municipal forestry programs prioritize drought-tolerant native canopies along south-facing avenues."},
                            {"label": "D", "text": ACADEMIC_PARA + " Permeable wetlands and bioswales further cool neighborhoods through sustained evapotranspiration."},
                            {"label": "E", "text": ACADEMIC_PARA + " Policy economists note that cooling rebates lower emergency hospital admissions during heatwaves."},
                            {"label": "F", "text": ACADEMIC_PARA + " Long-term urban master plans increasingly pair reflective materials with shaded pedestrian zones."},
                        ],
                        "questions": [
                            {
                                "number": 1,
                                "type": "TFNG",
                                "prompt": "Dark asphalt roads contribute to elevated nighttime city temperatures.",
                                "options": ["TRUE", "FALSE", "NOT GIVEN"],
                                "accepted_answers": ["TRUE"],
                                "explanation": "Paragraph A notes impermeable asphalt roadways elevate nocturnal air temperatures.",
                            },
                            {
                                "number": 2,
                                "type": "FILL_BLANK",
                                "prompt": "Permeable wetlands cool neighborhoods through sustained ______. (ONE WORD ONLY)",
                                "options": [],
                                "accepted_answers": ["evapotranspiration"],
                                "explanation": "Paragraph D explicitly cites sustained evapotranspiration.",
                            },
                        ],
                    }
                ],
            }
        raise RuntimeError("Unexpected prompt in stub LLM")


def _mock_open_source_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "en.wikipedia.org/api/rest_v1/page/summary" in url:
        return httpx.Response(
            200,
            json={
                "title": "Urban heat island",
                "extract": "An urban heat island is an urban area significantly warmer than surrounding rural areas.",
                "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Urban_heat_island"}},
            },
        )
    if "en.wikipedia.org/w/api.php" in url:
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "123": {
                            "title": "Urban heat island",
                            "extract": ACADEMIC_PARA * 3,
                        }
                    }
                }
            },
        )
    if "export.arxiv.org/api/query" in url:
        atom = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2501.00001</id>
            <title>CRISPR Prime Editing Advances in Crops</title>
            <summary>Recent prime editing enzymes enable targeted drought resilience in staple cereals.</summary>
          </entry>
        </feed>"""
        return httpx.Response(200, text=atom)
    if "api.worldbank.org/v2/country" in url:
        rows = []
        data = {
            "Denmark": {"2010": 21.4, "2014": 29.8, "2018": 35.6, "2022": 43.2},
            "Germany": {"2010": 11.7, "2014": 14.0, "2018": 16.5, "2022": 19.8},
            "Brazil": {"2010": 46.8, "2014": 41.8, "2018": 47.0, "2022": 49.5},
            "Japan": {"2010": 4.7, "2014": 5.6, "2018": 7.7, "2022": 10.4},
            "India": {"2010": 36.2, "2014": 33.9, "2018": 32.8, "2022": 34.9},
        }
        for country, years in data.items():
            for yr, val in years.items():
                rows.append({"country": {"value": country}, "date": yr, "value": val})
        return httpx.Response(200, json=[{"page": 1}, rows])
    return httpx.Response(404, text="Not mocked")


@pytest.mark.asyncio
async def test_open_source_fetchers_wikipedia_arxiv_worldbank():
    transport = httpx.MockTransport(_mock_open_source_handler)
    wiki = await fetch_wikipedia_article("Urban heat island", transport=transport)
    assert wiki["source"] == "wikipedia"
    assert "CC BY-SA 4.0" in wiki["attribution"]
    assert wiki["url"].startswith("https://en.wikipedia.org/")
    assert len(wiki["content_sha256"]) == 64
    assert "T" in wiki["fetched_at"]

    arxiv = await fetch_arxiv_abstracts("CRISPR", transport=transport)
    assert arxiv["source"] == "arxiv"
    assert "CRISPR" in arxiv["title"]
    assert arxiv["url"].startswith("https://arxiv.org/")
    assert len(arxiv["content_sha256"]) == 64

    wb = await fetch_world_bank_dataset("Renewable Energy", transport=transport)
    assert wb["source"] == "worldbank"
    assert wb["url"].startswith("https://data.worldbank.org/")
    assert len(wb["content_sha256"]) == 64
    assert len(wb["columns"]) == 5
    assert len(wb["rows"]) == 5
    assert wb["rows"][0][0] == "Denmark"


def test_strict_validator_rejects_missing_answers_placeholders_and_duplicates():
    # 1. Reading FILL_BLANK answer missing verbatim from passage -> MUST fail
    bad_reading = {
        "title": "Faulty Reading Test",
        "exam_track": "Academic",
        "duration_minutes": 20,
        "passages": [
            {
                "id": "p1",
                "title": "Passage 1",
                "paragraphs": [{"label": "A", "text": ACADEMIC_PARA}],
                "questions": [
                    {
                        "number": 1,
                        "type": "FILL_BLANK",
                        "prompt": "Cities experience elevated ______ temperatures.",
                        "options": [],
                        "accepted_answers": ["nonexistenttermxyz"],
                        "explanation": "Paragraph A mentions it.",
                    }
                ],
            }
        ],
    }
    rep = validate_generated_test("reading", bad_reading)
    assert rep.valid is False
    assert any("verbatim" in e.lower() for e in rep.errors)

    # 2. Speaking with duplicate existing question & wrong bullet count -> MUST fail
    bad_speaking = {
        "title": "Duplicate Speaking Topic",
        "category": "Tech",
        "part1_questions": ["Do you use a computer every day?", "What apps help you study?"],
        "part2_cue_card": {"prompt": "Describe a device you rely on.", "bullets": ["Only two", "bullets here"]},
        "part3_questions": ["How has AI changed learning?", "Should schools teach coding?"],
    }
    sp_rep = validate_generated_test(
        "speaking",
        bad_speaking,
        existing_speaking_questions={"do you use a computer every day?"},
    )
    assert sp_rep.valid is False
    assert any("4 non-empty bullet" in e for e in sp_rep.errors)
    assert any("already exists" in e for e in sp_rep.errors)


def test_factory_open_source_build_file_import_and_mock_bundles_end_to_end(tmp_path: Path):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    db = SessionMaker()
    seed_database(db)
    db.close()

    def override_db():
        s = SessionMaker()
        try:
            yield s
        finally:
            s.close()

    qb = QuestionBankStore(db_path=tmp_path / "test_question_bank.db")
    factory = ContentFactoryService(
        ollama=_StubAcademicLLM(),
        qb_store=qb,
        http_transport=httpx.MockTransport(_mock_open_source_handler),
    )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_qb_store] = lambda: qb
    app.dependency_overrides[get_factory_service] = lambda: factory

    client = TestClient(app)
    try:
        # 1. Open-source Reading build from mocked Wikipedia CC-BY-SA
        r_build = client.post(
            "/api/factory/build-from-open-source",
            json={"module": "reading", "topic": "Urban heat island", "source": "wikipedia", "difficulty": "Band 8-9"},
        )
        assert r_build.status_code == 200
        r_data = r_build.json()
        assert r_data["source_type"] == "open_academic_api"
        assert "Wikipedia (CC BY-SA 4.0)" in r_data["source_attribution"]
        assert r_data["source_url"].startswith("https://en.wikipedia.org/")
        assert len(r_data["content_sha256"]) == 64
        assert r_data["fetched_at"]
        assert r_data["validation"]["valid"] is True

        # 2. Open-source Writing Task 1 build from mocked World Bank Open Data
        w_build = client.post(
            "/api/factory/build-from-open-source",
            json={"module": "writing", "topic": "Renewable Energy", "source": "worldbank", "writing_task_type": "TASK_1"},
        )
        assert w_build.status_code == 200
        assert "World Bank Open Data" in w_build.json()["source_attribution"]

        # 3. Local File Import (.md markdown table -> Writing Task 1) + Preview mode
        md_content = (
            "The table compares annual solar capacity in gigawatts across three regions.\n\n"
            "| Region | 2020 | 2024 |\n"
            "| --- | --- | --- |\n"
            "| Europe | 140 | 290 |\n"
            "| Asia | 410 | 880 |\n"
            "| Americas | 120 | 260 |\n\n"
            "Write at least 150 words."
        ).encode("utf-8")
        prev = client.post(
            "/api/factory/import-file",
            data={"module": "writing", "title": "Solar Capacity Comparison", "preview_only": "true"},
            files={"file": ("solar_notes.md", md_content, "text/markdown")},
        )
        assert prev.status_code == 200
        assert prev.json()["validation"]["valid"] is True
        assert prev.json()["saved"] is None

        saved_md = client.post(
            "/api/factory/import-file",
            data={"module": "writing", "title": "Solar Capacity Comparison", "preview_only": "false"},
            files={"file": ("solar_notes.md", md_content, "text/markdown")},
        )
        assert saved_md.status_code == 200
        assert saved_md.json()["saved"]["source_type"] == "user_import"

        # 4. Local File Import with invalid FILL_BLANK answer -> rejected HTTP 422 (never saved)
        bad_json = json.dumps(
            {
                "title": "Bad Imported Reading",
                "exam_track": "Academic",
                "duration_minutes": 20,
                "passages": [
                    {
                        "id": "p1",
                        "title": "Passage 1",
                        "paragraphs": [{"label": "A", "text": ACADEMIC_PARA}],
                        "questions": [
                            {
                                "number": 1,
                                "type": "FILL_BLANK",
                                "prompt": "Fill missing ______.",
                                "options": [],
                                "accepted_answers": ["missingword999"],
                                "explanation": "Paragraph A.",
                            }
                        ],
                    }
                ],
            }
        ).encode("utf-8")
        bad_imp = client.post(
            "/api/factory/import-file",
            data={"module": "reading", "preview_only": "false"},
            files={"file": ("bad.json", bad_json, "application/json")},
        )
        assert bad_imp.status_code == 422

        # 5. Unified Question Bank listing + built-in deletion protection + custom deletion
        items = client.get("/api/question-bank/items?module=all").json()
        assert len(items["reading"]) >= 2  # 1 built-in + 1 Wikipedia open-source build
        builtin_r = next(i for i in items["reading"] if i["source_type"] == "built_in")
        assert client.delete(f"/api/question-bank/items/reading/{builtin_r['id']}").status_code == 400

        custom_w = next(i for i in items["writing"] if i["source_type"] == "user_import")
        assert client.delete(f"/api/question-bank/items/writing/{custom_w['id']}").status_code == 200

        # 6. Auto-synced Numbered Bundles (#1..#5) + 50-Slot Catalog + Create Custom Bundle + Scorecards persist
        bundles = client.get("/api/mock-bundles").json()
        initial_bundles = len(bundles)
        assert initial_bundles >= 5
        assert bundles[0]["bundle_number"] == 1

        catalog = client.get("/api/mock-bundles/catalog").json()
        assert catalog["total_slots"] == 50
        assert catalog["ready_count"] == initial_bundles
        assert len(catalog["slots"]) == 50
        assert catalog["slots"][0]["readiness"] == "ready"
        assert catalog["slots"][0]["ready_modules"] == 4
        assert catalog["slots"][49]["readiness"] == "pending_shard"
        assert catalog["slots"][49]["listening_app_id"] is None  # never fabricates missing link
        assert catalog["slots"][49]["speaking_app_id"] is not None  # all 50 speaking sets exist

        new_b = client.post(
            "/api/mock-bundles",
            json={
                "title": "Full Mock Exam Custom (Open Academic)",
                "exam_track": "Academic",
                "listening_test_id": items["listening"][0]["id"],
                "reading_test_id": r_data["bank_id"],
                "writing_prompt_id": w_build.json()["bank_id"],
                "speaking_set_id": items["speaking"][0]["id"],
            },
        )
        assert new_b.status_code == 200
        b_custom = new_b.json()
        assert b_custom["bundle_number"] == initial_bundles + 1

        scored = client.patch(
            f"/api/mock-bundles/{b_custom['id']}/scores",
            json={"listening_band": 7.5, "reading_band": 7.0, "writing_band": 6.5, "speaking_band": 7.0},
        )
        assert scored.status_code == 200
        assert scored.json()["overall_band"] == 7.0
        assert scored.json()["status"] == "completed"

        # Reload verifies persistence, orphaned FK rejection & Bundle #1 deletion protection
        bad_bundle = client.post(
            "/api/mock-bundles",
            json={"title": "Orphaned Bundle", "reading_test_id": 999999},
        )
        assert bad_bundle.status_code == 400

        reloaded = client.get("/api/mock-bundles").json()
        assert len(reloaded) == initial_bundles + 1
        assert next(b for b in reloaded if b["id"] == b_custom["id"])["overall_band"] == 7.0
        assert client.delete(f"/api/mock-bundles/{bundles[0]['id']}").status_code == 400
        assert client.delete(f"/api/mock-bundles/{b_custom['id']}").status_code == 200
    finally:
        app.dependency_overrides.clear()
