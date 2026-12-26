from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.application import backup_service as backup_mod
from app.application.backup_service import BackupService
from app.presentation.routers import api as api_router_mod


def _seed_isolated_three_dbs(tmp_path: Path) -> tuple[Path, Path, BackupService, FastAPI]:
    data_dir = tmp_path / "data"
    backup_dir = data_dir / "backups"
    data_dir.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Plant secret files right beside the DBs to prove they are NEVER packaged
    (data_dir / "ai_settings.json").write_text('{"providers":{"gemini":{"api_key":"AIzaSecretNeverLeak"}}}', encoding="utf-8")
    (data_dir / ".env").write_text("GEMINI_API_KEY=AIzaSecretEnvKey\n", encoding="utf-8")

    # 1. ielts_prep.db (WAL mode)
    prep_path = data_dir / "ielts_prep.db"
    c1 = sqlite3.connect(str(prep_path))
    c1.executescript(
        """
        PRAGMA journal_mode = WAL;
        CREATE TABLE user_profiles (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE reading_tests (id INTEGER PRIMARY KEY, title TEXT, passages_json TEXT);
        CREATE TABLE listening_tests (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE writing_prompts (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE speaking_topics (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE reading_attempts (
            id INTEGER PRIMARY KEY, test_id INTEGER, results_json TEXT, total_questions INTEGER, band_score REAL
        );
        CREATE TABLE study_phases (id INTEGER PRIMARY KEY, phase_code TEXT);
        CREATE TABLE resolved_mistakes (mistake_key TEXT PRIMARY KEY, module TEXT);
        INSERT INTO user_profiles VALUES (1, 'Original Candidate');
        INSERT INTO reading_tests VALUES (1, 'Mock 01', '[{"questions": [{}]}, {"questions": [{}]}]');
        INSERT INTO listening_tests VALUES (1, 'Listening 01');
        INSERT INTO writing_prompts VALUES (1, 'Writing 01');
        INSERT INTO speaking_topics VALUES (1, 'Speaking 01');
        INSERT INTO reading_attempts VALUES (1, 1, '[{"user_answer": "a"}, {"user_answer": ""}]', 2, 7.5);
        INSERT INTO reading_attempts VALUES (2, 1, '[{"user_answer": "a"}]', 1, 8.0);
        INSERT INTO study_phases VALUES (1, 'Phase-01');
        INSERT INTO resolved_mistakes VALUES ('reading_a1_q1', 'reading');
        """
    )
    c1.commit()
    c1.close()

    # 2. vocab.db (WAL mode)
    vocab_path = data_dir / "vocab.db"
    c2 = sqlite3.connect(str(vocab_path))
    c2.executescript(
        """
        PRAGMA journal_mode = WAL;
        CREATE TABLE vocab_items (id INTEGER PRIMARY KEY, term TEXT);
        CREATE TABLE user_vocab_progress (user_id TEXT, vocab_id INTEGER, status TEXT);
        CREATE TABLE vocab_paragraph_submissions (id INTEGER PRIMARY KEY, day_number INTEGER);
        INSERT INTO vocab_items VALUES (1, 'ubiquitous');
        INSERT INTO vocab_items VALUES (2, 'mitigate');
        INSERT INTO user_vocab_progress VALUES ('default', 1, 'mastered');
        INSERT INTO vocab_paragraph_submissions VALUES (1, 3);
        """
    )
    c2.commit()
    c2.close()

    # 3. question_bank.db (WAL mode)
    qb_path = data_dir / "question_bank.db"
    c3 = sqlite3.connect(str(qb_path))
    c3.executescript(
        """
        PRAGMA journal_mode = WAL;
        CREATE TABLE mock_exam_bundles (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE reading_tests (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE listening_tests (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE writing_prompts (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE speaking_sets (id INTEGER PRIMARY KEY, title TEXT);
        INSERT INTO mock_exam_bundles VALUES (1, 'Official Mock #01');
        INSERT INTO reading_tests VALUES (1, 'Bank Reading #01');
        INSERT INTO listening_tests VALUES (1, 'Bank Listening #01');
        INSERT INTO writing_prompts VALUES (1, 'Bank Writing #01');
        INSERT INTO speaking_sets VALUES (1, 'Bank Speaking #01');
        """
    )
    c3.commit()
    c3.close()

    test_engine = create_engine(f"sqlite:///{prep_path.as_posix()}", connect_args={"check_same_thread": False})
    svc = BackupService(data_dir=data_dir, backup_dir=backup_dir, db_engine=test_engine)

    app = FastAPI()
    app.include_router(api_router_mod.router)
    app.dependency_overrides[api_router_mod.get_backup_svc] = lambda: svc
    return data_dir, backup_dir, svc, app


