"""Zero-cost Neural British/Australian/Canadian IELTS Audio Engine (edge-tts + per-turn MP3 cache).

Zero API keys and zero `ffmpeg` required: synthesizes per-turn MP3 clips keyed by
`sha256(voice + text)` in `data/audio_cache/`, allowing seamless sequential playback
with live active-speaker badges, progress tracking, and Practice Mode click-to-seek.
Gracefully falls back to `web_speech_fallback` if `edge-tts` is absent or offline.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import re
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from app.config import AUDIO_CACHE_DIR

IELTS_NEURAL_VOICES: tuple[str, ...] = (
    "en-GB-SoniaNeural",
    "en-GB-RyanNeural",
    "en-AU-NatashaNeural",
    "en-CA-LiamNeural",
    "en-GB-LibbyNeural",
    "en-AU-WilliamNeural",
)

CACHE_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
INSTALL_HINT = r".\apps\api\.venv\Scripts\python.exe -m pip install edge-tts"

SynthesizerFn = Callable[[str, str, Path], Awaitable[None]]


def is_edge_tts_installed() -> bool:
    """Return True if the optional `edge_tts` package is importable in this Python environment."""
    return importlib.util.find_spec("edge_tts") is not None


def compute_audio_cache_key(voice: str, text: str) -> str:
    """Deterministic SHA-256 cache key for a (voice, text) synthesis pair."""
    payload = f"{voice.strip()}\n{(text or '').strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def assign_speaker_voices(script_turns: list[dict[str, Any]]) -> dict[str, str]:
    """Deterministically map each unique speaker in a Listening Part to an authentic IELTS neural voice."""
    mapping: dict[str, str] = {}
    for turn in script_turns:
        raw_speaker = str(turn.get("speaker") or "Speaker").strip()
        norm_key = raw_speaker.lower()
        if norm_key not in mapping:
            mapping[norm_key] = IELTS_NEURAL_VOICES[len(mapping) % len(IELTS_NEURAL_VOICES)]
    return mapping


async def _default_edge_tts_synthesize(text: str, voice: str, output_path: Path) -> None:
    """Synthesize one turn to an MP3 file using edge-tts (zero ffmpeg required)."""
    import edge_tts  # type: ignore[import-not-found]

    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(str(output_path))


class NeuralAudioService:
    """Manages per-turn neural MP3 synthesis, content-addressed caching, and safe fallback."""

    def __init__(
        self,
        *,
        cache_dir: Path = AUDIO_CACHE_DIR,
        synthesizer: SynthesizerFn | None = None,
        availability_check: Callable[[], bool] | None = None,
        max_concurrency: int = 4,
        timeout_seconds: float = 30.0,
        max_cache_bytes: int = 300 * 1024 * 1024,
    ):
        self.cache_dir = cache_dir
        self._synthesizer = synthesizer
        self._availability_check = availability_check or is_edge_tts_installed
        self._max_concurrency = max(1, int(max_concurrency))
        self._timeout_seconds = timeout_seconds
        self._max_cache_bytes = max_cache_bytes

    def is_neural_available(self) -> bool:
        if self._synthesizer is not None:
            return True
        return bool(self._availability_check())

    def count_cached_files(self) -> int:
        if not self.cache_dir.exists():
            return 0
        count = 0
        for p in self.cache_dir.glob("*.mp3"):
            if CACHE_KEY_RE.fullmatch(p.stem) and p.is_file() and p.stat().st_size > 0:
                count += 1
        return count

    def get_status(self) -> dict[str, Any]:
        available = self.is_neural_available()
        return {
            "neural_available": available,
            "engine": "edge_tts" if available else "web_speech_fallback",
            "voices": list(IELTS_NEURAL_VOICES),
            "cached_files": self.count_cached_files(),
            "install_hint": None if available else INSTALL_HINT,
        }

    def resolve_cached_mp3(self, cache_key: str) -> Path:
        """Strictly validate SHA-256 cache key and resolve the cached MP3 path (zero path traversal)."""
        clean_key = (cache_key or "").strip()
        if not CACHE_KEY_RE.fullmatch(clean_key):
            raise ValueError("Invalid audio cache key format. Expected a 64-character lowercase hex SHA-256 digest.")

        base_dir = self.cache_dir.resolve()
        target = (base_dir / f"{clean_key}.mp3").resolve()
        if target.parent != base_dir:
            raise ValueError("Invalid audio cache path.")
        if not target.is_file() or target.stat().st_size == 0:
            raise FileNotFoundError(f"Cached audio clip '{clean_key}.mp3' not found.")
        return target

    def _remove_oldest_clips(self, *, keep: set[str]) -> None:
        """Delete the oldest clips once the cache is over its size limit (they can be made again)."""
        try:
            clips = [(p.stat(), p) for p in self.cache_dir.glob("*.mp3") if CACHE_KEY_RE.fullmatch(p.stem)]
            total = sum(stat.st_size for stat, _ in clips)
            for stat, path in sorted(clips, key=lambda clip: clip[0].st_mtime):
                if total <= self._max_cache_bytes:
                    break
                if path.stem not in keep:
                    path.unlink()
                    total -= stat.st_size
        except OSError:
            pass  # a clip in use right now; it goes next time

    async def _ensure_turn_mp3(
        self,
        *,
        voice: str,
        text: str,
        cache_key: str,
        semaphore: asyncio.Semaphore,
    ) -> bool:
        """Return True if served from cache, False if freshly synthesized."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        final_path = self.cache_dir / f"{cache_key}.mp3"
        if final_path.is_file() and final_path.stat().st_size > 0:
            return True

        synth = self._synthesizer or _default_edge_tts_synthesize
        tmp_path = self.cache_dir / f".{cache_key}.{uuid.uuid4().hex[:8]}.mp3.tmp"
        async with semaphore:
            # Re-check inside semaphore in case a concurrent request just populated it
            if final_path.is_file() and final_path.stat().st_size > 0:
                return True
            try:
                await asyncio.wait_for(synth(text, voice, tmp_path), self._timeout_seconds)
                if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                    raise RuntimeError("Neural TTS produced an empty audio file.")
                tmp_path.replace(final_path)
                return False
            except Exception:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                raise

    async def build_part_audio_manifest(
        self,
        *,
        part_number: int,
        script_turns: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Generate (or serve cached) per-turn MP3 manifest for a Listening Part, or fall back cleanly."""
        if not script_turns:
            return {
                "engine": "web_speech_fallback",
                "reason": "Listening part contains no script turns.",
                "part_number": part_number,
                "turns": [],
            }

        if not self.is_neural_available():
            return {
                "engine": "web_speech_fallback",
                "reason": f"edge-tts is not installed in apps/api/.venv. Install via: {INSTALL_HINT}",
                "part_number": part_number,
                "turns": [],
            }

        voice_by_speaker = assign_speaker_voices(script_turns)
        turn_specs: list[dict[str, Any]] = []
        for idx, turn in enumerate(script_turns):
            speaker = str(turn.get("speaker") or "Speaker").strip()
            text = str(turn.get("text") or "").strip()
            if not text:
                continue
            voice = voice_by_speaker[speaker.lower()]
            key = compute_audio_cache_key(voice, text)
            turn_specs.append(
                {
                    "turn_index": idx,
                    "speaker": speaker,
                    "voice": voice,
                    "text": text,
                    "cache_key": key,
                    "audio_url": f"/api/audio/cache/{key}.mp3",
                }
            )

        if not turn_specs:
            return {
                "engine": "web_speech_fallback",
                "reason": "Listening part contains no non-empty spoken turns.",
                "part_number": part_number,
                "turns": [],
            }

        semaphore = asyncio.Semaphore(self._max_concurrency)
        try:
            cache_flags = await asyncio.gather(
                *(
                    self._ensure_turn_mp3(
                        voice=spec["voice"],
                        text=spec["text"],
                        cache_key=spec["cache_key"],
                        semaphore=semaphore,
                    )
                    for spec in turn_specs
                )
            )
        except Exception as exc:
            return {
                "engine": "web_speech_fallback",
                "reason": f"Neural audio synthesis unavailable ({type(exc).__name__}); using offline Browser Web Speech API.",
                "part_number": part_number,
                "turns": [],
            }

        self._remove_oldest_clips(keep={spec["cache_key"] for spec in turn_specs})
        cached_hits = sum(1 for hit in cache_flags if hit)
        synthesized_now = len(cache_flags) - cached_hits
        return {
            "engine": "edge_tts",
            "reason": None,
            "part_number": part_number,
            "cached_hits": cached_hits,
            "synthesized_now": synthesized_now,
            "turns": [
                {
                    "turn_index": spec["turn_index"],
                    "speaker": spec["speaker"],
                    "voice": spec["voice"],
                    "audio_url": spec["audio_url"],
                }
                for spec in turn_specs
            ],
        }


_default_audio_service = NeuralAudioService()


def get_audio_service() -> NeuralAudioService:
    return _default_audio_service
