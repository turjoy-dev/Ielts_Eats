"use client";

import { useState } from "react";
import {
  ArrowRight,
  BookOpenCheck,
  Brain,
  CheckCircle2,
  Flame,
  PenTool,
  RotateCw,
  Sparkles,
  Volume2,
} from "lucide-react";
import type { VocabCourseWordCard } from "@/lib/api";

export function speakWordPronunciation(text: string) {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-GB";
  u.rate = 0.92;
  window.speechSynthesis.speak(u);
}

/**
 * Interactive pointer-reactive 3D glassmorphic card with specular highlight.
 * Pure GPU-accelerated CSS transforms — 100% SSR-safe in Next.js 15 + React 19.
 */
export function Tilt3DCard({
  children,
  className = "",
  maxTilt = 7,
}: {
  children: React.ReactNode;
  className?: string;
  maxTilt?: number;
}) {
  const [tilt, setTilt] = useState({ rx: 0, ry: 0, gx: 50, gy: 50, active: false });

  const handleMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    const ry = (px - 0.5) * (maxTilt * 2);
    const rx = (0.5 - py) * (maxTilt * 2);
    setTilt({ rx, ry, gx: px * 100, gy: py * 100, active: true });
  };

  const handleLeave = () => {
    setTilt({ rx: 0, ry: 0, gx: 50, gy: 50, active: false });
  };

  return (
    <div className="perspective-1200" onMouseMove={handleMove} onMouseLeave={handleLeave}>
      <div
        className={`relative rounded-2xl transition-transform duration-200 ease-out preserve-3d ${className}`}
        style={{
          transform: `rotateX(${tilt.rx.toFixed(2)}deg) rotateY(${tilt.ry.toFixed(2)}deg) translateZ(${tilt.active ? "6px" : "0px"})`,
        }}
      >
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 rounded-2xl transition-opacity duration-300"
          style={{
            opacity: tilt.active ? 1 : 0,
            background: `radial-gradient(circle at ${tilt.gx}% ${tilt.gy}%, rgba(255,255,255,0.22), transparent 55%)`,
          }}
        />
        {children}
      </div>
    </div>
  );
}

/**
 * Layered 3D Orbital Progress Ring for the Hero Banner.
 */
export function OrbitalProgressRing3D({
  currentDay,
  durationDays,
  targetBand,
  learnedWords,
  assignedTotal,
}: {
  currentDay: number;
  durationDays: number;
  targetBand: number;
  learnedWords: number;
  assignedTotal: number;
}) {
  const pct = assignedTotal > 0 ? Math.min(100, Math.round((learnedWords / assignedTotal) * 100)) : 0;
  const radius = 54;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (pct / 100) * circumference;

  return (
    <div className="relative flex items-center justify-center w-40 h-40 shrink-0 select-none">
      {/* Soft 3D depth glow */}
      <div className="absolute inset-3 rounded-full bg-indigo-500/25 blur-xl" />
      <svg viewBox="0 0 140 140" className="w-40 h-40 relative z-10" role="img" aria-label={`Course progress ${pct}%`}>
        <defs>
          <linearGradient id="orbitalGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#38bdf8" />
            <stop offset="50%" stopColor="#818cf8" />
            <stop offset="100%" stopColor="#34d399" />
          </linearGradient>
        </defs>
        {/* Outer subtle orbital track */}
        <circle cx="70" cy="70" r="64" fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth="1.5" strokeDasharray="4 6" />
        {/* Main track */}
        <circle cx="70" cy="70" r={radius} fill="rgba(15,23,42,0.45)" stroke="rgba(255,255,255,0.14)" strokeWidth="10" />
        {/* Animated progress arc */}
        <circle
          cx="70"
          cy="70"
          r={radius}
          fill="none"
          stroke="url(#orbitalGrad)"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          transform="rotate(-90 70 70)"
          style={{ transition: "stroke-dashoffset 0.7s cubic-bezier(0.22, 1, 0.36, 1)" }}
        />
        <text x="70" y="61" textAnchor="middle" fontSize="11" fontWeight="700" fill="#a5b4fc">
          DAY {currentDay} / {durationDays}
        </text>
        <text x="70" y="81" textAnchor="middle" fontSize="22" fontWeight="800" fill="#ffffff" className="tabular-nums">
          {pct}%
        </text>
        <text x="70" y="96" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#34d399">
          GOAL BAND {targetBand.toFixed(1)}
        </text>
      </svg>
    </div>
  );
}

/**
 * Interactive 1-3-7 Memory Curve Banner with glowing pulse connectors.
 */