def test_online_backup_zip_contains_three_verified_dbs_and_zero_secrets(tmp_path: Path):
    _, _, svc, app = _seed_isolated_three_dbs(tmp_path)
    try:
        client = TestClient(app)
        status_r = client.get("/api/backup/status")
        assert status_r.status_code == 200
        st = status_r.json()
        assert st["databases"]["ielts_prep.db"]["row_counts"]["reading_attempts"] == 2
        assert st["databases"]["vocab.db"]["row_counts"]["vocab_items"] == 2
        assert st["databases"]["question_bank.db"]["row_counts"]["mock_exam_bundles"] == 1

        dl = client.get("/api/backup/download")
        assert dl.status_code == 200
        assert dl.headers["content-type"] == "application/zip"
        assert 'attachment; filename="ielts_eats_backup_' in dl.headers["content-disposition"]

        with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
            names = set(zf.namelist())
            assert names == {"manifest.json", "ielts_prep.db", "vocab.db", "question_bank.db"}
            assert "ai_settings.json" not in names
            assert ".env" not in names

            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            assert manifest["app"] == "Ielts_Eats"
            assert manifest["format_version"] == 1
            assert manifest["excludes_secrets"] is True
            for db_name in ("ielts_prep.db", "vocab.db", "question_bank.db"):
                raw = zf.read(db_name)
                assert hashlib.sha256(raw).hexdigest() == manifest["databases"][db_name]["sha256"]
    finally:
        if svc.db_engine is not None:
            svc.db_engine.dispose()


def test_backup_restore_security_rejections_zip_slip_unexpected_corrupt_and_413(tmp_path: Path, monkeypatch):
    _, _, svc, app = _seed_isolated_three_dbs(tmp_path)
    try:
        client = TestClient(app)
        good_zip = client.get("/api/backup/download").content

        # 1) Bad extension -> HTTP 400
        r_ext = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("backup.tar.gz", good_zip, "application/gzip")},
        )
        assert r_ext.status_code == 400

        # 2) Zip-Slip path traversal -> HTTP 400
        buf_slip = io.BytesIO()
        with zipfile.ZipFile(buf_slip, "w") as zf:
            zf.writestr("../evil.db", b"evil")
        r_slip = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("slip.zip", buf_slip.getvalue(), "application/zip")},
        )
        assert r_slip.status_code == 400
        assert "Unsafe path" in r_slip.json()["detail"]

        # 3) Unexpected secret/extra file inside zip -> HTTP 400
        buf_extra = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(good_zip), "r") as src, zipfile.ZipFile(buf_extra, "w") as dst:
            for item in src.infolist():
                dst.writestr(item.filename, src.read(item.filename))
            dst.writestr("ai_settings.json", b"{}")
        r_extra = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("extra.zip", buf_extra.getvalue(), "application/zip")},
        )
        assert r_extra.status_code == 400
        assert "Unexpected file" in r_extra.json()["detail"]

        # 4) Corrupted SQLite bytes even with matching manifest SHA-256 -> HTTP 400
        buf_corrupt = io.BytesIO()
        corrupt_db = b"NOT_A_SQLITE_DATABASE_AT_ALL_0000"
        with zipfile.ZipFile(io.BytesIO(good_zip), "r") as src, zipfile.ZipFile(buf_corrupt, "w") as dst:
            manifest = json.loads(src.read("manifest.json").decode("utf-8"))
            manifest["databases"]["vocab.db"]["sha256"] = hashlib.sha256(corrupt_db).hexdigest()
            dst.writestr("manifest.json", json.dumps(manifest))
            dst.writestr("ielts_prep.db", src.read("ielts_prep.db"))
            dst.writestr("question_bank.db", src.read("question_bank.db"))
            dst.writestr("vocab.db", corrupt_db)
        r_corrupt = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("corrupt.zip", buf_corrupt.getvalue(), "application/zip")},
        )
        assert r_corrupt.status_code == 400
        assert "not a valid SQLite" in r_corrupt.json()["detail"]

        # 5) Oversized upload (> MAX_BACKUP_UPLOAD_BYTES) -> HTTP 413
        monkeypatch.setattr(api_router_mod, "MAX_BACKUP_UPLOAD_BYTES", 1024)
        monkeypatch.setattr(backup_mod, "MAX_BACKUP_UPLOAD_BYTES", 1024)
        r_big = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("huge.zip", b"PK\x03\x04" + b"0" * 2048, "application/zip")},
        )
        assert r_big.status_code == 413
    finally:
        if svc.db_engine is not None:
            svc.db_engine.dispose()


