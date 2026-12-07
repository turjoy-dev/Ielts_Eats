# IELTS Eats — Design System (MASTER)

## Visual Direction: Academic Focus & Enterprise Clarity
Designed for adult IELTS Academic & General Training candidates taking timed 30–60 minute mock tests on a laptop. Calm, distraction-free, high-contrast light mode modeled on official Computer-Delivered IELTS (CBT) clarity enhanced with modern analytics.

## Color Tokens (WCAG AA 4.5:1+ Verified)
- `--color-primary`: `#4F46E5` (Indigo 600 — primary CTA, active nav, focus ring)
- `--color-primary-hover`: `#4338CA` (Indigo 700)
- `--color-surface`: `#FFFFFF` (Cards, exam panes)
- `--color-background`: `#F8FAFC` (Slate 50 — app canvas)
- `--color-foreground`: `#0F172A` (Slate 900 — primary text, >15:1 contrast)
- `--color-muted`: `#F1F5F9` (Slate 100 — subtle containers)
- `--color-muted-foreground`: `#475569` (Slate 600 — secondary text, >7:1 contrast)
- `--color-border`: `#E2E8F0` (Slate 200 — clean 1px hairlines)
- `--color-success`: `#059669` (Emerald 600 — Band 7.0+ & correct answers)
- `--color-warning`: `#D97706` (Amber 600 — Band 5.5–6.5 & filler/pause alerts)
- `--color-danger`: `#DC2626` (Red 600 — grammar errors, under-length warnings)

## Typography
- **UI & Headings:** `Plus Jakarta Sans` / `Inter` (system-ui fallback for 100% offline reliability)
- **Reading Passages & Essays:** Clean 16px–17px, line-height `1.7`, max-width `68ch` for zero eye strain
- **Timers, Word Counts & Band Scores:** `JetBrains Mono` / tabular-nums (`font-variant-numeric: tabular-nums`)

## Pre-Delivery UI/UX Checklist
- Crisp `lucide-react` SVG icons only (no emojis as UI icons)
- `cursor-pointer` on all interactive controls, smooth 150–200ms transitions
- Visible focus rings (`focus-visible:ring-2 focus-visible:ring-indigo-600`)
- Split-screen CBT layout for Reading & Writing with sticky timer header & question navigator
- Live Local AI Health bar (Ollama, Whisper, TTS) always visible and actionable
