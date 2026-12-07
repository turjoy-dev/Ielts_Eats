# IELTS Eats — Technical Implementation Plan (Option A)

**Spec:** `.specify/specs/001-ielts-eats-platform/spec.md`
**Constitution:** `.specify/memory/constitution.md`

## Clean / Hexagonal Monorepo Layout
```text
d:\Projects\Ielts_Eats\
├── apps/
│   ├── api/                           # FastAPI + SQLAlchemy 2.0 + Local AI
│   │   ├── pyproject.toml
│   │   ├── app/
│   │   │   ├── main.py                # FastAPI entrypoint, CORS, lifespan, seed
│   │   │   ├── config.py              # Pydantic Settings (SQLite/Postgres, Ollama URL)
│   │   │   ├── domain/                # PURE Python (zero framework/DB imports)
│   │   │   │   ├── scoring.py         # Official IELTS rounding & 40-Q band tables
│   │   │   │   ├── acoustics.py       # WPM, pauses, filler words, repetition analyzer
│   │   │   │   └── grading.py         # Deterministic Reading/Listening answer matcher
│   │   │   ├── application/           # Use-case services & ports
│   │   │   │   ├── ports.py           # Abstract LLM, STT, TTS protocols
│   │   │   │   ├── writing_service.py # Writing pre-check + LLM rubric + persistence
│   │   │   │   ├── speaking_service.py# STT + acoustic analysis + LLM grading
│   │   │   │   ├── mock_service.py    # Reading/Listening/Full Mock grading & study plan
│   │   │   │   └── health_service.py  # Ollama, Whisper, TTS live diagnostics
│   │   │   ├── infrastructure/        # Concrete adapters
│   │   │   │   ├── db.py              # SQLAlchemy engine & session factory
│   │   │   │   ├── models.py          # Relational tables (Profile, Writing, Speaking, Reading, Listening)
│   │   │   │   ├── seed_data.py       # Rich original IELTS mock tests & prompts
│   │   │   │   ├── ollama_adapter.py  # Local Ollama HTTP adapter + JSON schema repair
│   │   │   │   ├── whisper_adapter.py # Local faster-whisper CPU INT8 adapter
│   │   │   │   └── tts_adapter.py     # Local offline TTS (pyttsx3/edge/wav) adapter
│   │   │   └── presentation/          # FastAPI routers & Pydantic v2 DTOs
│   │   │       ├── schemas.py
│   │   │       └── routers/
│   │   │           ├── health.py
│   │   │           ├── profile.py
│   │   │           ├── writing.py
│   │   │           ├── speaking.py
│   │   │           ├── reading.py
│   │   │           ├── listening.py
│   │   │           └── dashboard.py
│   │   └── tests/                     # Automated pytest suite (TDD)
│   └── web/                           # Next.js 15 App Router + TypeScript + Tailwind v4
│       ├── package.json
│       ├── src/
│       │   ├── lib/api.ts             # Typed API client
│       │   ├── components/            # AppShell, HealthBar, Timer, BandBadge, Waveform
│       │   └── app/
│       │       ├── page.tsx           # Dashboard + Study Plan + Recent Bands
│       │       ├── speaking/page.tsx  # AI Speaking Studio (Parts 1-3, Mic, Waveform, Turn Analysis)
│       │       ├── writing/page.tsx   # AI Writing Lab (Task 1 & 2, Inline Highlights, Band 8+ Rewrite)
│       │       ├── reading/page.tsx   # Split-Screen CBT Reading Mock Tests + Highlighter
│       │       ├── listening/page.tsx # CBT Listening Mock Tests + Audio Player + Transcript
│       │       └── settings/page.tsx  # Profile, Target Band, Ollama Model Picker, Diagnostics
├── Start-IELTS-Prep.bat               # 1-click Windows desktop app launcher
└── README.md                          # Complete setup & architecture documentation
```

## Verification Gates
1. `pytest` passes 100% on domain logic (band rounding, acoustic analyzer, answer matching), service pipelines (mocked AI), and FastAPI integration tests.
2. `npm run build` succeeds with zero TypeScript or Next.js build errors.
3. Live local smoke test: FastAPI `/api/health`, `/api/dashboard`, `/api/writing/prompts`, `/api/speaking/topics`, `/api/reading/tests`, `/api/listening/tests` return valid 200 JSON responses.
