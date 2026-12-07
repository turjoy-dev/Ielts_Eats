# IELTS Eats — Project Constitution

## 1. Mission
Build a 100% free, open-source, offline-first IELTS preparation desktop web application (`IELTS Eats`) that delivers real computer-delivered (CBT) mock tests, rubric-calibrated AI Writing evaluation, hands-free AI Speaking practice with objective acoustic analytics, and deterministic Reading & Listening scoring — all running locally on consumer hardware (6 GB VRAM laptop).

## 2. Core Engineering Principles (Clean / Hexagonal Architecture)
1. **Strict Layer Boundaries:**
   - `domain/`: Pure Python entities, value objects, official IELTS band conversion tables, rounding rules, and acoustic fluency calculations. Zero framework or DB imports.
   - `application/`: Use-case services and abstract ports (`LLMGraderPort`, `SpeechToTextPort`, `TextToSpeechPort`, repository interfaces).
   - `infrastructure/`: Concrete adapters (`OllamaGraderAdapter`, `FasterWhisperAdapter`, `LocalTTSAdapter`, SQLAlchemy repositories).
   - `presentation/`: FastAPI HTTP routers & Pydantic v2 request/response schemas.
2. **Honesty & Anti-Hallucination:**
   - Never fake pronunciation scores from text-only transcripts; always label estimated pronunciation transparently and pair with real acoustic metrics (WPM, pauses, fillers, repetition).
   - Official IELTS overall band rounding (nearest 0.5) and 40-question Reading/Listening conversion are ALWAYS computed deterministically in Python, never delegated to an LLM.
   - All mock test content (passages, listening scripts, writing prompts, speaking cue cards) must be 100% original and legally clean (never pirated Cambridge copyrighted texts).
3. **Test-Driven Discipline:**
   - Core domain logic (band rounding, Reading/Listening grading, acoustic analyzer, rubric schema validation) and API endpoints MUST have automated `pytest` coverage before claiming completion.
4. **Zero-Friction Desktop UX:**
   - One-click launch (`Start-IELTS-Prep.bat`), zero login walls, WCAG AA contrast (4.5:1+), keyboard-accessible exam navigation, and live local AI health diagnostics.
5. **Hardware Respect (6 GB VRAM Budget):**
   - Run STT (`faster-whisper` INT8) and TTS on CPU so local Ollama models have dedicated GPU VRAM.
