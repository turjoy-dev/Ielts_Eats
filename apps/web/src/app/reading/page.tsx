"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Award,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  Clock,
  Eraser,
  Filter,
  Flag,
  Flame,
  Highlighter,
  Layers,
  RotateCcw,
  Search,
  Send,
  StickyNote,
  XCircle,
} from "lucide-react";
import {
  api,
  type ObjectiveSubmitResult,
  type ReadingPoolType,
  type ReadingTestDetail,
  type ReadingTestSummary,
} from "@/lib/api";
import { ANSWER_SHEET_ID, TestStartCard } from "@/components/TestStartCard";
import { clearAttempt, attemptToReopen, loadAttempt, resumeSeconds, saveAttempt } from "@/lib/attemptDraft";

function extractCitedParagraph(explanation: string): string | null {
  const m = explanation.match(/Paragraph\s+([A-G])\b/i);
  return m ? m[1].toUpperCase() : null;
}

function extractWordLimitHint(prompt: string): string | null {
  const m = prompt.match(/\(([^)]*(?:WORD|NUMBER|LETTER|DIGIT|NO MORE THAN)[^)]*)\)/i);
  return m ? m[1].trim() : null;
}

function groupRangeLabel(mockNum: number, pool: ReadingPoolType): string {
  const bucket = Math.floor((Math.max(1, mockNum) - 1) / 10);
  const start = bucket * 10 + 1;
  const end = start + 9;
  const prefix = pool === "practice_bank" ? "Practice" : "Mocks";
  return `${prefix} ${String(start).padStart(2, "0")}–${String(end).padStart(2, "0")}`;
}

function questionTypeLabel(qType: string): string {
  switch (qType.toUpperCase()) {
    case "TFNG":
      return "True / False / NG";
    case "YNNG":
      return "Yes / No / NG";
    case "MATCHING_HEADINGS":
      return "Matching Headings";
    case "FILL_BLANK":
      return "Completion";
    case "MCQ":
      return "Multiple Choice";
    default:
      return qType;
  }
}

function renderWithHighlights(text: string, phrases: string[]): React.ReactNode {
  if (!phrases || phrases.length === 0) return text;
  const escaped = phrases
    .filter((p) => p.trim().length >= 2)
    .sort((a, b) => b.length - a.length)
    .map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (escaped.length === 0) return text;
  const regex = new RegExp(`(${escaped.join("|")})`, "gi");
  const parts = text.split(regex);
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark key={idx} className="bg-amber-200 text-slate-900 rounded px-0.5">
        {part}
      </mark>
    ) : (
      part
    )
  );
}

