"""Restore a backup when the app can't start, for example because a database file is damaged.

    apps\\api\\.venv\\Scripts\\python.exe scripts\\restore_backup.py            (newest backup)
    apps\\api\\.venv\\Scripts\\python.exe scripts\\restore_backup.py backup.zip (one you choose)

Close the app first. The data being replaced is kept in data/backups/. If the app opens normally, use
Settings > Back up and restore instead.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.application.backup_service import (  # noqa: E402
    BackupService,
    BackupValidationError,
    get_backup_service,
)

HEALTH_URL = "http://127.0.0.1:8000/health"


def app_is_running() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=2):
            return True
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False


def newest_backup(backup_dir: Path) -> Path | None:
    """The newest daily or manual backup. Copies made just before a restore are only used if named."""
    found = [*backup_dir.glob("auto_*.zip"), *backup_dir.glob("ielts_eats_backup_*.zip")]
    return max(found, key=lambda path: path.stat().st_mtime, default=None)


def main(argv: list[str] | None = None, *, service: BackupService | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore an IELTS Eats backup while the app is closed.")
    parser.add_argument("backup", nargs="?", type=Path, help="backup .zip (default: the newest in data/backups)")
    parser.add_argument("--yes", action="store_true", help="restore without asking")
    args = parser.parse_args(argv)
    service = service or get_backup_service()

    if app_is_running():
        print("IELTS Eats is open. Close its API window first, or restore from Settings.")
        return 1
    backup = args.backup or newest_backup(service.backup_dir)
    if backup is None or not backup.is_file():
        print(f"No backup found: {backup or service.backup_dir}")
        return 1

    try:
        zip_bytes = backup.read_bytes()
        preview = service.validate_and_restore_zip(zip_bytes, preview_only=True)
        print(f"Backup: {backup}\nMade:   {preview['manifest']['created_at_utc']} (UTC)")
        for name, change in preview["comparison"].items():
            now = f"{sum(change['current_row_counts'].values())} rows" if change["current_row_counts"] else "unreadable"
            print(f"  {name}: {now} now, {sum(change['incoming_row_counts'].values())} in the backup")
        if not args.yes and input("Replace your current data with this backup? (y/n) ").strip().lower() != "y":
            print("Nothing was changed.")
            return 1
        result = service.validate_and_restore_zip(zip_bytes, preview_only=False)
    except (BackupValidationError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"Restore failed: {exc}")
        return 1
    print("Restored. You can start the app now.")
    if result["safety_backup_file"]:
        print(f"Your previous data is in {service.backup_dir / result['safety_backup_file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