export function MemoryCurve137Banner({
  selectedDay,
  day3Source,
  day7Source,
  activeTab,
  activeReviewCycle = "day3",
  onSelectTab,
  onSelectReviewCycle,
}: {
  selectedDay: number;
  day3Source: number | null;
  day7Source: number | null;
  activeTab: "learn" | "cloze" | "review";
  activeReviewCycle?: "day3" | "day7";
  onSelectTab: (tab: "learn" | "cloze" | "review") => void;
  onSelectReviewCycle?: (cycle: "day3" | "day7") => void;
}) {
  const nodes = [
    {
      key: "learn" as const,
      cycle: null,
      badge: `Day ${selectedDay} • Stage 1`,
      title: "Learn New Words",
      desc: "3D Flip Deck + Bangla & Collocations",
      icon: BookOpenCheck,
      active: activeTab === "learn",
      ready: true,
    },
    {
      key: "cloze" as const,
      cycle: null,
      badge: "24h Active Recall • Stage 2",
      title: "Optionless Cloze",
      desc: "1–5 Short IELTS Paragraphs (0 hints)",
      icon: Brain,
      active: activeTab === "cloze",
      ready: true,
    },
    {
      key: "review" as const,
      cycle: "day3" as const,
      badge: day3Source ? `Day 3 Pulls Day ${day3Source}` : "Unlocks on Day 3",
      title: "3rd-Day Write",
      desc: "Re-Learn Missed + AI Paragraph Audit",
      icon: PenTool,
      active: activeTab === "review" && activeReviewCycle === "day3" && Boolean(day3Source),
      ready: Boolean(day3Source),
    },
    {
      key: "review" as const,
      cycle: "day7" as const,
      badge: day7Source ? `Day 7 Pulls Day ${day7Source}` : "Unlocks on Day 7",
      title: "7th-Day Mastery",
      desc: "Final Retention & Band 9 Rewrite",
      icon: Flame,
      active: activeTab === "review" && activeReviewCycle === "day7" && Boolean(day7Source),
      ready: Boolean(day7Source),
    },
  ];

  return (
    <div className="rounded-2xl vocab-3d-glass border border-slate-200/80 p-4">
      <div className="flex flex-col lg:flex-row items-stretch lg:items-center gap-2.5">
        {nodes.map((n, idx) => {
          const Icon = n.icon;
          return (
            <div key={`${n.title}-${idx}`} className="flex-1 flex items-center gap-2 min-w-0">
              <button
                type="button"
                onClick={() => {
                  onSelectTab(n.key);
                  if (n.cycle && onSelectReviewCycle) {
                    onSelectReviewCycle(n.cycle);
                  }
                }}
                className={`w-full text-left rounded-xl p-3 border transition-all cursor-pointer ${
                  n.active
                    ? "bg-gradient-to-br from-indigo-600 to-violet-600 text-white border-indigo-500 shadow-md -translate-y-0.5"
                    : n.ready
                    ? "bg-white/90 text-slate-800 border-slate-200 hover:border-indigo-300 hover:shadow-xs"
                    : "bg-slate-50/80 text-slate-400 border-dashed border-slate-200"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full ${
                      n.active
                        ? "bg-white/20 text-white"
                        : n.ready
                        ? "bg-indigo-50 text-indigo-700"
                        : "bg-slate-200/70 text-slate-500"
                    }`}
                  >
                    {n.badge}
                  </span>
                  <Icon className={`h-4 w-4 shrink-0 ${n.active ? "text-white" : n.ready ? "text-indigo-600" : "text-slate-400"}`} />
                </div>
                <div className="text-xs font-bold mt-1.5">{n.title}</div>
                <div className={`text-[11px] mt-0.5 ${n.active ? "text-indigo-100" : "text-slate-500"}`}>{n.desc}</div>
              </button>
              {idx < nodes.length - 1 && (
                <div className="hidden lg:flex items-center shrink-0 animate-pulse-connector">
                  <div className="w-5 h-0.5 rounded-full bg-gradient-to-r from-indigo-400 to-emerald-400" />
                  <ArrowRight className="h-3.5 w-3.5 text-indigo-500 -ml-1" />
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/**
 * True 3D Flip Flashcard (`rotateY(180deg)`) with backface-hidden faces.
 */
export function FlipFlashcard3D({
  card,
  showBangla,
  busy,
  onToggleLearned,
}: {
  card: VocabCourseWordCard;
  showBangla: boolean;
  busy: boolean;
  onToggleLearned: (vocabId: number, nextLearned: boolean) => void;
}) {
  const [flipped, setFlipped] = useState(false);

  return (
    <div className="perspective-1200 w-full">
      <div
        className={`relative w-full min-h-[410px] sm:min-h-[380px] preserve-3d vocab-3d-flip-inner ${
          flipped ? "rotate-y-180" : ""
        }`}
      >
        {/* FRONT FACE — Recall Prompt (Bangla + Band 6 Equivalent + Pronunciation) */}
        <div
          onClick={() => setFlipped(true)}
          role="button"
          tabIndex={flipped ? -1 : 0}
          aria-hidden={flipped}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setFlipped(true);
            }
          }}
          className={`absolute inset-0 backface-hidden rounded-2xl vocab-3d-glass border border-slate-200 p-5 sm:p-6 flex flex-col justify-between cursor-pointer hover:border-indigo-300 overflow-y-auto ${
            flipped ? "pointer-events-none" : ""
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="px-2.5 py-1 rounded-full text-[11px] font-bold bg-indigo-600 text-white">
                {card.band_level}
              </span>
              <span className="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700">
                {card.pos} • {card.topic.replace(/_/g, " ")}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {card.learned && (
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-800">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Learned
                </span>
              )}
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  speakWordPronunciation(card.term);
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold cursor-pointer"
                title="Hear UK pronunciation"
              >
                <Volume2 className="h-3.5 w-3.5" /> Audio
              </button>
            </div>
          </div>

          <div className="my-auto py-4 text-center space-y-4">
            <div className="text-[11px] font-bold uppercase tracking-widest text-indigo-600">
              Active Recall Prompt — Can you recall the Band 8–9 word?
            </div>

            {showBangla && (
              <div className="text-2xl sm:text-3xl font-bold text-slate-900 leading-snug">
                {card.bn_meaning}
              </div>
            )}

            <p className="text-sm sm:text-base text-slate-600 max-w-xl mx-auto leading-relaxed">
              {card.en_meaning}
            </p>

            <div className="inline-flex items-center gap-2 rounded-xl bg-amber-50 border border-amber-200 px-4 py-2 text-xs text-amber-900">
              <Sparkles className="h-3.5 w-3.5 text-amber-600" />
              <span>
                Upgrade from Band 6 word: <strong className="font-bold">&ldquo;{card.band6_equivalent}&rdquo;</strong>
              </span>
            </div>
          </div>

          <div className="flex items-center justify-between pt-3 border-t border-slate-200/70 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5 font-semibold text-indigo-600">
              <RotateCw className="h-3.5 w-3.5" /> Click anywhere on card to 3D Flip
            </span>
            <span className="font-mono text-[11px]">{card.ipa}</span>
          </div>
        </div>

        {/* BACK FACE — Full Band 8-9 Reveal, Collocations, Examples & Mark Learned */}
        <div
          aria-hidden={!flipped}
          className={`absolute inset-0 backface-hidden rotate-y-180 rounded-2xl bg-gradient-to-br from-slate-900 via-indigo-950 to-slate-900 text-white border border-indigo-500/40 p-5 sm:p-6 flex flex-col justify-between shadow-xl overflow-y-auto ${
            !flipped ? "pointer-events-none" : ""
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex items-center gap-2.5 flex-wrap">
                <h3 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-white">
                  {card.term}
                </h3>
                <span className="text-sm font-mono text-indigo-200">{card.ipa}</span>
                <button
                  type="button"
                  onClick={() => speakWordPronunciation(card.term)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold text-indigo-100 cursor-pointer"
                >
                  <Volume2 className="h-3.5 w-3.5" /> Pronounce
                </button>
              </div>
              <div className="text-sm text-emerald-300 font-semibold mt-1">
                {showBangla ? `${card.bn_meaning} • ` : ""}
                <span className="text-indigo-200 font-normal">{card.en_meaning}</span>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setFlipped(false)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold text-white cursor-pointer"
            >
              <RotateCw className="h-3.5 w-3.5" /> Flip Front
            </button>
          </div>

          <div className="space-y-3 my-3">
            <div className="flex flex-wrap gap-1.5">
              {card.collocations.map((col) => (
                <span
                  key={col}
                  className="px-2.5 py-1 rounded-full bg-indigo-500/25 border border-indigo-400/40 text-xs font-semibold text-indigo-100"
                >
                  {col}
                </span>
              ))}
            </div>

            <div className="rounded-xl bg-white/10 border border-white/15 p-3 space-y-1.5 text-xs">
              <div>
                <span className="font-bold text-sky-300 uppercase tracking-wide text-[10px]">Writing Band 9: </span>
                <span className="text-slate-100 leading-relaxed">{card.writing_example}</span>
              </div>
              <div>
                <span className="font-bold text-emerald-300 uppercase tracking-wide text-[10px]">Speaking Band 9: </span>
                <span className="text-slate-100 leading-relaxed">{card.speaking_example}</span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-white/15">
            <span className="text-[11px] text-indigo-200">
              Band 6 &ldquo;{card.band6_equivalent}&rdquo; → Band 9 &ldquo;{card.term}&rdquo;
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={() => onToggleLearned(card.vocab_id, !card.learned)}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer disabled:opacity-50 ${
                card.learned
                  ? "bg-emerald-500/20 text-emerald-200 border border-emerald-400/50 hover:bg-emerald-500/30"
                  : "bg-emerald-500 text-slate-950 hover:bg-emerald-400 shadow-md"
              }`}
            >
              <CheckCircle2 className="h-4 w-4" />
              {card.learned ? "Learned ✓ (In 24h Cloze Pool)" : "Mark Learned (Add to 24h Cloze Pool)"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
