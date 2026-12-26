"""Secure, single-concurrency background dataset scaler & live job monitor.

Executes ONLY strictly allowlisted repository generator scripts via
``subprocess.Popen(..., shell=False)`` with validated argument arrays,
bounded UTF-8 log ring buffering, real SQLite/shard inventory reporting,
and Windows-safe graceful process termination.
"""

from __future__ import annotations

import collections
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Callable

from app.config import DATA_DIR, ROOT_DIR
from app.infrastructure.content.vocab_bank import TOPICS_20, VOCAB_DB_PATH
from app.infrastructure.llm_factory import AISettingsStore, get_ai_settings_store


ALLOWED_JOB_TYPES: tuple[str, ...] = (
    "vocab_shards",
    "listening_mocks",
    "reading_mocks",
    "writing_mocks",
)

ALLOWED_PROVIDER_OVERRIDES: tuple[str, ...] = (
    "auto",
    "gemini",
    "groq",
    "openrouter",
    "ollama",
)

SCRIPT_ALLOWLIST: dict[str, str] = {
    "vocab_shards": "generate_vocab_shards.py",
    "listening_mocks": "generate_50_listening_mocks.py",
    "reading_mocks": "generate_50_reading_mocks.py",
    "writing_mocks": "generate_50_writing_mocks.py",
}

VOCAB_TARGET_PER_TOPIC = 250
VOCAB_TOTAL_WORDS_TARGET = len(TOPICS_20) * VOCAB_TARGET_PER_TOPIC  # 5,000
VOCAB_TOTAL_PHRASES_TARGET = 250
MOCK_POOL_TARGET = 50
LOG_BUFFER_MAX_LINES = 200
_MOCK_NUM_RE = re.compile(r"^mock_(\d{2})\.json$")
_PRACTICE_NUM_RE = re.compile(r"^practice_(\d{2})\.json$")


MAX_JOB_SECONDS = 6 * 60 * 60  # a job older than this is stopped, and its lock file ignored


def _process_is_alive(pid: int) -> bool:
    if os.name == "nt":
        # os.kill(pid, 0) is not a harmless probe on Windows, so ask the system directly.
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class JobAlreadyRunningError(RuntimeError):
    """Raised when a second scaler job is requested while one is already active."""


