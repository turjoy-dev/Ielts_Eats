"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Flame,
  History,
  Info,
  Loader2,
  MessageSquare,
  Mic,
  MicOff,
  Play,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { NoMatches } from "@/components/NoMatches";
import { AnnotatedFeedbackView } from "@/components/AnnotatedFeedbackView";
import { ConfirmButton } from "@/components/ConfirmButton";
import { api, type ReportHistoryItem, type SpeakingTopic, type SpeakingTurnResult } from "@/lib/api";
import {
  hasSpeakingWork,
  lastSpeakingTopic,
  loadSpeaking,
  saveSpeaking,
  type SpeakingDraft,
} from "@/lib/attemptDraft";
import { localDay } from "@/lib/localDay";

interface SpeechRecognitionInstance {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: { results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort?: () => void;
}

const EMPTY_DRAFT: SpeakingDraft = { answers: {}, notes: "", part: 1, question: 0 };

const SPEAKING_RANGES = [
  { id: "ALL", label: "All 50", min: 1, max: 9999 },
  { id: "1-10", label: "01–10", min: 1, max: 10 },
  { id: "11-20", label: "11–20", min: 11, max: 20 },
  { id: "21-30", label: "21–30", min: 21, max: 30 },
  { id: "31-40", label: "31–40", min: 31, max: 40 },
  { id: "41-50", label: "41–50", min: 41, max: 50 },
] as const;

function splitTtsChunks(text: string): string[] {
  const sentences = text.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [text];
  const chunks: string[] = [];
  for (const s of sentences) {
    const trimmed = s.trim();
    if (!trimmed) continue;
    if (trimmed.length <= 160) {
      chunks.push(trimmed);
    } else {
      const parts = trimmed.split(/(?<=,|;|—)\s+/);
      chunks.push(...parts.filter((p) => p.trim().length > 0));
    }
  }
  return chunks;
}

let activeTtsSessionId = 0;
let activeTtsKeepAlive: ReturnType<typeof setInterval> | null = null;
let activeTtsUtterance: SpeechSynthesisUtterance | null = null;

function stopSpeakingTts() {
  activeTtsSessionId += 1;
  activeTtsUtterance = null;
  if (activeTtsKeepAlive) {
    clearInterval(activeTtsKeepAlive);
    activeTtsKeepAlive = null;
  }
  if (
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    Boolean(window.speechSynthesis)
  ) {
    try {
      window.speechSynthesis.cancel();
    } catch {
      // ignore speechSynthesis errors on restricted browsers
    }
  }
}

function speakText(text: string, muted: boolean) {
  if (
    muted ||
    !text ||
    typeof window === "undefined" ||
    !("speechSynthesis" in window) ||
    !window.speechSynthesis ||
    typeof SpeechSynthesisUtterance === "undefined"
  ) {
    return;
  }
  stopSpeakingTts();
  const chunks = splitTtsChunks(text);
  if (chunks.length === 0) return;

  const sessionId = activeTtsSessionId;
  activeTtsKeepAlive = setInterval(() => {
    if (activeTtsSessionId !== sessionId) return;
    if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
      window.speechSynthesis.pause();
      window.speechSynthesis.resume();
    }
  }, 10000);

  const speakIdx = (idx: number) => {
    if (activeTtsSessionId !== sessionId || idx >= chunks.length) {
      if (activeTtsSessionId === sessionId) {
        activeTtsUtterance = null;
        if (activeTtsKeepAlive) {
          clearInterval(activeTtsKeepAlive);
          activeTtsKeepAlive = null;
        }
      }
      return;
    }
    const utter = new SpeechSynthesisUtterance(chunks[idx]);
    utter.lang = "en-GB";
    utter.rate = 0.96;
    utter.onend = () => {
      if (activeTtsSessionId !== sessionId) return;
      speakIdx(idx + 1);
    };
    utter.onerror = (ev) => {
      if (activeTtsSessionId !== sessionId) return;
      if (ev.error !== "interrupted" && ev.error !== "canceled") {
        stopSpeakingTts();
      }
    };
    activeTtsUtterance = utter;
    window.speechSynthesis.speak(utter);
  };

  speakIdx(0);
}

function countWords(text: string): number {
  const normalized = text.replace(/[\u2018\u2019]/g, "'").trim();
  if (!normalized) return 0;
  return normalized.split(/\s+/).filter((tok) => /[A-Za-z0-9\u00C0-\u024F]/.test(tok)).length;
}

