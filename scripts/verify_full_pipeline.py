"""Agent 02 — Full Pipeline & Live Software Workability Verifier.

Verifies:
1. Real Uvicorn Cold-Boot + GET /api/health + CORS alignment with http://127.0.0.1:3000.
2. Flow A: Mock Exam Bundle #1 deep-linked launch -> 4-module submit -> 0.5-rounded Overall Band -> reload persistence.
3. Flow B: Module & Part-by-Part Practice (Reading P1-P3, Listening S1-S4, Writing T1/T2 + <30-word 400 + offline fallback,
   Speaking P1/P2/P3 + <5-word 400 + offline fallback).
4. Flow C: Vocabulary Active Learning (stats, due, SM-2 review, 4-mode test generate+submit, active-check).
5. Flow D: Factory Open-Source Build (provenance auth metadata), Local File Import preview_only + save, 422 validator
   rejection of corrupt payloads, and clean deletion.

All mutating flows execute against cloned copies of the real live SQLite databases in a temporary directory
so production data/ielts_prep.db, data/question_bank.db, and data/vocab.db remain 100% clean.
"""

from __future__ import annotations

import json
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
DATA_DIR = ROOT_DIR / "data"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.application.content_factory import ContentFactoryService  # noqa: E402
from app.application.ports import AIProviderUnavailableError  # noqa: E402
from app.application.speaking_service import SpeakingService  # noqa: E402
from app.application.writing_service import WritingService  # noqa: E402
from app.infrastructure.content.listening_bank import LISTENING_BANK  # noqa: E402
from app.infrastructure.content.reading_bank import READING_BANK  # noqa: E402
from app.infrastructure.content.vocab_bank import VocabBank  # noqa: E402
from app.infrastructure.db import Base, ensure_indexes, get_db  # noqa: E402
from app.infrastructure.question_bank_store import QuestionBankStore  # noqa: E402
from app.main import app  # noqa: E402
from app.presentation.routers.api import (  # noqa: E402
    get_factory_service,
    get_qb_store,
    get_speaking_service,
    get_writing_service,
)
from app.presentation.routers.vocab import get_vocab_bank, get_vocab_ollama  # noqa: E402


class _OfflineGrader:
    async def check_health(self) -> dict:
        return {"online": False, "models": [], "error": "offline in pipeline verification"}

    async def grade_writing(self, **kwargs):
        raise AIProviderUnavailableError("Offline provider", status_code=503)

    async def grade_speaking_turn(self, **kwargs):
        raise AIProviderUnavailableError("Offline provider", status_code=503)

    async def _generate_json(self, model: str, sys_p: str, user_p: str) -> dict:
        raise AIProviderUnavailableError("Offline provider", status_code=503)


def _mock_worldbank_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.worldbank.org/v2/country" in str(request.url):
            rows = []
            for cname, base in [("Denmark", 24.0), ("Germany", 13.0), ("Brazil", 45.0), ("Japan", 7.0), ("India", 34.0)]:
                for idx, yr in enumerate(["2010", "2014", "2018", "2022"]):
                    rows.append({"country": {"value": cname}, "date": yr, "value": base + idx * 2.0})
            return httpx.Response(200, json=[{"page": 1}, rows])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def verify_cold_boot_uvicorn() -> str:
    """Boot real FastAPI app via Uvicorn on a free localhost port, probe /api/health & CORS, then shut down."""
    port = _find_free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(API_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.time() + 18.0
        health_data = None
        cors_header = None
        last_err = None
        with httpx.Client(timeout=8.0, trust_env=False) as client:
            while time.time() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=2)
                    raise RuntimeError(f"Uvicorn exited prematurely ({proc.returncode}): {err or out}")
                try:
                    resp = client.get(
                        f"http://127.0.0.1:{port}/api/health",
                        headers={"Origin": "http://127.0.0.1:3000"},
                    )
                    if resp.status_code == 200:
                        health_data = resp.json()
                        cors_header = resp.headers.get("access-control-allow-origin")
                        break
                except Exception as exc:
                    last_err = exc
                time.sleep(0.35)

        if not health_data:
            raise RuntimeError(f"Uvicorn failed to respond on /api/health within 18s: {last_err}")
        if health_data.get("status") != "ok":
            raise RuntimeError(f"Unexpected /api/health payload: {health_data}")
        if cors_header != "http://127.0.0.1:3000":
            raise RuntimeError(f"CORS mismatch: expected http://127.0.0.1:3000, got {cors_header!r}")
        return f"Uvicorn booted cleanly on :{port} (/api/health ok, CORS={cors_header})"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)


