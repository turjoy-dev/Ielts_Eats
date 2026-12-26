"""Zero-corruption SQLite Online Backup & Safe Restore Engine for IELTS Eats.

Guarantees:
- Uses `sqlite3.Connection.backup(...)` (never raw file copies of healthy live WAL DBs).
- Zero secret leakage: packages ONLY `ielts_prep.db`, `vocab.db`, `question_bank.db`, and `manifest.json`.
- Zip-Slip, Zip-Bomb (header + streaming byte caps), symlink, and corruption defenses.
- Verifies SHA-256 checksums, `PRAGMA integrity_check == 'ok'`, and required schema tables
  BEFORE touching any live database.
- Automatically writes a pre-restore safety snapshot to `data/backups/pre_restore_<UTC>.zip`,
  disposes active SQLAlchemy connections, removes stale `-wal`/`-shm` sidecars, swaps
  atomically, re-verifies live integrity, and automatically rolls back on any error.
- A damaged live database does not block a restore: its files are first copied unchanged to
  `data/backups/damaged_<UTC>/`.
- Writes `data/backups/auto_<UTC>.zip` once a day while the app is running.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import shutil
import sqlite3
import stat
import tempfile
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from app.config import BACKUP_DIR, STATE_DIR
from app.domain.local_day import local_date, local_today
from app.infrastructure.db import engine as default_engine, ensure_schema_migrations

logger = logging.getLogger("ielts_eats.api")

APP_IDENTIFIER = "Ielts_Eats"
BACKUP_FORMAT_VERSION = 1

MAX_BACKUP_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB compressed upload cap
MAX_BACKUP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # 250 MB decompressed zip-bomb cap

DB_FILENAMES: tuple[str, ...] = (
    "ielts_prep.db",
    "vocab.db",
    "question_bank.db",
)
DAILY_BACKUPS_KEPT = 10
DAILY_BACKUP_CHECK_SECONDS = 3600

# A daily backup must never read the databases while a restore is replacing them.
_backup_lock = threading.RLock()

ALLOWED_ARCHIVE_FILES: frozenset[str] = frozenset({"manifest.json", *DB_FILENAMES})
SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"

REQUIRED_TABLES: dict[str, frozenset[str]] = {
    "ielts_prep.db": frozenset(
        {"user_profiles", "reading_tests", "listening_tests", "writing_prompts", "speaking_topics"}
    ),
    "vocab.db": frozenset({"vocab_items", "user_vocab_progress"}),
    "question_bank.db": frozenset(
        {"mock_exam_bundles", "reading_tests", "listening_tests", "writing_prompts", "speaking_sets"}
    ),
}

SUMMARY_TABLES: dict[str, tuple[str, ...]] = {
    "ielts_prep.db": (
        "reading_attempts",
        "listening_attempts",
        "writing_submissions",
        "speaking_sessions",
        "full_mock_exams",
        "study_phases",
        "checkpoint_mocks",
        "planner_tasks",
        "resolved_mistakes",
    ),
    "vocab.db": (
        "vocab_items",
        "user_vocab_progress",
        "vocab_test_sessions",
        "vocab_course_plans",
        "vocab_cloze_sets",
        "vocab_paragraph_submissions",
    ),
    "question_bank.db": (
        "mock_exam_bundles",
        "reading_tests",
        "listening_tests",
        "writing_prompts",
        "speaking_sets",
    ),
}


class BackupValidationError(ValueError):
    """Raised when an uploaded backup archive fails security, checksum, or integrity checks."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_online_backup(src_path: Path, dst_path: Path) -> None:
    """Create a transactionally consistent, self-contained SQLite snapshot via the Online Backup API."""
    if not src_path.is_file():
        raise FileNotFoundError(f"Source database not found: {src_path.name}")
    src_conn = sqlite3.connect(str(src_path), timeout=15.0)
    try:
        src_conn.execute("PRAGMA busy_timeout = 15000;")
        dst_conn = sqlite3.connect(str(dst_path), timeout=15.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _inspect_sqlite_db(db_path: Path, db_name: str, *, verify_integrity: bool = False) -> dict[str, Any]:
    """Inspect a SQLite file for integrity, required schema tables, and key row counts."""
    if not db_path.is_file():
        return {
            "exists": False,
            "size_bytes": 0,
            "integrity_ok": False,
            "tables": {},
            "row_counts": {},
        }

    size_bytes = int(db_path.stat().st_size)
    with db_path.open("rb") as fh:
        magic = fh.read(16)
    if magic != SQLITE_MAGIC_HEADER:
        raise BackupValidationError(f"'{db_name}' is not a valid SQLite 3 database file.")

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=15.0)
    try:
        conn.execute("PRAGMA busy_timeout = 15000;")
        integrity_ok = True
        if verify_integrity:
            ic_row = conn.execute("PRAGMA integrity_check;").fetchone()
            integrity_ok = bool(ic_row and str(ic_row[0]).strip().lower() == "ok")
            if not integrity_ok:
                raise BackupValidationError(
                    f"'{db_name}' failed SQLite PRAGMA integrity_check: {ic_row[0] if ic_row else 'unknown'}"
                )

        existing_tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = REQUIRED_TABLES.get(db_name, frozenset())
        missing = sorted(required - existing_tables)
        if verify_integrity and missing:
            raise BackupValidationError(
                f"'{db_name}' is missing required IELTS Eats table(s): {', '.join(missing)}"
            )

        row_counts: dict[str, int] = {}
        for tbl in SUMMARY_TABLES.get(db_name, ()):
            if tbl in existing_tables:
                # tbl comes strictly from our static SUMMARY_TABLES allowlist
                cnt = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                row_counts[tbl] = int(cnt)
            else:
                row_counts[tbl] = 0

        return {
            "exists": True,
            "size_bytes": size_bytes,
            "integrity_ok": integrity_ok,
            "missing_tables": missing,
            "row_counts": row_counts,
        }
    except sqlite3.DatabaseError as exc:
        raise BackupValidationError(f"'{db_name}' is corrupted or unreadable: {exc}") from exc
    finally:
        conn.close()