export default function SpeakingStudioPage() {
  const [fullTopics, setFullTopics] = useState<SpeakingTopic[]>([]);
  const [practiceTopics, setPracticeTopics] = useState<SpeakingTopic[]>([]);
  const [pool, setPool] = useState<"full_mock" | "practice_bank">("full_mock");
  const [selectedTopic, setSelectedTopic] = useState<SpeakingTopic | null>(null);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [mode, setMode] = useState<"practice" | "full">("practice");
  const [activePart, setActivePart] = useState<1 | 2 | 3>(1);
  // For Part 1 & Part 3: qIndex = 0..len-1.
  // For Part 2: qIndex = 0 is the 2-minute Cue Card talk; qIndex >= 1 is Rounding-Off Q1/Q2!
  const [qIndex, setQIndex] = useState(0);

  // Searchable 50-Mock selector filters
  const [topicSearch, setTopicSearch] = useState("");
  const [listsLoading, setListsLoading] = useState(true);
  const [topicRange, setTopicRange] = useState<string>("ALL");

  // Examiner audio & Full Exam clock (14 min = 840s)
  const [examinerMuted, setExaminerMuted] = useState(false);
  const [examSecondsLeft, setExamSecondsLeft] = useState(840);

  // Voice capture + Part 2 Prep & 2-min Speaking timers + Scratchpad
  const [interimText, setInterimText] = useState("");
  const [isRecording, setIsRecording] = useState(false);
  const [prepSeconds, setPrepSeconds] = useState(0);
  const [part2AutoSpeakActive, setPart2AutoSpeakActive] = useState(false);
  const [part2SpeakSeconds, setPart2SpeakSeconds] = useState(0);
  const [part2TalkFinished, setPart2TalkFinished] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [turnResults, setTurnResults] = useState<SpeakingTurnResult[]>([]);
  const [loadedReportTopicId, setLoadedReportTopicId] = useState<number | null>(null);
  const [pastReports, setPastReports] = useState<ReportHistoryItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [speechRecSupported, setSpeechRecSupported] = useState(true);

  // Unsent answers and notes, by topic. Each question keeps its own answer, and a reload brings it back.
  const [drafts, setDrafts] = useState<Record<number, SpeakingDraft>>({});
  const topicId = selectedTopic?.id ?? null;
  const draft = useMemo(
    () => (topicId === null ? EMPTY_DRAFT : drafts[topicId] ?? loadSpeaking(topicId) ?? EMPTY_DRAFT),
    [topicId, drafts]
  );
  const answerKey = `${activePart}-${qIndex}`;
  const transcript = draft.answers[answerKey] ?? "";
  const part2Notes = draft.notes;
  // Recording time belongs to the answer: it adds up across restarts, so words per minute stays true.
  const recSeconds = draft.seconds?.[answerKey] ?? 0;

  const updateDraft = (change: (current: SpeakingDraft) => SpeakingDraft) => {
    if (topicId === null) return;
    setDrafts((all) => ({ ...all, [topicId]: change(all[topicId] ?? loadSpeaking(topicId) ?? EMPTY_DRAFT) }));
  };
  const setTranscript = (next: string | ((previous: string) => string)) =>
    updateDraft((d) => ({
      ...d,
      answers: { ...d.answers, [answerKey]: typeof next === "string" ? next : next(d.answers[answerKey] ?? "") },
    }));
  const setRecSeconds = (next: number | ((previous: number) => number)) =>
    updateDraft((d) => ({
      ...d,
      seconds: {
        ...d.seconds,
        [answerKey]: typeof next === "number" ? next : next(d.seconds?.[answerKey] ?? 0),
      },
    }));

  useEffect(() => {
    if (topicId !== null) saveSpeaking(topicId, { ...draft, part: activePart, question: qIndex });
  }, [topicId, draft, activePart, qIndex]);

  const recRef = useRef<SpeechRecognitionInstance | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const baseTextRef = useRef<string>("");
  const interimTextRef = useRef<string>("");
  const examinerMutedRef = useRef(examinerMuted);
  const submittingRef = useRef(false);

  useEffect(() => {
    examinerMutedRef.current = examinerMuted;
  }, [examinerMuted]);

  const stopRecording = (opts?: { abort?: boolean; flushInterim?: boolean }) => {
    const rec = recRef.current;
    recRef.current = null;
    if (rec) {
      rec.onresult = null;
      rec.onerror = null;
      rec.onend = null;
      try {
        if (opts?.abort && typeof rec.abort === "function") {
          rec.abort();
        } else {
          rec.stop();
        }
      } catch {
        // ignore if already stopped
      }
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (opts?.flushInterim && interimTextRef.current.trim()) {
      const pending = interimTextRef.current.trim();
      setTranscript((prev) => [prev.trim(), pending].filter(Boolean).join(" ").trim());
    }
    interimTextRef.current = "";
    setIsRecording(false);
    setInterimText("");
  };

  const loadPastReport = async (reportId: number) => {
    try {
      const rep = await api.getReportDetail("speaking", reportId);
      const repPart: 1 | 2 | 3 = rep.part === 2 ? 2 : rep.part === 3 ? 3 : 1;
      setActivePart(repPart);
      setQIndex(0);
      if (rep.topic_id) {
        setLoadedReportTopicId(rep.topic_id);
        const allTopics = [...fullTopics, ...practiceTopics];
        const matchedTopic = allTopics.find((t) => t.id === rep.topic_id);
        if (matchedTopic) {
          setPool(matchedTopic.pool_type === "practice_bank" ? "practice_bank" : "full_mock");
          setSelectedTopic(matchedTopic);
        }
      }
      const fakeTurn: SpeakingTurnResult = {
        id: rep.id,
        session_id: rep.session_id ?? 0,
        part: repPart,
        question_text: rep.prompt_text,
        transcript: rep.submitted_text,
        metrics: {
          word_count: rep.word_count,
          words_per_minute: (rep.metrics?.words_per_minute as number | null) ?? null,
          filler_count: Number(rep.metrics?.filler_count ?? 0),
          filler_breakdown: (rep.metrics?.filler_breakdown as Record<string, number>) || {},
          long_pause_count: Number(rep.metrics?.long_pause_count ?? 0),
          max_pause_seconds: Number(rep.metrics?.max_pause_seconds ?? 0),
          lexical_diversity_ratio: Number(rep.metrics?.lexical_diversity_ratio ?? 0),
          repetition_count: Number(rep.metrics?.repetition_count ?? 0),
          avg_word_confidence: (rep.metrics?.avg_word_confidence as number | null) ?? null,
        },
        scores: {
          fluency_coherence: rep.scores.fluency_coherence ?? 0,
          lexical_resource: rep.scores.lexical_resource ?? 0,
          grammatical_range: rep.scores.grammatical_range ?? 0,
          pronunciation_estimated: rep.scores.pronunciation_estimated ?? 0,
          overall_band: rep.scores.overall_band ?? 0,
        },
        feedback: rep.summary_feedback,
        suggested_answer: rep.band9_model_rewrite || "",
        band9_model_rewrite: rep.band9_model_rewrite || "",
        lexical_upgrades: rep.lexical_upgrades || [],
        grammar_corrections: rep.grammar_corrections || [],
        line_annotations: rep.line_annotations || [],
        pronunciation_note: rep.pronunciation_note || "",
        evaluation_mode: rep.evaluation_mode || "",
        provider_used: rep.provider_used || "",
        provider_label: rep.provider_label || "",
        model_used: rep.model_used || "",
        session_overall_band: rep.session_overall_band ?? rep.scores.overall_band ?? 0,
      };
      setTurnResults((prev) => [fakeTurn, ...prev.filter((x) => x.id !== fakeTurn.id)]);
      setHistoryOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load past speaking report");
    }
  };

  useEffect(() => {
    let requestedTopicId: number | null = null;
    let requestedMockNumber: number | null = null;
    let requestedReportId: number | null = null;
    let initialFull = false;
    let requestedPool: "full_mock" | "practice_bank" | null = null;
    if (typeof window !== "undefined") {
      const w = window as unknown as {
        SpeechRecognition?: new () => SpeechRecognitionInstance;
        webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
      };
      setSpeechRecSupported(Boolean(w.SpeechRecognition || w.webkitSpeechRecognition));
      const params = new URLSearchParams(window.location.search);
      if (params.get("mode") === "full") {
        initialFull = true;
        setMode("full");
      } else if (params.get("mode") === "practice" || params.get("pool") === "practice_bank") {
        requestedPool = "practice_bank";
        setPool("practice_bank");
      }
      const tid = Number(params.get("topicId"));
      if (Number.isInteger(tid) && tid > 0) requestedTopicId = tid;
      const mnum = Number(params.get("mockNumber"));
      if (Number.isInteger(mnum) && mnum > 0) requestedMockNumber = mnum;
      const rid = Number(params.get("reportId"));
      if (Number.isInteger(rid) && rid > 0) requestedReportId = rid;
    }
    api.getReportsHistory("speaking", 25).then(setPastReports).catch(() => null);
    if (requestedReportId) {
      loadPastReport(requestedReportId);
    }
    Promise.all([
      api.getSpeakingTopics("full_mock"),
      api.getSpeakingTopics("practice_bank"),
    ])
      .then(([fullList, pracList]) => {
        setFullTopics(fullList);
        setPracticeTopics(pracList);
        const combined = [...fullList, ...pracList];
        const byId = requestedTopicId ? combined.find((t) => t.id === requestedTopicId) : null;
        if (byId) {
          setPool(byId.pool_type === "practice_bank" ? "practice_bank" : "full_mock");
          setSelectedTopic((prev) => prev || byId);
          if (initialFull && !requestedReportId) {
            api
              .startSpeakingSession(byId.id)
              .then((s) => setSessionId(s.id))
              .catch(() => null);
          }
          return;
        }
        const unfinishedId =
          requestedMockNumber || requestedReportId || initialFull ? null : lastSpeakingTopic();
        const unfinished = combined.find(
          (t) => t.id === unfinishedId && (!requestedPool || t.pool_type === requestedPool)
        );
        const activeList = requestedPool === "practice_bank" && pracList.length > 0 ? pracList : fullList;
        if (activeList.length > 0) {
          const target =
            (requestedMockNumber && activeList.find((t) => t.mock_number === requestedMockNumber)) ||
            unfinished ||
            activeList[0];
          if (unfinished) {
            setPool(unfinished.pool_type === "practice_bank" ? "practice_bank" : "full_mock");
            openQuestionOf(unfinished);
          }
          setSelectedTopic((prev) => prev || target);
          if (initialFull && !requestedReportId) {
            api
              .startSpeakingSession(target.id)
              .then((s) => setSessionId(s.id))
              .catch(() => null);
          }
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load Speaking topics"))
      .finally(() => setListsLoading(false));

    return () => {
      stopRecording({ abort: true });
      stopSpeakingTts();
    };
  }, []);

  const topics = pool === "practice_bank" ? practiceTopics : fullTopics;

  // Sync selected topic when a deep-linked past report's topic_id resolves before or after topics load
  useEffect(() => {
    if (!loadedReportTopicId) return;
    const allTopics = [...fullTopics, ...practiceTopics];
    if (allTopics.length === 0) return;
    const matched = allTopics.find((t) => t.id === loadedReportTopicId);
    if (matched) {
      setPool(matched.pool_type === "practice_bank" ? "practice_bank" : "full_mock");
      setSelectedTopic(matched);
    }
  }, [loadedReportTopicId, fullTopics, practiceTopics]);

  // Part 2 60-second prep timer -> single stable interval (zero per-tick teardown/drift)
  const prepActive = prepSeconds > 0;
  useEffect(() => {
    if (!prepActive) return;
    const t = setInterval(() => {
      setPrepSeconds((s) => {
        if (s <= 1) {
          setPart2AutoSpeakActive(true);
          setPart2SpeakSeconds(0);
          setPart2TalkFinished(false);
          speakText(
            "Your one minute preparation time is over. Please begin speaking now for up to two minutes.",
            examinerMutedRef.current
          );
          return 0;
        }
        return s - 1;
      });
    }, 1000);
    return () => clearInterval(t);
  }, [prepActive]);

  // Automatic 120-second Part 2 speaking timer
  useEffect(() => {
    if (!part2AutoSpeakActive) return;
    const t = setInterval(() => setPart2SpeakSeconds((s) => Math.min(120, s + 1)), 1000);
    return () => clearInterval(t);
  }, [part2AutoSpeakActive]);

  useEffect(() => {
    if (!part2AutoSpeakActive || part2SpeakSeconds < 120) return;
    setPart2AutoSpeakActive(false);
    setPart2TalkFinished(true);
    if (isRecording) {
      stopRecording({ flushInterim: true });
    }
    speakText(
      "Thank you. Two minutes are up. Now let me ask you a brief rounding-off question.",
      examinerMutedRef.current
    );
  }, [part2AutoSpeakActive, part2SpeakSeconds, isRecording]);

  // Full 11-14 min simulation countdown
  const hasExamTimeLeft = examSecondsLeft > 0;
  useEffect(() => {
    if (mode !== "full" || !hasExamTimeLeft) return;
    const t = setInterval(() => setExamSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, [mode, hasExamTimeLeft]);

  // Stop recording automatically at 120s during Part 2 main talk
  useEffect(() => {
    // Only on reaching two minutes, so a talk restarted after that isn't cut off at once.
    if (activePart === 2 && qIndex === 0 && isRecording && recSeconds === 120) {
      stopRecording({ flushInterim: true });
      setPart2TalkFinished(true);
    }
  }, [activePart, qIndex, isRecording, recSeconds]);

  const part2RoundingQs = useMemo(
    () => selectedTopic?.part2_cue_card?.rounding_off_questions || [],
    [selectedTopic]
  );

  const filteredTopics = useMemo(() => {
    const q = topicSearch.trim().toLowerCase();
    const bucket = SPEAKING_RANGES.find((b) => b.id === topicRange) || SPEAKING_RANGES[0];
    return topics
      .map((t, idx) => ({ topic: t, displayNum: t.mock_number ?? idx + 1 }))
      .filter(({ topic: t, displayNum: num }) => {
        if (!q && (num < bucket.min || num > bucket.max)) return false;
        if (!q) return true;
        return (
          t.title.toLowerCase().includes(q) ||
          t.category.toLowerCase().includes(q) ||
          String(num).includes(q)
        );
      });
  }, [topics, topicSearch, topicRange]);

  const completedTopicsCount = useMemo(() => topics.filter((t) => t.completed).length, [topics]);

  const totalExamTurns = useMemo(() => {
    if (!selectedTopic) return 10;
    return (
      (selectedTopic.part1_questions?.length || 0) +
      1 +
      (selectedTopic.part2_cue_card?.rounding_off_questions?.length || 0) +
      (selectedTopic.part3_questions?.length || 0)
    );
  }, [selectedTopic]);

  const currentQuestion = (() => {
    if (!selectedTopic) return "";
    if (activePart === 1) return selectedTopic.part1_questions?.[qIndex] || selectedTopic.part1_questions?.[0] || "";
    if (activePart === 2) {
      if (qIndex === 0) return selectedTopic.part2_cue_card?.prompt || "";
      return part2RoundingQs[qIndex - 1] || selectedTopic.part2_cue_card?.prompt || "";
    }
    return selectedTopic.part3_questions?.[qIndex] || selectedTopic.part3_questions?.[0] || "";
  })();

  /** Go to the question left unfinished in a topic, or to its first one. */
  const openQuestionOf = (topic: SpeakingTopic) => {
    const saved = loadSpeaking(topic.id);
    const count = {
      1: topic.part1_questions.length,
      2: 1 + (topic.part2_cue_card.rounding_off_questions?.length ?? 0),
      3: topic.part3_questions.length,
    };
    const usable = saved !== null && saved.question < count[saved.part];
    setActivePart(usable ? saved.part : 1);
    setQIndex(usable ? saved.question : 0);
  };

  const handleReset = () => {
    if (!selectedTopic) return;
    stopRecording({ abort: true });
    saveSpeaking(selectedTopic.id, EMPTY_DRAFT);
    setDrafts((all) => ({ ...all, [selectedTopic.id]: EMPTY_DRAFT }));
    void startSessionForTopic(selectedTopic);
  };

  const startSessionForTopic = async (topic: SpeakingTopic) => {
    stopRecording({ abort: true, flushInterim: true });
    stopSpeakingTts();
    setLoadedReportTopicId(null);
    setSelectedTopic(topic);
    if (mode === "full") {
      setActivePart(1);
      setQIndex(0);
    } else {
      openQuestionOf(topic);
    }
    setInterimText("");
    setPrepSeconds(0);
    setPart2AutoSpeakActive(false);
    setPart2SpeakSeconds(0);
    setPart2TalkFinished(false);
    setExamSecondsLeft(840);
    setTurnResults([]);
    setError(null);
    try {
      const s = await api.startSpeakingSession(topic.id);
      setSessionId(s.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start speaking session");
    }
  };

  const toggleRecording = () => {
    if (isRecording) {
      stopRecording({ flushInterim: true });
      return;
    }

    setError(null);
    if (typeof window === "undefined") return;
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionInstance;
      webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
    };
    const SpeechRec = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!SpeechRec) {
      setSpeechRecSupported(false);
      setError("Live browser speech recognition is unavailable in this browser. Type your spoken response below.");
      return;
    }

    stopRecording({ abort: true });
    baseTextRef.current = transcript.trim();

    const recognition = new SpeechRec();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onresult = (event) => {
      let sessionFinal = "";
      let sessionInterim = "";
      for (let i = 0; i < event.results.length; i++) {
        const res = event.results[i];
        if (res.isFinal) {
          sessionFinal += res[0].transcript.trim() + " ";
        } else {
          sessionInterim += res[0].transcript;
        }
      }
      const combined = [baseTextRef.current, sessionFinal.trim()].filter(Boolean).join(" ").trim();
      setTranscript(combined);
      const trimmedInterim = sessionInterim.trim();
      interimTextRef.current = trimmedInterim;
      setInterimText(trimmedInterim);
    };

    recognition.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        setError("Microphone permission denied by browser. Allow mic access in the address bar or type your answer below.");
      } else if (e.error !== "no-speech" && e.error !== "aborted") {
        setError(`Microphone recognition notice (${e.error}). You can edit or type your response directly.`);
      }
      stopRecording({ flushInterim: true });
    };

    recognition.onend = () => {
      if (recRef.current === recognition) {
        recRef.current = null;
      }
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      if (interimTextRef.current.trim()) {
        const pending = interimTextRef.current.trim();
        setTranscript((prev) => [prev.trim(), pending].filter(Boolean).join(" ").trim());
      }
      interimTextRef.current = "";
      setIsRecording(false);
      setInterimText("");
    };

    recRef.current = recognition;
    if (!transcript.trim()) setRecSeconds(0);
    setPrepSeconds(0);
    try {
      recognition.start();
      setIsRecording(true);
      timerRef.current = setInterval(() => setRecSeconds((s) => s + 1), 1000);
    } catch {
      stopRecording({ abort: true });
      setError("Could not start microphone capture. Check audio device permissions or type your response.");
    }
  };

  const advanceExamStep = () => {
    if (!selectedTopic) return;
    stopRecording({ abort: true, flushInterim: true });
    setInterimText("");
    setPrepSeconds(0);
    setPart2AutoSpeakActive(false);
    setPart2SpeakSeconds(0);

    let nextPart = activePart;
    let nextQIdx = qIndex;
    if (activePart === 1) {
      if (qIndex + 1 < selectedTopic.part1_questions.length) {
        nextQIdx = qIndex + 1;
      } else {
        nextPart = 2;
        nextQIdx = 0;
        setPart2TalkFinished(false);
      }
    } else if (activePart === 2) {
      // Advance from Cue Card talk (0) -> Rounding-Off Q1 (1) -> Q2 (2) -> Part 3 (0)
      if (qIndex < part2RoundingQs.length) {
        nextQIdx = qIndex + 1;
      } else {
        nextPart = 3;
        nextQIdx = 0;
      }
    } else if (activePart === 3) {
      if (qIndex + 1 < selectedTopic.part3_questions.length) {
        nextQIdx = qIndex + 1;
      }
    }
    setActivePart(nextPart);
    setQIndex(nextQIdx);

    const nextText =
      nextPart === 1
        ? selectedTopic.part1_questions[nextQIdx]
        : nextPart === 2
        ? nextQIdx === 0
          ? selectedTopic.part2_cue_card.prompt
          : part2RoundingQs[nextQIdx - 1]
        : selectedTopic.part3_questions[nextQIdx];
    if (nextText) speakText(nextText, examinerMutedRef.current);
  };

  const handleSubmitTurn = async () => {
    if (submittingRef.current) return;
    const fullSpoken = [transcript.trim(), interimText.trim()].filter(Boolean).join(" ").trim();
    const wc = countWords(fullSpoken);
    if (!selectedTopic || wc < 5) {
      setError(`Response too short (${wc} words). Please speak or enter at least 5 words for an honest IELTS grade.`);
      return;
    }

    const usedVoice = recSeconds > 0 || isRecording;
    const capturedRecSeconds = recSeconds;
    if (isRecording) stopRecording({ flushInterim: true });
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    try {
      let sid = sessionId;
      if (!sid) {
        const created = await api.startSpeakingSession(selectedTopic.id);
        sid = created.id;
        setSessionId(sid);
      }
      const elapsedSec = usedVoice
        ? activePart === 2 && qIndex === 0
          ? Math.max(capturedRecSeconds, part2SpeakSeconds)
          : capturedRecSeconds
        : 0;
      const result = await api.submitSpeakingTurn(sid, {
        part: activePart,
        question_text: currentQuestion,
        transcript: fullSpoken,
        duration_seconds: usedVoice && elapsedSec > 0 ? elapsedSec : null,
        input_mode: usedVoice ? "audio" : "text",
      });
      setTurnResults((prev) => [result, ...prev]);
      if (activePart === 2 && qIndex === 0) {
        setPart2TalkFinished(true);
      }
      api.getSpeakingTopics("full_mock").then(setFullTopics).catch(() => null);
      api.getSpeakingTopics("practice_bank").then(setPracticeTopics).catch(() => null);
      api.getReportsHistory("speaking", 25).then(setPastReports).catch(() => null);
      setTranscript("");
      setInterimText("");
      setRecSeconds(0);
      setPart2AutoSpeakActive(false);
      setPart2SpeakSeconds(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const latest = turnResults[0] || null;
  const fullLiveTranscript = [transcript, interimText].filter(Boolean).join(" ");
  const liveWordCount = countWords(fullLiveTranscript);

  const formatClock = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const effectivePart2Sec = Math.max(recSeconds, part2SpeakSeconds);
  const part2StatusBadge = (() => {
    if (activePart !== 2 || qIndex > 0) return null;
    if (effectivePart2Sec >= 120)
      return { color: "bg-rose-100 text-rose-800", text: "02:00 reached — Time's up! Proceed to Part 2 Rounding-Off Questions." };
    if (effectivePart2Sec >= 105)
      return {
        color: "bg-amber-100 text-amber-900",
        text: `${formatClock(effectivePart2Sec)} / 02:00 (1:45 Wrap-Up Cue) — Finish your concluding sentence (${120 - effectivePart2Sec}s left)`,
      };
    if (effectivePart2Sec >= 60)
      return {
        color: "bg-emerald-100 text-emerald-800",
        text: `${formatClock(effectivePart2Sec)} / 02:00 — Minimum 1-min target reached! Continue developing examples.`,
      };
    if (isRecording || part2AutoSpeakActive)
      return {
        color: "bg-indigo-100 text-indigo-800",
        text: `${formatClock(effectivePart2Sec)} / 02:00 — Speaking timer active (keep going past 1:00)`,
      };
    return {
      color: "bg-slate-100 text-slate-700",
      text: "Part 2: one minute to prepare, two minutes to talk, then one or two short questions",
    };
  })();

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-slate-900">Speaking</h1>
          <p className="mt-1 max-w-2xl text-base text-slate-600">
            Answer an examiner out loud and get a band score with fixes. {fullTopics.length} full mocks and {practiceTopics.length} harder sets.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                stopRecording({ abort: true, flushInterim: true });
                stopSpeakingTts();
                setMode("practice");
                setPrepSeconds(0);
                setPart2AutoSpeakActive(false);
                setPart2SpeakSeconds(0);
              }}
              className={`px-3 py-1.5 rounded-md cursor-pointer ${
                mode === "practice" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
              }`}
            >
              One part
            </button>
            <button
              type="button"
              onClick={() => {
                stopRecording({ abort: true, flushInterim: true });
                stopSpeakingTts();
                setMode("full");
                setExamSecondsLeft(840);
                setActivePart(1);
                setQIndex(0);
                setPrepSeconds(0);
                setPart2AutoSpeakActive(false);
                setPart2SpeakSeconds(0);
              }}
              className={`px-3 py-1.5 rounded-md cursor-pointer ${
                mode === "full" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
              }`}
            >
              Full test (14 min)
            </button>
          </div>

          <button
            type="button"
            onClick={() =>
              setExaminerMuted((m) => {
                const next = !m;
                if (next) stopSpeakingTts();
                return next;
              })
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
            title="Toggle Examiner Voice"
          >
            {examinerMuted ? <VolumeX className="h-4 w-4 text-rose-600" /> : <Volume2 className="h-4 w-4 text-indigo-600" />}
            {examinerMuted ? "Muted" : "Voice on"}
          </button>

          <button
            type="button"
            onClick={() => setHistoryOpen((v) => !v)}
            className="no-print inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <History className="h-3.5 w-3.5 text-indigo-600" />
            Past reports ({pastReports.length})
          </button>

          <ConfirmButton
            key={selectedTopic?.id}
            question="Clear your unsent answers and notes for this set?"
            confirmLabel="Clear them"
            needsConfirm={hasSpeakingWork(draft) || Boolean(interimText.trim())}
            onConfirm={handleReset}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Reset
          </ConfirmButton>
        </div>
      </div>

      {/* Searchable Dual-Pool Speaking Selector (Full Mock Pool 01-50 vs Hard Practice Bank 01-50) */}
      <section className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-semibold gap-0.5">
            <button
              type="button"
              onClick={() => {
                setPool("full_mock");
                setTopicRange("ALL");
                if (fullTopics.length > 0 && (!selectedTopic || selectedTopic.pool_type === "practice_bank")) {
                  void startSessionForTopic(fullTopics[0]);
                }
              }}
              className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                pool === "full_mock" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Full mocks ({fullTopics.length}/50)
            </button>
            <button
              type="button"
              onClick={() => {
                setPool("practice_bank");
                setTopicRange("ALL");
                if (practiceTopics.length > 0 && (!selectedTopic || selectedTopic.pool_type !== "practice_bank")) {
                  void startSessionForTopic(practiceTopics[0]);
                }
              }}
              className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg cursor-pointer ${
                pool === "practice_bank" ? "bg-white text-rose-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Flame className="h-3.5 w-3.5 text-rose-600" />
              Harder ({practiceTopics.length}/50)
            </button>
          </div>
          {pool === "practice_bank" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-bold text-rose-700">
              <Flame className="h-3 w-3" /> Band 8.5–9.0 level, no questions shared with the full mocks
            </span>
          )}
        </div>

        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-slate-800">
              {pool === "practice_bank" ? "Hard Practice Sets" : "Speaking Mocks"} ({completedTopicsCount}/{topics.length} Practiced)
            </span>
            <div className="flex flex-wrap gap-1">
              {SPEAKING_RANGES.map((b) => {
                const countInRange = topics.filter((t, idx) => {
                  const num = t.mock_number ?? idx + 1;
                  return num >= b.min && num <= b.max;
                }).length;
                if (b.id !== "ALL" && countInRange === 0) return null;
                return (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => setTopicRange(b.id)}
                    className={`px-2 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                      topicRange === b.id
                        ? pool === "practice_bank"
                          ? "bg-rose-600 text-white"
                          : "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {b.id === "ALL" ? `All (${topics.length})` : b.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="relative">
            <Search className="h-3.5 w-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              aria-label="Search topics"
              value={topicSearch}
              onChange={(e) => setTopicSearch(e.target.value)}
              placeholder={pool === "practice_bank" ? "Search Hard Practice 01–50..." : "Search Mock 01–50 or theme..."}
              className="rounded-lg border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 w-56 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-2 max-h-48 overflow-y-auto pr-1">
          {/* Holds the list's height while it loads, so the page below does not jump. */}
          {listsLoading && <div className="col-span-full h-48" />}
          {!listsLoading && topics.length > 0 && filteredTopics.length === 0 && (
            <NoMatches
              onClear={() => {
                setTopicSearch("");
                setTopicRange("ALL");
              }}
            />
          )}
          {filteredTopics.map(({ topic: t, displayNum: num }) => {
            const isSelected = selectedTopic?.id === t.id;
            const isHard = t.difficulty_tier === "hard_band9";
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => startSessionForTopic(t)}
                className={`text-left rounded-xl border p-2.5 transition cursor-pointer space-y-1 ${
                  isSelected
                    ? isHard
                      ? "border-rose-500 bg-rose-50/70 ring-1 ring-rose-500"
                      : "border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-500"
                    : "border-slate-200 bg-white hover:border-indigo-300 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className={`text-xs font-bold tabular-nums ${isHard ? "text-rose-700" : "text-indigo-700"}`}>
                    {pool === "practice_bank" ? "Practice" : "Mock"} {String(num).padStart(2, "0")}
                  </span>
                  <div className="flex items-center gap-1">
                    {isHard && (
                      <span className="text-xs font-bold px-1.5 py-0.5 rounded-full bg-rose-100 text-rose-800">
                        Band 9 level
                      </span>
                    )}
                    {t.completed && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />}
                    {t.best_band !== null && t.best_band !== undefined && (
                      <span className="text-xs font-bold px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 tabular-nums">
                        {t.best_band.toFixed(1)}
                      </span>
                    )}
                  </div>
                </div>
                <div className="text-xs font-semibold text-slate-900 line-clamp-1">{t.title}</div>
                <div className="text-xs text-slate-500 truncate">{t.category}</div>
              </button>
            );
          })}
        </div>
      </section>

      {historyOpen && (
        <section className="no-print rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900">Past speaking reports</h2>
            <button type="button" onClick={() => setHistoryOpen(false)} className="text-slate-500 hover:text-slate-800 cursor-pointer">
              <X className="h-4 w-4" />
            </button>
          </div>
          {pastReports.length === 0 ? (
            <p className="text-xs text-slate-500">No graded speaking reports saved yet.</p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-60 overflow-y-auto">
              {pastReports.map((rep) => (
                <button
                  key={rep.id}
                  type="button"
                  onClick={() => loadPastReport(rep.id)}
                  className="text-left rounded-xl border border-slate-200 p-3 hover:border-indigo-300 hover:bg-indigo-50/40 cursor-pointer flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-slate-900 truncate">{rep.title}</div>
                    <div className="text-xs text-slate-500">
                      {rep.task_label}, {rep.word_count} words, {localDay(rep.created_at)}
                    </div>
                  </div>
                  <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 text-xs font-bold tabular-nums shrink-0">
                    Band {rep.overall_band.toFixed(1)}
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {mode === "full" && (
        <div className="rounded-xl bg-indigo-50 border border-indigo-200 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="font-semibold text-indigo-900 flex items-center gap-2">
            <Clock className="h-4 w-4 text-indigo-600" />
            Time left:{" "}
            <span className="font-mono font-bold tabular-nums">{formatClock(examSecondsLeft)}</span>, answers given:{" "}
            <span className="font-bold tabular-nums">
              {turnResults.length} / {totalExamTurns}
            </span>
          </div>
          <button
            type="button"
            onClick={advanceExamStep}
            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-700 cursor-pointer"
          >
            Next Exam Question <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Part Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3">
        {([1, 2, 3] as const).map((part) => (
          <button
            key={part}
            type="button"
            onClick={() => {
              stopRecording({ abort: true, flushInterim: true });
              setActivePart(part);
              setQIndex(0);
              setPrepSeconds(0);
              setPart2AutoSpeakActive(false);
              setPart2SpeakSeconds(0);
            }}
            className={`px-4 py-2 rounded-lg text-sm font-semibold transition-colors cursor-pointer ${
              activePart === part
                ? "bg-indigo-600 text-white shadow-xs"
                : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
            }`}
          >
            Part {part}{" "}
            {part === 1
              ? `(interview, ${selectedTopic?.part1_questions.length || 4} questions)`
              : part === 2
              ? `(Cue Card + ${part2RoundingQs.length} Rounding-Off)`
              : `(discussion, ${selectedTopic?.part3_questions.length || 4} questions)`}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Examiner Prompt + Part 2 Prep/Scratchpad/Rounding-Off + Recorder */}
        <div className="lg:col-span-7 space-y-4">
          <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold text-indigo-600 bg-indigo-50 px-2.5 py-1 rounded-full">
                {selectedTopic ? `Mock ${String(selectedTopic.mock_number ?? 1).padStart(2, "0")}, ` : ""}
                part {activePart}
                {activePart === 2 && qIndex > 0 ? `, follow-up ${qIndex}` : ""}
              </span>
              <button
                type="button"
                disabled={examinerMuted}
                onClick={() => speakText(currentQuestion, examinerMuted)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 hover:text-indigo-900 bg-indigo-50 hover:bg-indigo-100 px-3 py-1.5 rounded-lg disabled:opacity-40 cursor-pointer"
              >
                <Volume2 className="h-3.5 w-3.5" /> Read Question Aloud
              </button>
            </div>

            <p className="text-lg font-semibold text-slate-900 leading-snug">{currentQuestion}</p>

            {/* Authentic Part 2 Cue Card + 1-Min Prep Timer + Scratchpad Notes + Rounding-Off Step */}
            {activePart === 2 && selectedTopic && (
              <div className="space-y-3">
                {qIndex === 0 && (
                  <div className="rounded-xl bg-amber-50/70 border border-amber-200 p-4 space-y-3">
                    <div className="text-xs font-bold text-amber-800">You should say:</div>
                    <ul className="list-disc pl-5 text-sm text-slate-800 space-y-1">
                      {selectedTopic.part2_cue_card.bullets.map((b, i) => (
                        <li key={i}>{b}</li>
                      ))}
                    </ul>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-amber-200/70">
                      <span className="text-xs text-amber-900 font-semibold flex items-center gap-1.5 tabular-nums">
                        <Clock className="h-3.5 w-3.5" />
                        {prepSeconds > 0
                          ? `Preparation Timer: ${formatClock(prepSeconds)} remaining`
                          : "1-Minute Preparation Phase"}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setPart2AutoSpeakActive(false);
                          setPart2SpeakSeconds(0);
                          setPart2TalkFinished(false);
                          setPrepSeconds(60);
                        }}
                        className="text-xs font-semibold px-3 py-1 rounded-md bg-amber-600 text-white hover:bg-amber-700 cursor-pointer"
                      >
                        {prepSeconds > 0 ? "Restart 1-Min Prep" : "Start 1-Min Prep"}
                      </button>
                    </div>

                    <textarea
                      rows={3}
                      aria-label="Preparation notes"
                      value={part2Notes}
                      onChange={(e) => updateDraft((d) => ({ ...d, notes: e.target.value }))}
                      placeholder="Part 2 Scratchpad Notes (jot down 4-5 keywords & Band 8 idioms during your 1-minute prep)..."
                      className="w-full rounded-lg border border-amber-300 bg-white/90 p-2.5 text-xs text-slate-800 focus:outline-none focus:ring-2 focus:ring-amber-500"
                    />
                  </div>
                )}

                {qIndex > 0 && (
                  <div className="rounded-xl bg-indigo-50/70 border border-indigo-200 p-3.5 text-xs text-indigo-900 flex items-start gap-2">
                    <MessageSquare className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
                    <span>
                      <strong>Part 2 Rounding-Off Question {qIndex} of {part2RoundingQs.length}:</strong> Give a natural, concise 2–3 sentence follow-up directly linked to your 2-minute talk before advancing to Part 3.
                    </span>
                  </div>
                )}

                {/* Part 2 Sub-Step Switcher: Cue Card Talk -> Rounding-Off Q1/Q2 */}
                {part2RoundingQs.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => {
                        stopRecording({ abort: true, flushInterim: true });
                        setQIndex(0);
                      }}
                      className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                        qIndex === 0 ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      Cue Card Talk (2m)
                    </button>
                    {part2RoundingQs.map((_, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => {
                          stopRecording({ abort: true, flushInterim: true });
                          setQIndex(idx + 1);
                          setPrepSeconds(0);
                          setPart2AutoSpeakActive(false);
                          setPart2SpeakSeconds(0);
                          speakText(part2RoundingQs[idx], examinerMuted);
                        }}
                        className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                          qIndex === idx + 1
                            ? "bg-indigo-600 text-white"
                            : part2TalkFinished
                            ? "bg-indigo-100 text-indigo-800 ring-1 ring-indigo-300 hover:bg-indigo-200"
                            : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        }`}
                      >
                        Rounding-Off Q{idx + 1}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Question Switcher for Part 1 / Part 3 */}
            {activePart !== 2 && selectedTopic && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {(activePart === 1 ? selectedTopic.part1_questions : selectedTopic.part3_questions).map((_, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => {
                      stopRecording({ abort: true, flushInterim: true });
                      setQIndex(idx);
                    }}
                    className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                      qIndex === idx ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    Q{idx + 1}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Voice Recording + Transcript Box */}
          <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  disabled={!selectedTopic}
                  onClick={toggleRecording}
                  className={`disabled:opacity-50 inline-flex items-center gap-2 px-4 py-2.5 rounded-xl font-semibold text-sm transition-colors cursor-pointer ${
                    isRecording
                      ? "bg-rose-600 text-white hover:bg-rose-700 shadow-sm"
                      : "bg-indigo-600 text-white hover:bg-indigo-700 shadow-xs"
                  }`}
                >
                  {isRecording ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                  {isRecording ? "Stop Speaking" : "Start speaking"}
                </button>
                {isRecording && (
                  <span className="inline-flex items-center gap-1.5 text-sm font-mono font-semibold text-rose-600 tabular-nums">
                    <span className="h-2 w-2 rounded-full bg-rose-600 animate-ping" />
                    {formatClock(recSeconds)}
                  </span>
                )}
              </div>
              <span className="text-xs font-medium text-slate-500 tabular-nums">
                {liveWordCount} words {recSeconds > 0 ? `in ${recSeconds}s` : "(min 5 words to grade)"}
              </span>
            </div>

            {!speechRecSupported && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 flex items-center gap-2">
                <Info className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                <span>
                  Live browser SpeechRecognition is unavailable in this browser (use Chrome/Edge for live voice capture, or type your spoken response below).
                </span>
              </div>
            )}

            {part2StatusBadge && (
              <div className={`rounded-lg px-3 py-2 text-xs font-semibold tabular-nums ${part2StatusBadge.color}`}>
                {part2StatusBadge.text}
              </div>
            )}

            <textarea
              rows={5}
              aria-label="Your spoken or typed answer"
              disabled={!selectedTopic}
              value={fullLiveTranscript}
              onChange={(e) => {
                setTranscript(e.target.value);
                setInterimText("");
              }}
              placeholder="Click 'Start speaking' and speak naturally, or type your response here if your mic is unavailable..."
              className="w-full rounded-xl border border-slate-300 bg-slate-50 p-3.5 text-sm text-slate-900 leading-relaxed focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600"
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs text-slate-500">
                Answers need at least five words to get a score. Unsent answers are kept on this computer.
              </span>
              <button
                type="button"
                disabled={submitting || liveWordCount < 5}
                onClick={handleSubmitTurn}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
              >
                {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                {submitting ? "Evaluating with AI..." : "Get my band"}
              </button>
            </div>
          </div>
        </div>

        {/* Right: Honest 4-Criterion Examiner Breakdown */}
        <div className="lg:col-span-5 space-y-4">
          {!latest ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center space-y-2">
              <Sparkles className="h-8 w-8 text-indigo-400 mx-auto" />
              <h2 className="font-semibold text-slate-800">Your feedback will appear here</h2>
              <p className="text-xs text-slate-500 leading-relaxed">
                Speak or type a full answer to receive equal-weight 4-criterion Band 0–9 grading, real WPM &amp; filler metrics,
                tailored Band 8–9 vocabulary upgrades, grammar fixes, and a Band 8.5–9.0 rewrite.
              </p>
            </div>
          ) : (
            <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
              <div className="flex items-center justify-between border-b border-slate-100 pb-4">
                <div className="space-y-1">
                  <div className="inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                    <Sparkles className="h-3 w-3" />
                    {latest.provider_label && latest.model_used
                      ? `Graded by ${latest.provider_label} (${latest.model_used})`
                      : latest.evaluation_mode || "AI Examiner"}
                  </div>
                  <div className="text-3xl font-bold text-indigo-700 tabular-nums">
                    Band {latest.scores.overall_band.toFixed(1)}
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-xs text-slate-500">Session Avg</div>
                  <div className="text-lg font-bold text-slate-900 tabular-nums">
                    {latest.session_overall_band.toFixed(1)}
                  </div>
                </div>
              </div>

              {/* 4 Equal-Weight Criteria (25% each) */}
              <div className="grid grid-cols-2 gap-2.5 text-xs">
                {[
                  { label: "Fluency & Coherence", val: latest.scores.fluency_coherence },
                  { label: "Lexical Resource", val: latest.scores.lexical_resource },
                  { label: "Grammar Range", val: latest.scores.grammatical_range },
                  { label: "Pronunciation (Est.)", val: latest.scores.pronunciation_estimated },
                ].map((c) => (
                  <div key={c.label} className="rounded-lg bg-slate-50 border border-slate-200 p-2.5 flex justify-between">
                    <span className="text-slate-600">{c.label}</span>
                    <span className="font-bold text-slate-900 tabular-nums">{c.val.toFixed(1)}</span>
                  </div>
                ))}
              </div>

              {latest.pronunciation_note && (
                <div className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-xs text-slate-600 flex items-start gap-1.5">
                  <Info className="h-3.5 w-3.5 text-indigo-600 mt-0.5 shrink-0" />
                  <span>{latest.pronunciation_note}</span>
                </div>
              )}

              {/* Objective Acoustic Metrics */}
              <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 space-y-2">
                <div className="text-xs font-bold text-slate-700">Objective Fluency Metrics</div>
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-lg bg-white p-2 border border-slate-100">
                    <div className="text-xs text-slate-500">Speed</div>
                    <div className="font-bold text-sm text-slate-900 tabular-nums">
                      {latest.metrics.words_per_minute ? `${latest.metrics.words_per_minute} WPM` : "Text"}
                    </div>
                  </div>
                  <div className="rounded-lg bg-white p-2 border border-slate-100">
                    <div className="text-xs text-slate-500">Fillers</div>
                    <div className="font-bold text-sm text-amber-700 tabular-nums">{latest.metrics.filler_count}</div>
                  </div>
                  <div className="rounded-lg bg-white p-2 border border-slate-100">
                    <div className="text-xs text-slate-500">Vocab Diversity</div>
                    <div className="font-bold text-sm text-emerald-700 tabular-nums">
                      {Math.round(latest.metrics.lexical_diversity_ratio * 100)}%
                    </div>
                  </div>
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="text-xs font-bold text-slate-700">Examiner Feedback</div>
                <p className="text-sm text-slate-700 leading-relaxed">{latest.feedback}</p>
              </div>

              {latest.lexical_upgrades && latest.lexical_upgrades.length > 0 && (
                <div className="rounded-xl bg-indigo-50/60 border border-indigo-200 p-3.5 space-y-1.5">
                  <div className="text-xs font-bold text-indigo-800">Band 8–9 Lexical Upgrades</div>
                  <ul className="text-xs text-slate-800 space-y-1">
                    {latest.lexical_upgrades.map((u, i) => (
                      <li key={i}>{u}</li>
                    ))}
                  </ul>
                </div>
              )}

              {latest.grammar_corrections && latest.grammar_corrections.length > 0 && (
                <div className="rounded-xl bg-amber-50/60 border border-amber-200 p-3.5 space-y-1.5">
                  <div className="text-xs font-bold text-amber-900">Grammar Corrections</div>
                  <ul className="text-xs text-slate-800 space-y-1">
                    {latest.grammar_corrections.map((g, i) => (
                      <li key={i}>{g}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-emerald-800">Band 8.5–9.0 Model Upgrade</span>
                  <button
                    type="button"
                    onClick={() => speakText(latest.suggested_answer, false)}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:text-emerald-900 cursor-pointer"
                  >
                    <Play className="h-3 w-3" /> Listen
                  </button>
                </div>
                <p className="text-sm text-slate-800 leading-relaxed">{latest.suggested_answer}</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Full-Width Interactive Line-by-Line Speaking Transcript Markup & Side-by-Side Band 9 */}
      {latest && (
        <AnnotatedFeedbackView
          title="Line-by-Line Speaking Transcript Markup & Band 9 Comparison"
          submittedText={latest.transcript}
          lineAnnotations={latest.line_annotations || []}
          band9Rewrite={latest.band9_model_rewrite || latest.suggested_answer}
        />
      )}
    </div>
  );
}