def verify_end_to_end_flows() -> list[tuple[str, str]]:
    """Run Flows A, B, C, and D against cloned live DB files (zero pollution of production DBs)."""
    results: list[tuple[str, str]] = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ap_copy = tmp / "ielts_prep.db"
        qb_copy = tmp / "question_bank.db"
        vb_copy = tmp / "vocab.db"
        for src_name, dst_path in (
            ("ielts_prep.db", ap_copy),
            ("question_bank.db", qb_copy),
            ("vocab.db", vb_copy),
        ):
            src_conn = sqlite3.connect(str(DATA_DIR / src_name), timeout=15.0)
            dst_conn = sqlite3.connect(str(dst_path), timeout=15.0)
            try:
                src_conn.execute("PRAGMA busy_timeout = 15000;")
                dst_conn.execute("PRAGMA journal_mode = MEMORY;")
                dst_conn.execute("PRAGMA synchronous = OFF;")
                src_conn.backup(dst_conn)
                dst_conn.commit()
            finally:
                dst_conn.close()
                src_conn.close()

        engine = create_engine(
            f"sqlite:///{ap_copy.as_posix()}",
            connect_args={"check_same_thread": False},
            future=True,
        )
        SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        Base.metadata.create_all(bind=engine)
        ensure_indexes(engine)

        def override_db():
            s = SessionMaker()
            try:
                yield s
            finally:
                s.close()

        offline = _OfflineGrader()
        qb_store = QuestionBankStore(db_path=qb_copy)
        factory = ContentFactoryService(
            ollama=offline,
            qb_store=qb_store,
            http_transport=_mock_worldbank_transport(),
        )
        vbank = VocabBank(db_path=vb_copy)

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_qb_store] = lambda: qb_store
        app.dependency_overrides[get_factory_service] = lambda: factory
        app.dependency_overrides[get_writing_service] = lambda: WritingService(grader=offline)
        app.dependency_overrides[get_speaking_service] = lambda: SpeakingService(grader=offline, stt=None)
        app.dependency_overrides[get_vocab_bank] = lambda: vbank
        app.dependency_overrides[get_vocab_ollama] = lambda: offline

        client = TestClient(app)
        try:
            # ---------------- FLOW A: Mock Exam Bundle #1 Pipeline ----------------
            bundles = client.get("/api/mock-bundles").json()
            assert bundles and bundles[0]["bundle_number"] == 1
            b1 = bundles[0]
            r_id = b1["reading_app_id"]
            l_id = b1["listening_app_id"]
            w_id = b1["writing_app_id"]
            s_id = b1["speaking_app_id"]
            assert all(x is not None for x in (r_id, l_id, w_id, s_id)), f"Unlinked Bundle #1 IDs: {b1}"

            # Deep-linked Reading full submit
            assert client.get(f"/api/reading/tests/{r_id}").status_code == 200
            r_ans = {
                str(q["number"]): q["accepted_answers"][0]
                for p in READING_BANK[0]["passages_json"]
                for q in p["questions"]
            }
            r_sub = client.post(
                f"/api/reading/tests/{r_id}/submit",
                json={"answers": r_ans, "time_spent_seconds": 2500, "part_index": None},
            )
            assert r_sub.status_code == 200 and r_sub.json()["band_score"] == 9.0

            # Deep-linked Listening full submit
            assert client.get(f"/api/listening/tests/{l_id}").status_code == 200
            l_ans = {
                str(q["number"]): q["accepted_answers"][0]
                for s in LISTENING_BANK[0]["sections_json"]
                for q in s["questions"]
            }
            l_sub = client.post(
                f"/api/listening/tests/{l_id}/submit",
                json={"answers": l_ans, "time_spent_seconds": 1600, "part_index": None},
            )
            assert l_sub.status_code == 200 and l_sub.json()["band_score"] == 9.0

            # Deep-linked Writing submit
            essay_t2 = (
                "Artificial intelligence and industrial automation are reshaping modern labor markets at an unprecedented pace. "
                "Although repetitive clerical roles face gradual displacement, technological adoption simultaneously generates skilled positions in systems engineering, data governance, and human-centered services.\n\n"
                "Furthermore, proactive public investment in lifelong vocational retraining allows displaced workers to transition smoothly into higher-productivity sectors rather than suffering prolonged structural unemployment. "
                "Countries that pair flexible adult education subsidies with transparent labor standards consistently maintain resilient employment levels.\n\n"
                "However, policymakers must also establish fair taxation and social protection safeguards so productivity gains are distributed equitably across urban and rural communities.\n\n"
                "In conclusion, while automation introduces genuine transitional pressures, strategic education reform and balanced governance ensure that its long-term economic impact remains overwhelmingly positive."
            )
            w_sub = client.post(
                "/api/writing/evaluate",
                json={"prompt_id": w_id, "essay_text": essay_t2, "time_spent_seconds": 1900},
            )
            assert w_sub.status_code == 200
            w_band = w_sub.json()["scores"]["overall_band"]

            # Deep-linked Speaking 3-part submit
            topics = client.get("/api/speaking/topics").json()
            t_obj = next(t for t in topics if t["id"] == s_id)
            sp_sess = client.post("/api/speaking/sessions", json={"topic_id": s_id}).json()
            for part_num, q_text in [
                (1, t_obj["part1_questions"][0]),
                (2, t_obj["part2_cue_card"]["prompt"]),
                (3, t_obj["part3_questions"][0]),
            ]:
                sp_turn = client.post(
                    f"/api/speaking/sessions/{sp_sess['id']}/turns",
                    json={
                        "part": part_num,
                        "question_text": q_text,
                        "transcript": (
                            "Although balancing academic preparation and daily work requires careful discipline, "
                            "I organize my schedule every morning so I can practice fluency, expand precise vocabulary, "
                            "and reflect on complex arguments consistently."
                        ),
                        "duration_seconds": 22.0,
                        "input_mode": "audio",
                    },
                )
                assert sp_turn.status_code == 200
            sp_list = client.get("/api/speaking/sessions").json()
            assert sp_list[0]["status"] == "completed"
            s_band = sp_list[0]["overall_band"]

            # Save Bundle #1 Overall Band + Reload Persistence
            patched = client.patch(
                f"/api/mock-bundles/{b1['id']}/scores",
                json={
                    "listening_band": 9.0,
                    "reading_band": 9.0,
                    "writing_band": w_band,
                    "speaking_band": s_band,
                },
            )
            assert patched.status_code == 200
            saved_overall = patched.json()["overall_band"]
            assert saved_overall is not None and (saved_overall * 2) % 1 == 0
            assert patched.json()["status"] == "completed"

            # Reload check via fresh TestClient
            reload_client = TestClient(app)
            b1_reloaded = reload_client.get("/api/mock-bundles").json()[0]
            assert b1_reloaded["overall_band"] == saved_overall
            assert b1_reloaded["status"] == "completed"
            results.append(("Flow A — Mock Exam Bundle #1 Pipeline", f"PASS (L=9.0, R=9.0, W={w_band}, S={s_band} -> Overall {saved_overall})"))

            # ---------------- FLOW B: Module & Part-by-Part Practice ----------------
            # Reading Passages 1-3 individually
            for p_idx, expected_q in [(0, 13), (1, 13), (2, 14)]:
                p_ans = {
                    str(q["number"]): q["accepted_answers"][0]
                    for q in READING_BANK[0]["passages_json"][p_idx]["questions"]
                }
                pr = client.post(
                    f"/api/reading/tests/{r_id}/submit",
                    json={"answers": p_ans, "time_spent_seconds": 600, "part_index": p_idx},
                )
                assert pr.status_code == 200 and pr.json()["total_questions"] == expected_q and pr.json()["correct_count"] == expected_q

            # Listening Sections 1-4 individually
            for s_idx in range(4):
                s_ans = {
                    str(q["number"]): q["accepted_answers"][0]
                    for q in LISTENING_BANK[0]["sections_json"][s_idx]["questions"]
                }
                ls = client.post(
                    f"/api/listening/tests/{l_id}/submit",
                    json={"answers": s_ans, "time_spent_seconds": 360, "part_index": s_idx},
                )
                assert ls.status_code == 200 and ls.json()["total_questions"] == 10 and ls.json()["correct_count"] == 10

            # Writing <30-word rejection (HTTP 400) + Task 1 valid offline fallback
            w_prompts = client.get("/api/writing/prompts").json()
            t1 = next(p for p in w_prompts if p["task_type"] == "TASK_1")
            w_short = client.post(
                "/api/writing/evaluate",
                json={"prompt_id": t1["id"], "essay_text": "Too short essay under thirty words.", "time_spent_seconds": 30},
            )
            assert w_short.status_code == 400
            t1_essay = (
                "The table illustrates comparative energy trends across five economies between 2010 and 2022. "
                "Overall, renewable generation expanded significantly in most countries, with Denmark recording the steepest upward trajectory throughout the twelve-year interval.\n\n"
                "Specifically, Denmark more than doubled its clean energy share from roughly one-fifth to over two-fifths, while Germany rose steadily from 11.7 percent to nearly 20 percent. "
                "By contrast, Brazil consistently maintained the highest proportion overall, remaining above 41 percent in every recorded year. "
                "Meanwhile, Japan progressed gradually from 4.7 percent to 10.4 percent, whereas India fluctuated moderately around one-third of total consumption."
            )
            w_t1 = client.post(
                "/api/writing/evaluate",
                json={"prompt_id": t1["id"], "essay_text": t1_essay, "time_spent_seconds": 900},
            )
            assert w_t1.status_code == 200 and w_t1.json().get("provider_used") == "deterministic_offline"

            # Speaking <5-word rejection (HTTP 400) + transparent offline fallback check
            sp_short = client.post(
                f"/api/speaking/sessions/{sp_sess['id']}/turns",
                json={"part": 1, "question_text": t_obj["part1_questions"][0], "transcript": "yes good", "duration_seconds": 1.0, "input_mode": "text"},
            )
            assert sp_short.status_code == 400
            results.append(("Flow B — Module & Part-by-Part Practice", "PASS (Reading P1-3, Listening S1-4, Writing T1/T2, Speaking P1-3, 400 guards)"))

            # ---------------- FLOW C: Vocabulary Active Learning ----------------
            v_stats = client.get("/api/vocab/stats").json()
            assert v_stats["total_items"] >= 500
            v_due = client.get("/api/vocab/due?limit=5").json()
            assert v_due["count"] == 5
            first_item = v_due["items"][0]
            rev = client.post("/api/vocab/review", json={"vocab_id": first_item["id"], "quality": 4})
            assert rev.status_code == 200 and rev.json()["repetitions"] == 1

            for mode in ("cloze", "band_upgrade", "bn_to_en", "mixed"):
                gen_resp = client.post("/api/vocab/test/generate", json={"mode": mode, "count": 4})
                assert gen_resp.status_code == 200, f"vocab generate {mode} failed: {gen_resp.text}"
                gen = gen_resp.json()
                assert len(gen["questions"]) == 4
                sub_v = client.post(
                    "/api/vocab/test/submit",
                    json={
                        "mode": mode,
                        "topic": "all",
                        "answers": [{"vocab_id": q["vocab_id"], "selected_answer": q["options"][0]} for q in gen["questions"]],
                    },
                )
                assert sub_v.status_code == 200

            chk = client.post(
                "/api/vocab/active-check",
                json={
                    "vocab_id": first_item["id"],
                    "user_sentence": f"In contemporary policy debates, {first_item['term']} remains an essential academic concept.",
                },
            )
            assert chk.status_code == 200
            results.append(
                (
                    "Flow C — Vocabulary Active Learning",
                    f"PASS ({v_stats['total_items']} items, SM-2 review, all 4 test modes, active-check)",
                )
            )

            # ---------------- FLOW D: Factory Online Build & Local Import ----------------
            wb_build = client.post(
                "/api/factory/build-from-open-source",
                json={"module": "writing", "topic": "Renewable energy", "source": "worldbank", "writing_task_type": "TASK_1"},
            )
            assert wb_build.status_code == 200
            wb_json = wb_build.json()
            assert wb_json["source_url"].startswith("https://data.worldbank.org/")
            assert len(wb_json["content_sha256"]) == 64
            assert wb_json["fetched_at"]

            # Local file preview_only=true + real save
            md_bytes = (
                "The table compares annual urban transit ridership across three cities.\n\n"
                "| City | 2018 | 2022 |\n"
                "| --- | --- | --- |\n"
                "| Tokyo | 84% | 88% |\n"
                "| Berlin | 52% | 61% |\n"
                "| Toronto | 41% | 46% |\n\n"
                "Write at least 150 words."
            ).encode("utf-8")
            prev = client.post(
                "/api/factory/import-file",
                data={"module": "writing", "title": "Urban Transit Comparison", "preview_only": "true"},
                files={"file": ("transit.md", md_bytes, "text/markdown")},
            )
            assert prev.status_code == 200 and prev.json()["saved"] is None and prev.json()["validation"]["valid"] is True

            saved = client.post(
                "/api/factory/import-file",
                data={"module": "writing", "title": "Urban Transit Comparison", "preview_only": "false"},
                files={"file": ("transit.md", md_bytes, "text/markdown")},
            )
            assert saved.status_code == 200 and saved.json()["saved"]["bank_id"] is not None

            # Corrupt JSON -> HTTP 422
            bad_json = json.dumps(
                {
                    "title": "Corrupt Reading Test",
                    "exam_track": "Academic",
                    "duration_minutes": 20,
                    "passages": [
                        {
                            "id": "p1",
                            "title": "Passage 1",
                            "paragraphs": [{"label": "A", "text": "Short valid text about urban forests and clean air."}],
                            "questions": [
                                {
                                    "number": 1,
                                    "type": "FILL_BLANK",
                                    "prompt": "Fill missing ______.",
                                    "options": [],
                                    "accepted_answers": ["nonexistenttoken99"],
                                    "explanation": "Paragraph A.",
                                }
                            ],
                        }
                    ],
                }
            ).encode("utf-8")
            bad_resp = client.post(
                "/api/factory/import-file",
                data={"module": "reading", "preview_only": "false"},
                files={"file": ("corrupt.json", bad_json, "application/json")},
            )
            assert bad_resp.status_code == 422

            # Clean delete of both temporary custom items
            assert client.delete(f"/api/question-bank/items/writing/{wb_json['bank_id']}").status_code == 200
            assert client.delete(f"/api/question-bank/items/writing/{saved.json()['saved']['bank_id']}").status_code == 200

            # Analytics, Planner & AI Settings live endpoints check
            assert client.get("/api/analytics/overview").status_code == 200
            assert client.get("/api/planner/today").status_code == 200
            assert client.get("/api/settings/ai").status_code == 200

            results.append(("Flow D — Factory, Import, Validator & Cleanup", "PASS (World Bank auth build, preview+save, 422 guard, delete cleanup)"))
        finally:
            app.dependency_overrides.clear()
            engine.dispose()

    return results


def main() -> int:
    print("=" * 78)
    print("AGENT 02 — FULL PIPELINE & LIVE WORKABILITY VERIFICATION")
    print("=" * 78)
    try:
        flow_results = verify_end_to_end_flows()
        boot_msg = verify_cold_boot_uvicorn()
        print(f"[PASS] Cold-Boot & Live Health/CORS          | {boot_msg}")
        for label, status in flow_results:
            print(f"[PASS] {label:<40} | {status}")
        print("=" * 78)
        print("RESULT: FULL PIPELINE VERIFICATION PASSED (0 ERRORS)")
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] Pipeline verification failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