class JobValidationError(ValueError):
    """Raised when job parameters fail allowlist or precondition checks."""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json_len(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return len(raw)
        if isinstance(raw, dict):
            return 1
    except Exception:
        return 0
    return 0


def _count_numbered_shards(directory: Path, pattern: re.Pattern[str]) -> list[int]:
    if not directory.exists():
        return []
    nums: list[int] = []
    for fp in directory.iterdir():
        if not fp.is_file():
            continue
        m = pattern.match(fp.name)
        if not m:
            continue
        n = int(m.group(1))
        if 1 <= n <= MOCK_POOL_TARGET:
            nums.append(n)
    return sorted(set(nums))


def _query_vocab_db_counts(db_path: Path) -> tuple[int, int]:
    """Return real (word_count, phrase_count) directly from data/vocab.db."""
    if not db_path.exists():
        return 0, 0
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = conn.execute(
                "SELECT entry_type, COUNT(*) FROM vocab_items GROUP BY entry_type"
            ).fetchall()
        finally:
            conn.close()
        counts = {str(k): int(v) for k, v in rows}
        return counts.get("word", 0), counts.get("phrase", 0)
    except Exception:
        return 0, 0


class DatasetScalerJobRunner:
    """Thread-safe single-job runner for allowlisted IELTS dataset generator CLIs."""

    def __init__(
        self,
        *,
        root_dir: Path = ROOT_DIR,
        data_dir: Path = DATA_DIR,
        vocab_db_path: Path = VOCAB_DB_PATH,
        ai_settings_store: AISettingsStore | None = None,
        popen_factory: Callable[..., subprocess.Popen[str]] | None = None,
        log_maxlen: int = LOG_BUFFER_MAX_LINES,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.scripts_dir = (self.root_dir / "scripts").resolve()
        self.data_dir = Path(data_dir).resolve()
        self.vocab_db_path = Path(vocab_db_path).resolve()
        self._ai_settings_store = ai_settings_store
        self._popen_factory = popen_factory or subprocess.Popen

        self._lock = threading.Lock()
        self._logs: collections.deque[str] = collections.deque(maxlen=max(10, log_maxlen))
        self._process: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        # Survives a restart of the API, unlike the fields above: the job itself may still be running.
        self._lock_path = self.data_dir / ".scaler_job.lock"
        self._timer: threading.Timer | None = None

        self._state: str = "idle"  # idle | running | completed | cancelled | failed
        self._job_type: str | None = None
        self._count: int | None = None
        self._provider_override: str = "auto"
        self._effective_provider: str | None = None
        self._command_display: list[str] = []
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._started_monotonic: float | None = None
        self._finished_monotonic: float | None = None
        self._exit_code: int | None = None
        self._cancel_requested: bool = False
        self._last_error: str | None = None

    def _get_ai_store(self) -> AISettingsStore:
        return self._ai_settings_store or get_ai_settings_store()

    def _get_active_ai_summary(self) -> dict[str, Any]:
        try:
            pub = self._get_ai_store().get_public_status()
            active_id = str(pub.get("active_provider") or "ollama")
            providers = pub.get("providers") or []
            active_meta = next((p for p in providers if p.get("id") == active_id), None)
            configured_cloud = [
                str(p.get("id"))
                for p in providers
                if p.get("id") != "ollama" and bool(p.get("key_configured"))
            ]
            return {
                "active_provider": active_id,
                "active_provider_label": str(active_meta.get("label")) if active_meta else active_id,
                "active_model": str(active_meta.get("model")) if active_meta else "",
                "auto_failover_enabled": bool(pub.get("auto_failover_enabled", True)),
                "failover_order": list(pub.get("failover_order") or []),
                "configured_cloud_providers": configured_cloud,
            }
        except Exception:
            return {
                "active_provider": "ollama",
                "active_provider_label": "Local Ollama",
                "active_model": "gemma4:e4b",
                "auto_failover_enabled": True,
                "failover_order": ["gemini", "groq", "openrouter", "ollama"],
                "configured_cloud_providers": [],
            }

    def _inspect_vocab_topics(self) -> tuple[list[str], list[str], int]:
        """Return (completed_topics, pending_topics, checkpoint_words_in_progress)."""
        topics_dir = self.data_dir / "vocab" / "topics"
        checkpoints_dir = self.data_dir / "vocab" / ".checkpoints"
        completed: list[str] = []
        pending: list[str] = []
        checkpoint_words = 0

        for topic in TOPICS_20:
            shard_count = _safe_json_len(topics_dir / f"{topic}.json")
            if shard_count >= VOCAB_TARGET_PER_TOPIC:
                completed.append(topic)
            else:
                pending.append(topic)
                cp_file = checkpoints_dir / f"{topic}.jsonl"
                if cp_file.exists():
                    try:
                        lines = [ln for ln in cp_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
                        checkpoint_words += len(lines)
                    except Exception:
                        pass
        return completed, pending, checkpoint_words

    def get_inventory(self) -> dict[str, Any]:
        """Read live verified counts directly from SQLite and on-disk shard directories."""
        word_count, phrase_count = _query_vocab_db_counts(self.vocab_db_path)
        completed_topics, pending_topics, checkpoint_words = self._inspect_vocab_topics()

        listening_mocks = _count_numbered_shards(self.data_dir / "mocks" / "listening", _MOCK_NUM_RE)
        listening_practice = _count_numbered_shards(self.data_dir / "practice" / "listening", _PRACTICE_NUM_RE)

        reading_mocks = _count_numbered_shards(self.data_dir / "mocks" / "reading", _MOCK_NUM_RE)
        reading_practice = _count_numbered_shards(self.data_dir / "practice" / "reading", _PRACTICE_NUM_RE)

        writing_mocks = _count_numbered_shards(self.data_dir / "mocks" / "writing", _MOCK_NUM_RE)
        writing_practice = _count_numbered_shards(self.data_dir / "practice" / "writing", _PRACTICE_NUM_RE)
        speaking_mocks = _count_numbered_shards(self.data_dir / "mocks" / "speaking", _MOCK_NUM_RE)
        speaking_practice = _count_numbered_shards(self.data_dir / "practice" / "speaking", _PRACTICE_NUM_RE)

        return {
            "vocab": {
                "current": word_count,
                "target": VOCAB_TOTAL_WORDS_TARGET,
                "phrases_current": phrase_count,
                "phrases_target": VOCAB_TOTAL_PHRASES_TARGET,
                "completed_topics": len(completed_topics),
                "total_topics": len(TOPICS_20),
                "pending_topics": pending_topics,
                "checkpoint_words": checkpoint_words,
                "complete": word_count >= VOCAB_TOTAL_WORDS_TARGET and len(pending_topics) == 0,
            },
            "listening": {
                "current": len(listening_mocks),
                "target": MOCK_POOL_TARGET,
                "remaining": max(0, MOCK_POOL_TARGET - len(listening_mocks)),
                "practice_bank_current": len(listening_practice),
                "practice_bank_target": MOCK_POOL_TARGET,
                "complete": len(listening_mocks) >= MOCK_POOL_TARGET,
            },
            "reading": {
                "current": len(reading_mocks),
                "target": MOCK_POOL_TARGET,
                "remaining": max(0, MOCK_POOL_TARGET - len(reading_mocks)),
                "practice_bank_current": len(reading_practice),
                "practice_bank_target": MOCK_POOL_TARGET,
                "complete": len(reading_mocks) >= MOCK_POOL_TARGET,
            },
            "writing": {
                "current": len(writing_mocks),
                "target": MOCK_POOL_TARGET,
                "remaining": max(0, MOCK_POOL_TARGET - len(writing_mocks)),
                "practice_bank_current": len(writing_practice),
                "practice_bank_target": MOCK_POOL_TARGET,
                "complete": len(writing_mocks) >= MOCK_POOL_TARGET,
            },
            "speaking": {
                "current": len(speaking_mocks),
                "target": MOCK_POOL_TARGET,
                "remaining": max(0, MOCK_POOL_TARGET - len(speaking_mocks)),
                "practice_bank_current": len(speaking_practice),
                "practice_bank_target": MOCK_POOL_TARGET,
                "complete": len(speaking_mocks) >= MOCK_POOL_TARGET,
            },
        }

    def _build_command(
        self,
        *,
        job_type: str,
        count: int,
        provider_override: str,
    ) -> tuple[list[str], str]:
        """Build a strictly allowlisted argv list (never shell strings)."""
        if job_type not in ALLOWED_JOB_TYPES:
            raise JobValidationError(
                f"Invalid job_type '{job_type}'. Allowed: {', '.join(ALLOWED_JOB_TYPES)}"
            )
        if not isinstance(count, int) or count < 1 or count > 50:
            raise JobValidationError("count must be an integer between 1 and 50.")
        prov = str(provider_override or "auto").strip().lower()
        if prov not in ALLOWED_PROVIDER_OVERRIDES:
            raise JobValidationError(
                f"Invalid provider_override '{provider_override}'. Allowed: {', '.join(ALLOWED_PROVIDER_OVERRIDES)}"
            )

        script_name = SCRIPT_ALLOWLIST[job_type]
        script_path = (self.scripts_dir / script_name).resolve()
        # Containment check: script must strictly live inside scripts_dir
        if script_path.parent != self.scripts_dir:
            raise JobValidationError("Refusing to execute script outside allowlisted scripts directory.")
        if not script_path.exists():
            raise JobValidationError(f"Allowlisted generator script not found: {script_name}")

        ai_summary = self._get_active_ai_summary()
        effective_provider = ai_summary["active_provider"] if prov == "auto" else prov

        argv: list[str] = [sys.executable, str(script_path)]

        if job_type == "vocab_shards":
            _completed, pending, _cp = self._inspect_vocab_topics()
            if not pending:
                raise JobValidationError("All 20 vocabulary topics (5,000 words) are already complete.")
            if count >= len(pending):
                argv.append("--all-remaining")
            else:
                chosen_topics = [t for t in pending[:count] if t in TOPICS_20]
                argv.extend(["--topics", *chosen_topics])
            if effective_provider == "ollama":
                argv.extend(["--batch-size", "10"])
            if prov != "auto":
                argv.extend(["--provider", prov])
            argv.append("--continue-on-error")
            return argv, effective_provider

        if job_type in ("listening_mocks", "reading_mocks"):
            subdir = "listening" if job_type == "listening_mocks" else "reading"
            existing = set(_count_numbered_shards(self.data_dir / "mocks" / subdir, _MOCK_NUM_RE))
            missing = [n for n in range(1, MOCK_POOL_TARGET + 1) if n not in existing]
            if not missing:
                label = "Listening" if job_type == "listening_mocks" else "Reading"
                raise JobValidationError(f"All {MOCK_POOL_TARGET} {label} full mocks are already complete.")
            batch = missing[:count]
            start_num, end_num = batch[0], batch[-1]
            argv.extend(
                [
                    "--pool",
                    "full_mock",
                    "--start",
                    str(start_num),
                    "--end",
                    str(end_num),
                    "--continue-on-error",
                ]
            )
            if prov != "auto":
                argv.extend(["--provider", prov])
            return argv, effective_provider

        # writing_mocks
        existing_w = set(_count_numbered_shards(self.data_dir / "mocks" / "writing", _MOCK_NUM_RE))
        missing_w = [n for n in range(1, MOCK_POOL_TARGET + 1) if n not in existing_w]
        if not missing_w:
            raise JobValidationError(f"All {MOCK_POOL_TARGET} Writing full mocks are already complete.")
        batch_w = missing_w[:count]
        start_w, end_w = batch_w[0], batch_w[-1]
        argv.extend(
            [
                "--start",
                str(start_w),
                "--end",
                str(end_w),
                "--continue-on-error",
            ]
        )
        if prov != "auto":
            argv.extend(["--provider", prov])
        return argv, effective_provider

    def _append_log_unlocked(self, line: str) -> None:
        clean = line.rstrip("\r\n")
        if clean:
            self._logs.append(clean)

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        try:
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    with self._lock:
                        self._append_log_unlocked(raw_line)
        except Exception as exc:
            with self._lock:
                self._append_log_unlocked(f"[SCALER] Log reader warning: {exc}")
        finally:
            try:
                exit_code = proc.wait(timeout=5.0)
            except Exception:
                exit_code = proc.poll()
            with self._lock:
                if self._process is proc:
                    self._exit_code = exit_code
                    self._finished_at = _utcnow_iso()
                    self._finished_monotonic = time.monotonic()
                    if self._cancel_requested:
                        self._state = "cancelled"
                    elif exit_code == 0:
                        self._state = "completed"
                        self._append_log_unlocked("[SCALER] Build completed cleanly (exit code 0).")
                    else:
                        self._state = "failed"
                        self._last_error = f"Job exited with code {exit_code}"
                        self._append_log_unlocked(f"[SCALER] Build exited with code {exit_code}.")
                    self._process = None
                    self._forget_job_unlocked(proc)

    def _left_over_job_running(self) -> bool:
        try:
            held = json.loads(self._lock_path.read_text(encoding="utf-8"))
            recent = time.time() - float(held["started"]) < MAX_JOB_SECONDS
            return recent and _process_is_alive(int(held["pid"]))
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def _remember_job_unlocked(self, proc: subprocess.Popen[str]) -> None:
        pid = getattr(proc, "pid", None)
        if isinstance(pid, int):
            try:
                self._lock_path.parent.mkdir(parents=True, exist_ok=True)
                self._lock_path.write_text(json.dumps({"pid": pid, "started": time.time()}), encoding="utf-8")
            except OSError:
                pass
        self._timer = threading.Timer(MAX_JOB_SECONDS, self._stop_overdue, args=(proc,))
        self._timer.daemon = True
        self._timer.start()

    def _forget_job_unlocked(self, proc: subprocess.Popen[str]) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        try:
            if json.loads(self._lock_path.read_text(encoding="utf-8"))["pid"] == getattr(proc, "pid", None):
                self._lock_path.unlink()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _stop_overdue(self, proc: subprocess.Popen[str]) -> None:
        with self._lock:
            if self._process is not proc:
                return
            self._append_log_unlocked("[SCALER] The job ran too long and is being stopped.")
        self.stop_job()

    def start_job(
        self,
        *,
        job_type: str,
        count: int = 2,
        provider_override: str = "auto",
    ) -> dict[str, Any]:
        """Start an allowlisted background scaler job if no job is currently running."""
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                raise JobAlreadyRunningError(
                    f"A dataset scaler job ('{self._job_type}') is already running. Pause or stop it before starting another."
                )
            if self._left_over_job_running():
                raise JobAlreadyRunningError(
                    "A dataset scaler job started earlier is still running. Wait for it to finish, "
                    "or restart the computer."
                )

            argv, effective_provider = self._build_command(
                job_type=job_type,
                count=count,
                provider_override=provider_override,
            )

            env = dict(os.environ)
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"

            self._logs.clear()
            self._cancel_requested = False
            self._last_error = None
            self._exit_code = None
            self._job_type = job_type
            self._count = count
            self._provider_override = str(provider_override or "auto").strip().lower()
            self._effective_provider = effective_provider
            self._command_display = [Path(argv[0]).name, Path(argv[1]).name, *argv[2:]]
            self._started_at = _utcnow_iso()
            self._finished_at = None
            self._started_monotonic = time.monotonic()
            self._finished_monotonic = None
            self._state = "running"

            self._append_log_unlocked(
                f"[SCALER] Starting {job_type} (count={count}, provider={self._provider_override} -> {effective_provider})"
            )
            self._append_log_unlocked(f"[SCALER] Command: {' '.join(self._command_display)}")

            try:
                proc = self._popen_factory(
                    argv,
                    cwd=str(self.root_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    shell=False,
                    env=env,
                )
            except Exception as exc:
                self._state = "failed"
                self._finished_at = _utcnow_iso()
                self._finished_monotonic = time.monotonic()
                self._last_error = str(exc)
                self._append_log_unlocked(f"[SCALER] Failed to start process: {exc}")
                raise JobValidationError(f"Failed to launch scaler process: {exc}") from exc

            self._process = proc
            self._remember_job_unlocked(proc)
            reader = threading.Thread(
                target=self._reader_loop,
                args=(proc,),
                name=f"scaler-{job_type}",
                daemon=True,
            )
            self._reader_thread = reader
            reader.start()

        return self.get_status()

    def stop_job(self, timeout_sec: float = 5.0) -> dict[str, Any]:
        """Gracefully terminate the running scaler job while preserving checkpoints."""
        proc: subprocess.Popen[str] | None
        reader: threading.Thread | None
        with self._lock:
            proc = self._process
            reader = self._reader_thread
            if proc is None or proc.poll() is not None:
                snapshot = self._snapshot_state_unlocked()
                snapshot["inventory"] = self.get_inventory()
                snapshot["ai"] = self._get_active_ai_summary()
                return snapshot
            self._cancel_requested = True
            self._append_log_unlocked("[SCALER] Pause/Stop requested — terminating child job cleanly...")

        try:
            proc.terminate()
            try:
                proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
        except OSError:
            pass

        if reader is not None and reader.is_alive():
            reader.join(timeout=2.0)

        with self._lock:
            if self._process is proc:
                self._exit_code = proc.poll()
                self._process = None
                self._forget_job_unlocked(proc)
            self._state = "cancelled"
            if self._finished_at is None:
                self._finished_at = _utcnow_iso()
            if self._finished_monotonic is None:
                self._finished_monotonic = time.monotonic()
            self._append_log_unlocked(
                "[SCALER] Stopped safely. All completed shards and atomic checkpoints are preserved for resume."
            )
            snapshot = self._snapshot_state_unlocked()
        snapshot["inventory"] = self.get_inventory()
        snapshot["ai"] = self._get_active_ai_summary()
        return snapshot

    def shutdown(self) -> None:
        """FastAPI lifespan teardown hook to avoid orphaned child processes."""
        with self._lock:
            has_running = self._process is not None and self._process.poll() is None
        if has_running:
            self.stop_job(timeout_sec=3.0)

    def _snapshot_state_unlocked(self) -> dict[str, Any]:
        elapsed_sec = 0.0
        if self._started_monotonic is not None:
            end_t = (
                self._finished_monotonic
                if self._finished_monotonic is not None and self._state != "running"
                else time.monotonic()
            )
            elapsed_sec = round(max(0.0, end_t - self._started_monotonic), 1)

        return {
            "state": self._state,
            "job_type": self._job_type,
            "count": self._count,
            "provider_override": self._provider_override,
            "effective_provider": self._effective_provider,
            "command": list(self._command_display),
            "started_at": self._started_at,
            "finished_at": self._finished_at,
            "elapsed_sec": elapsed_sec,
            "exit_code": self._exit_code,
            "last_error": self._last_error,
            "logs": list(self._logs),
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            snapshot = self._snapshot_state_unlocked()
        snapshot["inventory"] = self.get_inventory()
        snapshot["ai"] = self._get_active_ai_summary()
        return snapshot


_job_runner_singleton: DatasetScalerJobRunner | None = None


def get_job_runner() -> DatasetScalerJobRunner:
    global _job_runner_singleton
    if _job_runner_singleton is None:
        _job_runner_singleton = DatasetScalerJobRunner()
    return _job_runner_singleton