export default function ReadingCbtPage() {
  const [activePool, setActivePool] = useState<ReadingPoolType>("full_mock");
  const [fullMockTests, setFullMockTests] = useState<ReadingTestSummary[]>([]);
  const [practiceTests, setPracticeTests] = useState<ReadingTestSummary[]>([]);
  const [test, setTest] = useState<ReadingTestDetail | null>(null);
  const [mode, setMode] = useState<"full" | "part">("full");
  const [activePassageIdx, setActivePassageIdx] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [flagged, setFlagged] = useState<Record<number, boolean>>({});
  const [paraHighlights, setParaHighlights] = useState<Record<string, boolean>>({});
  const [phraseHighlights, setPhraseHighlights] = useState<Record<string, string[]>>({});
  const [passageNotes, setPassageNotes] = useState<Record<string, string>>({});
  const [notesOpen, setNotesOpen] = useState(false);
  const [highlightToolActive, setHighlightToolActive] = useState(true);
  const [evidenceParaKey, setEvidenceParaKey] = useState<string | null>(null);
  const [secondsLeft, setSecondsLeft] = useState(3600);
  // The clock waits for Start, so a page that is only left open never submits anything.
  const [started, setStarted] = useState(false);
  const [result, setResult] = useState<ObjectiveSubmitResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Searchable & Grouped 50-Mock Test Selector State
  const [selectorOpen, setSelectorOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const selectorRef = useRef<HTMLDivElement | null>(null);
  const selectorButtonRef = useRef<HTMLButtonElement | null>(null);
  /** Closing the list removes what had the focus, so hand it back to the button that opened it. */
  const refocusSelector = () => {
    if (selectorRef.current?.contains(document.activeElement)) selectorButtonRef.current?.focus();
  };
  const loadSeqRef = useRef(0);
  const submittingRef = useRef(false);
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadTest = (id: number, targetMode: "full" | "part" = mode, targetPassageIdx = 0) => {
    const seq = ++loadSeqRef.current;
    refocusSelector();
    setSelectorOpen(false);
    setError(null);
    api
      .getReadingTest(id)
      .then((detail) => {
        if (seq !== loadSeqRef.current) return;
        const clampedPassage = Math.max(0, Math.min(targetPassageIdx, Math.max(0, detail.passages.length - 1)));
        const draft = loadAttempt("reading", detail.id);
        setTest(detail);
        setAnswers(draft?.answers ?? {});
        setFlagged(draft?.flagged ?? {});
        setParaHighlights({});
        setPhraseHighlights({});
        setPassageNotes(draft?.notes ?? {});
        setEvidenceParaKey(null);
        setResult(null);
        setActivePassageIdx(clampedPassage);
        const fullSeconds = targetMode === "full" ? detail.duration_minutes * 60 : 20 * 60;
        setSecondsLeft(resumeSeconds(draft, targetMode, clampedPassage, fullSeconds));
        setStarted(draft !== null);
      })
      .catch((err) => {
        if (seq !== loadSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Could not load Reading test");
      });
  };

  const refreshPools = () =>
    Promise.all([
      api.getReadingTests("full_mock"),
      api.getReadingTests("practice_bank"),
    ]).then(([mocks, practice]) => {
      setFullMockTests(mocks);
      setPracticeTests(practice);
      return { mocks, practice };
    });

  const handleSwitchPool = (nextPool: ReadingPoolType) => {
    if (nextPool === activePool) return;
    setActivePool(nextPool);
    setSearchQuery("");
    setSelectorOpen(false);
    const poolList = nextPool === "practice_bank" ? practiceTests : fullMockTests;
    if (poolList.length > 0) {
      loadTest(poolList[0].id, mode, mode === "part" ? activePassageIdx : 0);
    }
  };

  /** Switch between the full test and single passages. Each one gets a fresh clock that waits for Start. */
  const switchTo = (nextMode: "full" | "part", passageIdx = activePassageIdx) => {
    if (!test) return;
    if (!result && nextMode === mode && (nextMode === "full" || passageIdx === activePassageIdx)) return;
    if (result) {
      setResult(null);
      setAnswers({});
      setFlagged({});
    }
    setEvidenceParaKey(null);
    setMode(nextMode);
    setActivePassageIdx(passageIdx);
    setSecondsLeft(nextMode === "full" ? test.duration_minutes * 60 : 20 * 60);
    setStarted(false);
  };

  useEffect(() => {
    const onDocClick = (ev: MouseEvent) => {
      if (selectorRef.current && !selectorRef.current.contains(ev.target as Node)) {
        setSelectorOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    const onEscape = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape") return;
      refocusSelector();
      setSelectorOpen(false);
    };
    document.addEventListener("keydown", onEscape);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onEscape);
      if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
    };
  }, []);

  useEffect(() => {
    let initialMode: "full" | "part" = "full";
    let requestedPoolParam: ReadingPoolType = "full_mock";
    let requestedPassageIdx: number | null = null;
    let requestedId: number | null = null;
    let requestedMockNumber: number | null = null;
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      if (params.get("pool") === "practice_bank") {
        requestedPoolParam = "practice_bank";
      }
      const pNum = Number(params.get("passage"));
      if (Number.isInteger(pNum) && pNum >= 1 && pNum <= 3) {
        requestedPassageIdx = pNum - 1;
        initialMode = "part";
      } else if (params.get("mode") === "part") {
        initialMode = "part";
      } else if (params.get("mode") === "full") {
        initialMode = "full";
      }
      const tid = Number(params.get("testId"));
      if (Number.isInteger(tid) && tid > 0) requestedId = tid;
      const mnum = Number(params.get("mockNumber"));
      if (Number.isInteger(mnum) && mnum > 0) requestedMockNumber = mnum;
      // A plain visit, or a reload, reopens where the learner was.
      const open = attemptToReopen("reading", params);
      if (open) {
        requestedId = open.testId;
        initialMode = open.mode;
        requestedPassageIdx = open.part;
      }
      setMode(initialMode);
    }
    refreshPools()
      .then(({ mocks, practice }) => {
        const allList = [...mocks, ...practice];
        const byId = requestedId ? allList.find((t) => t.id === requestedId) : undefined;
        let resolvedPool: ReadingPoolType = requestedPoolParam;
        if (byId?.pool_type) {
          resolvedPool = byId.pool_type;
        } else if (resolvedPool === "practice_bank" && practice.length === 0 && mocks.length > 0) {
          resolvedPool = "full_mock";
        }
        setActivePool(resolvedPool);
        const activeList = resolvedPool === "practice_bank" ? practice : mocks;
        const target =
          byId ||
          (requestedMockNumber && activeList.find((t) => t.mock_number === requestedMockNumber)) ||
          activeList[0] ||
          allList[0];
        if (target) {
          loadTest(target.id, initialMode, requestedPassageIdx ?? 0);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load Reading tests"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The address names what is on screen, so a reload or a bookmark opens the same test.
  useEffect(() => {
    if (!test) return;
    const params = new URLSearchParams({ pool: activePool, testId: String(test.id), mode });
    if (mode === "part") params.set("passage", String(activePassageIdx + 1));
    window.history.replaceState(null, "", `?${params}`);
  }, [test, activePool, mode, activePassageIdx]);

  const hasTimeLeft = secondsLeft > 0;
  useEffect(() => {
    if (!test || !started || result || !hasTimeLeft) return;
    const t = setInterval(() => setSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, [test, started, result, hasTimeLeft]);

  useEffect(() => {
    if (!test || result) return;
    saveAttempt("reading", test.id, {
      mode,
      part: activePassageIdx,
      answers,
      flagged,
      secondsLeft,
      notes: passageNotes,
    });
  }, [test, result, mode, activePassageIdx, answers, flagged, secondsLeft, passageNotes]);

  // When the clock runs out the attempt is submitted, as in the real computer-delivered test.
  const submitRef = useRef<() => void>(() => {});
  const timeUp = !!test && started && !result && secondsLeft === 0;
  useEffect(() => {
    if (timeUp) submitRef.current();
  }, [timeUp]);

  const tests = useMemo(
    () => (activePool === "practice_bank" ? practiceTests : fullMockTests),
    [activePool, practiceTests, fullMockTests]
  );

  const currentSummary = useMemo(
    () => tests.find((t) => t.id === test?.id) || null,
    [tests, test?.id]
  );

  const groupedTests = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = q
      ? tests.filter(
          (t) =>
            t.title.toLowerCase().includes(q) ||
            t.slug.toLowerCase().includes(q) ||
            `${activePool === "practice_bank" ? "practice" : "mock"} ${String(t.mock_number ?? t.id).padStart(2, "0")}`.includes(q)
        )
      : tests;
    const map = new Map<string, ReadingTestSummary[]>();
    for (const item of filtered) {
      const lbl = groupRangeLabel(item.mock_number ?? item.id, activePool);
      const bucket = map.get(lbl) || [];
      bucket.push(item);
      map.set(lbl, bucket);
    }
    return Array.from(map.entries());
  }, [tests, searchQuery, activePool]);

  const completedCount = useMemo(() => tests.filter((t) => t.completed).length, [tests]);
  const fullMockCompletedCount = useMemo(() => fullMockTests.filter((t) => t.completed).length, [fullMockTests]);
  const practiceCompletedCount = useMemo(() => practiceTests.filter((t) => t.completed).length, [practiceTests]);

  const passage = test?.passages[activePassageIdx] || test?.passages[0] || null;
  if (!test || !passage) {
    if (error) {
      return (
        <div className="p-8 max-w-xl mx-auto">
          <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 p-6 space-y-3 text-sm text-rose-800">
            <div className="font-bold">Could not load Reading CBT Mock Test</div>
            <p className="text-xs leading-relaxed">{error}</p>
            <button
              type="button"
              onClick={() => {
                setError(null);
                refreshPools()
                  .then(({ mocks, practice }) => {
                    const activeList = activePool === "practice_bank" ? practice : mocks;
                    const first = activeList[0] || mocks[0] || practice[0];
                    if (first) loadTest(first.id, mode);
                  })
                  .catch((err) => setError(err instanceof Error ? err.message : "Could not load Reading tests"));
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-white border border-rose-200 px-3.5 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer"
            >
              Retry Load
            </button>
          </div>
        </div>
      );
    }
    return (
      <div className="space-y-5 animate-pulse" role="status" aria-label="Loading Reading CBT Mock Test">
        <div className="h-16 rounded-2xl bg-white border border-slate-200" />
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 h-[62vh] rounded-2xl bg-white border border-slate-200 p-6 space-y-3">
            <div className="h-6 w-2/3 rounded bg-slate-200" />
            <div className="h-4 w-full rounded bg-slate-100" />
            <div className="h-4 w-5/6 rounded bg-slate-100" />
            <div className="h-4 w-full rounded bg-slate-100" />
          </div>
          <div className="lg:col-span-5 h-[62vh] rounded-2xl bg-white border border-slate-200 p-6 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-20 rounded-xl bg-slate-100" />
            ))}
          </div>
        </div>
      </div>
    );
  }
  const activeQuestions = mode === "part" ? passage.questions : test.passages.flatMap((p) => p.questions);
  const answeredCount = activeQuestions.filter((q) => (answers[String(q.number)] || "").trim().length > 0).length;
  const flaggedCount = activeQuestions.filter((q) => flagged[q.number]).length;
  const currentNote = passageNotes[passage.id] || "";

  const formatClock = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const handleParagraphMouseUp = (paraKey: string) => {
    if (!highlightToolActive || typeof window === "undefined") return;
    const sel = window.getSelection()?.toString().trim() || "";
    if (sel.length >= 2 && sel.length <= 220) {
      setPhraseHighlights((prev) => {
        const existing = prev[paraKey] || [];
        if (existing.includes(sel)) return prev;
        return { ...prev, [paraKey]: [...existing, sel] };
      });
      window.getSelection()?.removeAllRanges();
    }
  };

  const handleJumpToQuestion = (qNumber: number) => {
    const pIdx = test.passages.findIndex((p) => p.questions.some((q) => q.number === qNumber));
    if (pIdx !== -1 && pIdx !== activePassageIdx) {
      setActivePassageIdx(pIdx);
    }
    if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
    scrollTimerRef.current = setTimeout(() => {
      document.getElementById(`reading-q-${qNumber}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 60);
  };

  const handleJumpToEvidence = (passageId: string, paraLabel: string) => {
    const pIdx = test.passages.findIndex((p) => p.id === passageId);
    if (pIdx !== -1 && pIdx !== activePassageIdx) {
      setActivePassageIdx(pIdx);
    }
    const key = `${passageId}-${paraLabel}`;
    setEvidenceParaKey(key);
    setTimeout(() => {
      document.getElementById(`reading-para-${key}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 60);
  };

  const handleSubmit = async () => {
    if (submittingRef.current || result) return;
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    try {
      const baseSec = mode === "full" ? test.duration_minutes * 60 : 20 * 60;
      const spent = baseSec - secondsLeft;
      const res = await api.submitReadingTest(
        test.id,
        answers,
        Math.max(0, spent),
        mode === "part" ? activePassageIdx : null
      );
      clearAttempt("reading", test.id);
      setResult(res);
      // Immediately refresh both dual-pool selector badges (Best Band + completion checkmark)
      refreshPools().catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit Reading test");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  submitRef.current = () => {
    if (answeredCount > 0) void handleSubmit();
  };
  const ranOutBlank = timeUp && answeredCount === 0;
  const sheetOpen = started && !ranOutBlank;

  const handleReset = () => {
    clearAttempt("reading", test.id);
    setAnswers({});
    setFlagged({});
    setEvidenceParaKey(null);
    setResult(null);
    setError(null);
    setSecondsLeft(mode === "full" ? test.duration_minutes * 60 : 20 * 60);
    setStarted(true);
  };

  const resultMap = new Map((result?.results || []).map((r) => [r.number, r]));
  const totalHighlightsCount =
    Object.values(paraHighlights).filter(Boolean).length +
    Object.values(phraseHighlights).reduce((acc, arr) => acc + arr.length, 0);

  const isHardMode =
    test.difficulty_tier === "hard_band9" ||
    currentSummary?.difficulty_tier === "hard_band9" ||
    activePool === "practice_bank";

  return (
    <div className="space-y-4 max-lg:pb-20">
      <header className="no-print">
        <h1 className="text-3xl font-semibold text-slate-900">Reading</h1>
        <p className="mt-1 max-w-2xl text-base text-slate-600">
          Three passages with 40 questions. Take the full test against the clock, or practise one passage.
        </p>
      </header>

      {/* Top-Level Dual-Pool Switcher (Zero-Overlap Pool A vs Pool B) + Passage 1-3 Drill Pills */}
      <div className="rounded-2xl bg-white border border-slate-200 px-5 py-3.5 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Reading Test Pool Switcher"
          className="inline-flex flex-wrap items-center gap-1.5 rounded-xl bg-slate-100 p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activePool === "full_mock"}
            onClick={() => handleSwitchPool("full_mock")}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors cursor-pointer ${
              activePool === "full_mock"
                ? "bg-white text-indigo-700 shadow-xs ring-1 ring-slate-200/80"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            <span>Full mocks</span>
            <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-bold text-indigo-700 tabular-nums">
              {fullMockTests.length}
            </span>
            {fullMockCompletedCount > 0 && (
              <span className="inline-flex items-center gap-0.5 text-xs font-bold text-emerald-700 tabular-nums">
                <CheckCircle2 className="h-3 w-3" /> {fullMockCompletedCount}
              </span>
            )}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activePool === "practice_bank"}
            onClick={() => handleSwitchPool("practice_bank")}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors cursor-pointer ${
              activePool === "practice_bank"
                ? "bg-white text-rose-700 shadow-xs ring-1 ring-rose-200"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Flame className="h-3.5 w-3.5 text-rose-600" />
            <span>Harder practice</span>
            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-xs font-bold text-rose-800">
              Band 9 level
            </span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-bold text-slate-700 tabular-nums">
              {practiceTests.length}
            </span>
            {practiceCompletedCount > 0 && (
              <span className="inline-flex items-center gap-0.5 text-xs font-bold text-emerald-700 tabular-nums">
                <CheckCircle2 className="h-3 w-3" /> {practiceCompletedCount}
              </span>
            )}
          </button>
        </div>

        {/* Passage 1–3 Drill Filter Pills */}
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Passage 1 to 3 Drill Filter">
          <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 mr-1">
            <Filter className="h-3 w-3" /> Practise:
          </span>
          <button
            type="button"
            onClick={() => switchTo("full")}
            className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              mode === "full"
                ? "bg-indigo-600 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            All Passages
          </button>
          {[0, 1, 2].map((pIdx) => {
            const active = mode === "part" && activePassageIdx === pIdx;
            return (
              <button
                key={pIdx}
                type="button"
                onClick={() => switchTo("part", pIdx)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
                  active
                    ? "bg-indigo-600 text-white shadow-xs"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                Passage {pIdx + 1}
              </button>
            );
          })}
        </div>
      </div>

      {/* Top Bar with Searchable Dual-Pool Selector + Mode Switch */}
      <div className="rounded-2xl bg-white border border-slate-200 px-5 py-4 space-y-3 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2.5">
            {/* Searchable & Grouped Dual-Pool Test Selector */}
            <div ref={selectorRef} className="relative min-w-0 max-w-full">
              <button
                ref={selectorButtonRef}
                type="button"
                aria-label="Select Reading Test"
                aria-haspopup="true"
                aria-expanded={selectorOpen}
                onClick={() => setSelectorOpen((o) => !o)}
                className="inline-flex items-center justify-between gap-3 w-full max-w-[490px] sm:min-w-[280px] rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-left text-sm font-semibold text-slate-900 hover:bg-slate-50 cursor-pointer"
              >
                <span className="flex items-center gap-2 truncate">
                  {currentSummary?.completed && (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  )}
                  <span className="truncate">{test.title}</span>
                </span>
                <span className="flex items-center gap-1.5 shrink-0">
                  {isHardMode && (
                    <span className="inline-flex items-center gap-0.5 rounded-full bg-rose-100 px-2 py-0.5 text-xs font-bold text-rose-800">
                      <Flame className="h-3 w-3" /> Band 9 level
                    </span>
                  )}
                  {currentSummary?.best_band != null && (
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-bold text-emerald-800 tabular-nums">
                      Best {currentSummary.best_band.toFixed(1)}
                    </span>
                  )}
                  <ChevronDown className="h-4 w-4 text-slate-500" />
                </span>
              </button>

              {selectorOpen && (
                <div className="menu-pop absolute left-0 z-30 mt-2 w-[min(380px,calc(100vw-2rem))] sm:w-[465px] rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden">
                  <div className="p-3 border-b border-slate-100 space-y-2 bg-slate-50/70">
                    <div className="flex items-center justify-between text-xs font-semibold text-slate-600">
                      <span>
                        {activePool === "practice_bank"
                          ? `${tests.length} harder tests`
                          : `${tests.length} full mocks`}
                      </span>
                      <span className="text-emerald-700">{completedCount} finished</span>
                    </div>
                    <div className="relative">
                      <Search className="h-3.5 w-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        aria-label="Search tests"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        placeholder={
                          activePool === "practice_bank"
                            ? "Search hard practice number or topic..."
                            : "Search by mock number or academic topic..."
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                    </div>
                  </div>

                  <div className="max-h-80 overflow-y-auto p-2 space-y-3">
                    {groupedTests.length === 0 ? (
                      <div className="py-6 text-center text-xs text-slate-500">
                        No tests match that search.
                      </div>
                    ) : (
                      groupedTests.map(([groupLabel, groupItems]) => (
                        <div key={groupLabel} className="space-y-1">
                          <div className="px-2 text-xs font-medium text-slate-500">
                            {groupLabel}
                          </div>
                          {groupItems.map((item) => {
                            const active = item.id === test.id;
                            const itemHard = item.difficulty_tier === "hard_band9";
                            return (
                              <button
                                key={item.id}
                                type="button"
                                onClick={() => loadTest(item.id, mode, mode === "part" ? activePassageIdx : 0)}
                                className={`w-full flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                                  active
                                    ? "bg-indigo-50 border border-indigo-200 text-indigo-950 font-semibold"
                                    : "hover:bg-slate-50 text-slate-800 border border-transparent"
                                }`}
                              >
                                <div className="min-w-0 flex items-center gap-2">
                                  {item.completed ? (
                                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                                  ) : (
                                    <span className="h-2 w-2 rounded-full bg-slate-300 shrink-0 ml-1 mr-1" />
                                  )}
                                  <div className="truncate">
                                    <div className="truncate font-semibold">{item.title}</div>
                                    <div className="text-xs text-slate-500">
                                      3 passages, {item.question_count} questions
                                      {item.word_count ? `, ${item.word_count.toLocaleString()} words` : ""}
                                    </div>
                                  </div>
                                </div>
                                <div className="shrink-0 flex items-center gap-1">
                                  {itemHard && (
                                    <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-xs font-bold text-rose-800">
                                      Band 9 level
                                    </span>
                                  )}
                                  {item.best_band != null ? (
                                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-bold text-emerald-800 tabular-nums">
                                      <Award className="h-3 w-3" /> {item.best_band.toFixed(1)}
                                    </span>
                                  ) : (
                                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-500">
                                      New
                                    </span>
                                  )}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
              <button
                type="button"
                onClick={() => switchTo("full")}
                className={`px-3 py-1 rounded-md cursor-pointer ${
                  mode === "full" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                }`}
              >
                Full test ({test.passages.reduce((a, p) => a + p.questions.length, 0)} questions, 60 min)
              </button>
              <button
                type="button"
                onClick={() => switchTo("part")}
                className={`px-3 py-1 rounded-md cursor-pointer ${
                  mode === "part" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                }`}
              >
                One passage (20 min)
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3 max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:z-20 max-lg:justify-between max-lg:border-t max-lg:border-slate-200 max-lg:bg-white max-lg:px-4 max-lg:py-2 md:max-lg:left-60">
            <div
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-mono text-sm font-bold tabular-nums ${
                secondsLeft <= 300 ? "bg-rose-100 text-rose-800" : "bg-slate-100 text-slate-900"
              }`}
            >
              <Clock className="h-4 w-4 text-indigo-600" />
              {formatClock(secondsLeft)}
            </div>
            {!sheetOpen ? null : !result ? (
              <button
                type="button"
                disabled={submitting}
                onClick={handleSubmit}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                <Send className="h-4 w-4" />
                {mode === "part" ? `Grade Passage ${activePassageIdx + 1}` : "Submit test"}
              </button>
            ) : (
              <button
                type="button"
                onClick={handleReset}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <RotateCcw className="h-4 w-4" /> Retake
              </button>
            )}
          </div>
        </div>
        {sheetOpen && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
            <div>
              Answered <strong className="text-slate-800">{answeredCount}</strong> / {activeQuestions.length}, flagged{" "}
              <strong className="text-amber-700">{flaggedCount}</strong>, mode{" "}
              <span className="font-semibold text-slate-700">
                {mode === "full" ? "full test, 60 minutes" : `Passage ${activePassageIdx + 1} Only`}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setHighlightToolActive((v) => !v)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border font-semibold cursor-pointer ${
                  highlightToolActive
                    ? "border-amber-300 bg-amber-50 text-amber-800"
                    : "border-slate-200 bg-white text-slate-600"
                }`}
              >
                <Highlighter className="h-3.5 w-3.5" />
                {highlightToolActive ? "Highlighter: ON" : "Highlighter: OFF"}
              </button>
              <button
                type="button"
                onClick={() => setNotesOpen((v) => !v)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border font-semibold cursor-pointer ${
                  notesOpen || currentNote.trim()
                    ? "border-indigo-300 bg-indigo-50 text-indigo-800"
                    : "border-slate-200 bg-white text-slate-600"
                }`}
              >
                <StickyNote className="h-3.5 w-3.5" />
                Passage Notes{currentNote.trim() ? " (kept until you submit)" : ""}
              </button>
              {totalHighlightsCount > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setParaHighlights({});
                    setPhraseHighlights({});
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 font-semibold cursor-pointer"
                >
                  <Eraser className="h-3.5 w-3.5" /> Clear ({totalHighlightsCount})
                </button>
              )}
            </div>
          </div>
        )}

        {/* 2026 CD-IELTS Inline Passage Notes Drawer */}
        {sheetOpen && notesOpen && (
          <div className="pt-2 border-t border-slate-100">
            <textarea
              rows={2}
              aria-label="Passage notes"
              value={currentNote}
              onChange={(e) => setPassageNotes((prev) => ({ ...prev, [passage.id]: e.target.value }))}
              placeholder={`Scratchpad notes for Passage ${activePassageIdx + 1} (keywords, paragraph summaries, dates)...`}
              className="w-full rounded-xl border border-indigo-200 bg-indigo-50/40 px-3 py-2 text-xs text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        )}
      </div>

      {timeUp && !ranOutBlank && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 flex flex-wrap items-center justify-between gap-3">
          <span className="font-semibold">
            Time is up. Your answers are submitted automatically; if that failed, submit them again.
          </span>
          <button
            type="button"
            disabled={submitting}
            onClick={handleSubmit}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-amber-800 disabled:opacity-50 cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" /> Submit Now
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Result Banner */}
      {result && (
        <div className="rounded-2xl bg-emerald-50 border border-emerald-200 p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-xs font-bold text-emerald-700">
              {result.counts_toward_band ? "Your reading band (full test)" : `Passage ${activePassageIdx + 1} practice`}
            </div>
            <div className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
              {result.counts_toward_band
                ? `Band ${result.band_score.toFixed(1)} (${result.correct_count} / ${result.total_questions} correct)`
                : `${result.correct_count} / ${result.total_questions} correct`}
            </div>
            {!result.counts_toward_band && (
              <p className="mt-1 text-sm text-slate-700">One passage is practice, so it does not change your band.</p>
            )}
          </div>
          <p className="text-xs text-emerald-900 max-w-md">
            Inspect every question in the right pane for your answer vs accepted key, and click &ldquo;Jump to Paragraph&rdquo; to verify evidence in the passage.
          </p>
        </div>
      )}

      {!sheetOpen ? (
        <TestStartCard
          {...(ranOutBlank
            ? {
                title: "Time is up",
                detail: "You did not answer any question, so nothing was submitted or saved.",
                action: "Start again",
                onStart: handleReset,
              }
            : {
                title: mode === "full" ? "Full reading test" : `Passage ${activePassageIdx + 1} practice`,
                detail:
                  mode === "full"
                    ? `${activeQuestions.length} questions in ${test.duration_minutes} minutes. The clock starts when you press Start, and your answers are submitted when it reaches zero.`
                    : `${activeQuestions.length} questions in 20 minutes. The clock starts when you press Start. This is practice, so it does not change your band.`,
                action: mode === "full" ? "Start test" : `Start passage ${activePassageIdx + 1}`,
                onStart: () => setStarted(true),
              })}
        />
      ) : (
        <div id={ANSWER_SHEET_ID} tabIndex={-1} className="space-y-4 outline-none">
          {/* Passage Tabs */}
          <div className="flex flex-wrap items-center gap-2">
            {test.passages.map((p, idx) => {
              const pAnswered = p.questions.filter((q) => (answers[String(q.number)] || "").trim().length > 0).length;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    if (mode === "part") return switchTo("part", idx);
                    setActivePassageIdx(idx);
                    setEvidenceParaKey(null);
                  }}
                  className={`px-4 py-2 rounded-lg text-sm font-semibold cursor-pointer ${
                    activePassageIdx === idx
                      ? "bg-indigo-600 text-white"
                      : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  Passage {idx + 1} ({pAnswered}/{p.questions.length})
                </button>
              );
            })}
          </div>

          {/* True Independently-Scrollable Split-Screen CBT Layout */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <article className="lg:col-span-7 rounded-2xl bg-white border border-slate-200 p-6 space-y-4 lg:h-[66vh] overflow-y-auto shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 sticky top-0 bg-white/95 backdrop-blur-xs z-10">
                <h2 className="text-lg font-bold text-slate-900">{passage.title}</h2>
                <span className="text-xs text-slate-500">
                  Select text to highlight it. Click a paragraph letter to tint it.
                </span>
              </div>

              <div className="space-y-4">
                {passage.paragraphs.map((para) => {
                  const key = `${passage.id}-${para.label}`;
                  const isParaMarked = !!paraHighlights[key];
                  const isEvidenceTarget = evidenceParaKey === key;
                  const phrases = phraseHighlights[key] || [];
                  return (
                    <div
                      id={`reading-para-${key}`}
                      key={para.label}
                      onMouseUp={() => handleParagraphMouseUp(key)}
                      className={`p-3.5 rounded-xl transition-colors leading-7 text-[15.5px] ${
                        isEvidenceTarget
                          ? "bg-indigo-50/90 border-2 border-indigo-500 text-slate-900 shadow-xs"
                          : isParaMarked
                          ? "bg-amber-50/80 border border-amber-300 text-slate-900"
                          : "hover:bg-slate-50/70 text-slate-800 border border-transparent"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setParaHighlights((h) => ({ ...h, [key]: !h[key] }))}
                        title={`Toggle paragraph ${para.label} highlight`}
                        className="inline-block font-bold text-indigo-700 bg-indigo-50 hover:bg-indigo-100 px-1.5 py-0.5 rounded mr-2 text-xs align-middle cursor-pointer"
                      >
                        [{para.label}]
                      </button>
                      {isEvidenceTarget && (
                        <span className="inline-block text-xs font-bold bg-indigo-600 text-white px-2 py-0.5 rounded-full mr-2 align-middle">
                          Evidence
                        </span>
                      )}
                      <span>{renderWithHighlights(para.text, phrases)}</span>
                    </div>
                  );
                })}
              </div>
            </article>

            <div className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 p-5 space-y-4 lg:h-[66vh] overflow-y-auto shadow-xs">
              {passage.questions.map((q) => {
                const val = answers[String(q.number)] || "";
                const isFlagged = !!flagged[q.number];
                const graded = resultMap.get(q.number);
                const citedPara = graded ? extractCitedParagraph(graded.explanation) : null;
                const limitHint = q.options.length === 0 ? extractWordLimitHint(q.prompt) : null;
                return (
                  <div
                    id={`reading-q-${q.number}`}
                    key={q.number}
                    className={`rounded-xl border p-4 space-y-2.5 ${
                      graded
                        ? graded.is_correct
                          ? "border-emerald-300 bg-emerald-50/40"
                          : "border-rose-300 bg-rose-50/40"
                        : isFlagged
                        ? "border-amber-300 bg-amber-50/30"
                        : "border-slate-200 bg-slate-50/50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-bold text-indigo-700">Question {q.number}</span>
                        <span className="rounded-full bg-white border border-slate-200 px-2 py-0.5 text-xs font-semibold text-slate-600 capitalize">
                          {questionTypeLabel(q.type)}
                        </span>
                      </div>
                      {!result && (
                        <button
                          type="button"
                          onClick={() => setFlagged((f) => ({ ...f, [q.number]: !f[q.number] }))}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 pointer-coarse:min-h-11 pointer-coarse:px-3 rounded text-xs font-semibold cursor-pointer ${
                            isFlagged
                              ? "bg-amber-100 text-amber-800"
                              : "text-slate-500 hover:text-slate-700 hover:bg-slate-100"
                          }`}
                          title="Flag question for review"
                        >
                          <Flag className="h-3 w-3" />
                          {isFlagged ? "Flagged" : "Flag"}
                        </button>
                      )}
                    </div>
                    <p className="text-sm font-medium text-slate-900 leading-snug">{q.prompt}</p>

                    {q.options.length > 0 ? (
                      <div className="space-y-1.5">
                        {q.options.map((opt) => (
                          <label
                            key={opt}
                            className={`flex items-center gap-2.5 pointer-coarse:min-h-11 rounded-lg border px-3 py-2 text-xs cursor-pointer transition-colors ${
                              val === opt
                                ? "border-indigo-500 bg-indigo-50 text-indigo-900 font-semibold"
                                : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                            }`}
                          >
                            <input
                              type="radio"
                              name={`q-${q.number}`}
                              value={opt}
                              disabled={!!result}
                              checked={val === opt}
                              onChange={(e) => setAnswers((a) => ({ ...a, [String(q.number)]: e.target.value }))}
                              className="accent-indigo-600"
                            />
                            <span>{opt}</span>
                          </label>
                        ))}
                      </div>
                    ) : (
                      <div className="space-y-1.5">
                        <div className="inline-flex items-center gap-1 rounded-md bg-amber-50 border border-amber-200 px-2 py-0.5 text-xs font-bold text-amber-800">
                          Word Limit: {limitHint || "CHECK PROMPT INSTRUCTION"}
                        </div>
                        <input
                          type="text"
                          disabled={!!result}
                          aria-label={`Answer to question ${q.number}`}
                          autoComplete="off"
                          autoCorrect="off"
                          autoCapitalize="off"
                          spellCheck={false}
                          value={val}
                          onChange={(e) => setAnswers((a) => ({ ...a, [String(q.number)]: e.target.value }))}
                          placeholder={limitHint ? `Type exact answer (${limitHint})...` : "Type your exact answer..."}
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                        />
                      </div>
                    )}

                    {graded && (
                      <div className="pt-2 border-t border-slate-200/70 text-xs space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 font-semibold">
                            {graded.is_correct ? (
                              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                            ) : (
                              <XCircle className="h-4 w-4 text-rose-600" />
                            )}
                            <span className={graded.is_correct ? "text-emerald-800" : "text-rose-800"}>
                              Accepted: {graded.accepted_answers?.[0] ?? "—"}
                            </span>
                          </div>
                          {citedPara && (
                            <button
                              type="button"
                              onClick={() => handleJumpToEvidence(passage.id, citedPara)}
                              className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 hover:text-indigo-900 bg-indigo-50 hover:bg-indigo-100 px-2 py-0.5 rounded cursor-pointer"
                            >
                              <BookOpen className="h-3 w-3" /> Jump to Paragraph {citedPara}
                            </button>
                          )}
                        </div>
                        {!graded.is_correct && (
                          <div className="text-rose-700">
                            Your answer: <span className="font-semibold">{graded.user_answer || "(Blank)"}</span>
                          </div>
                        )}
                        <p className="text-slate-600 leading-relaxed">{graded.explanation}</p>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Interactive Question Navigator Palette (Answered / Flagged / Unanswered / Graded) */}
          <div className="rounded-xl bg-white border border-slate-200 px-4 py-3 space-y-2 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span className="font-semibold text-slate-700">Question Navigator (Click to jump)</span>
              <div className="flex items-center gap-3">
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-xs bg-indigo-600" /> Answered
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-xs bg-amber-400" /> Flagged
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-2.5 w-2.5 rounded-xs bg-slate-200" /> Unanswered
                </span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {activeQuestions.map((q) => {
                const filled = (answers[String(q.number)] || "").trim().length > 0;
                const isFlagged = !!flagged[q.number];
                const graded = resultMap.get(q.number);
                return (
                  <button
                    key={q.number}
                    type="button"
                    onClick={() => handleJumpToQuestion(q.number)}
                    className={`relative h-7 w-7 pointer-coarse:h-11 pointer-coarse:w-11 rounded-md text-xs font-bold flex items-center justify-center tabular-nums cursor-pointer transition-transform ${
                      graded
                        ? graded.is_correct
                          ? "bg-emerald-600 text-white"
                          : "bg-rose-600 text-white"
                        : filled
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    } ${isFlagged && !graded ? "ring-2 ring-amber-400 ring-offset-1" : ""}`}
                    title={`Jump to Question ${q.number}${isFlagged ? " (Flagged)" : ""}`}
                  >
                    {q.number}
                    {isFlagged && !graded && (
                      <span className="absolute -top-1 -right-1 h-2 w-2 rounded-full bg-amber-500" />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