def _copy_database(db_path: Path, dest: Path) -> bool:
    """Copy a live database to `dest`. A damaged one is copied byte for byte; returns False for those."""
    # Copy the raw files first: SQLite can delete the -wal file of a damaged database just by opening it.
    raw_copies: list[Path] = []
    for suffix in ("", "-wal", "-journal"):
        source = Path(f"{db_path}{suffix}")
        if source.is_file():
            raw_copies.append(Path(f"{dest}{suffix}"))
            shutil.copyfile(source, raw_copies[-1])

    snapshot = dest.with_name(f"{dest.name}.snapshot")
    try:
        _sqlite_online_backup(db_path, snapshot)
        _inspect_sqlite_db(snapshot, db_path.name, verify_integrity=True)
    except (sqlite3.DatabaseError, BackupValidationError) as exc:
        if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc):
            raise  # busy, not damaged
        snapshot.unlink(missing_ok=True)
        return False
    for path in raw_copies:
        path.unlink()
    snapshot.replace(dest)
    return True


def _cleanup_sqlite_sidecars(db_path: Path) -> None:
    """Remove stale WAL/SHM/journal sidecar files before replacing a SQLite database file."""
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass


class BackupService:
    """Manages SQLite Online Backups, safety snapshots, and verified atomic restores."""

    def __init__(
        self,
        *,
        data_dir: Path = STATE_DIR,
        backup_dir: Path = BACKUP_DIR,
        db_engine: Engine | None = default_engine,
    ):
        self.data_dir = data_dir
        self.backup_dir = backup_dir
        self.db_engine = db_engine

    def _db_paths(self) -> dict[str, Path]:
        return {name: self.data_dir / name for name in DB_FILENAMES}

    def _list_local_safety_backups(self) -> list[dict[str, Any]]:
        if not self.backup_dir.exists():
            return []
        entries: list[dict[str, Any]] = []
        for p in sorted(self.backup_dir.glob("*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
            if not p.is_file():
                continue
            st = p.stat()
            entries.append(
                {
                    "filename": p.name,
                    "size_bytes": int(st.st_size),
                    "modified_at_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
        return entries

    def get_backup_status(self) -> dict[str, Any]:
        """Return live DB sizes, progress row counts, and local safety backup telemetry."""
        db_paths = self._db_paths()
        databases: dict[str, Any] = {}
        total_size_bytes = 0
        for name, path in db_paths.items():
            try:
                info = _inspect_sqlite_db(path, name, verify_integrity=False)
            except BackupValidationError:
                info = {"exists": path.is_file(), "size_bytes": path.stat().st_size if path.is_file() else 0, "integrity_ok": False, "row_counts": {}}
            total_size_bytes += int(info.get("size_bytes", 0))
            databases[name] = info

        local_backups = self._list_local_safety_backups()
        return {
            "app": APP_IDENTIFIER,
            "format_version": BACKUP_FORMAT_VERSION,
            "privacy_note": "API keys, .env, and data/ai_settings.json are NEVER included in backup archives.",
            "total_size_bytes": total_size_bytes,
            "databases": databases,
            "local_backups_count": len(local_backups),
            "latest_local_backup": local_backups[0] if local_backups else None,
            "recent_local_backups": local_backups[:5],
        }

    def create_backup_zip(self) -> tuple[bytes, str, dict[str, Any]]:
        """Create an in-memory .zip archive using SQLite Online Backup API for all 3 databases."""
        now = _utc_now()
        stamp = now.strftime("%Y%m%d_%H%M%S")
        filename = f"ielts_eats_backup_{stamp}.zip"
        db_paths = self._db_paths()

        with tempfile.TemporaryDirectory(prefix="ielts_backup_") as tmp_str:
            tmp_dir = Path(tmp_str)
            manifest_dbs: dict[str, Any] = {}

            for name, src_path in db_paths.items():
                snap_path = tmp_dir / name
                _sqlite_online_backup(src_path, snap_path)
                info = _inspect_sqlite_db(snap_path, name, verify_integrity=True)
                manifest_dbs[name] = {
                    "sha256": _sha256_file(snap_path),
                    "size_bytes": info["size_bytes"],
                    "row_counts": info["row_counts"],
                }

            manifest: dict[str, Any] = {
                "app": APP_IDENTIFIER,
                "format_version": BACKUP_FORMAT_VERSION,
                "created_at_utc": now.isoformat(),
                "excludes_secrets": True,
                "databases": manifest_dbs,
            }

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                zf.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))
                for name in DB_FILENAMES:
                    zf.write(tmp_dir / name, arcname=name)

            return buf.getvalue(), filename, manifest

    def write_local_backup(self, *, prefix: str = "ielts_eats_backup", keep_latest: int | None = None) -> dict[str, Any]:
        """Write an Online Backup snapshot into `data/backups/` and optionally prune older ones."""
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        with _backup_lock:
            zip_bytes, default_name, manifest = self.create_backup_zip()
        stamp = _utc_now().strftime("%Y%m%d_%H%M%S")
        out_name = f"{prefix}_{stamp}.zip" if prefix != "ielts_eats_backup" else default_name
        out_path = self.backup_dir / out_name
        tmp_path = self.backup_dir / f".{out_name}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            tmp_path.write_bytes(zip_bytes)
            os.replace(tmp_path, out_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        pruned = 0
        if keep_latest is not None and keep_latest > 0:
            pruned = self.prune_old_backups(keep=keep_latest, prefix=prefix)

        return {
            "filename": out_path.name,
            "path": str(out_path),
            "size_bytes": len(zip_bytes),
            "created_at_utc": manifest["created_at_utc"],
            "pruned_count": pruned,
            "manifest": manifest,
        }

    def write_daily_backup(self) -> dict[str, Any] | None:
        """Back up unless today already has an automatic backup. Old ones go only after a new one is saved."""
        for path in self.backup_dir.glob("auto_*.zip"):
            if local_date(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)) == local_today():
                return None
        return self.write_local_backup(prefix="auto", keep_latest=DAILY_BACKUPS_KEPT)

    def prune_old_backups(self, *, keep: int = 10, prefix: str | None = None) -> int:
        """Retain only the newest `keep` zip snapshots in `data/backups/`."""
        if not self.backup_dir.exists() or keep < 1:
            return 0
        pattern = f"{prefix}_*.zip" if prefix else "*.zip"
        files = sorted(self.backup_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        removed = 0
        for stale in files[keep:]:
            try:
                stale.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def _validate_and_extract_zip(self, zip_bytes: bytes, dest_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
        """Validate archive structure, prevent Zip-Slip/Zip-Bomb, verify SHA-256 + integrity + schema."""
        if not zip_bytes:
            raise BackupValidationError("Uploaded backup file is empty.")
        if len(zip_bytes) > MAX_BACKUP_UPLOAD_BYTES:
            raise BackupValidationError(
                f"Uploaded backup exceeds maximum allowed size of {MAX_BACKUP_UPLOAD_BYTES // (1024 * 1024)} MB."
            )
        if not zip_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise BackupValidationError("Uploaded file is not a valid ZIP archive.")

        buf = io.BytesIO(zip_bytes)
        if not zipfile.is_zipfile(buf):
            raise BackupValidationError("Uploaded file is not a valid ZIP archive.")
        buf.seek(0)

        seen_names: set[str] = set()
        declared_total_uncompressed = 0
        actual_total_uncompressed = 0
        dest_root = dest_dir.resolve()

        try:
            with zipfile.ZipFile(buf, mode="r") as zf:
                infos = zf.infolist()
                if not infos:
                    raise BackupValidationError("Backup ZIP archive is empty.")

                for info in infos:
                    raw_name = info.filename
                    if info.is_dir():
                        raise BackupValidationError(f"Subdirectories are not permitted in backup archives: '{raw_name}'.")
                    if "/" in raw_name or "\\" in raw_name or ".." in raw_name or ":" in raw_name or "\x00" in raw_name:
                        raise BackupValidationError(f"Unsafe path detected in backup archive: '{raw_name}'.")
                    # Reject POSIX symlinks stored in zip external_attr
                    mode = (info.external_attr >> 16) & 0o170000
                    if stat.S_ISLNK(mode):
                        raise BackupValidationError(f"Symlinks are not permitted in backup archives: '{raw_name}'.")
                    if raw_name not in ALLOWED_ARCHIVE_FILES:
                        raise BackupValidationError(
                            f"Unexpected file '{raw_name}' in backup archive. Allowed files: {', '.join(sorted(ALLOWED_ARCHIVE_FILES))}."
                        )
                    if raw_name in seen_names:
                        raise BackupValidationError(f"Duplicate entry '{raw_name}' found in backup archive.")
                    seen_names.add(raw_name)

                    declared_total_uncompressed += max(0, int(info.file_size))
                    if declared_total_uncompressed > MAX_BACKUP_UNCOMPRESSED_BYTES:
                        raise BackupValidationError(
                            f"Backup archive uncompressed size exceeds safe {MAX_BACKUP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit."
                        )

                missing_files = sorted(ALLOWED_ARCHIVE_FILES - seen_names)
                if missing_files:
                    raise BackupValidationError(
                        f"Backup archive is incomplete; missing required file(s): {', '.join(missing_files)}."
                    )

                # Stream-extract with real byte counter (defeats forged zip header zip-bombs)
                for info in infos:
                    target = (dest_root / info.filename).resolve()
                    if target.parent != dest_root:
                        raise BackupValidationError(f"Path traversal blocked for '{info.filename}'.")
                    with zf.open(info, "r") as src, target.open("wb") as out:
                        while True:
                            chunk = src.read(1024 * 1024)
                            if not chunk:
                                break
                            actual_total_uncompressed += len(chunk)
                            if actual_total_uncompressed > MAX_BACKUP_UNCOMPRESSED_BYTES:
                                raise BackupValidationError(
                                    f"Backup archive exceeded {MAX_BACKUP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB decompressed safety limit."
                                )
                            out.write(chunk)
        except zipfile.BadZipFile as exc:
            raise BackupValidationError("Uploaded file is a corrupted ZIP archive.") from exc

        # Parse & validate manifest.json
        manifest_path = dest_root / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise BackupValidationError(f"Invalid manifest.json in backup archive: {exc}") from exc

        if not isinstance(manifest, dict):
            raise BackupValidationError("manifest.json must be a JSON object.")
        if manifest.get("app") != APP_IDENTIFIER:
            raise BackupValidationError(f"Backup archive app mismatch (expected '{APP_IDENTIFIER}').")
        if manifest.get("format_version") != BACKUP_FORMAT_VERSION:
            raise BackupValidationError(
                f"Unsupported backup format_version '{manifest.get('format_version')}' (expected {BACKUP_FORMAT_VERSION})."
            )
        manifest_dbs = manifest.get("databases")
        if not isinstance(manifest_dbs, dict):
            raise BackupValidationError("manifest.json is missing 'databases' checksum map.")

        # Verify SHA-256 + SQLite PRAGMA integrity_check + required tables for all 3 DBs
        incoming_info: dict[str, Any] = {}
        for name in DB_FILENAMES:
            entry = manifest_dbs.get(name)
            expected_sha = str(entry.get("sha256") or "").strip().lower() if isinstance(entry, dict) else ""
            if len(expected_sha) != 64:
                raise BackupValidationError(f"manifest.json is missing a valid SHA-256 checksum for '{name}'.")
            extracted_db = dest_root / name
            actual_sha = _sha256_file(extracted_db).lower()
            if not hmac.compare_digest(actual_sha, expected_sha):
                raise BackupValidationError(
                    f"SHA-256 checksum mismatch for '{name}' — archive may be tampered with or corrupted."
                )
            inspected = _inspect_sqlite_db(extracted_db, name, verify_integrity=True)
            incoming_info[name] = {
                "sha256": actual_sha,
                "size_bytes": inspected["size_bytes"],
                "integrity_ok": True,
                "row_counts": inspected["row_counts"],
            }

        return manifest, incoming_info

    def validate_and_restore_zip(
        self,
        zip_bytes: bytes,
        *,
        preview_only: bool = True,
    ) -> dict[str, Any]:
        """Validate a backup ZIP archive and either preview diff counts or perform an atomic restore."""
        with _backup_lock:
            return self._validate_and_restore_zip(zip_bytes, preview_only=preview_only)

    def _keep_current_data(self, copies_dir: Path, *, all_healthy: bool) -> str | None:
        """Save today's data before a restore replaces it; returns the name to look for in `data/backups/`."""
        if all_healthy:
            return self.write_local_backup(prefix="pre_restore", keep_latest=10)["filename"]
        if not any(copies_dir.iterdir()):
            return None  # every database was missing: nothing to keep
        kept = self.backup_dir / f"damaged_{_utc_now().strftime('%Y%m%d_%H%M%S')}"
        shutil.copytree(copies_dir, kept)
        return kept.name

    def _validate_and_restore_zip(self, zip_bytes: bytes, *, preview_only: bool) -> dict[str, Any]:
        current_status = self.get_backup_status()

        with tempfile.TemporaryDirectory(prefix="ielts_restore_") as tmp_str:
            tmp_dir = Path(tmp_str)
            manifest, incoming_info = self._validate_and_extract_zip(zip_bytes, tmp_dir)

            comparison: dict[str, Any] = {}
            for name in DB_FILENAMES:
                cur_db = current_status["databases"].get(name, {})
                inc_db = incoming_info[name]
                comparison[name] = {
                    "current_size_bytes": int(cur_db.get("size_bytes", 0)),
                    "incoming_size_bytes": int(inc_db["size_bytes"]),
                    "current_row_counts": cur_db.get("row_counts", {}),
                    "incoming_row_counts": inc_db["row_counts"],
                    "sha256": inc_db["sha256"],
                    "integrity_ok": True,
                }

            if preview_only:
                return {
                    "restored": False,
                    "preview_only": True,
                    "checksums_verified": True,
                    "integrity_verified": True,
                    "manifest": {
                        "app": manifest["app"],
                        "format_version": manifest["format_version"],
                        "created_at_utc": manifest.get("created_at_utc"),
                        "excludes_secrets": bool(manifest.get("excludes_secrets", True)),
                    },
                    "comparison": comparison,
                }

            # 1. Dispose active SQLAlchemy pool so Windows releases file handles cleanly
            if self.db_engine is not None:
                self.db_engine.dispose()

            # 2. Copy the live DBs inside tmp_dir, to put back if the swap fails mid-way
            rollback_dir = tmp_dir / "_rollback"
            rollback_dir.mkdir(parents=True, exist_ok=True)
            db_paths = self._db_paths()
            healthy = [path.is_file() and _copy_database(path, rollback_dir / name) for name, path in db_paths.items()]

            # 3. Keep the current data in the backups folder before touching any live DB
            safety_name = self._keep_current_data(rollback_dir, all_healthy=all(healthy))
            if self.db_engine is not None:
                self.db_engine.dispose()

            # 4. Stage validated incoming DBs into data_dir and swap atomically
            staged_paths: dict[str, Path] = {}
            swapped_names: list[str] = []
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                for name in DB_FILENAMES:
                    staged = self.data_dir / f".{name}.restore.{uuid.uuid4().hex[:8]}.tmp"
                    staged.write_bytes((tmp_dir / name).read_bytes())
                    staged_paths[name] = staged

                for name in DB_FILENAMES:
                    live_path = db_paths[name]
                    _cleanup_sqlite_sidecars(live_path)
                    os.replace(staged_paths[name], live_path)
                    swapped_names.append(name)

                # A backup from an older version may lack columns this version needs
                if self.db_engine is not None:
                    ensure_schema_migrations(self.db_engine)

                # 5. Post-restore live integrity verification
                for name, live_path in db_paths.items():
                    _inspect_sqlite_db(live_path, name, verify_integrity=True)
            except Exception as exc:
                # Automatic rollback on ANY swap or post-restore verification error
                if self.db_engine is not None:
                    self.db_engine.dispose()
                for name in swapped_names:
                    rb_src = rollback_dir / name
                    if rb_src.is_file():
                        _cleanup_sqlite_sidecars(db_paths[name])
                        rb_tmp = self.data_dir / f".{name}.rb.{uuid.uuid4().hex[:8]}.tmp"
                        rb_tmp.write_bytes(rb_src.read_bytes())
                        os.replace(rb_tmp, db_paths[name])
                        for suffix in ("-wal", "-journal"):  # only a damaged database has these copies
                            if Path(f"{rb_src}{suffix}").is_file():
                                shutil.copyfile(f"{rb_src}{suffix}", f"{db_paths[name]}{suffix}")
                raise RuntimeError(f"Restore failed and was automatically rolled back cleanly: {exc}") from exc
            finally:
                for sp in staged_paths.values():
                    if sp.exists():
                        try:
                            sp.unlink()
                        except OSError:
                            pass

            return {
                "restored": True,
                "preview_only": False,
                "checksums_verified": True,
                "integrity_verified": True,
                "safety_backup_file": safety_name,
                "manifest": {
                    "app": manifest["app"],
                    "format_version": manifest["format_version"],
                    "created_at_utc": manifest.get("created_at_utc"),
                    "excludes_secrets": bool(manifest.get("excludes_secrets", True)),
                },
                "comparison": comparison,
                "summary": self.get_backup_status(),
            }


_default_backup_service = BackupService()


def get_backup_service() -> BackupService:
    return _default_backup_service


class DailyBackupThread(threading.Thread):
    """Backs up at startup, then looks again every hour in case the app stays open past midnight."""

    def __init__(self, service: BackupService):
        super().__init__(name="daily-backup", daemon=True)
        self._service = service
        self._stopping = threading.Event()

    def run(self) -> None:
        while True:
            try:
                saved = self._service.write_daily_backup()
                if saved:
                    logger.info("Daily backup saved: %s", saved["filename"])
            except Exception:
                logger.exception("Daily backup failed; the app keeps running")
            if self._stopping.wait(DAILY_BACKUP_CHECK_SECONDS):
                return

    def stop(self) -> None:
        self._stopping.set()
        self.join(timeout=15)
