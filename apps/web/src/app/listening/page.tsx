"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Award,
  CheckCircle2,
  ChevronDown,
  Clock,
  Filter,
  Flag,
  Flame,
  Headphones,
  Layers,
  Loader2,
  Lock,
  Pause,
  Play,
  RotateCcw,
  Search,
  Send,
  Sparkles,
  Square,
  Timer,
  Volume2,
  XCircle,
} from "lucide-react";
import {
  api,
  type ListeningAudioManifest,
  type ListeningPoolType,
  type ListeningTestDetail,
  type ListeningTestSummary,
  type ObjectiveSubmitResult,
} from "@/lib/api";
import { ANSWER_SHEET_ID, TestStartCard } from "@/components/TestStartCard";
import { clearAttempt, attemptToReopen, loadAttempt, resumeSeconds, saveAttempt } from "@/lib/attemptDraft";

const REVIEW_WINDOW_SECONDS = 120; // Official 2026 CD-IELTS 2-minute final answer check

function splitIntoChunks(text: string): string[] {
  // Split long turns into sentence-level chunks to prevent Chrome/Edge >15s SpeechSynthesis silent cutoff
  const sentences = text.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [text];
  const chunks: string[] = [];
  for (const s of sentences) {
    const trimmed = s.trim();
    if (trimmed.length <= 160) {
      chunks.push(trimmed);
    } else {
      const parts = trimmed.split(/(?<=,|;|—)\s+/);
      chunks.push(...parts.filter((p) => p.trim().length > 0));
    }
  }
  return chunks;
}

