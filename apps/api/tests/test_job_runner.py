"""Security, concurrency-lock, and lifecycle tests for the Dataset Scaler Job Runner."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.application.job_runner_service import (
    DatasetScalerJobRunner,
    JobValidationError,
    SCRIPT_ALLOWLIST,
)
from app.infrastructure.content.vocab_bank import SCHEMA_SQL, TOPICS_20
from app.infrastructure.llm_factory import AISettingsStore
from app.main import app
from app.presentation.routers.api import get_job_runner


def _seed_isolated_env(tmp_path: Path, *, script_body: str) -> tuple[Path, Path, Path, AISettingsStore]:
    """Create a completely isolated root/scripts/data tree with dummy allowlisted Python scripts."""
    root_dir = tmp_path / "repo"
    scripts_dir = root_dir / "scripts"
    data_dir = root_dir / "data"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "vocab" / "topics").mkdir(parents=True, exist_ok=True)
    for mod in ("listening", "reading", "writing", "speaking"):
        (data_dir / "mocks" / mod).mkdir(parents=True, exist_ok=True)
    for mod in ("listening", "reading"):
        (data_dir / "practice" / mod).mkdir(parents=True, exist_ok=True)

    # Seed realistic mock shards: 8 listening, 8 reading, 20 writing, 50 speaking
    for i in range(1, 9):
        (data_dir / "mocks" / "listening" / f"mock_{i:02d}.json").write_text("{}", encoding="utf-8")
        (data_dir / "mocks" / "reading" / f"mock_{i:02d}.json").write_text("{}", encoding="utf-8")
    for i in range(1, 21):
        (data_dir / "mocks" / "writing" / f"mock_{i:02d}.json").write_text("{}", encoding="utf-8")
    for i in range(1, 51):
        (data_dir / "mocks" / "speaking" / f"mock_{i:02d}.json").write_text("{}", encoding="utf-8")

    # Seed 2 completed vocab topics (250 items each)
    for topic in TOPICS_20[:2]:
        (data_dir / "vocab" / "topics" / f"{topic}.json").write_text(
            json.dumps([{"term": f"{topic}_{idx}"} for idx in range(250)]),
            encoding="utf-8",
        )

    # Seed lightweight vocab.db with 500 words + 250 phrases
    vocab_db = data_dir / "vocab.db"
    conn = sqlite3.connect(vocab_db)
    conn.executescript(SCHEMA_SQL)
    rows = []
    for idx in range(500):
        rows.append(
            (
                "word",
                f"word_{idx}",
                f"word_{idx}",
                "/w/",
                "noun",
                "Band 8",
                "both",
                TOPICS_20[0],
                "Academic meaning.",
                "বাংলা অর্থ",
                "basic",
                '["collocation a"]',
                "Writing example sentence.",
                "Speaking example sentence.",
                "Fill in ____ here.",
                '["d1","d2","d3"]',
            )
        )
    for idx in range(250):
        rows.append(
            (
                "phrase",
                f"phrase_{idx}",
                f"phrase_{idx}",
                "/p/",
                "phrase",
                "Band 9",
                "writing",
                "writing_task2_arguments",
                "Academic phrase meaning.",
                "বাংলা প্রবাদ",
                "simple phrase",
                '["collocation b"]',
                "Writing phrase example.",
                "Speaking phrase example.",
                "Complete ____ now.",
                '["p1","p2","p3"]',
            )
        )
    conn.executemany(
        """
        INSERT INTO vocab_items (
            entry_type, term, term_normalized, ipa, pos, band_level, module_focus,
            topic, en_meaning, bn_meaning, band6_equivalent, collocations_json,
            writing_example, speaking_example, cloze_sentence, distractors_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    conn.close()

    # Write lightweight Python scripts at the exact allowlisted script names
    for script_name in SCRIPT_ALLOWLIST.values():
        (scripts_dir / script_name).write_text(script_body, encoding="utf-8")

    ai_store = AISettingsStore(settings_path=data_dir / "ai_settings.json")
    return root_dir, data_dir, vocab_db, ai_store


def test_scaler_rejects_invalid_inputs_and_shell_injection(tmp_path: Path) -> None:
    root_dir, data_dir, vocab_db, ai_store = _seed_isolated_env(
        tmp_path,
        script_body="print('ok')\n",
    )
    runner = DatasetScalerJobRunner(
        root_dir=root_dir,
        data_dir=data_dir,
        vocab_db_path=vocab_db,
        ai_settings_store=ai_store,
    )

    # Service-level allowlist validation (independent of FastAPI schema)
    with pytest.raises(JobValidationError):
        runner._build_command(job_type="rm -rf /", count=1, provider_override="auto")
    with pytest.raises(JobValidationError):
        runner._build_command(job_type="../evil.py", count=1, provider_override="auto")
    with pytest.raises(JobValidationError):
        runner._build_command(job_type="vocab_shards", count=0, provider_override="auto")
    with pytest.raises(JobValidationError):
        runner._build_command(job_type="vocab_shards", count=51, provider_override="auto")
    with pytest.raises(JobValidationError):
        runner._build_command(job_type="vocab_shards", count=2, provider_override="ollama; whoami")

    # FastAPI route-level rejection (HTTP 422)
    app.dependency_overrides[get_job_runner] = lambda: runner
    try:
        client = TestClient(app)
        for bad_payload in (
            {"job_type": "rm -rf /", "count": 1},
            {"job_type": "speaking_mocks", "count": 2},
            {"job_type": "vocab_shards", "count": 0},
            {"job_type": "vocab_shards", "count": 51},
            {"job_type": "listening_mocks", "count": 5, "provider_override": "gemini && calc"},
        ):
            res = client.post("/api/factory/scaler/start", json=bad_payload)
            assert res.status_code == 422, f"Expected 422 for {bad_payload}, got {res.status_code}: {res.text}"
    finally:
        app.dependency_overrides.pop(get_job_runner, None)
        runner.shutdown()


def test_scaler_builds_strict_allowlisted_argv_with_shell_false(tmp_path: Path) -> None:
    root_dir, data_dir, vocab_db, ai_store = _seed_isolated_env(
        tmp_path,
        script_body="import sys; print('ARGS:', ' '.join(sys.argv[1:]), flush=True)\n",
    )

    captured_calls: list[dict[str, Any]] = []

    def _recording_popen(argv: list[str], **kwargs: Any) -> subprocess.Popen[str]:
        captured_calls.append({"argv": list(argv), "shell": kwargs.get("shell"), "cwd": kwargs.get("cwd")})
        return subprocess.Popen(argv, **kwargs)

    runner = DatasetScalerJobRunner(
        root_dir=root_dir,
        data_dir=data_dir,
        vocab_db_path=vocab_db,
        ai_settings_store=ai_store,
        popen_factory=_recording_popen,
    )

    try:
        # 1. Vocab shards (next 2 topics, ollama -> auto --batch-size 10)
        argv_v, eff_v = runner._build_command(job_type="vocab_shards", count=2, provider_override="ollama")
        assert eff_v == "ollama"
        assert argv_v[0] == sys.executable
        assert Path(argv_v[1]).name == "generate_vocab_shards.py"
        assert "--topics" in argv_v
        assert TOPICS_20[2] in argv_v and TOPICS_20[3] in argv_v
        assert "--batch-size" in argv_v and argv_v[argv_v.index("--batch-size") + 1] == "10"
        assert "--provider" in argv_v and argv_v[argv_v.index("--provider") + 1] == "ollama"
        assert "--continue-on-error" in argv_v

        # 2. Vocab shards (all remaining)
        argv_all, _ = runner._build_command(job_type="vocab_shards", count=20, provider_override="gemini")
        assert "--all-remaining" in argv_all
        assert "--batch-size" not in argv_all
        assert "--provider" in argv_all and argv_all[argv_all.index("--provider") + 1] == "gemini"

        # 3. Listening & Reading next 5 missing mocks (starts at 9, ends at 13)
        for jtype, sname in (
            ("listening_mocks", "generate_50_listening_mocks.py"),
            ("reading_mocks", "generate_50_reading_mocks.py"),
        ):
            argv_m, _ = runner._build_command(job_type=jtype, count=5, provider_override="auto")
            assert Path(argv_m[1]).name == sname
            assert "--pool" in argv_m and argv_m[argv_m.index("--pool") + 1] == "full_mock"
            assert argv_m[argv_m.index("--start") + 1] == "9"
            assert argv_m[argv_m.index("--end") + 1] == "13"
            assert "--continue-on-error" in argv_m

        # 4. Writing next 5 missing mocks (starts at 21, ends at 25)
        argv_w, _ = runner._build_command(job_type="writing_mocks", count=5, provider_override="auto")
        assert Path(argv_w[1]).name == "generate_50_writing_mocks.py"
        assert argv_w[argv_w.index("--start") + 1] == "21"
        assert argv_w[argv_w.index("--end") + 1] == "25"
        assert "--continue-on-error" in argv_w

        # Verify actual Popen invocation passes shell=False
        runner.start_job(job_type="listening_mocks", count=5, provider_override="auto")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            st = runner.get_status()
            if st["state"] != "running":
                break
            time.sleep(0.05)

        assert len(captured_calls) == 1
        assert captured_calls[0]["shell"] is False
    finally:
        runner.shutdown()


def test_scaler_single_job_lock_returns_409_and_graceful_stop(tmp_path: Path) -> None:
    script_body = (
        "import time\n"
        "print('[GEN ] Long-running test batch started', flush=True)\n"
        "for i in range(60):\n"
        "    print(f'[STEP] tick {i}', flush=True)\n"
        "    time.sleep(0.25)\n"
    )
    root_dir, data_dir, vocab_db, ai_store = _seed_isolated_env(tmp_path, script_body=script_body)
    runner = DatasetScalerJobRunner(
        root_dir=root_dir,
        data_dir=data_dir,
        vocab_db_path=vocab_db,
        ai_settings_store=ai_store,
    )

    app.dependency_overrides[get_job_runner] = lambda: runner
    try:
        client = TestClient(app)

        # Start first job -> HTTP 200 & running
        res1 = client.post(
            "/api/factory/scaler/start",
            json={"job_type": "vocab_shards", "count": 2, "provider_override": "ollama"},
        )
        assert res1.status_code == 200
        body1 = res1.json()
        assert body1["state"] == "running"
        assert body1["inventory"]["vocab"]["current"] == 500
        assert body1["inventory"]["listening"]["current"] == 8
        assert body1["inventory"]["speaking"]["current"] == 50

        # Wait briefly for live log line to appear
        deadline = time.monotonic() + 4.0
        saw_log = False
        while time.monotonic() < deadline:
            st = client.get("/api/factory/scaler/status").json()
            if any("Long-running test batch started" in ln for ln in st["logs"]):
                saw_log = True
                break
            time.sleep(0.1)
        assert saw_log, "Expected live stdout output to be captured while running"

        # Second concurrent start MUST return HTTP 409 Conflict
        res2 = client.post(
            "/api/factory/scaler/start",
            json={"job_type": "reading_mocks", "count": 5, "provider_override": "auto"},
        )
        assert res2.status_code == 409
        assert "already running" in res2.json()["detail"].lower()

        # Graceful stop -> state == cancelled
        stop_res = client.post("/api/factory/scaler/stop")
        assert stop_res.status_code == 200
        stop_body = stop_res.json()
        assert stop_body["state"] == "cancelled"
        assert any("checkpoints are preserved" in ln for ln in stop_body["logs"])
    finally:
        app.dependency_overrides.pop(get_job_runner, None)
        runner.shutdown()


def test_scaler_start_utf8_log_capture_and_natural_completion(tmp_path: Path) -> None:
    script_body = (
        "import sys\n"
        "print('[START] Generating environment_climate -> বাংলা ইউনিকোড লগ', flush=True)\n"
        "print('[OK  ] Completed batch 1/1 cleanly', flush=True)\n"
    )
    root_dir, data_dir, vocab_db, ai_store = _seed_isolated_env(tmp_path, script_body=script_body)
    runner = DatasetScalerJobRunner(
        root_dir=root_dir,
        data_dir=data_dir,
        vocab_db_path=vocab_db,
        ai_settings_store=ai_store,
    )

    app.dependency_overrides[get_job_runner] = lambda: runner
    try:
        client = TestClient(app)

        start_res = client.post(
            "/api/factory/scaler/start",
            json={"job_type": "writing_mocks", "count": 5, "provider_override": "auto"},
        )
        assert start_res.status_code == 200

        deadline = time.monotonic() + 5.0
        final_status: dict[str, Any] = {}
        while time.monotonic() < deadline:
            final_status = client.get("/api/factory/scaler/status").json()
            if final_status["state"] != "running":
                break
            time.sleep(0.05)

        assert final_status["state"] == "completed"
        assert final_status["exit_code"] == 0
        assert any("বাংলা ইউনিকোড লগ" in ln for ln in final_status["logs"])
        assert any("Completed batch 1/1 cleanly" in ln for ln in final_status["logs"])
        assert final_status["inventory"]["writing"]["current"] == 20
        assert final_status["inventory"]["writing"]["remaining"] == 30
        # Ensure zero raw API keys in status payload
        assert "api_key" not in json.dumps(final_status).lower()
    finally:
        app.dependency_overrides.pop(get_job_runner, None)
        runner.shutdown()