def test_backup_preview_is_nondestructive_and_full_roundtrip_restores_with_safety_snapshot(tmp_path: Path):
    data_dir, backup_dir, svc, app = _seed_isolated_three_dbs(tmp_path)
    try:
        client = TestClient(app)

        # 1) Take clean Online Backup
        dl = client.get("/api/backup/download")
        assert dl.status_code == 200
        original_zip = dl.content

        # 2) Mutate all 3 live DBs (simulate accidental deletion/change)
        c1 = sqlite3.connect(str(data_dir / "ielts_prep.db"))
        c1.execute("DELETE FROM reading_attempts")
        c1.execute("UPDATE user_profiles SET name = 'Mutated User' WHERE id = 1")
        c1.commit()
        c1.close()

        c2 = sqlite3.connect(str(data_dir / "vocab.db"))
        c2.execute("DELETE FROM vocab_items WHERE id = 2")
        c2.commit()
        c2.close()

        c3 = sqlite3.connect(str(data_dir / "question_bank.db"))
        c3.execute("DELETE FROM mock_exam_bundles")
        c3.commit()
        c3.close()

        # 3) Non-destructive preview_only=true -> MUST NOT mutate DBs or create safety backup
        prev = client.post(
            "/api/backup/restore?preview_only=true",
            files={"file": ("restore.zip", original_zip, "application/zip")},
        )
        assert prev.status_code == 200
        pbody = prev.json()
        assert pbody["restored"] is False
        assert pbody["preview_only"] is True
        assert pbody["checksums_verified"] is True
        assert pbody["comparison"]["ielts_prep.db"]["current_row_counts"]["reading_attempts"] == 0
        assert pbody["comparison"]["ielts_prep.db"]["incoming_row_counts"]["reading_attempts"] == 2
        assert list(backup_dir.glob("pre_restore_*.zip")) == []

        # Confirm DB still has mutated state after preview
        chk_c1 = sqlite3.connect(str(data_dir / "ielts_prep.db"))
        assert chk_c1.execute("SELECT name FROM user_profiles WHERE id = 1").fetchone()[0] == "Mutated User"
        chk_c1.close()

        # 4) Execute full atomic restore (preview_only=false)
        rest = client.post(
            "/api/backup/restore?preview_only=false",
            files={"file": ("restore.zip", original_zip, "application/zip")},
        )
        assert rest.status_code == 200
        rbody = rest.json()
        assert rbody["restored"] is True
        assert rbody["integrity_verified"] is True
        safety_name = rbody["safety_backup_file"]
        assert safety_name.startswith("pre_restore_") and safety_name.endswith(".zip")
        assert (backup_dir / safety_name).is_file()

        # 5) Verify exact original rows restored across ALL 3 DBs + PRAGMA integrity_check == ok
        v1 = sqlite3.connect(str(data_dir / "ielts_prep.db"))
        assert v1.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert v1.execute("SELECT name FROM user_profiles WHERE id = 1").fetchone()[0] == "Original Candidate"
        assert v1.execute("SELECT COUNT(*) FROM reading_attempts").fetchone()[0] == 2
        # The backup predates this column; the second attempt covers one of the test's two passages
        assert v1.execute("SELECT counts_toward_band FROM reading_attempts ORDER BY id").fetchall() == [(1,), (0,)]
        v1.close()

        v2 = sqlite3.connect(str(data_dir / "vocab.db"))
        assert v2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert v2.execute("SELECT COUNT(*) FROM vocab_items").fetchone()[0] == 2
        v2.close()

        v3 = sqlite3.connect(str(data_dir / "question_bank.db"))
        assert v3.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert v3.execute("SELECT COUNT(*) FROM mock_exam_bundles").fetchone()[0] == 1
        v3.close()

        # 6) Verify automatic pre-restore safety snapshot actually captured the pre-restore mutated state!
        with zipfile.ZipFile(backup_dir / safety_name, "r") as szf:
            s_manifest = json.loads(szf.read("manifest.json").decode("utf-8"))
            assert s_manifest["databases"]["ielts_prep.db"]["row_counts"]["reading_attempts"] == 0
    finally:
        if svc.db_engine is not None:
            svc.db_engine.dispose()
