"""Agent 05 End-to-End 6-Flow Verification Suite (real file-backed SQLite persistence across reload)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.ports import AIProviderUnavailableError
from app.application.speaking_service import SpeakingService
from app.application.writing_service import WritingService
from app.infrastructure.content.listening_bank import LISTENING_BANK
from app.infrastructure.content.reading_bank import READING_BANK
from app.infrastructure.content.vocab_bank import VocabBank
from app.infrastructure.db import Base, get_db
from app.infrastructure.seed_data import seed_database
from app.main import app
from app.presentation.routers.api import get_speaking_service, get_writing_service
from app.presentation.routers.vocab import get_vocab_bank, get_vocab_ollama


class _OfflineGrader:
    async def check_health(self) -> dict:
        return {"online": False, "models": [], "error": "offline in e2e test"}

    async def grade_writing(self, **kwargs):
        raise AIProviderUnavailableError("Offline local provider", status_code=503)

    async def grade_speaking_turn(self, **kwargs):
        raise AIProviderUnavailableError("Offline local provider", status_code=503)


def test_all_six_end_to_end_user_flows_with_reload_persistence(tmp_path: Path):
    db_path = tmp_path / "e2e_ielts.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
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

    vbank = VocabBank(db_path=tmp_path / "e2e_vocab.db")
    vbank.upsert_items(
        [
            {
                "entry_type": "word",
                "term": "ubiquitous",
                "ipa": "/juːˈbɪk.wɪ.təs/",
                "pos": "adjective",
                "band_level": "Band 8.5",
                "module_focus": "both",
                "topic": "technology_ai",
                "en_meaning": "Present or found everywhere.",
                "bn_meaning": "সর্বত্র বিরাজমান",
                "band6_equivalent": "everywhere",
                "collocations": ["ubiquitous presence", "become increasingly ubiquitous"],
                "writing_example": "Smartphones have become increasingly ubiquitous in higher education.",
                "speaking_example": "Contactless payment apps are now ubiquitous across the city.",
                "cloze_sentence": "Digital sensors have become ____ in modern urban transport systems.",
                "distractors": ["scarce", "obsolete", "fragile"],
            },
            {
                "entry_type": "phrase",
                "term": "a watershed moment",
                "ipa": "/ə ˈwɔː.tə.ʃed ˈməʊ.mənt/",
                "pos": "collocation",
                "band_level": "Band 9",
                "module_focus": "writing",
                "topic": "writing_task2_arguments",
                "en_meaning": "A critical turning point that fundamentally alters future developments.",
                "bn_meaning": "একটি গুরুত্বপূর্ণ বাঁকবদলকারী মুহূর্ত",
                "band6_equivalent": "a big turning point",
                "collocations": ["mark a watershed moment", "represent a watershed moment"],
                "writing_example": "The transition to renewable grids marks a watershed moment for industrial policy.",
                "speaking_example": "Moving abroad for university was a watershed moment in my personal growth.",
                "cloze_sentence": "The treaty was hailed as ____ in international climate cooperation.",
                "distractors": ["a foregone conclusion", "a drop in the ocean", "a vicious cycle"],
            },
        ]
    )

    offline = _OfflineGrader()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_writing_service] = lambda: WritingService(grader=offline)
    app.dependency_overrides[get_speaking_service] = lambda: SpeakingService(grader=offline, stt=None)
    app.dependency_overrides[get_vocab_bank] = lambda: vbank
    app.dependency_overrides[get_vocab_ollama] = lambda: offline

    client = TestClient(app)
    try:
        # -------- FLOW 1: Dashboard -> Reading CBT (Part & Full 40-Q) --------
        dash0 = client.get("/api/dashboard").json()
        assert dash0["module_bands"]["reading"] is None

        r_list = client.get("/api/reading/tests").json()
        assert r_list[0]["question_count"] == 40
        r_full_answers = {
            str(q["number"]): q["accepted_answers"][0]
            for p in READING_BANK[0]["passages_json"]
            for q in p["questions"]
        }
        r_sub = client.post(
            f"/api/reading/tests/{r_list[0]['id']}/submit",
            json={"answers": r_full_answers, "time_spent_seconds": 2800, "part_index": None},
        )
        assert r_sub.status_code == 200
        assert r_sub.json()["band_score"] == 9.0

        # -------- FLOW 2: Listening CBT (Full 40-Q + Multi-speaker scripts) --------
        l_list = client.get("/api/listening/tests").json()
        l_detail = client.get(f"/api/listening/tests/{l_list[0]['id']}").json()
        assert len(l_detail["sections"]) == 4
        assert all(len(s["script_turns"]) >= 3 for s in l_detail["sections"])
        l_full_answers = {
            str(q["number"]): q["accepted_answers"][0]
            for s in LISTENING_BANK[0]["sections_json"]
            for q in s["questions"]
        }
        l_sub = client.post(
            f"/api/listening/tests/{l_list[0]['id']}/submit",
            json={"answers": l_full_answers, "time_spent_seconds": 1700, "part_index": None},
        )
        assert l_sub.status_code == 200
        assert l_sub.json()["band_score"] == 9.0

        # -------- FLOW 3: Writing Studio (Task 2 valid essay + history persistence) --------
        w_prompts = client.get("/api/writing/prompts").json()
        t2 = next(p for p in w_prompts if p["task_type"] == "TASK_2")
        essay = (
            "Artificial intelligence is transforming modern workplaces across global economies. "
            "Although automation displaces repetitive clerical roles, it simultaneously generates specialized engineering and analytical careers.\n\n"
            "Furthermore, governments and universities should invest substantially in lifelong vocational retraining. "
            "Consequently, workers can transition smoothly into higher-productivity sectors rather than facing prolonged structural unemployment.\n\n"
            "However, policymakers must also enact transparent regulatory frameworks so productivity gains are shared equitably across society. "
            "Without targeted social safeguards, rapid technological disruption could exacerbate income inequality between urban hubs and rural regions.\n\n"
            "In conclusion, while automation presents legitimate transition challenges, proactive educational investment and sound governance ensure that artificial intelligence yields net long-term benefits."
        )
        w_res = client.post(
            "/api/writing/evaluate",
            json={"prompt_id": t2["id"], "essay_text": essay, "time_spent_seconds": 1800},
        )
        assert w_res.status_code == 200
        assert w_res.json()["scores"]["overall_band"] >= 5.0
        assert len(client.get("/api/writing/submissions").json()) == 1

        # -------- FLOW 4: AI Speaking Studio (Parts 1 -> 2 -> 3 completed session) --------
        topics = client.get("/api/speaking/topics").json()
        sess = client.post("/api/speaking/sessions", json={"topic_id": topics[0]["id"]}).json()
        for part, q_txt in [
            (1, topics[0]["part1_questions"][0]),
            (2, topics[0]["part2_cue_card"]["prompt"]),
            (3, topics[0]["part3_questions"][0]),
        ]:
            sp_res = client.post(
                f"/api/speaking/sessions/{sess['id']}/turns",
                json={
                    "part": part,
                    "question_text": q_txt,
                    "transcript": (
                        "Although balancing daily work and exam study can be challenging, I follow a structured timetable "
                        "every morning so I can practice fluency, expand academic vocabulary, and review mistakes consistently."
                    ),
                    "duration_seconds": 18.0,
                    "input_mode": "audio",
                },
            )
            assert sp_res.status_code == 200
        sessions_list = client.get("/api/speaking/sessions").json()
        assert sessions_list[0]["status"] == "completed"
        assert sessions_list[0]["turn_count"] == 3

        # -------- FLOW 5: Band 8-9 Vocabulary (SM-2 -> Quiz -> Active Sentence Lab) --------
        due = client.get("/api/vocab/due").json()
        assert due["count"] == 2
        vid = due["items"][0]["id"]
        assert client.post("/api/vocab/review", json={"vocab_id": vid, "quality": 4}).status_code == 200
        gen = client.post("/api/vocab/test/generate", json={"mode": "mixed", "count": 2}).json()
        sub_v = client.post(
            "/api/vocab/test/submit",
            json={
                "mode": "mixed",
                "topic": "all",
                "answers": [{"vocab_id": q["vocab_id"], "selected_answer": q["options"][0]} for q in gen["questions"]],
            },
        )
        assert sub_v.status_code == 200
        chk_v = client.post(
            "/api/vocab/active-check",
            json={"vocab_id": vid, "user_sentence": "Smartphones have become increasingly ubiquitous across modern campuses."},
        )
        assert chk_v.status_code == 200
        assert client.get("/api/vocab/stats").json()["tests_taken"] == 1

        # -------- FLOW 6: /mock-exam Hub -> 4-Module Scorecard Reload Persistence --------
        dash_final = client.get("/api/dashboard").json()
        bands = dash_final["module_bands"]
        assert all(bands[m] is not None for m in ("listening", "reading", "writing", "speaking"))
        fm_post = client.post(
            "/api/mock-exams",
            json={
                "title": "E2E Verified 4-Module Exam",
                "exam_track": "Academic",
                "listening_band": bands["listening"],
                "reading_band": bands["reading"],
                "writing_band": bands["writing"],
                "speaking_band": bands["speaking"],
            },
        )
        assert fm_post.status_code == 200
        assert fm_post.json()["status"] == "completed"
        assert fm_post.json()["overall_band"] is not None

        # Simulate reload by opening a fresh TestClient against the same persisted SQLite file
        reload_client = TestClient(app)
        saved_exams = reload_client.get("/api/mock-exams").json()
        assert len(saved_exams) == 1
        assert saved_exams[0]["title"] == "E2E Verified 4-Module Exam"
        assert saved_exams[0]["overall_band"] == fm_post.json()["overall_band"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
