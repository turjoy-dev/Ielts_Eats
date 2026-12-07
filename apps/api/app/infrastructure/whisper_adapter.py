"""Optional local CPU INT8 faster-whisper adapter (keeps GPU VRAM free for Ollama)."""

from __future__ import annotations

import importlib.util

from app.application.ports import TranscriptionResult
from app.config import settings


class FasterWhisperAdapter:
    def __init__(self, model_size: str | None = None):
        self.model_size = model_size or settings.whisper_model_size
        self._model = None

    def is_available(self) -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def transcribe_file(self, audio_path: str) -> TranscriptionResult:
        if not self.is_available():
            raise RuntimeError(
                "Local faster-whisper is not installed in this Python environment. "
                "Use the built-in browser live speech recognizer or install faster-whisper."
            )
        model = self._load()
        segments, info = model.transcribe(audio_path, word_timestamps=True, beam_size=1)
        words: list[dict] = []
        parts: list[str] = []
        for seg in segments:
            parts.append(seg.text.strip())
            if seg.words:
                for w in seg.words:
                    words.append(
                        {
                            "word": w.word.strip(),
                            "start": round(float(w.start), 3),
                            "end": round(float(w.end), 3),
                            "probability": round(float(w.probability), 3),
                        }
                    )
        return TranscriptionResult(
            transcript=" ".join(p for p in parts if p).strip(),
            duration_seconds=round(float(getattr(info, "duration", 0.0)), 2) or None,
            word_timestamps=words,
        )