function highlightEvidence(text: string, terms: string[]): React.ReactNode {
  const cleanTerms = Array.from(
    new Set(
      terms
        .map((t) => t.replace(/^[A-E]\.\s*/i, "").trim())
        .filter((t) => t.length >= 2)
    )
  );
  if (cleanTerms.length === 0) return text;

  const escaped = cleanTerms
    .sort((a, b) => b.length - a.length)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(${escaped.join("|")})`, "gi");
  const segments = text.split(regex);
  return segments.map((seg, i) =>
    i % 2 === 1 ? (
      <mark key={i} className="rounded bg-emerald-200/80 px-1 font-semibold text-emerald-950">
        {seg}
      </mark>
    ) : (
      <span key={i}>{seg}</span>
    )
  );
}

function questionTypeLabel(qType: string): string {
  switch (qType.toUpperCase()) {
    case "FILL_BLANK":
      return "Completion";
    case "MCQ":
      return "Multiple Choice";
    case "MATCHING":
      return "Matching";
    case "MAP_LABEL":
      return "Map / Plan Labelling";
    default:
      return qType;
  }
}

function groupRangeLabel(mockNum: number, pool: ListeningPoolType): string {
  const bucket = Math.floor((Math.max(1, mockNum) - 1) / 10);
  const start = bucket * 10 + 1;
  const end = start + 9;
  const prefix = pool === "practice_bank" ? "Practice" : "Mocks";
  return `${prefix} ${String(start).padStart(2, "0")}–${String(end).padStart(2, "0")}`;
}

export default function ListeningCbtPage() {
  const [activePool, setActivePool] = useState<ListeningPoolType>("full_mock");
  const [fullMockTests, setFullMockTests] = useState<ListeningTestSummary[]>([]);
  const [practiceTests, setPracticeTests] = useState<ListeningTestSummary[]>([]);
  const [test, setTest] = useState<ListeningTestDetail | null>(null);
  const [mode, setMode] = useState<"full" | "part">("full");
  const [activePart, setActivePart] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [flagged, setFlagged] = useState<Record<number, boolean>>({});

  // Searchable / Grouped Test Selector State
  const [selectorOpen, setSelectorOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const selectorRef = useRef<HTMLDivElement | null>(null);
  const selectorButtonRef = useRef<HTMLButtonElement | null>(null);
  /** Closing the list removes what had the focus, so hand it back to the button that opened it. */
  const refocusSelector = () => {
    if (selectorRef.current?.contains(document.activeElement)) selectorButtonRef.current?.focus();
  };

  // Audio Engine State
  const [isPlaying, setIsPlaying] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [activeSpeaker, setActiveSpeaker] = useState<string | null>(null);
  const [currentTurnIdx, setCurrentTurnIdx] = useState(0);
  const [playedParts, setPlayedParts] = useState<Record<number, boolean>>({});
  const [rate, setRate] = useState(1.0);
  const [ttsAvailable, setTtsAvailable] = useState(true);
  const [neuralAvailable, setNeuralAvailable] = useState(false);
  const [activeAudioEngine, setActiveAudioEngine] = useState<"edge_tts" | "web_speech_fallback">("web_speech_fallback");
  const [audioLoading, setAudioLoading] = useState(false);
  const [activeVoiceLabel, setActiveVoiceLabel] = useState<string | null>(null);

  // Exam Timer & Official 2026 CD-IELTS 2-Minute Review Window State
  const [secondsLeft, setSecondsLeft] = useState(1800);
  // The clock waits for Start, so a page that is only left open never submits anything.
  const [started, setStarted] = useState(false);
  const [inFinalReview, setInFinalReview] = useState(false);
  const [reviewSecondsLeft, setReviewSecondsLeft] = useState(REVIEW_WINDOW_SECONDS);
  const [showTranscript, setShowTranscript] = useState(false);
  const [result, setResult] = useState<ObjectiveSubmitResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const playingRef = useRef(false);
  const pausedRef = useRef(false);
  const playSessionIdRef = useRef(0);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const audioElRef = useRef<HTMLAudioElement | null>(null);
  const manifestCacheRef = useRef<Map<string, ListeningAudioManifest>>(new Map());
  const keepAliveRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const loadSeqRef = useRef(0);
  const submittingRef = useRef(false);
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const hasBrowserTts = () =>
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    Boolean(window.speechSynthesis) &&
    typeof SpeechSynthesisUtterance !== "undefined";

  const clearKeepAlive = () => {
    if (keepAliveRef.current) {
      clearInterval(keepAliveRef.current);
      keepAliveRef.current = null;
    }
  };

  const stopAudio = () => {
    playSessionIdRef.current += 1;
    playingRef.current = false;
    pausedRef.current = false;
    utteranceRef.current = null;
    clearKeepAlive();
    if (audioElRef.current) {
      try {
        audioElRef.current.onended = null;
        audioElRef.current.onerror = null;
        audioElRef.current.pause();
        audioElRef.current.removeAttribute("src");
        audioElRef.current.load();
      } catch {
        // ignore HTMLAudio cleanup errors
      }
      audioElRef.current = null;
    }
    setAudioLoading(false);
    setIsPlaying(false);
    setIsPaused(false);
    setActiveSpeaker(null);
    setActiveVoiceLabel(null);
    if (hasBrowserTts()) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // ignore speechSynthesis errors on restricted browsers
      }
    }
  };

  const loadTest = (id: number, targetMode: "full" | "part" = mode, targetPartIdx = 0) => {
    const seq = ++loadSeqRef.current;
    stopAudio();
    refocusSelector();
    setSelectorOpen(false);
    setError(null);
    api
      .getListeningTest(id)
      .then((detail) => {
        if (seq !== loadSeqRef.current) return;
        const clampedPart = Math.max(0, Math.min(targetPartIdx, Math.max(0, detail.sections.length - 1)));
        const draft = loadAttempt("listening", detail.id);
        const fullSeconds = targetMode === "full" ? detail.duration_minutes * 60 : 600;
        const review = targetMode === "full" && draft?.mode === "full" && draft.inFinalReview === true;
        setTest(detail);
        setActivePart(clampedPart);
        setAnswers(draft?.answers ?? {});
        setFlagged(draft?.flagged ?? {});
        setResult(null);
        setPlayedParts(draft?.playedParts ?? {});
        setCurrentTurnIdx(0);
        setShowTranscript(false);
        setInFinalReview(review);
        setReviewSecondsLeft(review ? draft?.reviewSecondsLeft ?? REVIEW_WINDOW_SECONDS : REVIEW_WINDOW_SECONDS);
        setSecondsLeft(resumeSeconds(draft, targetMode, clampedPart, fullSeconds));
        setStarted(draft !== null);
      })
      .catch((err) => {
        if (seq !== loadSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Could not load Listening test");
      });
  };

  const refreshPools = () =>
    Promise.all([
      api.getListeningTests("full_mock"),
      api.getListeningTests("practice_bank"),
    ]).then(([mocks, practice]) => {
      setFullMockTests(mocks);
      setPracticeTests(practice);
      return { mocks, practice };
    });

  const handleSwitchPool = (nextPool: ListeningPoolType) => {
    if (nextPool === activePool) return;
    stopAudio();
    setActivePool(nextPool);
    setSearchQuery("");
    setSelectorOpen(false);
    const poolList = nextPool === "practice_bank" ? practiceTests : fullMockTests;
    if (poolList.length > 0) {
      loadTest(poolList[0].id, mode, mode === "part" ? activePart : 0);
    }
  };

  /** Switch between the full test and single parts. Each one gets a fresh clock that waits for Start. */
  const switchTo = (nextMode: "full" | "part", partIdx = activePart) => {
    if (!test) return;
    if (!result && nextMode === mode && (nextMode === "full" || partIdx === activePart)) return;
    stopAudio();
    if (result) {
      setResult(null);
      setAnswers({});
      setFlagged({});
      setPlayedParts({});
    }
    setCurrentTurnIdx(0);
    setShowTranscript(false);
    setInFinalReview(false);
    setReviewSecondsLeft(REVIEW_WINDOW_SECONDS);
    setMode(nextMode);
    setActivePart(partIdx);
    setSecondsLeft(nextMode === "full" ? test.duration_minutes * 60 : 600);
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
    };
  }, []);

  useEffect(() => {
    const onVoicesChanged = () => {
      if (hasBrowserTts()) {
        window.speechSynthesis.getVoices();
      }
    };

    if (typeof window !== "undefined") {
      const hasTts = hasBrowserTts();
      setTtsAvailable(hasTts);
      if (hasTts) {
        window.speechSynthesis.getVoices();
        window.speechSynthesis.addEventListener?.("voiceschanged", onVoicesChanged);
      }
      const params = new URLSearchParams(window.location.search);
      const requestedPoolParam = params.get("pool") === "practice_bank" ? "practice_bank" : "full_mock";
      const partParam = Number(params.get("part"));
      // A plain visit, or a reload, reopens where the learner was.
      const open = attemptToReopen("listening", params);
      const urlPartIdx = Number.isInteger(partParam) && partParam >= 1 && partParam <= 4 ? partParam - 1 : null;
      const requestedPartIdx = open ? open.part : urlPartIdx;
      const initialMode = open ? open.mode : params.get("mode") === "part" || urlPartIdx !== null ? "part" : "full";
      const tid = Number(params.get("testId"));
      const requestedId = open ? open.testId : Number.isInteger(tid) && tid > 0 ? tid : null;
      const mnum = Number(params.get("mockNumber"));
      const requestedMockNumber = Number.isInteger(mnum) && mnum > 0 ? mnum : null;
      setMode(initialMode);
      api
        .getAudioStatus()
        .then((st) => {
          setNeuralAvailable(Boolean(st.neural_available));
          setActiveAudioEngine(st.neural_available ? "edge_tts" : "web_speech_fallback");
        })
        .catch(() => {
          setNeuralAvailable(false);
          setActiveAudioEngine("web_speech_fallback");
        });
      refreshPools()
        .then(({ mocks, practice }) => {
          const allList = [...mocks, ...practice];
          const byId = requestedId ? allList.find((t) => t.id === requestedId) : undefined;
          let resolvedPool: ListeningPoolType = requestedPoolParam;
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
            loadTest(target.id, initialMode, requestedPartIdx ?? 0);
          }
        })
        .catch((err) => setError(err instanceof Error ? err.message : "Could not load Listening tests"));
    }
    return () => {
      if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
      if (hasBrowserTts()) {
        window.speechSynthesis.removeEventListener?.("voiceschanged", onVoicesChanged);
      }
      stopAudio();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Main audio exam countdown (pauses once 2-minute final review takes over)
  // The address names what is on screen, so a reload or a bookmark opens the same test.
  useEffect(() => {
    if (!test) return;
    const params = new URLSearchParams({ pool: activePool, testId: String(test.id), mode });
    if (mode === "part") params.set("part", String(activePart + 1));
    window.history.replaceState(null, "", `?${params}`);
  }, [test, activePool, mode, activePart]);

  const hasTimeLeft = secondsLeft > 0;
  useEffect(() => {
    if (!test || !started || result || inFinalReview || !hasTimeLeft) return;
    const t = setInterval(() => setSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, [test, started, result, inFinalReview, hasTimeLeft]);

  // Official 2026 CD-IELTS 2-minute final review countdown after Part 4 finishes
  const hasReviewTimeLeft = reviewSecondsLeft > 0;
  useEffect(() => {
    if (!test || !started || result || !inFinalReview || !hasReviewTimeLeft) return;
    const t = setInterval(() => setReviewSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, [test, started, result, inFinalReview, hasReviewTimeLeft]);

  useEffect(() => {
    if (!test || result) return;
    saveAttempt("listening", test.id, {
      mode,
      part: activePart,
      answers,
      flagged,
      secondsLeft,
      playedParts,
      inFinalReview,
      reviewSecondsLeft,
    });
  }, [test, result, mode, activePart, answers, flagged, secondsLeft, playedParts, inFinalReview, reviewSecondsLeft]);

  // When the clock runs out the attempt is submitted, as in the real computer-delivered test.
  const submitRef = useRef<() => void>(() => {});
  const timeUp =
    !!test && started && !result && (inFinalReview ? reviewSecondsLeft === 0 : secondsLeft === 0 && !isPlaying);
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
    const map = new Map<string, ListeningTestSummary[]>();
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

  const section = test?.sections[activePart] || test?.sections[0] || null;
  const resultMap = useMemo(() => new Map((result?.results || []).map((r) => [r.number, r])), [result]);

  if (!test || !section) {
    if (error) {
      return (
        <div className="p-8 max-w-xl mx-auto">
          <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 p-6 space-y-3 text-sm text-rose-800">
            <div className="font-bold">Could not load Listening CBT Mock Test</div>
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
                  .catch((err) => setError(err instanceof Error ? err.message : "Could not load Listening tests"));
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
      <div className="space-y-5 animate-pulse" role="status" aria-label="Loading Listening CBT Mock Test">
        <div className="h-16 rounded-2xl bg-white border border-slate-200" />
        <div className="h-28 rounded-2xl bg-white border border-slate-200" />
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-8 h-[50vh] rounded-2xl bg-white border border-slate-200 p-6 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-16 rounded-xl bg-slate-100" />
            ))}
          </div>
          <div className="lg:col-span-4 h-[50vh] rounded-2xl bg-white border border-slate-200" />
        </div>
      </div>
    );
  }

  const allQuestions = mode === "part" ? section.questions : test.sections.flatMap((s) => s.questions);
  const answeredCount = allQuestions.filter((q) => (answers[String(q.number)] || "").trim().length > 0).length;
  const flaggedCount = allQuestions.filter((q) => flagged[q.number]).length;
  const isLockedSinglePlay = mode === "full" && !result && !!playedParts[section.part];

  const sectionEvidenceTerms = result
    ? section.questions.flatMap((q) => resultMap.get(q.number)?.accepted_answers || [])
    : [];

  const formatClock = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const completePartPlayback = (currentPartNum: number) => {
    clearKeepAlive();
    utteranceRef.current = null;
    audioElRef.current = null;
    setAudioLoading(false);
    setIsPlaying(false);
    setIsPaused(false);
    setActiveSpeaker(null);
    setActiveVoiceLabel(null);
    setPlayedParts((prev) => ({ ...prev, [currentPartNum]: true }));
    // Trigger official 2026 CD-IELTS 2-minute review window once Part 4 completes in Full Exam Mode
    if (mode === "full" && currentPartNum === 4 && !result) {
      setInFinalReview(true);
      setReviewSecondsLeft(REVIEW_WINDOW_SECONDS);
    }
    playingRef.current = false;
    pausedRef.current = false;
  };

  const playWithWebSpeech = (startTurnIndex: number, existingSessionId?: number) => {
    if (!hasBrowserTts()) {
      stopAudio();
      return;
    }
    const turns = section.script_turns || [];
    const queue: Array<{ turnIdx: number; speaker: string; chunk: string }> = [];
    for (let t = Math.max(0, startTurnIndex); t < turns.length; t++) {
      for (const ch of splitIntoChunks(turns[t].text)) {
        if (ch.trim().length > 0) {
          queue.push({ turnIdx: t, speaker: turns[t].speaker, chunk: ch });
        }
      }
    }
    if (queue.length === 0) {
      stopAudio();
      return;
    }

    let mySessionId: number;
    if (existingSessionId !== undefined && playSessionIdRef.current === existingSessionId) {
      mySessionId = existingSessionId;
    } else {
      stopAudio();
      mySessionId = playSessionIdRef.current;
    }

    setActiveAudioEngine("web_speech_fallback");
    setActiveVoiceLabel(null);
    setAudioLoading(false);
    playingRef.current = true;
    pausedRef.current = false;
    setIsPlaying(true);
    setIsPaused(false);

    const currentPartNum = section.part;
    const voices = window.speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith("en"));

    const uniqueSpeakers = Array.from(new Set(turns.map((t) => t.speaker)));
    const pitchPalette = [1.0, 0.9, 1.08, 0.95];
    const speakerProfile = new Map<string, { voice: SpeechSynthesisVoice | null; pitch: number }>();
    uniqueSpeakers.forEach((spk, idx) => {
      speakerProfile.set(spk, {
        voice: voices.length > 0 ? voices[idx % voices.length] : null,
        pitch: pitchPalette[idx % pitchPalette.length],
      });
    });

    // Chrome 15-second SpeechSynthesis keep-alive: only pulse when actively speaking and NOT user-paused
    clearKeepAlive();
    keepAliveRef.current = setInterval(() => {
      if (
        !playingRef.current ||
        pausedRef.current ||
        playSessionIdRef.current !== mySessionId ||
        !hasBrowserTts()
      ) {
        return;
      }
      if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
        window.speechSynthesis.pause();
        window.speechSynthesis.resume();
      }
    }, 10000);

    const speakQueueIdx = (qIdx: number) => {
      if (!playingRef.current || playSessionIdRef.current !== mySessionId) {
        return;
      }
      if (qIdx >= queue.length) {
        completePartPlayback(currentPartNum);
        return;
      }

      const item = queue[qIdx];
      setCurrentTurnIdx(item.turnIdx);
      setActiveSpeaker(item.speaker);

      const utter = new SpeechSynthesisUtterance(item.chunk);
      utter.rate = rate;
      utter.lang = "en-GB";
      const prof = speakerProfile.get(item.speaker);
      if (prof?.voice) utter.voice = prof.voice;
      if (prof) utter.pitch = prof.pitch;

      utter.onend = () => {
        if (playSessionIdRef.current !== mySessionId || !playingRef.current) return;
        speakQueueIdx(qIdx + 1);
      };
      utter.onerror = (ev) => {
        if (playSessionIdRef.current !== mySessionId) return;
        if (ev.error !== "interrupted" && ev.error !== "canceled") {
          stopAudio();
        }
      };
      // Retain strong reference to prevent Chrome GC from dropping onend mid-part
      utteranceRef.current = utter;
      window.speechSynthesis.speak(utter);
    };

    speakQueueIdx(0);
  };

  const playFromTurn = async (startTurnIndex: number) => {
    if (isLockedSinglePlay) return;
    const turns = section.script_turns || [];
    if (turns.length === 0) {
      stopAudio();
      return;
    }

    stopAudio();
    const mySessionId = playSessionIdRef.current;
    const currentPartNum = section.part;
    const cacheKey = `${test.id}:${currentPartNum}`;

    setAudioLoading(true);
    let manifest: ListeningAudioManifest | null = manifestCacheRef.current.get(cacheKey) || null;
    if (!manifest) {
      try {
        manifest = await api.getListeningPartAudioManifest(test.id, currentPartNum);
        if (manifest.engine === "edge_tts" && manifest.turns.length > 0) {
          manifestCacheRef.current.set(cacheKey, manifest);
        }
      } catch {
        manifest = null;
      }
    }

    // Abort cleanly if user stopped, switched parts, or started another playback while awaiting manifest
    if (playSessionIdRef.current !== mySessionId) return;
    setAudioLoading(false);

    if (!manifest || manifest.engine !== "edge_tts" || manifest.turns.length === 0) {
      setNeuralAvailable(false);
      playWithWebSpeech(startTurnIndex, mySessionId);
      return;
    }

    const neuralTurns = manifest.turns.filter((t) => t.turn_index >= Math.max(0, startTurnIndex));
    if (neuralTurns.length === 0) {
      completePartPlayback(currentPartNum);
      return;
    }

    setNeuralAvailable(true);
    setActiveAudioEngine("edge_tts");
    playingRef.current = true;
    pausedRef.current = false;
    setIsPlaying(true);
    setIsPaused(false);

    const playNeuralIdx = (idx: number) => {
      if (!playingRef.current || playSessionIdRef.current !== mySessionId) return;
      if (idx >= neuralTurns.length) {
        completePartPlayback(currentPartNum);
        return;
      }
      const turn = neuralTurns[idx];
      setCurrentTurnIdx(turn.turn_index);
      setActiveSpeaker(turn.speaker);
      setActiveVoiceLabel(turn.voice);

      const audio = new Audio(api.resolveAudioUrl(turn.audio_url));
      audio.playbackRate = rate;
      audioElRef.current = audio;

      audio.onended = () => {
        if (playSessionIdRef.current !== mySessionId || !playingRef.current) return;
        playNeuralIdx(idx + 1);
      };
      audio.onerror = () => {
        if (playSessionIdRef.current !== mySessionId || !playingRef.current) return;
        audioElRef.current = null;
        // Seamless runtime fallback to Web Speech API from the exact turn that failed
        playWithWebSpeech(turn.turn_index, mySessionId);
      };

      audio.play().catch(() => {
        if (playSessionIdRef.current !== mySessionId || !playingRef.current) return;
        audioElRef.current = null;
        playWithWebSpeech(turn.turn_index, mySessionId);
      });
    };

    playNeuralIdx(0);
  };

  const togglePauseResume = () => {
    if (!playingRef.current) return;
    if (audioElRef.current) {
      if (pausedRef.current) {
        pausedRef.current = false;
        audioElRef.current.playbackRate = rate;
        audioElRef.current.play().catch(() => stopAudio());
        setIsPaused(false);
      } else {
        pausedRef.current = true;
        audioElRef.current.pause();
        setIsPaused(true);
      }
      return;
    }
    if (!hasBrowserTts()) return;
    if (pausedRef.current) {
      pausedRef.current = false;
      window.speechSynthesis.resume();
      setIsPaused(false);
    } else {
      pausedRef.current = true;
      window.speechSynthesis.pause();
      setIsPaused(true);
    }
  };

  const handleJumpToQuestion = (qNumber: number) => {
    const pIdx = test.sections.findIndex((s) => s.questions.some((q) => q.number === qNumber));
    if (pIdx !== -1 && pIdx !== activePart) {
      if (mode === "part") return switchTo("part", pIdx);
      stopAudio();
      setActivePart(pIdx);
      setCurrentTurnIdx(0);
    }
    if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
    scrollTimerRef.current = setTimeout(() => {
      document.getElementById(`listening-q-${qNumber}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 60);
  };

  const handleSubmit = async () => {
    if (submittingRef.current || result) return;
    submittingRef.current = true;
    stopAudio();
    setSubmitting(true);
    setError(null);
    try {
      const baseSec = mode === "full" ? test.duration_minutes * 60 : 600;
      const reviewUsed = inFinalReview ? REVIEW_WINDOW_SECONDS - reviewSecondsLeft : 0;
      const elapsed = Math.max(1, baseSec - secondsLeft + reviewUsed);
      const res = await api.submitListeningTest(test.id, answers, elapsed, mode === "part" ? activePart : null);
      clearAttempt("listening", test.id);
      setResult(res);
      setInFinalReview(false);
      setShowTranscript(true);
      // Refresh both dual-pool test selector summaries to update Best Band badge & completion checkmark
      refreshPools().catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit Listening exam");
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
    stopAudio();
    clearAttempt("listening", test.id);
    setAnswers({});
    setFlagged({});
    setResult(null);
    setPlayedParts({});
    setCurrentTurnIdx(0);
    setShowTranscript(false);
    setInFinalReview(false);
    setReviewSecondsLeft(REVIEW_WINDOW_SECONDS);
    setSecondsLeft(mode === "full" ? test.duration_minutes * 60 : 600);
    setStarted(true);
  };

  const progressPct =
    section.script_turns.length > 0
      ? Math.round(((currentTurnIdx + (isPlaying ? 1 : 0)) / section.script_turns.length) * 100)
      : 0;

  const isHardMode =
    test.difficulty_tier === "hard_band9" ||
    currentSummary?.difficulty_tier === "hard_band9" ||
    activePool === "practice_bank";

  return (
    <div className="space-y-5 max-lg:pb-20">
      <header className="no-print">
        <h1 className="text-3xl font-semibold text-slate-900">Listening</h1>
        <p className="mt-1 max-w-2xl text-base text-slate-600">
          Four recordings with 40 questions. Take the full test, or practise one part.
        </p>
      </header>

      {/* Top-Level Dual-Pool Switcher (Zero-Overlap Pool A vs Pool B) + Part 1-4 Drill Filters */}
      <div className="rounded-2xl bg-white border border-slate-200 px-5 py-3.5 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Listening Test Pool Switcher"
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

        {/* Part 1–4 Drill Filter Pills */}
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Part 1 to 4 Drill Filter">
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
            All parts
          </button>
          {[0, 1, 2, 3].map((pIdx) => {
            const active = mode === "part" && activePart === pIdx;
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
                Part {pIdx + 1}
              </button>
            );
          })}
        </div>
      </div>

      {/* Sticky Exam Top Controls */}
      <div className="rounded-2xl bg-white border border-slate-200 px-5 py-4 space-y-3 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2.5">
            {/* Searchable & Grouped Dual-Pool Test Selector */}
            <div ref={selectorRef} className="relative min-w-0 max-w-full">
              <button
                ref={selectorButtonRef}
                type="button"
                aria-label="Select Listening Test"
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
                <div className="menu-pop absolute left-0 z-30 mt-2 w-[min(380px,calc(100vw-2rem))] sm:w-[460px] rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden">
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
                            : "Search by mock number or topic..."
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
                                onClick={() => loadTest(item.id, mode, mode === "part" ? activePart : 0)}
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
                                      4 parts, {item.question_count} questions, 32 minutes
                                    </div>
                                  </div>
                                </div>
                                <div className="shrink-0 flex items-center gap-1">
                                  {itemHard && (
                                    <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-xs font-bold text-rose-800">
                                      Hard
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
                Full test (40 questions, played once)
              </button>
              <button
                type="button"
                onClick={() => switchTo("part")}
                className={`px-3 py-1 rounded-md cursor-pointer ${
                  mode === "part" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                }`}
              >
                One part
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3 max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:z-20 max-lg:justify-between max-lg:border-t max-lg:border-slate-200 max-lg:bg-white max-lg:px-4 max-lg:py-2 md:max-lg:left-60">
            <div
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-mono text-sm font-bold tabular-nums ${
                inFinalReview
                  ? "bg-amber-100 text-amber-900 border border-amber-300"
                  : "bg-slate-100 text-slate-900"
              }`}
            >
              {inFinalReview ? (
                <Timer className="h-4 w-4 text-amber-700" />
              ) : (
                <Clock className="h-4 w-4 text-indigo-600" />
              )}
              {inFinalReview ? `Review ${formatClock(reviewSecondsLeft)}` : formatClock(secondsLeft)}
            </div>
            {!sheetOpen ? null : !result ? (
              <button
                type="button"
                disabled={submitting}
                onClick={handleSubmit}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                <Send className="h-4 w-4" />
                {mode === "part" ? `Grade Part ${section.part}` : "Submit test"}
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
          <div className="text-xs text-slate-500">
            Answered <strong className="text-slate-800">{answeredCount}</strong> / {allQuestions.length}, flagged{" "}
            <strong className="text-amber-700">{flaggedCount}</strong>,{" "}
            {mode === "full"
              ? "each recording plays once, and you get two minutes to check at the end."
              : "Practice Mode: Replay freely, click any transcript turn to jump, and grade Part 1–4 individually."}
          </div>
        )}
      </div>

      {/* Official 2026 CD-IELTS 2-Minute Final Review Banner */}
      {inFinalReview && !result && !ranOutBlank && (
        <div className="rounded-2xl border border-amber-300 bg-amber-50 px-5 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-0.5">
            <div className="text-xs font-bold text-amber-800 flex items-center gap-1.5">
              <Timer className="h-4 w-4" />
              Two minutes to check your answers
            </div>
            <p className="text-sm text-amber-950 font-medium">
              {reviewSecondsLeft > 0
                ? `Part 4 audio has finished. You have ${formatClock(reviewSecondsLeft)} left to check spelling, plurals, and word limits across Parts 1–4 (${answeredCount}/${allQuestions.length} answered).`
                : "Your 2-minute review window has ended. Please submit your final answers now."}
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={handleSubmit}
            className="inline-flex items-center gap-2 rounded-lg bg-amber-700 px-4 py-2 text-xs font-bold text-white hover:bg-amber-800 disabled:opacity-50 cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" /> Submit Final Answers
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {result && (
        <div className="rounded-2xl bg-emerald-50 border border-emerald-200 p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-xs font-bold text-emerald-700">
              {result.counts_toward_band ? "Your listening band (full test)" : `Part ${section.part} practice`}
            </div>
            <div className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
              {result.counts_toward_band
                ? `Band ${result.band_score.toFixed(1)} (${result.correct_count} / ${result.total_questions} correct)`
                : `${result.correct_count} / ${result.total_questions} correct`}
            </div>
            {!result.counts_toward_band && (
              <p className="mt-1 text-sm text-slate-700">One part is practice, so it does not change your band.</p>
            )}
          </div>
          <span className="text-xs text-emerald-900">
            Transcript unlocked below with accepted answer evidence highlighted in green.
          </span>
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
                title: mode === "full" ? "Full listening test" : `Part ${section.part} practice`,
                detail:
                  mode === "full"
                    ? `${allQuestions.length} questions in ${test.duration_minutes} minutes. Each recording plays once, so check your sound first. The clock starts when you press Start, and your answers are submitted when it reaches zero.`
                    : `${section.questions.length} questions in 10 minutes. The clock starts when you press Start. This is practice, so it does not change your band.`,
                action: mode === "full" ? "Start test" : `Start part ${section.part}`,
                onStart: () => setStarted(true),
              })}
        />
      ) : (
        <div id={ANSWER_SHEET_ID} tabIndex={-1} className="space-y-5 outline-none">
          {/* Official 2026 Part 1–4 Tabs */}
          <div className="flex flex-wrap items-center gap-2">
            {test.sections.map((s, idx) => {
              const partAnswered = s.questions.filter((q) => (answers[String(q.number)] || "").trim().length > 0).length;
              return (
                <button
                  key={s.part}
                  type="button"
                  onClick={() => {
                    if (mode === "part") return switchTo("part", idx);
                    stopAudio();
                    setActivePart(idx);
                    setCurrentTurnIdx(0);
                  }}
                  className={`px-4 py-2 rounded-lg text-sm font-semibold cursor-pointer flex items-center gap-2 ${
                    activePart === idx
                      ? "bg-indigo-600 text-white"
                      : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <span>
                    Part {s.part} ({partAnswered}/{s.questions.length})
                  </span>
                  {playedParts[s.part] && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
                </button>
              );
            })}
          </div>

          {/* Multi-Speaker Audio Player Card */}
          <div className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3.5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-0.5">
                <div className="text-sm font-bold text-slate-900 flex flex-wrap items-center gap-2">
                  <Headphones className="h-4 w-4 text-indigo-600" />
                  <span>{section.title}</span>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                      activeAudioEngine === "edge_tts"
                        ? "border-indigo-200 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-slate-100 text-slate-600"
                    }`}
                  >
                    {activeAudioEngine === "edge_tts" ? (
                      <>
                        <Sparkles className="h-3 w-3" /> Neural UK/AU Audio
                      </>
                    ) : (
                      "Browser Offline Voice"
                    )}
                  </span>
                </div>
                <p className="text-xs text-slate-600">{section.context}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Playback Speed"
                  value={rate}
                  disabled={audioLoading || (isPlaying && !audioElRef.current)}
                  onChange={(e) => {
                    const nextRate = Number(e.target.value);
                    setRate(nextRate);
                    if (audioElRef.current) {
                      audioElRef.current.playbackRate = nextRate;
                    }
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 cursor-pointer"
                >
                  <option value={0.85}>0.85x (Slow)</option>
                  <option value={1.0}>1.0x (Exam)</option>
                  <option value={1.15}>1.15x (Fast)</option>
                </select>

                {!isPlaying ? (
                  <button
                    type="button"
                    disabled={(!ttsAvailable && !neuralAvailable) || isLockedSinglePlay || audioLoading}
                    onClick={() => void playFromTurn(0)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                  >
                    {audioLoading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : isLockedSinglePlay ? (
                      <Lock className="h-3.5 w-3.5" />
                    ) : (
                      <Play className="h-3.5 w-3.5" />
                    )}
                    {audioLoading
                      ? `Preparing Part ${section.part} Audio...`
                      : isLockedSinglePlay
                      ? `Part ${section.part} Played Once (Locked)`
                      : `Play Part ${section.part} Audio`}
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={togglePauseResume}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                    >
                      {isPaused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                      {isPaused ? "Resume" : "Pause"}
                    </button>
                    <button
                      type="button"
                      onClick={stopAudio}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-700 cursor-pointer"
                    >
                      <Square className="h-3.5 w-3.5" /> Stop
                    </button>
                  </>
                )}
              </div>
            </div>

            {/* Live Speaker + Progress Bar */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-700 flex items-center gap-1.5">
                  <Volume2
                    className={`h-3.5 w-3.5 ${
                      isPlaying && !isPaused ? "text-emerald-600" : "text-slate-500"
                    }`}
                  />
                  {activeSpeaker
                    ? `Speaking now: ${activeSpeaker}${activeVoiceLabel ? ` (${activeVoiceLabel})` : ""}`
                    : audioLoading
                    ? "Synthesizing studio UK/AU neural clips..."
                    : activeAudioEngine === "edge_tts"
                    ? "Ready to play (Neural UK/AU/CA Voices — cached per turn)"
                    : ttsAvailable
                    ? "Ready to play (Offline Multi-Voice Browser TTS)"
                    : "Browser Text-to-Speech (SpeechSynthesis) is unavailable in this browser — switch to Practice Mode to view the transcript."}
                </span>
                <span className="font-mono text-slate-500 tabular-nums">
                  Segment {Math.min(currentTurnIdx + (isPlaying ? 1 : 0), section.script_turns.length)} /{" "}
                  {section.script_turns.length}
                </span>
              </div>
              <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                <div
                  className="h-full bg-indigo-600 transition-[width] duration-300"
                  style={{ width: `${Math.min(100, progressPct)}%` }}
                />
              </div>
            </div>
          </div>

          {/* Questions Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {section.questions.map((q) => {
              const val = answers[String(q.number)] || "";
              const isFlagged = !!flagged[q.number];
              const graded = resultMap.get(q.number);
              return (
                <div
                  id={`listening-q-${q.number}`}
                  key={q.number}
                  className={`rounded-2xl border p-5 space-y-3 bg-white ${
                    graded
                      ? graded.is_correct
                        ? "border-emerald-300 bg-emerald-50/30"
                        : "border-rose-300 bg-rose-50/30"
                      : isFlagged
                      ? "border-amber-300 bg-amber-50/30"
                      : "border-slate-200"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-indigo-700">Question {q.number}</span>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold capitalize text-slate-600">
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
                  <p className="text-sm font-medium text-slate-900">{q.prompt}</p>
                  {q.options.length > 0 ? (
                    <div className="space-y-1.5">
                      {q.options.map((opt) => (
                        <label
                          key={opt}
                          className={`flex items-center gap-2 pointer-coarse:min-h-11 rounded-lg border px-3 py-2 text-xs cursor-pointer transition-colors ${
                            val === opt
                              ? "border-indigo-500 bg-indigo-50 text-indigo-900 font-semibold"
                              : "border-slate-200 hover:bg-slate-50"
                          }`}
                        >
                          <input
                            type="radio"
                            name={`lq-${q.number}`}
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
                      placeholder="Type your exact answer..."
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-base text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                    />
                  )}

                  {graded && (
                    <div className="pt-2 border-t border-slate-200 text-xs space-y-1">
                      <div className="flex items-center gap-1.5 font-semibold">
                        {graded.is_correct ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        ) : (
                          <XCircle className="h-4 w-4 text-rose-600" />
                        )}
                        <span className={graded.is_correct ? "text-emerald-800" : "text-rose-800"}>
                          {graded.is_correct
                            ? `Correct (${graded.accepted_answers?.[0] ?? "—"})`
                            : `Your answer: "${graded.user_answer || "(blank)"}". Accepted: ${graded.accepted_answers?.[0] ?? "—"}`}
                        </span>
                      </div>
                      <p className="text-slate-600">{graded.explanation}</p>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Interactive Q1–Q40 Question Navigator Palette (Answered / Flagged / Unanswered / Graded) */}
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
              {allQuestions.map((q) => {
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

          {/* Transcript Card: Locked in Full Exam Mode until submission */}
          <div className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                Part {section.part} Audio Transcript (Study Review)
                {mode === "full" && !result && (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-full">
                    <Lock className="h-3 w-3" /> Locked until submission
                  </span>
                )}
              </h2>
              {(result || mode === "part") && (
                <button
                  type="button"
                  onClick={() => setShowTranscript((v) => !v)}
                  className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 cursor-pointer"
                >
                  {showTranscript ? "Hide Transcript" : "Show Transcript"}
                </button>
              )}
            </div>

            {showTranscript && (result || mode === "part") && (
              <div className="space-y-2 text-sm text-slate-700 leading-relaxed pt-2 border-t border-slate-100">
                {section.script_turns.map((t, i) => (
                  <div
                    key={i}
                    className={`flex items-start justify-between gap-3 rounded-lg p-2 ${
                      isPlaying && currentTurnIdx === i ? "bg-indigo-50 border border-indigo-200" : ""
                    }`}
                  >
                    <p>
                      <span className="font-bold text-slate-900">{t.speaker}:</span>{" "}
                      {result ? highlightEvidence(t.text, sectionEvidenceTerms) : t.text}
                    </p>
                    {mode === "part" && (
                      <button
                        type="button"
                        onClick={() => playFromTurn(i)}
                        className="shrink-0 text-xs font-semibold text-indigo-600 hover:text-indigo-800 px-2 py-1 rounded bg-indigo-50 cursor-pointer"
                      >
                        Play here
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
