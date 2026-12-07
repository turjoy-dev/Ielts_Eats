"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Award,
  BookOpenCheck,
  Brain,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Flame,
  Languages,
  Loader2,
  PenTool,
  RefreshCw,
  Send,
  SlidersHorizontal,
  Sparkles,
  Volume2,
  XCircle,
} from "lucide-react";
import {
  FlipFlashcard3D,
  MemoryCurve137Banner,
  OrbitalProgressRing3D,
  Tilt3DCard,
  speakWordPronunciation,
} from "@/components/VocabCourse3D";
import {
  api,
  type VocabCourseClozeGenerated,
  type VocabCourseClozeResult,
  type VocabCourseDayDetail,
  type VocabCourseOverview,
  type VocabCourseParagraphEvaluation,
  type VocabCourseReviewQueue,
  type VocabCourseWordCard,
} from "@/lib/api";

const BAND_CHOICES = [7.0, 7.5, 8.0, 8.5, 9.0] as const;
const TARGET_WORD_PRESETS = [300, 500, 1000, 2500, 5000] as const;

function countWords(text: string): number {
  const m = text.trim().match(/[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*/g);
  return m ? m.length : 0;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function isWordUsedInText(term: string, text: string): boolean {
  const clean = term.trim().toLowerCase();
  if (!clean || !text.trim()) return false;
  const low = text.toLowerCase();
  if (clean.includes(" ")) return low.includes(clean);
  const stem = clean.length > 5 && clean.endsWith("e") ? clean.slice(0, -1) : clean;
  const rx = new RegExp(`\\b${escapeRegExp(stem)}(?:s|es|ed|d|ing|ly|ies|ied)?\\b`, "i");
  return rx.test(low);
}

export default function VocabCoursePage() {
  const [overview, setOverview] = useState<VocabCourseOverview | null>(null);
  const [selectedDay, setSelectedDay] = useState<number>(1);
  const [dayDetail, setDayDetail] = useState<VocabCourseDayDetail | null>(null);
  const [reviewQueue, setReviewQueue] = useState<VocabCourseReviewQueue | null>(null);
  const [activeTab, setActiveTab] = useState<"learn" | "cloze" | "review">("learn");

  // Setup configurator state
  const [showSetup, setShowSetup] = useState(false);
  const [goalBand, setGoalBand] = useState<number>(8.0);
  const [durationDays, setDurationDays] = useState<number>(14);
  const [targetTotalWords, setTargetTotalWords] = useState<number>(5000);
  const [settingUp, setSettingUp] = useState(false);

  // Tab 1: 3D Flip Deck state
  const [cardIndex, setCardIndex] = useState(0);
  const [showBangla, setShowBangla] = useState(true);
  const [markingBusy, setMarkingBusy] = useState(false);

  // Tab 2: Optionless 1-5 Paragraph Cloze state
  const [clozeSetCount, setClozeSetCount] = useState<number>(2);
  const [includePosHints, setIncludePosHints] = useState<boolean>(false);
  const [clozeData, setClozeData] = useState<VocabCourseClozeGenerated | null>(null);
  const [clozeAnswers, setClozeAnswers] = useState<Record<string, string>>({});
  const [clozeResult, setClozeResult] = useState<VocabCourseClozeResult | null>(null);
  const [clozeBusy, setClozeBusy] = useState(false);

  // Tab 3: Day 3 & Day 7 Re-Learn + Paragraph AI Examiner state
  const [reviewCycle, setReviewCycle] = useState<"day3" | "day7">("day3");
  const [selectedTargetIds, setSelectedTargetIds] = useState<number[]>([]);
  const [userParagraph, setUserParagraph] = useState("");
  const [paraEval, setParaEval] = useState<VocabCourseParagraphEvaluation | null>(null);
  const [paraBusy, setParaBusy] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const dayLoadSeqRef = useRef(0);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showTransientNotice = (msg: string, ms = 5000) => {
    setNotice(msg);
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    noticeTimerRef.current = setTimeout(() => {
      if (mountedRef.current) setNotice(null);
    }, ms);
  };

  const loadDayBundle = async (dayNum: number) => {
    const seq = ++dayLoadSeqRef.current;
    try {
      const [det, rq] = await Promise.all([
        api.getVocabCourseDay(dayNum),
        api.getVocabCourseReviewQueue(dayNum),
      ]);
      if (!mountedRef.current || seq !== dayLoadSeqRef.current) return;
      setDayDetail(det);
      setReviewQueue(rq);
      setCardIndex(0);
      setClozeData(null);
      setClozeAnswers({});
      setClozeResult(null);
      setParaEval(null);

      // Auto-select review cycle & top target words when due
      if (rq.day7.due && !rq.day3.due) {
        setReviewCycle("day7");
        setSelectedTargetIds(rq.day7.words.slice(0, 6).map((w) => w.vocab_id));
      } else if (rq.day3.due) {
        setReviewCycle("day3");
        setSelectedTargetIds(rq.day3.words.slice(0, 6).map((w) => w.vocab_id));
      } else {
        setSelectedTargetIds(det.words.slice(0, 5).map((w) => w.vocab_id));
      }
    } catch (err) {
      if (!mountedRef.current || seq !== dayLoadSeqRef.current) return;
      setError(err instanceof Error ? err.message : "Could not load day schedule");
    }
  };

  const loadOverview = async (keepSelectedDay = false) => {
    setError(null);
    try {
      const ov = await api.getVocabCourseOverview();
      if (!mountedRef.current) return;
      setOverview(ov);
      if (ov.has_active_plan && ov.plan) {
        setGoalBand(ov.plan.target_ielts_band);
        setDurationDays(ov.plan.duration_days);
        setTargetTotalWords(ov.plan.target_total_words);
        setShowSetup(false);
        const dayToLoad = keepSelectedDay
          ? Math.min(selectedDay, ov.plan.duration_days)
          : ov.plan.current_day;
        setSelectedDay(dayToLoad);
        await loadDayBundle(dayToLoad);
      } else {
        setShowSetup(true);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof Error ? err.message : "Could not connect to Vocab Course API");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    void loadOverview(false);
    return () => {
      mountedRef.current = false;
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSelectDay = async (dayNum: number) => {
    setSelectedDay(dayNum);
    setError(null);
    await loadDayBundle(dayNum);
  };

  const handleSetupCourse = async () => {
    if (settingUp) return;
    setSettingUp(true);
    setError(null);
    setNotice(null);
    try {
      const ov = await api.setupVocabCourse({
        target_ielts_band: goalBand,
        duration_days: durationDays,
        target_total_words: targetTotalWords,
      });
      if (!mountedRef.current) return;
      setOverview(ov);
      setShowSetup(false);
      setSelectedDay(1);
      setActiveTab("learn");
      await loadDayBundle(1);
      if (!mountedRef.current) return;
      showTransientNotice(
        `Activated your ${durationDays}-Day 1–3–7 Mastery Course (${ov.plan?.words_per_day} target words/day, Goal Band ${goalBand.toFixed(1)})!`,
        5000
      );
    } catch (err) {
      if (mountedRef.current) setError(err instanceof Error ? err.message : "Course setup failed");
    } finally {
      if (mountedRef.current) setSettingUp(false);
    }
  };

  const handleToggleLearned = async (vocabId: number, nextLearned: boolean) => {
    if (markingBusy) return;
    setMarkingBusy(true);
    setError(null);
    try {
      await api.markVocabCourseLearned(selectedDay, [vocabId], nextLearned);
      const [ov, det] = await Promise.all([
        api.getVocabCourseOverview(),
        api.getVocabCourseDay(selectedDay),
      ]);
      if (!mountedRef.current) return;
      setOverview(ov);
      setDayDetail(det);
    } catch (err) {
      if (mountedRef.current) setError(err instanceof Error ? err.message : "Could not update learned status");
    } finally {
      if (mountedRef.current) setMarkingBusy(false);
    }
  };

  const handleMarkBatchLearned = async () => {
    if (!dayDetail || dayDetail.words.length === 0) return;
    const unlearnedIds = dayDetail.words.filter((w) => !w.learned).map((w) => w.vocab_id);
    if (unlearnedIds.length === 0) return;
    setMarkingBusy(true);
    setError(null);
    try {
      const BATCH_SIZE = 300;
      for (let i = 0; i < unlearnedIds.length; i += BATCH_SIZE) {
        await api.markVocabCourseLearned(selectedDay, unlearnedIds.slice(i, i + BATCH_SIZE), true);
      }
      const [ov, det] = await Promise.all([
        api.getVocabCourseOverview(),
        api.getVocabCourseDay(selectedDay),
      ]);
      if (!mountedRef.current) return;
      setOverview(ov);
      setDayDetail(det);
      showTransientNotice(
        `Marked ${unlearnedIds.length} words learned — ready for your 24h Optionless Cloze Arena!`,
        4000
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not mark batch learned");
    } finally {
      if (mountedRef.current) setMarkingBusy(false);
    }
  };

  const handleGenerateCloze = async () => {
    setClozeBusy(true);
    setError(null);
    setClozeResult(null);
    try {
      const gen = await api.generateVocabCourseCloze(selectedDay, clozeSetCount, includePosHints);
      setClozeData(gen);
      setClozeAnswers({});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate optionless Cloze");
    } finally {
      setClozeBusy(false);
    }
  };

  const handleSubmitCloze = async () => {
    if (!clozeData) return;
    setClozeBusy(true);
    setError(null);
    try {
      const res = await api.submitVocabCourseCloze(selectedDay, clozeData.cloze_set_id, clozeAnswers);
      setClozeResult(res);
      const [ov, det, rq] = await Promise.all([
        api.getVocabCourseOverview(),
        api.getVocabCourseDay(selectedDay),
        api.getVocabCourseReviewQueue(selectedDay),
      ]);
      setOverview(ov);
      setDayDetail(det);
      setReviewQueue(rq);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not grade Cloze answers");
    } finally {
      setClozeBusy(false);
    }
  };

  const activeReviewBucket = useMemo(() => {
    if (!reviewQueue) return null;
    return reviewCycle === "day3" ? reviewQueue.day3 : reviewQueue.day7;
  }, [reviewQueue, reviewCycle]);

  const activeReviewWords: VocabCourseWordCard[] = useMemo(
    () => activeReviewBucket?.words || [],
    [activeReviewBucket]
  );

  const selectedReviewWordCards = useMemo(() => {
    const idSet = new Set(selectedTargetIds);
    return activeReviewWords.filter((w) => idSet.has(w.vocab_id));
  }, [activeReviewWords, selectedTargetIds]);

  const handleSwitchReviewCycle = (cycle: "day3" | "day7") => {
    setReviewCycle(cycle);
    setParaEval(null);
    const words = cycle === "day3" ? reviewQueue?.day3.words || [] : reviewQueue?.day7.words || [];
    setSelectedTargetIds(words.slice(0, 6).map((w) => w.vocab_id));
  };

  const toggleTargetWordChip = (vid: number) => {
    setSelectedTargetIds((prev) =>
      prev.includes(vid) ? prev.filter((id) => id !== vid) : [...prev, vid].slice(0, 12)
    );
  };

  const handleEvaluateParagraph = async () => {
    if (selectedTargetIds.length === 0) {
      setError("Select at least 1 target word chip to audit in your paragraph.");
      return;
    }
    const wc = countWords(userParagraph);
    if (wc < 20) {
      setError(`Paragraph too short (${wc} words). Write at least 20 words for an accurate IELTS audit.`);
      return;
    }
    setParaBusy(true);
    setError(null);
    try {
      const ev = await api.evaluateVocabCourseParagraph({
        day_number: selectedDay,
        review_cycle: reviewCycle,
        target_vocab_ids: selectedTargetIds,
        user_paragraph: userParagraph,
      });
      setParaEval(ev);
      const [ov, rq] = await Promise.all([
        api.getVocabCourseOverview(),
        api.getVocabCourseReviewQueue(selectedDay),
      ]);
      setOverview(ov);
      setReviewQueue(rq);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Paragraph evaluation failed");
    } finally {
      setParaBusy(false);
    }
  };

  const liveWordsPerDay = Math.ceil(targetTotalWords / Math.max(7, durationDays));
  const availableInDb = overview?.available_in_db ?? 0;
  const plan = overview?.plan || null;
  const schedule = overview?.schedule || [];
  const currentCard = dayDetail?.words[cardIndex] || null;
  const paraWordCount = countWords(userParagraph);

  const clozeResultByIndex = useMemo(() => {
    const map = new Map<number, VocabCourseClozeResult["results"][number]>();
    if (clozeResult) {
      for (const r of clozeResult.results) map.set(r.index, r);
    }
    return map;
  }, [clozeResult]);

  const posHintByIndex = useMemo(() => {
    const map = new Map<number, string | null>();
    if (clozeData) {
      for (const b of clozeData.blanks) map.set(b.index, b.pos);
    }
    return map;
  }, [clozeData]);

  const renderInlineClozeParagraph = (text: string) => {
    const parts = text.split(/(___\d+___)/g);
    return parts.map((segment, i) => {
      const m = segment.match(/^___(\d+)___$/);
      if (!m) return <span key={i}>{segment}</span>;
      const blankNum = Number(m[1]);
      const key = String(blankNum);
      const val = clozeAnswers[key] || "";
      const graded = clozeResultByIndex.get(blankNum);
      const posHint = posHintByIndex.get(blankNum);

      return (
        <span key={i} className="inline-flex flex-wrap items-baseline gap-1 mx-1 my-1 align-baseline max-w-full">
          <span className="text-[10px] font-extrabold text-indigo-600">#{blankNum}</span>
          <input
            type="text"
            aria-label={`Blank ${blankNum}`}
            disabled={Boolean(clozeResult)}
            value={val}
            onChange={(e) => setClozeAnswers((prev) => ({ ...prev, [key]: e.target.value }))}
            placeholder={posHint ? `${posHint}...` : "type word..."}
            autoComplete="off"
            spellCheck={false}
            className={`w-36 sm:w-40 max-w-full rounded-lg border px-2.5 py-1 text-sm font-semibold transition focus:outline-none focus:ring-2 ${
              graded
                ? graded.is_correct
                  ? "border-emerald-500 bg-emerald-50 text-emerald-900"
                  : "border-rose-400 bg-rose-50 text-rose-900 line-through"
                : "border-indigo-300 bg-white text-slate-900 focus:ring-indigo-500 shadow-2xs"
            }`}
          />
          {graded && !graded.is_correct && (
            <span className="inline-flex flex-wrap items-center gap-1 rounded-md bg-emerald-100 border border-emerald-300 px-2 py-0.5 text-xs font-bold text-emerald-900 break-words max-w-full">
              {graded.expected_term}
              <span className="font-normal text-emerald-800">({graded.bn_meaning})</span>
            </span>
          )}
        </span>
      );
    });
  };

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse pb-10" role="status" aria-label="Loading 1-3-7 Vocabulary Course Studio">
        <div className="h-52 rounded-3xl bg-slate-900/85" />
        <div className="h-20 rounded-2xl bg-white border border-slate-200" />
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 h-80 rounded-3xl bg-white border border-slate-200" />
          <div className="lg:col-span-5 h-80 rounded-3xl bg-white border border-slate-200" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-10">
      {/* 3D Animated Glassmorphic Hero + Orbital Ring */}
      <section className="relative overflow-hidden rounded-3xl vocab-3d-hero-glass text-white p-6 sm:p-7">
        {/* Ambient GPU-animated floating orbs */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-16 -right-12 h-56 w-56 rounded-full bg-indigo-500/30 blur-3xl animate-orb-a"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-20 -left-10 h-60 w-60 rounded-full bg-emerald-400/20 blur-3xl animate-orb-b"
        />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div className="space-y-3 max-w-2xl">
            <div className="inline-flex items-center gap-2 rounded-full bg-white/10 border border-white/20 px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-sky-200">
              <Sparkles className="h-3.5 w-3.5 text-amber-300" />
              1–3–7 Scientific Active Recall Engine • Bangla + Band 9 IELTS
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight leading-tight">
              7–30 Day Vocabulary &amp; Paragraph Mastery Course
            </h1>
            <p className="text-sm text-indigo-100/90 leading-relaxed">
              Learn today&apos;s Band 8–9 words in 3D, prove recall in <strong>optionless 24h IELTS paragraphs</strong>, and cement permanent fluency with <strong>Day 3 &amp; Day 7 AI-graded paragraph writing</strong>.
            </p>

            {/* Honest DB Inventory vs 5,000-Word Mastery Bar */}
            <div className="pt-1 space-y-1.5 max-w-lg">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-indigo-200 tabular-nums">
                  Verified Bank in <code className="font-mono text-white">data/vocab.db</code>:{" "}
                  <strong className="text-emerald-300">{availableInDb.toLocaleString()}</strong> / 5,000 target capacity
                </span>
                {plan && (
                  <span className="font-bold text-sky-300 tabular-nums">
                    {overview?.summary.learned_words || 0} / {plan.assigned_total_words} learned
                  </span>
                )}
              </div>
              <div className="h-2 w-full rounded-full bg-white/15 overflow-hidden">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-sky-400 via-indigo-400 to-emerald-400 transition-all duration-500"
                  style={{ width: `${Math.max(4, Math.min(100, Math.round((availableInDb / 5000) * 100)))}%` }}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button
                type="button"
                onClick={() => setShowSetup((v) => !v)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-white text-slate-900 px-4 py-2 text-xs font-bold hover:bg-indigo-50 transition shadow-md cursor-pointer"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-indigo-600" />
                {plan ? (showSetup ? "Hide Course Configurator" : "Reconfigure 7–30 Day Goal") : "Configure Your Course"}
              </button>
              <button
                type="button"
                onClick={() => loadOverview(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-white/10 border border-white/20 px-3.5 py-2 text-xs font-semibold text-white hover:bg-white/20 transition cursor-pointer"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Sync Live Progress
              </button>
            </div>
          </div>

          {/* 3D Orbital Progress Ring */}
          <div className="flex items-center gap-5 self-center lg:self-auto">
            <OrbitalProgressRing3D
              currentDay={plan ? selectedDay : 1}
              durationDays={plan ? plan.duration_days : durationDays}
              targetBand={plan ? plan.target_ielts_band : goalBand}
              learnedWords={overview?.summary.learned_words || 0}
              assignedTotal={plan ? plan.assigned_total_words : Math.min(targetTotalWords, availableInDb)}
            />
          </div>
        </div>
      </section>

      {/* Hero Course Configurator (3D Tilt Elevated Card) */}
      {showSetup && (
        <Tilt3DCard maxTilt={4} className="vocab-3d-glass border border-indigo-200/80 p-6">
          <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900 flex items-center gap-2">
                  <CalendarDays className="h-5 w-5 text-indigo-600" />
                  Design Your 1–3–7 Active Recall Course
                </h2>
                <p className="text-xs text-slate-600">
                  Choose your target IELTS Band and duration (7–30 days). Words split evenly across days with automatic 3rd-day &amp; 7th-day paragraph mastery checks.
                </p>
              </div>
              <div className="rounded-2xl bg-gradient-to-r from-indigo-600 to-violet-600 text-white px-4 py-2.5 text-right shadow-md">
                <div className="text-[10px] font-bold uppercase tracking-wider text-indigo-100">Live Daily Quota</div>
                <div className="text-lg font-extrabold tabular-nums">
                  {liveWordsPerDay.toLocaleString()} Words / Day
                </div>
                <div className="text-[10px] text-indigo-100">1–3–7 Active Recall &amp; Paragraph Schedule</div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
              {/* Target IELTS Band */}
              <div className="rounded-xl bg-white/80 border border-slate-200 p-4 space-y-2.5">
                <div className="text-xs font-bold text-slate-800">1. Target IELTS Band</div>
                <div className="flex flex-wrap gap-1.5">
                  {BAND_CHOICES.map((b) => (
                    <button
                      key={b}
                      type="button"
                      onClick={() => setGoalBand(b)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold tabular-nums cursor-pointer transition ${
                        goalBand === b
                          ? "bg-indigo-600 text-white shadow-sm"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      Band {b.toFixed(1)}
                    </button>
                  ))}
                </div>
              </div>

              {/* Duration Slider (7 -> 30 Days) */}
              <div className="rounded-xl bg-white/80 border border-slate-200 p-4 space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800">
                  <span>2. Course Duration</span>
                  <span className="text-indigo-700 tabular-nums">
                    {durationDays} Days ({durationDays === 7 ? "1 Week" : durationDays === 30 ? "1 Month" : `${Math.round((durationDays / 7) * 10) / 10} Weeks`})
                  </span>
                </div>
                <input
                  type="range"
                  min={7}
                  max={30}
                  step={1}
                  value={durationDays}
                  onChange={(e) => setDurationDays(Number(e.target.value))}
                  className="w-full accent-indigo-600 cursor-pointer"
                />
                <div className="flex justify-between text-[10px] font-semibold text-slate-500">
                  <span>7 Days (Sprint)</span>
                  <span>14 Days</span>
                  <span>21 Days</span>
                  <span>30 Days (Mastery)</span>
                </div>
              </div>

              {/* Target Words Selector */}
              <div className="rounded-xl bg-white/80 border border-slate-200 p-4 space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800">
                  <span>3. Target Word Goal</span>
                  <span className="text-emerald-700 tabular-nums">{targetTotalWords.toLocaleString()} words</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {TARGET_WORD_PRESETS.map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setTargetTotalWords(n)}
                      className={`px-2.5 py-1.5 rounded-lg text-xs font-bold tabular-nums cursor-pointer transition ${
                        targetTotalWords === n
                          ? "bg-slate-900 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      {n.toLocaleString()}
                    </button>
                  ))}
                </div>
                <p className="text-[11px] text-slate-500">
                  Assigns all {Math.min(targetTotalWords, availableInDb).toLocaleString()} verified DB words immediately and expands automatically as more shards load.
                </p>
              </div>
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                disabled={settingUp}
                onClick={handleSetupCourse}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-6 py-3 text-sm font-bold text-white hover:from-indigo-700 hover:to-violet-700 shadow-lg disabled:opacity-50 cursor-pointer"
              >
                {settingUp ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                {settingUp ? "Generating 1–3–7 Schedule..." : `Start ${durationDays}-Day Active Recall Course`}
              </button>
            </div>
          </div>
        </Tilt3DCard>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Active Course Workspace */}
      {plan && dayDetail && (
        <>
          {/* Interactive Day 1 -> Day N Timeline */}
          <section className="rounded-2xl vocab-3d-glass border border-slate-200 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-extrabold uppercase tracking-wider text-slate-700">
                Interactive Day 1 → Day {plan.duration_days} Timeline (Click any Day to inspect its 1–3–7 tasks)
              </div>
              <div className="flex flex-wrap items-center gap-3 text-[11px] font-semibold text-slate-600">
                <span className="inline-flex items-center gap-1">
                  <span className="h-2 w-2 rounded-full bg-emerald-500" /> Learned / Mastered
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="px-1.5 py-0.2 rounded bg-amber-100 text-amber-800 text-[10px]">D3</span> 3rd-Day Write
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="px-1.5 py-0.2 rounded bg-violet-100 text-violet-800 text-[10px]">D7</span> 7th-Day Mastery
                </span>
              </div>
            </div>

            <div className="flex gap-2 overflow-x-auto pb-1">
              {schedule.map((d) => {
                const isSelected = d.day_number === selectedDay;
                const isDone =
                  d.stage1_new_words_count > 0 && d.stage1_learned_count >= d.stage1_new_words_count;
                const isCurrent = d.day_number === plan.current_day;
                return (
                  <button
                    key={d.day_number}
                    type="button"
                    onClick={() => handleSelectDay(d.day_number)}
                    className={`shrink-0 w-24 rounded-xl border p-2.5 text-left transition-all cursor-pointer ${
                      isSelected
                        ? "bg-slate-900 text-white border-slate-900 shadow-md -translate-y-0.5"
                        : isDone
                        ? "bg-emerald-50/70 text-emerald-950 border-emerald-200 hover:border-emerald-400"
                        : "bg-white text-slate-800 border-slate-200 hover:border-indigo-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-extrabold tabular-nums">Day {d.day_number}</span>
                      {isDone ? (
                        <CheckCircle2 className={`h-3.5 w-3.5 ${isSelected ? "text-emerald-400" : "text-emerald-600"}`} />
                      ) : isCurrent ? (
                        <span className="h-2 w-2 rounded-full bg-indigo-500" />
                      ) : null}
                    </div>
                    <div className={`text-[10px] mt-1 tabular-nums ${isSelected ? "text-slate-300" : "text-slate-500"}`}>
                      {d.stage1_learned_count}/{d.stage1_new_words_count} learned
                    </div>
                    <div className="flex items-center gap-1 mt-1.5 min-h-[16px]">
                      {d.stage3_day3_source_day && (
                        <span className="px-1.5 py-0.2 rounded bg-amber-100 text-amber-900 text-[9px] font-extrabold">
                          D3→{d.stage3_day3_source_day}
                        </span>
                      )}
                      {d.stage4_day7_source_day && (
                        <span className="px-1.5 py-0.2 rounded bg-violet-100 text-violet-900 text-[9px] font-extrabold">
                          D7→{d.stage4_day7_source_day}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {/* 1-3-7 Memory Curve Mission Deck */}
          <MemoryCurve137Banner
            selectedDay={selectedDay}
            day3Source={dayDetail.day3_source_day}
            day7Source={dayDetail.day7_source_day}
            activeTab={activeTab}
            activeReviewCycle={reviewCycle}
            onSelectTab={setActiveTab}
            onSelectReviewCycle={handleSwitchReviewCycle}
          />

          {/* Main 3-Tab Course Navigation */}
          <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3">
            <button
              type="button"
              onClick={() => setActiveTab("learn")}
              className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                activeTab === "learn"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <BookOpenCheck className="h-4 w-4" />
              Tab 1: Learn Day {selectedDay} Words ({dayDetail.learned_count}/{dayDetail.total_words})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("cloze")}
              className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                activeTab === "cloze"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Brain className="h-4 w-4" />
              Tab 2: 24h Optionless Cloze Arena (1–5 Sets)
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("review")}
              className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                activeTab === "review"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <PenTool className="h-4 w-4" />
              Tab 3: Day 3 &amp; Day 7 Re-Learn + AI Paragraph Examiner
            </button>
          </div>

          {/* ================= TAB 1: 3D FLIP FLASHCARD DECK ================= */}
          {activeTab === "learn" && (
            <section className="space-y-5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
                <div className="space-y-1 flex-1 max-w-md">
                  <div className="flex items-center justify-between text-xs font-bold text-slate-800 tabular-nums">
                    <span>Day {selectedDay} Learning Progress</span>
                    <span className="text-emerald-700">
                      Learned {dayDetail.learned_count} / {dayDetail.total_words} today
                    </span>
                  </div>
                  <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-indigo-600 to-emerald-500 transition-all duration-500"
                      style={{
                        width: `${
                          dayDetail.total_words > 0
                            ? Math.round((dayDetail.learned_count / dayDetail.total_words) * 100)
                            : 0
                        }%`,
                      }}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowBangla((v) => !v)}
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border cursor-pointer ${
                      showBangla
                        ? "bg-indigo-50 text-indigo-700 border-indigo-200"
                        : "bg-white text-slate-600 border-slate-200"
                    }`}
                  >
                    <Languages className="h-3.5 w-3.5" />
                    Bangla: {showBangla ? "ON" : "OFF"}
                  </button>
                  <button
                    type="button"
                    disabled={markingBusy || dayDetail.learned_count >= dayDetail.total_words}
                    onClick={handleMarkBatchLearned}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" /> Mark All Learned ({dayDetail.total_words - dayDetail.learned_count} left)
                  </button>
                </div>
              </div>

              {currentCard ? (
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
                  <div className="lg:col-span-8 space-y-4">
                    <FlipFlashcard3D
                      key={currentCard.vocab_id}
                      card={currentCard}
                      showBangla={showBangla}
                      busy={markingBusy}
                      onToggleLearned={handleToggleLearned}
                    />

                    <div className="flex items-center justify-between gap-3">
                      <button
                        type="button"
                        disabled={cardIndex <= 0}
                        onClick={() => setCardIndex((i) => Math.max(0, i - 1))}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-40 cursor-pointer"
                      >
                        <ChevronLeft className="h-4 w-4" /> Previous Word
                      </button>
                      <span className="text-xs font-bold text-slate-600 tabular-nums">
                        Card {cardIndex + 1} of {dayDetail.words.length}
                      </span>
                      <button
                        type="button"
                        disabled={cardIndex >= dayDetail.words.length - 1}
                        onClick={() => setCardIndex((i) => Math.min(dayDetail.words.length - 1, i + 1))}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-bold hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
                      >
                        Next Word <ChevronRight className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {/* Quick Word Stack Sidebar */}
                  <div className="lg:col-span-4 rounded-2xl vocab-3d-glass border border-slate-200 p-4 space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-700">
                        Day {selectedDay} Word Deck
                      </h3>
                      {dayDetail.learned_count > 0 && (
                        <button
                          type="button"
                          onClick={() => setActiveTab("cloze")}
                          className="text-[11px] font-bold text-indigo-600 hover:text-indigo-800 cursor-pointer"
                        >
                          Go to 24h Cloze →
                        </button>
                      )}
                    </div>
                    <div className="space-y-1.5 max-h-[340px] overflow-y-auto pr-1">
                      {dayDetail.words.map((w, idx) => (
                        <button
                          key={w.vocab_id}
                          type="button"
                          onClick={() => setCardIndex(idx)}
                          className={`w-full text-left rounded-xl border px-3 py-2 flex items-center justify-between gap-2 transition cursor-pointer ${
                            idx === cardIndex
                              ? "border-indigo-500 bg-indigo-50/80 ring-1 ring-indigo-500"
                              : "border-slate-200 bg-white hover:border-indigo-300"
                          }`}
                        >
                          <div className="min-w-0">
                            <div className="text-xs font-bold text-slate-900 truncate">{w.term}</div>
                            {showBangla && (
                              <div className="text-[11px] text-slate-500 truncate">{w.bn_meaning}</div>
                            )}
                          </div>
                          {w.learned ? (
                            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                          ) : (
                            <span className="text-[10px] font-semibold text-slate-400 shrink-0">#{idx + 1}</span>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                  No words assigned to Day {selectedDay}. Reconfigure your course plan above.
                </div>
              )}
            </section>
          )}

          {/* ================= TAB 2: 24H OPTIONLESS PARAGRAPH CLOZE ARENA ================= */}
          {activeTab === "cloze" && (
            <section className="space-y-5">
              <Tilt3DCard maxTilt={3} className="vocab-3d-glass border border-slate-200 p-5">
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-extrabold uppercase tracking-wider text-indigo-700 bg-indigo-50 px-2.5 py-0.5 rounded-full">
                      <Brain className="h-3.5 w-3.5" /> Strictly Optionless Active Recall (Zero Word Bank)
                    </div>
                    <h2 className="text-lg font-extrabold text-slate-900">
                      24h Paragraph Fill-in-the-Blanks Arena — Day {selectedDay}
                    </h2>
                    <p className="text-xs text-slate-600">
                      Tests ONLY words marked learned on Day {selectedDay} or within the last 24 hours ({dayDetail.learned_count} learned today). Type every word from pure memory!
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    <div className="flex items-center gap-1 rounded-xl bg-slate-100 p-1">
                      <span className="text-[11px] font-bold text-slate-600 px-2">Paragraphs:</span>
                      {[1, 2, 3, 4, 5].map((n) => (
                        <button
                          key={n}
                          type="button"
                          onClick={() => setClozeSetCount(n)}
                          className={`h-7 w-7 rounded-lg text-xs font-bold tabular-nums cursor-pointer ${
                            clozeSetCount === n
                              ? "bg-indigo-600 text-white shadow-xs"
                              : "text-slate-700 hover:bg-white"
                          }`}
                        >
                          {n}
                        </button>
                      ))}
                    </div>

                    <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={includePosHints}
                        onChange={(e) => setIncludePosHints(e.target.checked)}
                        className="rounded accent-indigo-600"
                      />
                      POS Hint
                    </label>

                    <button
                      type="button"
                      disabled={clozeBusy}
                      onClick={handleGenerateCloze}
                      className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-xs font-bold text-white hover:from-indigo-700 hover:to-violet-700 shadow-md disabled:opacity-50 cursor-pointer"
                    >
                      {clozeBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                      Generate {clozeSetCount} Optionless {clozeSetCount === 1 ? "Paragraph" : "Paragraphs"}
                    </button>
                  </div>
                </div>
              </Tilt3DCard>

              {clozeData && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                    <span className="font-semibold">
                      {clozeData.set_count} IELTS {clozeData.set_count === 1 ? "Paragraph" : "Paragraphs"} •{" "}
                      {clozeData.total_blanks} Optionless Blanks • Mode:{" "}
                      <span className="font-mono text-indigo-700">{clozeData.generation_mode}</span>
                    </span>
                    <span className="px-2.5 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200 font-bold text-[11px]">
                      Zero Options • Pure Memory Recall
                    </span>
                  </div>

                  {clozeData.paragraphs.map((p) => (
                    <div
                      key={p.paragraph_index}
                      className="rounded-2xl bg-white border border-slate-200 p-6 shadow-xs space-y-2"
                    >
                      <div className="text-[11px] font-extrabold uppercase tracking-wider text-indigo-600">
                        Paragraph {p.paragraph_index}
                      </div>
                      <p className="text-[15px] leading-9 text-slate-800">
                        {renderInlineClozeParagraph(p.text)}
                      </p>
                    </div>
                  ))}

                  {!clozeResult && (
                    <div className="flex justify-end">
                      <button
                        type="button"
                        disabled={clozeBusy}
                        onClick={handleSubmitCloze}
                        className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-6 py-3 text-sm font-bold text-white hover:bg-emerald-700 shadow-md disabled:opacity-50 cursor-pointer"
                      >
                        {clozeBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                        Check &amp; Score Active Recall
                      </button>
                    </div>
                  )}

                  {/* Animated 3D Score Reveal Card */}
                  {clozeResult && (
                    <div className="animate-score-reveal-3d space-y-4">
                      <Tilt3DCard
                        maxTilt={5}
                        className="rounded-2xl bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 text-white p-6 border border-indigo-500/40 shadow-xl"
                      >
                        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                          <div className="space-y-1">
                            <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-emerald-300">
                              <Award className="h-4 w-4" /> 24h Optionless Active Recall Score
                            </div>
                            <div className="text-4xl font-extrabold tabular-nums">
                              {clozeResult.score_0_100.toFixed(0)}%
                              <span className="text-base font-semibold text-indigo-200 ml-2">
                                ({clozeResult.correct_count} / {clozeResult.total_blanks} recalled cleanly)
                              </span>
                            </div>
                            {clozeResult.missed_vocab_ids.length > 0 ? (
                              <div className="inline-flex items-center gap-1.5 mt-1 px-3 py-1 rounded-full bg-amber-500/20 border border-amber-400/40 text-amber-200 text-xs font-bold">
                                <Flame className="h-3.5 w-3.5" />
                                {clozeResult.missed_vocab_ids.length} missed word(s) automatically queued for Day 3 &amp; Day 7 Priority Re-Learn!
                              </div>
                            ) : (
                              <div className="inline-flex items-center gap-1.5 mt-1 px-3 py-1 rounded-full bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 text-xs font-bold">
                                <CheckCircle2 className="h-3.5 w-3.5" /> Perfect 100% Active Recall — All words marked Day 1 Mastered!
                              </div>
                            )}
                          </div>

                          <button
                            type="button"
                            onClick={handleGenerateCloze}
                            className="inline-flex items-center gap-2 rounded-xl bg-white text-slate-900 px-4 py-2.5 text-xs font-bold hover:bg-indigo-50 cursor-pointer self-start md:self-auto"
                          >
                            <RefreshCw className="h-3.5 w-3.5 text-indigo-600" /> New Optionless Set
                          </button>
                        </div>
                      </Tilt3DCard>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {clozeResult.results.map((r) => (
                          <div
                            key={r.index}
                            className={`rounded-xl border p-3.5 text-xs space-y-1 ${
                              r.is_correct
                                ? "bg-emerald-50/70 border-emerald-200"
                                : "bg-rose-50/70 border-rose-200"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-extrabold text-slate-900">
                                Blank #{r.index}: {r.expected_term}
                              </span>
                              {r.is_correct ? (
                                <span className="inline-flex items-center gap-1 font-bold text-emerald-700">
                                  <CheckCircle2 className="h-3.5 w-3.5" /> Correct
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 font-bold text-rose-700">
                                  <XCircle className="h-3.5 w-3.5" /> Missed (Typed: {r.user_answer || "blank"})
                                </span>
                              )}
                            </div>
                            <div className="text-slate-700 font-semibold">{r.bn_meaning}</div>
                            <div className="text-slate-500">{r.en_meaning}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* ================= TAB 3: DAY 3 & DAY 7 RE-LEARN + PARAGRAPH AI EXAMINER ================= */}
          {activeTab === "review" && reviewQueue && (
            <section className="space-y-6">
              {/* Cycle Switcher */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleSwitchReviewCycle("day3")}
                    className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer transition ${
                      reviewCycle === "day3"
                        ? "bg-amber-600 text-white shadow-sm"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    Day 3 Review{" "}
                    {reviewQueue.day3.source_day
                      ? `(Pulls Day ${reviewQueue.day3.source_day} • ${reviewQueue.day3.total_words} words)`
                      : "(Starts Day 3)"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSwitchReviewCycle("day7")}
                    className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer transition ${
                      reviewCycle === "day7"
                        ? "bg-violet-600 text-white shadow-sm"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    Day 7 Mastery Exam{" "}
                    {reviewQueue.day7.source_day
                      ? `(Pulls Day ${reviewQueue.day7.source_day} • ${reviewQueue.day7.total_words} words)`
                      : "(Starts Day 7)"}
                  </button>
                </div>

                {!activeReviewBucket?.due && (
                  <div className="flex items-center gap-2">
                    {selectedDay < 3 && (
                      <button
                        type="button"
                        onClick={() => handleSelectDay(3)}
                        className="text-xs font-bold text-indigo-600 hover:text-indigo-800 cursor-pointer"
                      >
                        Jump to Day 3 Preview →
                      </button>
                    )}
                    {selectedDay < 7 && plan.duration_days >= 7 && (
                      <button
                        type="button"
                        onClick={() => handleSelectDay(7)}
                        className="text-xs font-bold text-violet-600 hover:text-violet-800 cursor-pointer"
                      >
                        Jump to Day 7 Preview →
                      </button>
                    )}
                  </div>
                )}
              </div>

              {!activeReviewBucket?.due ? (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center space-y-2">
                  <CalendarDays className="h-8 w-8 text-indigo-400 mx-auto" />
                  <h3 className="font-bold text-slate-900">
                    {reviewCycle === "day3"
                      ? `Day 3 Re-Learn unlocks starting on Day 3 (currently viewing Day ${selectedDay})`
                      : `Day 7 Mastery Exam unlocks starting on Day 7 (currently viewing Day ${selectedDay})`}
                  </h3>
                  <p className="text-xs text-slate-500 max-w-md mx-auto">
                    Under the 1–3–7 curve, Day 1 words automatically return on Day 3 (for active paragraph practice) and Day 7 (for permanent mastery). Select Day 3 or Day 7 on the timeline above to test it now!
                  </p>
                </div>
              ) : (
                <>
                  {/* Step A: Quick Re-Learn 3D Mini-Card Carousel (Missed Words Highlighted First) */}
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-extrabold text-slate-900">
                        Step A — Quick Re-Learn (Day {activeReviewBucket.source_day} Words •{" "}
                        {activeReviewBucket.priority_missed_count} Priority Missed)
                      </h3>
                      <span className="text-xs text-slate-500">
                        Click cards to select/deselect target words for Step B below
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 max-h-72 overflow-y-auto pr-1">
                      {activeReviewWords.map((w) => {
                        const isPicked = selectedTargetIds.includes(w.vocab_id);
                        return (
                          <Tilt3DCard
                            key={w.vocab_id}
                            maxTilt={6}
                            className={`border p-4 cursor-pointer transition ${
                              w.priority_missed
                                ? "bg-amber-50/90 border-amber-300"
                                : isPicked
                                ? "bg-indigo-50/70 border-indigo-400"
                                : "bg-white border-slate-200"
                            }`}
                          >
                            <div
                              onClick={() => toggleTargetWordChip(w.vocab_id)}
                              className="space-y-2"
                            >
                              <div className="flex items-start justify-between gap-2">
                                <div>
                                  <div className="text-sm font-extrabold text-slate-900 flex items-center gap-1.5">
                                    {w.term}
                                    {isPicked && <CheckCircle2 className="h-3.5 w-3.5 text-indigo-600" />}
                                  </div>
                                  <div className="text-[11px] font-mono text-slate-500">{w.ipa} • {w.pos}</div>
                                </div>
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    speakWordPronunciation(w.term);
                                  }}
                                  className="p-1.5 rounded-lg bg-white/80 border border-slate-200 text-indigo-600 hover:bg-indigo-50 cursor-pointer"
                                  aria-label={`Pronounce ${w.term}`}
                                >
                                  <Volume2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                              {w.priority_missed && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-200 text-amber-950 text-[10px] font-extrabold">
                                  <Flame className="h-3 w-3" /> Missed in Cloze — Priority
                                </span>
                              )}
                              <div className="text-xs font-bold text-indigo-900">{w.bn_meaning}</div>
                              <div className="text-[11px] text-slate-600 line-clamp-2">{w.en_meaning}</div>
                            </div>
                          </Tilt3DCard>
                        );
                      })}
                    </div>
                  </div>

                  {/* Step B: Freehand Self-Written Paragraph Editor with Live Target Word Chips */}
                  <div className="rounded-2xl vocab-3d-glass border border-slate-200 p-6 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-extrabold text-slate-900">
                          Step B — Write Your Own IELTS Academic Paragraph ({reviewCycle === "day3" ? "Day 3 Practice" : "Day 7 Mastery Exam"})
                        </h3>
                        <p className="text-xs text-slate-600">
                          Use the target chips below naturally in a cohesive paragraph (min 20 words). Chips light up emerald green live as you type them!
                        </p>
                      </div>
                      <span
                        className={`px-3 py-1 rounded-full text-xs font-bold tabular-nums ${
                          paraWordCount >= 60
                            ? "bg-emerald-100 text-emerald-800"
                            : paraWordCount >= 20
                            ? "bg-indigo-100 text-indigo-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {paraWordCount} words {paraWordCount < 20 ? "(min 20)" : "✓"}
                      </span>
                    </div>

                    {/* Live Target Word Chips */}
                    <div className="flex flex-wrap gap-2">
                      {selectedReviewWordCards.map((w) => {
                        const usedLive = isWordUsedInText(w.term, userParagraph);
                        return (
                          <span
                            key={w.vocab_id}
                            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-bold border transition-all duration-300 ${
                              usedLive
                                ? "bg-emerald-600 text-white border-emerald-500 shadow-sm scale-[1.03]"
                                : "bg-white text-slate-700 border-slate-300"
                            }`}
                          >
                            {usedLive ? <Check className="h-3.5 w-3.5" /> : <span className="h-2 w-2 rounded-full bg-slate-300" />}
                            {w.term}
                            <span className={`text-[10px] font-normal ${usedLive ? "text-emerald-100" : "text-slate-400"}`}>
                              ({w.pos})
                            </span>
                          </span>
                        );
                      })}
                    </div>

                    <textarea
                      rows={6}
                      value={userParagraph}
                      onChange={(e) => setUserParagraph(e.target.value)}
                      placeholder="Write a cohesive IELTS Band 8–9 academic paragraph weaving in the target vocabulary words above..."
                      className="w-full rounded-xl border border-slate-300 bg-white p-4 text-[15px] leading-7 text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                    />

                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <span className="text-xs text-slate-500">
                        Audited word-by-word by your active AI Examiner (Gemini / Groq / OpenRouter / Local Ollama) with Bangla coaching.
                      </span>
                      <button
                        type="button"
                        disabled={paraBusy || paraWordCount < 20 || selectedTargetIds.length === 0}
                        onClick={handleEvaluateParagraph}
                        className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-bold text-white hover:from-indigo-700 hover:to-violet-700 shadow-md disabled:opacity-50 cursor-pointer"
                      >
                        {paraBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                        {paraBusy ? "Auditing Grammar & Lexical Usage..." : "Evaluate Paragraph with AI Examiner"}
                      </button>
                    </div>
                  </div>

                  {/* Step C: Animated 3D AI Examiner Scorecard */}
                  {paraEval && (
                    <div className="animate-score-reveal-3d space-y-5">
                      <Tilt3DCard
                        maxTilt={4}
                        className="rounded-2xl bg-gradient-to-r from-slate-900 via-indigo-950 to-violet-950 text-white p-6 border border-indigo-400/40 shadow-xl"
                      >
                        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                          <div className="space-y-1">
                            <div className="inline-flex items-center gap-1.5 text-xs font-bold px-2.5 py-0.5 rounded-full bg-white/15 text-sky-200">
                              <Sparkles className="h-3.5 w-3.5" />
                              {paraEval.evaluation_mode}
                            </div>
                            <h3 className="text-2xl font-extrabold tabular-nums">
                              Overall Score {paraEval.overall_score_0_100.toFixed(0)} / 100 • Estimated Band{" "}
                              {paraEval.estimated_band.toFixed(1)}
                            </h3>
                          </div>

                          <div className="grid grid-cols-3 gap-2.5 text-center">
                            <div className="rounded-xl bg-white/10 px-4 py-2.5">
                              <div className="text-[10px] text-indigo-200 uppercase font-bold">Overall</div>
                              <div className="text-xl font-extrabold tabular-nums">{paraEval.overall_score_0_100.toFixed(0)}%</div>
                            </div>
                            <div className="rounded-xl bg-white/10 px-4 py-2.5">
                              <div className="text-[10px] text-indigo-200 uppercase font-bold">Grammar</div>
                              <div className="text-xl font-extrabold tabular-nums">{paraEval.grammar_score.toFixed(0)}%</div>
                            </div>
                            <div className="rounded-xl bg-emerald-500/25 border border-emerald-400/40 px-4 py-2.5">
                              <div className="text-[10px] text-emerald-200 uppercase font-bold">IELTS Band</div>
                              <div className="text-xl font-extrabold text-emerald-300 tabular-nums">
                                {paraEval.estimated_band.toFixed(1)}
                              </div>
                            </div>
                          </div>
                        </div>
                      </Tilt3DCard>

                      {/* Word-by-Word Usage Audit Cards */}
                      <div className="space-y-3">
                        <h4 className="text-sm font-extrabold text-slate-900">Word-by-Word Lexical Usage Audit</h4>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                          {paraEval.word_usage_results.map((item) => {
                            const isOk = item.status === "correct";
                            const isMis = item.status === "misused";
                            return (
                              <div
                                key={item.vocab_id}
                                className={`rounded-2xl border p-4 space-y-2 text-xs ${
                                  isOk
                                    ? "bg-emerald-50/70 border-emerald-200"
                                    : isMis
                                    ? "bg-amber-50/80 border-amber-200"
                                    : "bg-rose-50/70 border-rose-200"
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div>
                                    <span className="text-sm font-extrabold text-slate-900">{item.term}</span>
                                    <span className="ml-2 text-slate-600 font-semibold">{item.bn_meaning}</span>
                                  </div>
                                  <span
                                    className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-extrabold uppercase text-[10px] ${
                                      isOk
                                        ? "bg-emerald-200 text-emerald-900"
                                        : isMis
                                        ? "bg-amber-200 text-amber-900"
                                        : "bg-rose-200 text-rose-900"
                                    }`}
                                  >
                                    {isOk ? (
                                      <>
                                        <CheckCircle2 className="h-3 w-3" /> Correct
                                      </>
                                    ) : isMis ? (
                                      <>
                                        <AlertTriangle className="h-3 w-3" /> Misused
                                      </>
                                    ) : (
                                      <>
                                        <XCircle className="h-3 w-3" /> Missing
                                      </>
                                    )}
                                  </span>
                                </div>
                                <p className="text-slate-700 leading-relaxed">{item.why_wrong_or_right}</p>
                                <div className="rounded-lg bg-white/90 border border-slate-200 p-2.5 text-slate-800">
                                  <span className="font-bold text-indigo-700">Correct Model Usage: </span>
                                  {item.correct_usage_example}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>

                      {/* Grammar Fixes + Band 9 Rewrite + Bangla Coach Tip */}
                      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                        <div className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
                          <h4 className="text-sm font-extrabold text-slate-900">
                            Grammar &amp; Register Fixes ({paraEval.grammar_corrections.length})
                          </h4>
                          {paraEval.grammar_corrections.length === 0 ? (
                            <p className="text-xs text-emerald-700 font-semibold">
                              Clean academic grammar &amp; register — no mechanical errors detected!
                            </p>
                          ) : (
                            <div className="space-y-2.5">
                              {paraEval.grammar_corrections.map((g, idx) => (
                                <div key={idx} className="rounded-xl bg-slate-50 border border-slate-200 p-3 text-xs space-y-1">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="text-rose-700 line-through font-semibold">{g.original}</span>
                                    <span className="text-slate-400">→</span>
                                    <span className="text-emerald-800 font-bold">{g.corrected}</span>
                                  </div>
                                  <div className="text-slate-600">{g.rule_explanation}</div>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="space-y-4">
                          <div className="rounded-2xl bg-indigo-50/70 border border-indigo-200 p-5 space-y-2">
                            <h4 className="text-sm font-extrabold text-indigo-950">Band 9 Polished Rewrite</h4>
                            <p className="text-sm text-slate-800 leading-7">{paraEval.band9_rewrite}</p>
                          </div>

                          <div className="rounded-2xl bg-emerald-50/80 border border-emerald-200 p-5 space-y-1.5">
                            <div className="text-xs font-extrabold uppercase tracking-wider text-emerald-800 flex items-center gap-1.5">
                              <Languages className="h-4 w-4" /> Bangla Coach Tip
                            </div>
                            <p className="text-sm font-medium text-emerald-950 leading-relaxed">
                              {paraEval.bangla_coach_tip}
                            </p>
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
