<div align="center">

# 🎓 IELTS Eats — 100% Free Local-First AI IELTS Preparation Studio

**A production-hardened, zero-cost IELTS Academic & General preparation platform with 2026 CD-IELTS 4-module mock exams, multi-provider AI auto-failover, neural UK/AU listening audio, a 3D 1–3–7 Bangla + English vocabulary mastery course, closed-loop phased coaching, and a smart mistake retry engine.**

[![Next.js 15](https://img.shields.io/badge/Next.js-15.5.31-000000?style=flat-square&logo=next.js)](https://nextjs.org/)
[![React 19](https://img.shields.io/badge/React-19-149ECA?style=flat-square&logo=react)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Python%203.11+-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com/)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?style=flat-square&logo=sqlite)](https://www.sqlite.org/)
[![Tailwind CSS v4](https://img.shields.io/badge/Tailwind%20CSS-v4-38BDF8?style=flat-square&logo=tailwindcss)](https://tailwindcss.com/)
[![Tests](https://github.com/turjoy-dev/Ielts_Eats/actions/workflows/ci.yml/badge.svg)](#verification--testing)
[![License: MIT](https://img.shields.io/badge/Cost-%240%20Local--First-4F46E5?style=flat-square)](#quick-start)

<br />

<img src="docs/screenshots/dashboard.png" alt="IELTS Eats dashboard" width="100%" />

</div>

---

## ✨ Core Features

### 1. 📊 Live SQLite Analytics Dashboard (`/`)
- **Zero Fake Metrics**: Every KPI (0.5-rounded Overall Band, Active Study Streak, Daily Goal ring, 4-Module Breakdown, Band Trajectory SVG chart, and Weak-Area Spotlight) is computed strictly from persisted SQLite attempts.
- **Live Phased Coaching Strip**: Displays current diagnostic status, active 2-week phase completion percentage, or 2-week checkpoint alerts.

### 2. 🧭 Closed-Loop Phased Coaching & Adaptive Planner (`/planner`)
- **Diagnostic → Phase-01 → 2-Week Checkpoint → Auto-Recalibration**:
  - Tracks honest 4-module Diagnostic completion (never fabricates baseline scores).
  - Weights weekly module quotas **2× heavier** toward the candidate's two weakest modules (`4/wk` focus modules, `2/wk` maintenance modules, `5/wk` vocabulary).
  - **Self-Practice Auto-Credit**: Every graded Reading, Listening, Writing, Speaking, or Vocabulary session inside the 14-day window automatically credits phase quotas.
  - **Automatic Checkpoint Gate**: Unlocks early at **≥ 80% quota completion** or at **Day 14**, calculates exact `+0.5 / +1.0` per-module deltas vs. Diagnostic Baseline, and auto-recalibrates the next phase (`Phase-02`, `Phase-03`, ...) around the *new* weakest modules.

### 3. 📖 2026 CD-IELTS Academic Reading CBT (`/reading`)
- **Authentic Split-Screen Interface**: 3 Academic Passages (40 questions, 60-minute timer, or 20-minute single-passage drill) with interactive phrase highlighter, paragraph tinting, passage notes drawer, question flagging, and 1–40 Question Navigator.
- **Official IELTS Deterministic Grading**: Supports TFNG/YNNG aliases (`T`/`F`/`NG`), UK/US spelling equivalents (`colour`/`color`, `organisation`/`organization`), decimal & clock-time precision, and official 40-question Academic Reading raw-to-band conversion.

### 4. 🎧 Listening CBT + Zero-Cost Neural British/Australian Audio (`/listening`)
- **Per-Turn Neural MP3 Synthesis (`edge-tts`)**: Studio-clarity British (`en-GB-SoniaNeural`, `en-GB-RyanNeural`, `en-GB-LibbyNeural`), Australian (`en-AU-NatashaNeural`, `en-AU-WilliamNeural`), and Canadian (`en-CA-LiamNeural`) voices cached in `data/audio_cache/` by `sha256(voice + text)` — **zero API keys, zero `ffmpeg` required**.
- **Seamless Offline Fallback**: Automatically falls back to multi-accent Browser Web Speech API when offline or if `edge-tts` is not installed.
- **2026 CD-IELTS Rules**: Full 4-Part exam (30-min audio + official 2-min final review window, single-play lock in Exam Mode) or Part Drill Mode with interactive transcript & evidence highlighting.

### 5. ✍️ AI Writing Studio (`/writing`)
- **Paired Academic Mock Mode (Task 1 + Task 2, 60m)** & **Single Task Practice** with native SVG Task 1 charts/tables/maps (`Task1VisualRenderer.tsx`), spellcheck-off CBT editor, live word counter, and auto-saved local drafts.
- **Official 1/3 + 2/3 Weighted Band Scoring** (`Task Achievement`, `Coherence & Cohesion`, `Lexical Resource`, `Grammatical Range`) + verbatim inline `AnnotatedFeedbackView` with clickable sentence highlights, Band 9 model rewrites, and print/PDF export.

### 6. 🎙️ AI Speaking Studio (`/speaking`)
- **50 Authentic Speaking Mocks (580 Unique Questions)** covering Part 1 Interview, Part 2 Cue Card (60s prep countdown → automatic 120s speaking timer + rounding-off questions), and Part 3 Abstract Discussion.
- **Acoustic Fluency Telemetry**: Real-time browser SpeechRecognition + optional offline `faster-whisper` audio upload transcription (`<= 15 MB`) with deterministic WPM, pause, filler-word, and repetition metrics (`acoustics.py`).

### 7. 🧠 3D 1–3–7 Active Recall Vocabulary & Paragraph Course (`/vocab-course`, `/vocabulary`)
- **500 Verified Band 8–9 Academic Words & Phrases** (`data/vocab.db`) with English definitions, crisp **Bangla (বাংলা)** meanings, IPA pronunciation, Band 6→9 upgrades, and academic collocations — expandable to 5,000 words via the resumable CLI generator (`scripts/generate_vocab_shards.py`).
- **4-Stage 1–3–7 Scientific Mastery Cycle**:
  1. **Day D Learn**: GPU-accelerated 3D flip flashcards with Web Speech audio.
  2. **24h Optionless Cloze**: Strictly optionless IELTS paragraphs with zero answer leaks in API responses.
  3. **Day 3 Re-Learn & AI Paragraph Audit**: Prioritizes missed Cloze words and evaluates freehand academic paragraphs with Bangla coaching tips.
  4. **Day 7 Final Mastery Exam** + **SM-2 Spaced Repetition Deck** (`/vocabulary`).

### 8. 🎯 Smart Mistake Bank & Weak-Pattern Retry Engine (`/mistakes`)
- **100% Real Aggregated Errors**: Pulls every wrong Reading/Listening question, every Writing/Speaking examiner line annotation (`grammar`, `lexical`, `coherence`, `task`), and every missed 1–3–7 Cloze word / SM-2 lapsed card directly from SQLite.
- **Blind Inline Retry Mode**: Hides the answer key and grades retries server-side using `grading.py` normalization — auto-resolving mastered items in a dedicated `resolved_mistakes` table without ever mutating historical attempt records.

### 9. 🏭 Full 50-Mock Exam Hub (`/mock-exam`), Content Factory (`/factory`) & Auto-Failover AI (`/settings`)
- **Zero-Cost Auto-Failover Chain**: Configure free-tier **Google Gemini**, **Groq**, **OpenRouter**, and offline **Local Ollama** in priority order; HTTP `429` rate limits automatically roll over to the next provider with transparent `failover_events[]` badges and deterministic offline fallback.
- **Open-License Content Factory**: Build validated IELTS items grounded in Wikipedia (CC BY-SA), arXiv Open Access, World Bank Open Data, or local `.json` / `.txt` / `.md` / `.pdf` study files (`<= 5 MB`).

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend — Next.js 15 App Router (React 19 · TypeScript · Tailwind v4)"]
        UI["12 Interactive Studios & WCAG 2.1 AA AppShell\n/ · /planner · /mistakes · /mock-exam · /vocab-course\n/vocabulary · /reading · /listening · /writing · /speaking · /factory · /settings"]
        APIClient["Typed API Client (src/lib/api.ts)\n67 OpenAPI-Aligned Calls · AbortController · Error Unwrapper"]
        UI --> APIClient
    end

    subgraph Edge["Presentation & AppSec Boundary — FastAPI"]
        Routers["REST Routers (api.py · vocab.py · vocab_course.py)\nPydantic v2 Bounds · SSRF & Path Guards · 413 Upload Caps\nLeast-Privilege CORS · Global INTERNAL_ERROR Shield"]
    end

    subgraph App["Hexagonal Application Services & Pure Domain Layer"]
        Services["Use-Case Services\nWritingService · SpeakingService · MockTestService\nPlannerService · MistakeBankService · AnalyticsService\nVocabCourseService · ContentFactoryService · NeuralAudioService"]
        Domain["Pure Python Domain Core (Zero External I/O)\nOfficial 0.5 Band Rounding · 40-Q Conversion Tables\nUK/US & Decimal Grading · SM-2 Algorithm · Acoustics & Verbatim Markup"]
        Services --> Domain
    end

    subgraph Infra["Infrastructure Adapters & Resilience"]
        Failover["DynamicLLMGrader + FailoverLLMAdapter\nAuto-Rollover on HTTP 429 / 503 · Secret Scrubbing"]
        Providers["Gemini · Groq · OpenRouter · Local Ollama\n+ Deterministic Offline Fallback"]
        Audio["NeuralAudioService (edge-tts)\nSHA-256 Per-Turn MP3 Cache + Web Speech Fallback"]
        OpenSrc["Open-License Fetchers (SSRF-Guarded HTTPS)\nWikipedia · arXiv · World Bank · Local File Parser"]
        Failover --> Providers
    end

    subgraph Storage["Local Persistence — SQLite WAL Mode"]
        DB1[("data/ielts_prep.db\nAttempts, Reports, Phases,\nCheckpoints, Resolved Mistakes")]
        DB2[("data/question_bank.db\nUnified Question Bank\n& 50-Mock Bundles")]
        DB3[("data/vocab.db\nBand 8–9 Lexicon, SM-2,\n1–3–7 Cloze & Paragraphs")]
        FS[("Local Filesystem\ndata/audio_cache/ · data/ai_settings.json (gitignored)")]
    end

    APIClient -- "HTTP/JSON (127.0.0.1:8000)" --> Routers
    Routers --> Services
    Services --> Failover
    Services --> Audio
    Services --> OpenSrc
    Services --> DB1
    Services --> DB2
    Services --> DB3
    Audio --> FS
    Failover --> FS
```

---

## 🗄️ Database Schema

IELTS Eats uses three isolated, WAL-enabled SQLite databases with composite hot-path indexes and `PRAGMA foreign_keys = ON`.

```mermaid
erDiagram
    %% ===== data/ielts_prep.db (Core Exam, Analytics & Coaching DB) =====
    USER_PROFILES {
        int id PK
        string name
        string exam_type
        float target_band
        string exam_date
        string ollama_model
    }

    STUDY_PROFILE {
        int id PK
        float target_band
        string exam_date
        int daily_minutes
        int daily_goal_sessions
    }

    READING_TESTS ||--o{ READING_ATTEMPTS : "has attempts"
    READING_TESTS {
        int id PK
        string slug UK
        string title
        string exam_track
        int duration_minutes
        json passages_json
    }
    READING_ATTEMPTS {
        int id PK
        int test_id FK
        json answers_json
        json results_json
        int correct_count
        int total_questions
        float band_score
        datetime created_at
    }

    LISTENING_TESTS ||--o{ LISTENING_ATTEMPTS : "has attempts"
    LISTENING_TESTS {
        int id PK
        string slug UK
        string title
        int duration_minutes
        json sections_json
    }
    LISTENING_ATTEMPTS {
        int id PK
        int test_id FK
        json answers_json
        json results_json
        int correct_count
        int total_questions
        float band_score
        datetime created_at
    }

    WRITING_PROMPTS ||--o{ WRITING_SUBMISSIONS : "graded essays"
    WRITING_PROMPTS {
        int id PK
        string slug UK
        string task_type
        string exam_track
        string title
        text prompt_text
        json chart_data_json
    }
    WRITING_SUBMISSIONS {
        int id PK
        int prompt_id FK
        text essay_text
        int word_count
        float overall_band
        json annotations_json
        text band8_rewrite
        datetime created_at
    }

    SPEAKING_TOPICS ||--o{ SPEAKING_SESSIONS : "practice sessions"
    SPEAKING_SESSIONS ||--o{ SPEAKING_TURNS : "contains turns"
    SPEAKING_TOPICS {
        int id PK
        string slug UK
        string title
        json part1_questions_json
        json part2_cue_card_json
        json part3_questions_json
    }
    SPEAKING_SESSIONS {
        int id PK
        int topic_id FK
        string status
        float overall_band
        datetime created_at
    }
    SPEAKING_TURNS {
        int id PK
        int session_id FK
        int part
        text question_text
        text transcript
        json metrics_json
        float overall_band
        datetime created_at
    }

    STUDY_PHASES ||--o{ CHECKPOINT_MOCKS : "triggers checkpoint"
    STUDY_PHASES {
        int id PK
        int phase_number
        string phase_code
        string start_date
        string end_date
        json focus_modules_json
        json weekly_quotas_json
        string status
    }
    CHECKPOINT_MOCKS {
        int id PK
        int phase_id FK
        string checkpoint_type
        float listening_band
        float reading_band
        float writing_band
        float speaking_band
        float overall_band
        json delta_vs_baseline_json
    }

    FULL_MOCK_EXAMS {
        int id PK
        string title
        string exam_track
        float overall_band
        datetime created_at
    }

    PLANNER_TASKS {
        int id PK
        int week_number
        string scheduled_date
        string module
        string title
        bool completed
    }

    RESOLVED_MISTAKES {
        string mistake_key PK
        string module
        datetime resolved_at
        int retry_attempts
    }

    %% ===== data/vocab.db (Band 8-9 Lexicon & 1-3-7 Engine) =====
    VOCAB_ITEMS ||--o{ USER_VOCAB_PROGRESS : "SM-2 state"
    VOCAB_ITEMS ||--o{ VOCAB_COURSE_DAY_WORDS : "assigned to days"
    VOCAB_COURSE_PLANS ||--o{ VOCAB_COURSE_DAY_WORDS : "daily syllabus"
    VOCAB_COURSE_PLANS ||--o{ VOCAB_CLOZE_SETS : "24h optionless cloze"
    VOCAB_COURSE_PLANS ||--o{ VOCAB_PARAGRAPH_SUBMISSIONS : "Day 3/7 audits"

    VOCAB_ITEMS {
        int id PK
        string entry_type
        string term UK
        string band_level
        string topic
        text en_meaning
        text bn_meaning
        text cloze_sentence
    }
    USER_VOCAB_PROGRESS {
        string user_id PK
        int vocab_id PK,FK
        string status
        float ease_factor
        int interval_days
        int lapses
        string next_review_at
    }
    VOCAB_COURSE_PLANS {
        int id PK
        float target_ielts_band
        int duration_days
        int target_total_words
        string start_date
        string status
    }
    VOCAB_COURSE_DAY_WORDS {
        int id PK
        int plan_id FK
        int day_number
        int vocab_id FK
        string learned_at
        int cloze_missed_count
    }
    VOCAB_CLOZE_SETS {
        int id PK
        int plan_id FK
        int day_number
        json paragraphs_json
        json blanks_json
        float score_0_100
        string status
    }
    VOCAB_PARAGRAPH_SUBMISSIONS {
        int id PK
        int plan_id FK
        int day_number
        string review_cycle
        float estimated_band
        json evaluation_json
    }

    %% ===== data/question_bank.db (Unified 50-Mock Bundle Hub) =====
    MOCK_EXAM_BUNDLES {
        int id PK
        int bundle_number UK
        string title
        int listening_test_id
        int reading_test_id
        int writing_prompt_id
        int speaking_set_id
        float overall_band
    }
```

---

## 📸 Application Screenshots

### Dashboard (`/`)
<img src="docs/screenshots/dashboard.png" alt="Dashboard with a starting point for each skill, daily goal, streak and words learned" width="100%" />

### Full mock exam (`/mock-exam`)
<img src="docs/screenshots/mock-exam.png" alt="List of full mock exams with listening, reading, writing and speaking stages" width="100%" />

### Listening (`/listening`)
<img src="docs/screenshots/listening.png" alt="Listening test with audio player, timer and answer boxes" width="100%" />

### Reading (`/reading`)
<img src="docs/screenshots/reading.png" alt="Reading passage beside its questions, with timer and highlighter" width="100%" />

### Writing (`/writing`)
<img src="docs/screenshots/writing.png" alt="Writing mock picker with a task 1 prompt and the answer editor" width="100%" />

### Speaking (`/speaking`)
<img src="docs/screenshots/speaking.png" alt="Speaking mock picker with an examiner question and recorder" width="100%" />

### 1-3-7 vocabulary course (`/vocab-course`)
<img src="docs/screenshots/vocab-course.png" alt="Vocabulary course showing daily tasks and the 1-3-7 review steps" width="100%" />

### Word bank (`/vocabulary`)
<img src="docs/screenshots/vocabulary.png" alt="Word bank flashcard with English and Bangla meanings" width="100%" />

### Study plan (`/planner`)
<img src="docs/screenshots/planner.png" alt="Study plan with diagnostic tests, two-week phases and goals" width="100%" />

### Mistakes (`/mistakes`)
<img src="docs/screenshots/mistakes.png" alt="Mistakes page grouped by skill, with open and resolved counts" width="100%" />

### Question bank (`/factory`)
<img src="docs/screenshots/factory.png" alt="Question bank page for building new tests from open sources" width="100%" />

---

## 🔒 Security & Production Hardening

- **OWASP API Defense**: Masked API keys on `GET /api/settings/ai`, regex + literal secret scrubbing on upstream errors, SSRF & cloud-metadata IP blocking (`169.254.169.254`, `fe80::`, `0.0.0.0`), Gemini model path-injection guard, `verify=True` TLS verification, and least-privilege CORS.
- **Upload & Payload Safety**: 15 MB audio cap & 5 MB file import cap (`HTTP 413`), strict extension + MIME allowlists, canonical `Path.resolve()` containment checks, bounded JSON inputs, and zero string-interpolated SQL.
- **Zero-Crash & Zero-Leak Architecture**: Global `INTERNAL_ERROR` exception shield with correlation `error_id` (no stack-trace leakage), atomic settings/cache writes, zero answer leaks in Reading/Listening/Cloze endpoints, and WCAG 2.1 AA accessibility (`:focus-visible`, Skip-to-Content, `>= 40px` touch targets, `prefers-reduced-motion`).

---

## 🚀 Quick Start

### Option 1 — 1-Click Windows Launcher (Recommended)
```powershell
.\start_ielts_eats.ps1 -OpenBrowser
```
*(Or double-click `Start-IELTS-Prep.bat` to launch in standalone desktop app mode. It builds the app by itself on the first start and after an update, which takes about a minute.)*

### Option 2 — Manual Local Setup

#### 1. Backend (`FastAPI` on `http://127.0.0.1:8000`)
```powershell
cd apps\api
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" -c constraints.txt
# Optional: free British/Australian/Canadian neural Listening voices (zero API key)
.\.venv\Scripts\python.exe -m pip install edge-tts
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 2. Frontend (`Next.js 15` on `http://127.0.0.1:3000`)
```powershell
cd apps\web
npm install
npm run dev
```

#### 3. Configure AI Provider (100% Free)
Open **`http://127.0.0.1:3000/settings`** to choose your provider & auto-failover order:
- **Local Ollama** (`http://127.0.0.1:11434`, e.g. `gemma4:e4b`) — 100% offline default
- **Google Gemini Free Tier** (`aistudio.google.com`)
- **Groq Free Tier** (`console.groq.com`)
- **OpenRouter Free Models** (`openrouter.ai`)

Keys are saved locally to gitignored `data/ai_settings.json` (or configured via `.env` copied from `.env.example`).

If something goes wrong, the server's errors are kept in `data/logs/api.log`.

---

## ✅ Verification & Testing

```powershell
# 1. Master dataset & source authentication audit (0 errors)
.\apps\api\.venv\Scripts\python.exe scripts\audit_all_data_and_sources.py

# 2. Full end-to-end pipeline verification (0 errors)
.\apps\api\.venv\Scripts\python.exe scripts\verify_full_pipeline.py

# 3. Backend test suite (uses a temporary data folder, never your own)
cd apps\api
.\.venv\Scripts\python.exe -m pytest -v

# 4. Web tests, strict TypeScript and production build
cd ..\web
npm test
npx tsc --noEmit
npm run build
```

---

## 💾 Backup & Restore

Your progress lives in three SQLite files in `data/`. The app backs them up once a day while it is open. To make an extra backup:

```powershell
.\scripts\backup_data.ps1
```

Backups are saved to `data/backups/` (the latest 10 of each kind are kept). To restore one, open **Settings** in the app, choose the `.zip`, review the preview and confirm. Your current data is copied to `data/backups/` before anything is replaced.

If the app won't start because a database file is damaged, close it and restore the newest backup from the project folder:

```powershell
.\apps\api\.venv\Scripts\python.exe scripts\restore_backup.py
```

Add the path of a `.zip` to the end of the command to choose another backup.

---

## 📂 Repository Structure

```text
Ielts_Eats/
├── apps/
│   ├── api/                 # FastAPI Clean/Hexagonal backend (domain, application, infrastructure, presentation, tests)
│   └── web/                 # Next.js 15 App Router + React 19 + TypeScript + Tailwind CSS v4 frontend
├── data/                    # Verified IELTS mock & vocabulary JSON shards (SQLite DBs & secrets gitignored)
├── docs/screenshots/        # Live 1440x900 application screenshots
├── scripts/                 # Data auditors, E2E pipeline verifier, and resumable mock/vocab CLI generators
├── .env.example             # Safe template environment config
├── start_ielts_eats.ps1     # 1-click PowerShell launcher with health checks
└── Start-IELTS-Prep.bat     # 1-click Windows standalone desktop launcher
```
