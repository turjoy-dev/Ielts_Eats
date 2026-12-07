# Feature Specification: IELTS Eats Local Enterprise Prep Platform

**Feature Branch:** `main`
**Created:** 2026-12-04
**Status:** Approved (Option A — Next.js + FastAPI + SQLite + Local Ollama/Whisper/TTS)

## 1. User Value & Context
Students preparing for IELTS often pay ৳256–৳1,980/month for credit-capped AI tools (`ieltsnext.online`, `ieltsly.ai`) that restrict speaking minutes and rely on copyrighted test banks. `IELTS Eats` gives learners a **100% free, unlimited, offline-first laptop app** covering all four IELTS modules — **Speaking, Writing, Reading, and Listening** — plus full timed mock tests and progress analytics.

## 2. Core Modules & User Stories

### M1: AI Writing Lab (Task 1 & Task 2)
- **As a learner**, I can pick from original Academic & General Task 1 (charts/tables/processes/letters) and Task 2 (opinion, discussion, problem-solution, advantages-disadvantages) prompts, write in a timed CBT editor with live word count, and submit for instant local AI evaluation.
- **Acceptance Criteria:**
  - Deterministic pre-checks compute exact word count, paragraph count, and under-length flags (<150 Task 1 / <250 Task 2).
  - Local Ollama (`gemma4:e4b` default, switchable in Settings) returns strict JSON validated by Pydantic v2 for **TA, CC, LR, GRA** (`0.0–9.0` in `0.5` steps), sentence-level error annotations (`original`, `issue`, `suggestion`, `category`), strengths, weaknesses, and a Band 8+ model rewrite.
  - Overall band is computed deterministically in Python using official IELTS rounding (`mean` rounded to nearest `0.5`, `.25 -> .5`, `.75 -> +1.0`).

### M2: AI Speaking Studio (Parts 1, 2 & 3)
- **As a learner**, I can practice full IELTS Speaking tests (Part 1 interview, Part 2 Cue Card with 1-min prep & 2-min speaking timers, Part 3 discussion) using my laptop microphone, hear the examiner read questions aloud, and receive honest turn-by-turn + overall band feedback.
- **Acceptance Criteria:**
  - Browser `MediaRecorder` captures audio with a live waveform visualizer; users can also type/paste a response if no mic is available.
  - Backend transcribes audio locally via `faster-whisper` (`base.en` CPU INT8) with word-level timestamps and confidence scores (graceful fallback if Whisper is still downloading/unavailable).
  - Deterministic Python **Acoustic Analyzer** computes real **WPM**, **long pauses (>1.5s)**, **filler word count** (`um`, `uh`, `like`, `you know`, `actually`, `basically`), and **lexical repetition ratio**.
  - Ollama grades **Fluency & Coherence (FC)**, **Lexical Resource (LR)**, **Grammatical Range & Accuracy (GRA)**, and **Estimated Pronunciation Clarity (P)** (transparently anchored to Whisper word-confidence & prosody metrics) plus provides a Band 8+ suggested answer.

### M3: Reading & Listening CBT Mock Engine
- **As a learner**, I can take timed Computer-Delivered (CBT) IELTS Reading and Listening mock tests with authentic split-screen layouts (passage + text highlighter on left, interactive questions + question navigator strip on right) and get instant official Band 0.0–9.0 scores with detailed answer explanations.
- **Acceptance Criteria:**
  - Seeded with rich, 100% original Academic Reading full mock tests (3 passages, multiple question types: `TRUE/FALSE/NOT GIVEN`, `MCQ`, `FILL_BLANK`, `MATCHING_HEADINGS`) and Listening tests (4 sections with real audio playback + interactive transcript review).
  - Deterministic grading engine normalizes case, whitespace, punctuation, and acceptable synonyms/spellings (UK/US), converting raw score to official IELTS Band (`0.0–9.0`).

### M4: Dashboard, Full Mock Mode, Study Plan & Local AI Health
- **As a learner**, I can open the app with 1 click (`Start-IELTS-Prep.bat`), see my target band, recent band trends across all 4 modules, a personalized weak-area study checklist, and a live local AI Health Bar (Ollama status, active model selector, Whisper & TTS status).

## 3. Non-Goals & Edge Cases
- No cloud API keys, paywalls, or login barriers required.
- If Ollama is stopped or slow, API returns a clear, actionable `503` message (never a silent crash) and the UI displays a 1-click troubleshooting banner.
- Never silently invent fake audio metrics when text-only fallback is used — mark acoustic fields as `null` / "Text Mode".
