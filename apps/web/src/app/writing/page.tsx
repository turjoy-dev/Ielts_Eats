"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Award,
  CheckCircle2,
  Clock,
  FileText,
  Flame,
  History,
  Loader2,
  RotateCcw,
  Save,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { NoMatches } from "@/components/NoMatches";
import { AnnotatedFeedbackView } from "@/components/AnnotatedFeedbackView";
import { ConfirmButton } from "@/components/ConfirmButton";
import { Task1VisualRenderer } from "@/components/Task1VisualRenderer";
import {
  api,
  type ReportHistoryItem,
  type WritingEvaluation,
  type WritingMockSummary,
  type WritingPairEvaluation,
  type WritingPrompt,
} from "@/lib/api";
import { localDay } from "@/lib/localDay";

const DRAFT_PREFIX = "ielts_eats_writing_draft_v1_";

type StudioMode = "full_mock" | "practice_bank" | "single" | "general";

const TASK2_CATEGORIES = [
  "Opinion (Agree/Disagree)",
  "Discussion (Both Views)",
  "Advantages & Disadvantages",
  "Problem & Solution",
  "Two-Part Question",
] as const;

const VISUAL_TYPE_LABEL: Record<string, string> = {
  line_graph: "Line Graph",
  bar_chart: "Bar Chart",
  pie_chart: "Pie Charts",
  table: "Table",
  process: "Process",
  map_comparison: "Map Comparison",
};

const RANGE_BUCKETS = [
  { id: "ALL", label: "All Mocks", min: 1, max: 9999 },
  { id: "1-10", label: "01–10", min: 1, max: 10 },
  { id: "11-20", label: "11–20", min: 11, max: 20 },
  { id: "21-30", label: "21–30", min: 21, max: 30 },
  { id: "31-40", label: "31–40", min: 31, max: 40 },
  { id: "41-50", label: "41–50", min: 41, max: 50 },
] as const;

function countWords(text: string): number {
  const normalized = text.replace(/[\u2018\u2019]/g, "'").trim();
  if (!normalized) return 0;
  return normalized.split(/\s+/).filter((tok) => /[A-Za-z0-9\u00C0-\u024F]/.test(tok)).length;
}

function loadDraftForPrompt(promptId: number): string {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(`${DRAFT_PREFIX}${promptId}`) || "";
  } catch {
    return "";
  }
}

function saveDraftForPrompt(promptId: number, text: string): boolean {
  if (typeof window === "undefined") return false;
  try {
    const key = `${DRAFT_PREFIX}${promptId}`;
    if (text.trim().length > 0) {
      window.localStorage.setItem(key, text);
      return true;
    }
    window.localStorage.removeItem(key);
    return false;
  } catch {
    return false;
  }
}

function EvaluationReportCard({
  result,
  taskType,
  fallbackText,
  headingPrefix,
}: {
  result: WritingEvaluation;
  taskType: "TASK_1" | "TASK_2";
  fallbackText: string;
  headingPrefix?: string;
}) {
  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div
            className={`inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full border ${
              result.evaluation_mode === "deterministic_offline_fallback"
                ? "text-amber-800 bg-amber-50 border-amber-200"
                : "text-emerald-700 bg-emerald-50 border-emerald-200"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            {result.evaluation_mode === "deterministic_offline_fallback"
              ? "Deterministic Offline Fallback (AI unreachable)"
              : `Graded by ${result.provider_label || "AI"} (${result.model_used})`}
          </div>
          <h3 className="text-xl font-bold text-slate-900 mt-1 tabular-nums">
            {headingPrefix ? `${headingPrefix}: ` : ""}Band {result.scores.overall_band.toFixed(1)}
          </h3>
          <div className="text-xs text-slate-500 tabular-nums mt-0.5">
            {result.word_count} words{result.min_words ? ` (min ${result.min_words})` : ""}
            {result.under_length ? ", under the word target" : ""}
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: taskType === "TASK_1" ? "Task Achievement" : "Task Response", score: result.scores.task_achievement },
            { label: "Coherence & Cohesion", score: result.scores.coherence_cohesion },
            { label: "Lexical Resource", score: result.scores.lexical_resource },
            { label: "Grammar Range", score: result.scores.grammatical_range },
          ].map((c) => (
            <div key={c.label} className="rounded-xl bg-slate-50 border border-slate-200 px-3.5 py-2.5 text-center">
              <div className="text-xs text-slate-500">{c.label}</div>
              <div className="text-lg font-bold text-indigo-700 tabular-nums">{c.score.toFixed(1)}</div>
            </div>
          ))}
        </div>
      </div>

      <p className="text-sm text-slate-700 leading-relaxed">{result.summary_feedback}</p>

      {result.paragraph_feedback && (
        <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-1">
          <div className="text-xs font-bold text-slate-700">Paragraph Structure & Flow</div>
          <p className="text-sm text-slate-700 leading-relaxed">{result.paragraph_feedback}</p>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-xl bg-emerald-50/60 border border-emerald-200 p-4 space-y-2">
          <div className="text-xs font-bold text-emerald-800">Strengths</div>
          <ul className="space-y-1.5 text-sm text-slate-800">
            {result.strengths.map((s, i) => (
              <li key={i} className="flex items-start gap-2">
                <CheckCircle2 className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" />
                <span>{s}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="rounded-xl bg-amber-50/60 border border-amber-200 p-4 space-y-2">
          <div className="text-xs font-bold text-amber-800">Priority Fixes</div>
          <ul className="space-y-1.5 text-sm text-slate-800">
            {result.improvements.map((s, i) => (
              <li key={i} className="flex items-start gap-2">
                <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5 shrink-0" />
                <span>{s}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <AnnotatedFeedbackView
        title="Line-by-Line Interactive Essay Markup & Band 9 Comparison"
        submittedText={result.essay_text || fallbackText}
        lineAnnotations={result.line_annotations || []}
        band9Rewrite={result.band9_model_rewrite || result.band8_rewrite}
      />

      {result.annotations.length > 0 && (
        <div className="space-y-2.5">
          <h4 className="text-sm font-bold text-slate-900">Grammar Fixes & Band 8–9 Lexical Upgrades</h4>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {result.annotations.map((a, i) => (
              <div key={i} className="rounded-xl border border-slate-200 p-3.5 space-y-1.5 text-xs">
                <span className="inline-block font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                  {a.category}
                </span>
                <div className="text-rose-700 line-through">{a.original}</div>
                <div className="text-emerald-800 font-semibold">{a.suggestion}</div>
                <div className="text-slate-600">{a.issue}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {result.band8_rewrite && (
        <div className="rounded-xl bg-indigo-50/50 border border-indigo-200 p-5 space-y-2">
          <h4 className="text-sm font-bold text-indigo-900">Band 8.5–9.0 Model Rewrite</h4>
          <p className="text-sm text-slate-800 leading-7 whitespace-pre-line">{result.band8_rewrite}</p>
        </div>
      )}
    </div>
  );
}

export default function WritingLabPage() {
  const [fullMocks, setFullMocks] = useState<WritingMockSummary[]>([]);
  const [practiceMocks, setPracticeMocks] = useState<WritingMockSummary[]>([]);
  const [prompts, setPrompts] = useState<WritingPrompt[]>([]);
  const [listsLoading, setListsLoading] = useState(true);
  const [mode, setMode] = useState<StudioMode>("full_mock");

  // Paired Academic Writing (Full Mock Pool A + Hard Practice Pool B) state
  const [selectedMock, setSelectedMock] = useState<WritingMockSummary | null>(null);
  const [activePart, setActivePart] = useState<"TASK_1" | "TASK_2">("TASK_1");
  const [task1Essay, setTask1Essay] = useState("");
  const [task2Essay, setTask2Essay] = useState("");
  const [pairResult, setPairResult] = useState<WritingPairEvaluation | null>(null);
  const [pairFeedbackTab, setPairFeedbackTab] = useState<"TASK_1" | "TASK_2">("TASK_2");
  const [mockSearch, setMockSearch] = useState("");
  const [mockRange, setMockRange] = useState<string>("ALL");
  const [visualFilter, setVisualFilter] = useState<string>("ALL");
  const [categoryFilter, setCategoryFilter] = useState<string>("ALL");

  // Single Task / General Letters state
  const [selectedSingle, setSelectedSingle] = useState<WritingPrompt | null>(null);
  const [singleFilter, setSingleFilter] = useState<"ALL" | "TASK_1" | "TASK_2">("ALL");
  const [singleEssay, setSingleEssay] = useState("");
  const [singleResult, setSingleResult] = useState<WritingEvaluation | null>(null);
  const [loadedReportTaskType, setLoadedReportTaskType] = useState<"TASK_1" | "TASK_2" | null>(null);
  const [loadedReportPromptId, setLoadedReportPromptId] = useState<number | null>(null);
  const [deepLinkFullExam, setDeepLinkFullExam] = useState(false);

  // Shared CBT timer & history state
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(null);
  const [secondsLeft, setSecondsLeft] = useState(3600);
  const [timerRunning, setTimerRunning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [pastReports, setPastReports] = useState<ReportHistoryItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submittingRef = useRef(false);
  const viewingHistoricalReportRef = useRef(false);

  const loadPastReport = async (reportId: number) => {
    try {
      const rep = await api.getReportDetail("writing", reportId);
      viewingHistoricalReportRef.current = true;
      const targetMode: StudioMode = rep.exam_track === "General" ? "general" : "single";
      setMode(targetMode);
      setDeepLinkFullExam(false);
      setLoadedReportPromptId(rep.prompt_id ?? null);
      setLoadedReportTaskType(
        rep.task_type === "TASK_1" || /task[\s_]*1/i.test(rep.task_type || rep.title || "") ? "TASK_1" : "TASK_2"
      );
      if (rep.prompt_id) {
        const matched = prompts.find((p) => p.id === rep.prompt_id);
        if (matched) setSelectedSingle(matched);
      }
      setSingleEssay(rep.submitted_text);
      setPairResult(null);
      setSingleResult({
        id: rep.id,
        prompt_id: rep.prompt_id ?? 0,
        essay_text: rep.submitted_text,
        word_count: rep.word_count,
        min_words: rep.min_words,
        under_length: rep.under_length,
        time_spent_seconds: rep.time_spent_seconds ?? 0,
        scores: {
          task_achievement: rep.scores.task_achievement ?? 0,
          coherence_cohesion: rep.scores.coherence_cohesion ?? 0,
          lexical_resource: rep.scores.lexical_resource ?? 0,
          grammatical_range: rep.scores.grammatical_range ?? 0,
          overall_band: rep.scores.overall_band ?? 0,
        },
        summary_feedback: rep.summary_feedback,
        strengths: rep.strengths || [],
        improvements: rep.improvements || [],
        annotations: rep.annotations || [],
        line_annotations: rep.line_annotations || [],
        band8_rewrite: rep.band9_model_rewrite || "",
        band9_model_rewrite: rep.band9_model_rewrite || "",
        model_used: rep.model_used || "",
        created_at: rep.created_at,
      });
      setHistoryOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load past report");
    }
  };

  useEffect(() => {
    let requestedPromptId: number | null = null;
    let requestedMockNumber: number | null = null;
    let requestedReportId: number | null = null;
    let requestedMode: string | null = null;
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      requestedMode = params.get("mode");
      const pid = Number(params.get("promptId"));
      if (Number.isInteger(pid) && pid > 0) requestedPromptId = pid;
      const mnum = Number(params.get("mockNumber"));
      if (Number.isInteger(mnum) && mnum > 0) requestedMockNumber = mnum;
      const rid = Number(params.get("reportId"));
      if (Number.isInteger(rid) && rid > 0) requestedReportId = rid;
    }

    api.getReportsHistory("writing", 25).then(setPastReports).catch(() => null);
    if (requestedReportId) {
      loadPastReport(requestedReportId);
    }

    Promise.all([
      api.getWritingMocks("full_mock"),
      api.getWritingMocks("practice_bank"),
      api.getWritingPrompts(),
    ])
      .then(([fullList, practiceList, promptList]) => {
        setFullMocks(fullList);
        setPracticeMocks(practiceList);
        setPrompts(promptList);

        const initialPoolList = requestedMode === "practice" && practiceList.length > 0 ? practiceList : fullList;
        if (initialPoolList.length > 0) {
          const targetMock =
            (requestedMockNumber && initialPoolList.find((m) => m.mock_number === requestedMockNumber)) ||
            initialPoolList[0];
          setSelectedMock(targetMock);
          setTask1Essay(loadDraftForPrompt(targetMock.task1.id));
          setTask2Essay(loadDraftForPrompt(targetMock.task2.id));
        }

        const academicPrompts = promptList.filter((p) => p.exam_track !== "General");
        const generalPrompts = promptList.filter((p) => p.exam_track === "General");

        // Never overwrite mode/essay when user deep-linked directly to a past graded report
        if (requestedReportId) {
          if (academicPrompts.length > 0) {
            setSelectedSingle((prev) => prev || academicPrompts[0]);
          }
          return;
        }

        if (requestedPromptId) {
          // If launched from Full Mock Hub (?mode=full&promptId=...) and prompt belongs to a paired mock, open Full Mock Mode
          if (requestedMode === "full") {
            const pairedMock = fullList.find(
              (m) => m.task1.id === requestedPromptId || m.task2.id === requestedPromptId
            );
            if (pairedMock) {
              setMode("full_mock");
              setDeepLinkFullExam(true);
              setSelectedMock(pairedMock);
              setActivePart(pairedMock.task2.id === requestedPromptId ? "TASK_2" : "TASK_1");
              setTask1Essay(loadDraftForPrompt(pairedMock.task1.id));
              setTask2Essay(loadDraftForPrompt(pairedMock.task2.id));
              setSecondsLeft(60 * 60);
              if (academicPrompts.length > 0) {
                setSelectedSingle(academicPrompts[0]);
                setSingleEssay(loadDraftForPrompt(academicPrompts[0].id));
              }
              return;
            }
          }

          const matchedPrompt = promptList.find((p) => p.id === requestedPromptId);
          if (matchedPrompt) {
            const targetMode: StudioMode = matchedPrompt.exam_track === "General" ? "general" : "single";
            setMode(targetMode);
            setDeepLinkFullExam(requestedMode === "full");
            setSelectedSingle(matchedPrompt);
            setSingleEssay(loadDraftForPrompt(matchedPrompt.id));
            setSecondsLeft(matchedPrompt.recommended_minutes * 60);
            return;
          }
        }

        if (requestedMode === "practice" && practiceList.length > 0) {
          setMode("practice_bank");
          setDeepLinkFullExam(false);
          setSecondsLeft(60 * 60);
          if (academicPrompts.length > 0) {
            setSelectedSingle(academicPrompts[0]);
            setSingleEssay(loadDraftForPrompt(academicPrompts[0].id));
          }
        } else if (requestedMode === "general" && generalPrompts.length > 0) {
          setMode("general");
          setDeepLinkFullExam(false);
          setSelectedSingle(generalPrompts[0]);
          setSingleEssay(loadDraftForPrompt(generalPrompts[0].id));
          setSecondsLeft(generalPrompts[0].recommended_minutes * 60);
        } else if (requestedMode === "single" && academicPrompts.length > 0) {
          setMode("single");
          setDeepLinkFullExam(false);
          setSelectedSingle(academicPrompts[0]);
          setSingleEssay(loadDraftForPrompt(academicPrompts[0].id));
          setSecondsLeft(academicPrompts[0].recommended_minutes * 60);
        } else {
          setMode("full_mock");
          setDeepLinkFullExam(requestedMode === "full");
          setSecondsLeft(60 * 60);
          if (academicPrompts.length > 0) {
            setSelectedSingle(academicPrompts[0]);
            setSingleEssay(loadDraftForPrompt(academicPrompts[0].id));
          }
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load Writing bank"))
      .finally(() => setListsLoading(false));
  }, []);

  const isPairedMode = mode === "full_mock" || mode === "practice_bank";
  const activePoolMocks = mode === "practice_bank" ? practiceMocks : fullMocks;

  // Auto-save drafts in Paired Modes (Full Mock + Hard Practice Bank)
  useEffect(() => {
    if (!isPairedMode || !selectedMock) return;
    const saved = saveDraftForPrompt(selectedMock.task1.id, task1Essay);
    if (saved) setDraftSavedAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  }, [task1Essay, selectedMock, isPairedMode]);

  useEffect(() => {
    if (!isPairedMode || !selectedMock) return;
    const saved = saveDraftForPrompt(selectedMock.task2.id, task2Essay);
    if (saved) setDraftSavedAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  }, [task2Essay, selectedMock, isPairedMode]);

  // Sync prompt selection when a historical report's prompt_id arrives before or after prompts load
  useEffect(() => {
    if (!loadedReportPromptId || prompts.length === 0) return;
    const matched = prompts.find((p) => p.id === loadedReportPromptId);
    if (matched) {
      setSelectedSingle(matched);
      setMode(matched.exam_track === "General" ? "general" : "single");
    }
  }, [loadedReportPromptId, prompts]);

  // Auto-save draft in Single / General mode (never overwrite local drafts while viewing an unmodified historical report)
  useEffect(() => {
    if (isPairedMode || !selectedSingle || viewingHistoricalReportRef.current) return;
    const saved = saveDraftForPrompt(selectedSingle.id, singleEssay);
    if (saved) {
      setDraftSavedAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
    } else {
      setDraftSavedAt(null);
    }
  }, [singleEssay, selectedSingle, isPairedMode]);

  const hasTimeLeft = secondsLeft > 0;
  useEffect(() => {
    if (!timerRunning || !hasTimeLeft) return;
    const t = setInterval(() => {
      setSecondsLeft((s) => {
        if (s <= 1) {
          setTimerRunning(false);
          return 0;
        }
        return s - 1;
      });
    }, 1000);
    return () => clearInterval(t);
  }, [timerRunning, hasTimeLeft]);

  const filteredMocks = useMemo(() => {
    const q = mockSearch.trim().toLowerCase();
    const bucket = RANGE_BUCKETS.find((b) => b.id === mockRange) || RANGE_BUCKETS[0];
    return activePoolMocks.filter((m) => {
      if (m.mock_number < bucket.min || m.mock_number > bucket.max) return false;
      if (visualFilter !== "ALL" && m.visual_type !== visualFilter) return false;
      if (categoryFilter !== "ALL" && m.task2_category !== categoryFilter) return false;
      if (!q) return true;
      return (
        m.title.toLowerCase().includes(q) ||
        m.task1.title.toLowerCase().includes(q) ||
        m.task2.title.toLowerCase().includes(q) ||
        m.task2_category.toLowerCase().includes(q) ||
        String(m.mock_number).includes(q)
      );
    });
  }, [activePoolMocks, mockSearch, mockRange, visualFilter, categoryFilter]);

  const academicPrompts = useMemo(() => prompts.filter((p) => p.exam_track !== "General"), [prompts]);
  const generalPrompts = useMemo(() => prompts.filter((p) => p.exam_track === "General"), [prompts]);

  const filteredSinglePrompts = useMemo(() => {
    const base = mode === "general" ? generalPrompts : academicPrompts;
    if (mode === "general" || singleFilter === "ALL") return base;
    return base.filter((p) => p.task_type === singleFilter);
  }, [mode, generalPrompts, academicPrompts, singleFilter]);

  const activePrompt: WritingPrompt | null =
    isPairedMode
      ? selectedMock
        ? activePart === "TASK_1"
          ? selectedMock.task1
          : selectedMock.task2
        : null
      : selectedSingle;

  const activeEssay =
    isPairedMode ? (activePart === "TASK_1" ? task1Essay : task2Essay) : singleEssay;

  const setActiveEssay = (val: string) => {
    if (isPairedMode) {
      if (activePart === "TASK_1") setTask1Essay(val);
      else setTask2Essay(val);
    } else {
      viewingHistoricalReportRef.current = false;
      setSingleEssay(val);
    }
  };

  const t1Words = countWords(task1Essay);
  const t2Words = countWords(task2Essay);
  const activeWords = countWords(activeEssay);
  const activeMinWords = activePrompt?.min_words || 250;
  const activeUnderLength = activeWords > 0 && activeWords < activeMinWords;

  const formatClock = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const handleSelectMock = (m: WritingMockSummary) => {
    setSelectedMock(m);
    setActivePart("TASK_1");
    setTask1Essay(loadDraftForPrompt(m.task1.id));
    setTask2Essay(loadDraftForPrompt(m.task2.id));
    setSecondsLeft(60 * 60);
    setTimerRunning(false);
    setPairResult(null);
    setError(null);
  };

  const handleSwitchMode = (nextMode: StudioMode) => {
    viewingHistoricalReportRef.current = false;
    setLoadedReportPromptId(null);
    setMode(nextMode);
    setDeepLinkFullExam(false);
    setLoadedReportTaskType(null);
    setTimerRunning(false);
    setError(null);
    if (nextMode === "full_mock" || nextMode === "practice_bank") {
      const targetPool = nextMode === "practice_bank" ? practiceMocks : fullMocks;
      setMockRange("ALL");
      setPairResult(null);
      if (targetPool.length > 0) {
        const chosen =
          selectedMock && targetPool.some((m) => m.slug === selectedMock.slug)
            ? selectedMock
            : targetPool[0];
        setSelectedMock(chosen);
        setActivePart("TASK_1");
        setTask1Essay(loadDraftForPrompt(chosen.task1.id));
        setTask2Essay(loadDraftForPrompt(chosen.task2.id));
      } else {
        setSelectedMock(null);
      }
      setSecondsLeft(60 * 60);
    } else {
      const pool = nextMode === "general" ? generalPrompts : academicPrompts;
      const chosen =
        selectedSingle && pool.some((p) => p.id === selectedSingle.id)
          ? selectedSingle
          : pool[0] || null;
      setSelectedSingle(chosen);
      setSingleEssay(chosen ? loadDraftForPrompt(chosen.id) : "");
      setSecondsLeft((chosen?.recommended_minutes || 20) * 60);
      setSingleResult(null);
    }
  };

  const handleSelectSingle = (p: WritingPrompt) => {
    viewingHistoricalReportRef.current = false;
    setLoadedReportPromptId(null);
    setSelectedSingle(p);
    setLoadedReportTaskType(null);
    setSingleEssay(loadDraftForPrompt(p.id));
    setSecondsLeft(p.recommended_minutes * 60);
    setTimerRunning(false);
    setSingleResult(null);
    setError(null);
  };

  const handleResetDraft = () => {
    if (isPairedMode && selectedMock) {
      if (activePart === "TASK_1") {
        setTask1Essay("");
        saveDraftForPrompt(selectedMock.task1.id, "");
      } else {
        setTask2Essay("");
        saveDraftForPrompt(selectedMock.task2.id, "");
      }
      setPairResult(null);
    } else if (selectedSingle) {
      viewingHistoricalReportRef.current = false;
      setLoadedReportPromptId(null);
      setSingleEssay("");
      saveDraftForPrompt(selectedSingle.id, "");
      setSingleResult(null);
    }
    setDraftSavedAt(null);
    setError(null);
  };

  const refreshBothWritingPools = () => {
    api.getWritingMocks("full_mock").then(setFullMocks).catch(() => null);
    api.getWritingMocks("practice_bank").then(setPracticeMocks).catch(() => null);
  };

  const handleSubmitPair = async () => {
    if (!selectedMock || submittingRef.current) return;
    if (t1Words < 30 || t2Words < 30) {
      setError(
        `Complete both tasks before submitting the paired set (Task 1: ${t1Words}/30 min words, Task 2: ${t2Words}/30 min words).`
      );
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    setTimerRunning(false);
    const spent = Math.max(0, 60 * 60 - secondsLeft);
    try {
      const res = await api.evaluateWritingPair({
        task1_prompt_id: selectedMock.task1.id,
        task1_essay: task1Essay,
        task2_prompt_id: selectedMock.task2.id,
        task2_essay: task2Essay,
        time_spent_seconds: spent,
      });
      setPairResult(res);
      setPairFeedbackTab("TASK_2");
      refreshBothWritingPools();
      api.getReportsHistory("writing", 25).then(setPastReports).catch(() => null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Paired evaluation failed");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const handleSubmitSingle = async () => {
    if (!selectedSingle || submittingRef.current) return;
    if (activeWords < 30) {
      setError(`Response too short (${activeWords} words). Write at least 30 words for an honest IELTS Band evaluation.`);
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    setTimerRunning(false);
    const spent = Math.max(0, selectedSingle.recommended_minutes * 60 - secondsLeft);
    try {
      const res = await api.evaluateWriting({
        prompt_id: selectedSingle.id,
        essay_text: singleEssay,
        time_spent_seconds: spent,
      });
      setLoadedReportTaskType(selectedSingle.task_type);
      setSingleResult(res);
      refreshBothWritingPools();
      api.getReportsHistory("writing", 25).then(setPastReports).catch(() => null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const completedMockCount = useMemo(() => activePoolMocks.filter((m) => m.completed).length, [activePoolMocks]);
  const isStrictExamCbt = mode === "full_mock" || deepLinkFullExam;

  return (
    <div className="space-y-6">
      {/* Header & Dual-Pool Mode Switcher */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-slate-900">Writing</h1>
          <p className="mt-1 max-w-2xl text-base text-slate-600">
            Write task 1 and task 2, then see your band and line-by-line corrections. {fullMocks.length} full mocks and {practiceMocks.length} harder sets.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-semibold gap-0.5">
            <button
              type="button"
              onClick={() => handleSwitchMode("full_mock")}
              className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                mode === "full_mock" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Full mocks ({fullMocks.length}/50)
            </button>
            <button
              type="button"
              onClick={() => handleSwitchMode("practice_bank")}
              className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg cursor-pointer ${
                mode === "practice_bank" ? "bg-white text-rose-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Flame className="h-3.5 w-3.5 text-rose-600" />
              Harder ({practiceMocks.length}/50)
            </button>
            <button
              type="button"
              onClick={() => handleSwitchMode("single")}
              className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                mode === "single" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              One task ({academicPrompts.length})
            </button>
            <button
              type="button"
              onClick={() => handleSwitchMode("general")}
              className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                mode === "general" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Letters ({generalPrompts.length})
            </button>
          </div>

          <button
            type="button"
            onClick={() => setHistoryOpen((v) => !v)}
            className="no-print inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <History className="h-3.5 w-3.5 text-indigo-600" />
            Past reports ({pastReports.length})
          </button>
        </div>
      </div>

      {/* Past Reports Drawer */}
      {historyOpen && (
        <section className="no-print rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900">Past writing reports</h2>
            <button type="button" onClick={() => setHistoryOpen(false)} className="text-slate-500 hover:text-slate-800 cursor-pointer">
              <X className="h-4 w-4" />
            </button>
          </div>
          {pastReports.length === 0 ? (
            <p className="text-xs text-slate-500">No graded writing reports saved yet.</p>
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

      {/* Mode 1 & 2: Paired Dual-Pool Selector Bar (Full Mock Pool A vs Hard Practice Pool B) */}
      {isPairedMode && (
        <section className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3 shadow-xs">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-slate-800">
                {mode === "practice_bank"
                  ? `Harder sets (${completedMockCount} of ${activePoolMocks.length} finished)`
                  : `Academic Full Mocks (${completedMockCount}/${activePoolMocks.length} Completed)`}
              </span>
              {mode === "practice_bank" && (
                <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-bold text-rose-700">
                  <Flame className="h-3 w-3" /> Band 9 level
                </span>
              )}
              <div className="flex flex-wrap gap-1">
                {RANGE_BUCKETS.map((b) => {
                  const countInBucket = activePoolMocks.filter((m) => m.mock_number >= b.min && m.mock_number <= b.max).length;
                  if (b.id !== "ALL" && countInBucket === 0) return null;
                  return (
                    <button
                      key={b.id}
                      type="button"
                      onClick={() => setMockRange(b.id)}
                      className={`px-2 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                        mockRange === b.id
                          ? mode === "practice_bank"
                            ? "bg-rose-600 text-white"
                            : "bg-indigo-600 text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      {b.label} ({countInBucket})
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Filter by Task 1 visual type"
                value={visualFilter}
                onChange={(e) => setVisualFilter(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 cursor-pointer"
              >
                <option value="ALL">All 6 Visual Types</option>
                {Object.entries(VISUAL_TYPE_LABEL).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter by Task 2 essay category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 cursor-pointer"
              >
                <option value="ALL">All 5 Essay Categories</option>
                {TASK2_CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  aria-label="Search mocks"
                  value={mockSearch}
                  onChange={(e) => setMockSearch(e.target.value)}
                  placeholder={mode === "practice_bank" ? "Search practice sets..." : "Search mocks..."}
                  className="rounded-lg border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 w-44 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-2 max-h-52 overflow-y-auto pr-1">
            {/* Holds the list's height while it loads, so the page below does not jump. */}
            {listsLoading && <div className="col-span-full h-52" />}
            {!listsLoading && activePoolMocks.length > 0 && filteredMocks.length === 0 && (
              <NoMatches
                onClear={() => {
                  setMockSearch("");
                  setMockRange("ALL");
                  setVisualFilter("ALL");
                  setCategoryFilter("ALL");
                }}
              />
            )}
            {filteredMocks.map((m) => {
              const isSelected = selectedMock?.slug === m.slug;
              const isHard = m.difficulty_tier === "hard_band9";
              return (
                <button
                  key={m.slug}
                  type="button"
                  onClick={() => handleSelectMock(m)}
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
                      {mode === "practice_bank" ? "Practice" : "Mock"} {String(m.mock_number).padStart(2, "0")}
                    </span>
                    <div className="flex items-center gap-1">
                      {isHard && (
                        <span className="text-xs font-bold px-1.5 py-0.5 rounded-full bg-rose-100 text-rose-800">
                          Band 9 level
                        </span>
                      )}
                      {m.completed && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />}
                      {m.best_band !== null && (
                        <span className="text-xs font-bold px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 tabular-nums">
                          Best {m.best_band.toFixed(1)}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="text-xs font-semibold text-slate-900 line-clamp-1">
                    {m.title.replace(/^(?:Academic Writing Mock|Hard Practice Writing) \d+:\s*/i, "")}
                  </div>
                  <div className="flex flex-wrap gap-1 text-xs">
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                      {VISUAL_TYPE_LABEL[m.visual_type] || m.visual_type}
                    </span>
                    <span className="px-1.5 py-0.5 rounded bg-indigo-100/70 text-indigo-800 font-medium truncate max-w-full">
                      {m.task2_category.split(" (")[0]}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Mode 3 / 4: Single Task or General Training Selector */}
      {!isPairedMode && (
        <section className="rounded-2xl bg-white border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3 shadow-xs">
          <div className="flex flex-wrap items-center gap-2">
            {mode === "single" &&
              (["ALL", "TASK_1", "TASK_2"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => {
                    setSingleFilter(f);
                    const nextPool = f === "ALL" ? academicPrompts : academicPrompts.filter((p) => p.task_type === f);
                    if (nextPool.length > 0 && (!selectedSingle || !nextPool.some((p) => p.id === selectedSingle.id))) {
                      handleSelectSingle(nextPool[0]);
                    }
                  }}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                    singleFilter === f
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  {f === "ALL" ? `All Academic (${academicPrompts.length})` : f === "TASK_1" ? "Task 1 Visuals" : "Task 2 Essays"}
                </button>
              ))}
            {mode === "general" && (
              <span className="text-xs font-bold text-indigo-800 bg-indigo-50 px-3 py-1.5 rounded-lg">
                General Training Task 1 Letters ({generalPrompts.length} Formal / Semi-Formal / Informal)
              </span>
            )}
          </div>
          <select
            aria-label="Select Writing Prompt"
            value={selectedSingle?.id || ""}
            onChange={(e) => {
              const found = prompts.find((p) => p.id === Number(e.target.value));
              if (found) handleSelectSingle(found);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 max-w-md cursor-pointer"
          >
            {filteredSinglePrompts.map((p) => (
              <option key={p.id} value={p.id}>
                [{p.task_type.replace("_", " ")}, {p.category}] {p.title}
              </option>
            ))}
          </select>
        </section>
      )}

      {/* Holds the place of the bar below while the tests load (it wraps taller on narrow screens). */}
      {isPairedMode && !selectedMock && listsLoading && <div className="h-48 md:h-[138px] lg:h-[94px] xl:h-[63px]" />}

      {/* Paired Academic Writing Part 1 <-> Part 2 Bar */}
      {isPairedMode && selectedMock && (
        <div className={`rounded-xl border px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs ${
          selectedMock.difficulty_tier === "hard_band9"
            ? "bg-rose-50/70 border-rose-200"
            : "bg-indigo-50 border-indigo-200"
        }`}>
          <div className="flex flex-wrap items-center gap-2 font-semibold text-slate-900">
            <ShieldCheck className={`h-4 w-4 shrink-0 ${selectedMock.difficulty_tier === "hard_band9" ? "text-rose-600" : "text-indigo-600"}`} />
            <span>
              {selectedMock.title}. 60 minutes for both tasks. Task 2 counts double.
            </span>
            {selectedMock.difficulty_tier === "hard_band9" && (
              <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2 py-0.5 text-xs font-bold text-white">
                Band 9 level
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setActivePart("TASK_1")}
              className={`px-3 py-1.5 rounded-lg font-semibold cursor-pointer inline-flex items-center gap-1.5 ${
                activePart === "TASK_1"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white border border-indigo-200 text-indigo-800 hover:bg-indigo-100/50"
              }`}
            >
              Part 1: Task 1 (1/3)
              <span
                className={`px-1.5 py-0.5 rounded-full text-xs tabular-nums ${
                  t1Words >= 150
                    ? "bg-emerald-700 text-white"
                    : activePart === "TASK_1"
                    ? "bg-white text-indigo-800"
                    : "bg-slate-100 text-slate-700"
                }`}
              >
                {t1Words}/150w
              </span>
            </button>
            <button
              type="button"
              onClick={() => setActivePart("TASK_2")}
              className={`px-3 py-1.5 rounded-lg font-semibold cursor-pointer inline-flex items-center gap-1.5 ${
                activePart === "TASK_2"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white border border-indigo-200 text-indigo-800 hover:bg-indigo-100/50"
              }`}
            >
              Part 2: Task 2 (2/3)
              <span
                className={`px-1.5 py-0.5 rounded-full text-xs tabular-nums ${
                  t2Words >= 250
                    ? "bg-emerald-700 text-white"
                    : activePart === "TASK_2"
                    ? "bg-white text-indigo-800"
                    : "bg-slate-100 text-slate-700"
                }`}
              >
                {t2Words}/250w
              </span>
            </button>
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Split-Screen CBT Writing Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Prompt + Native SVG/Table Visual */}
        <div className="lg:col-span-5 space-y-4">
          {activePrompt && (
            <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-indigo-700 bg-indigo-50 px-2.5 py-1 rounded-full">
                  {activePrompt.task_type.replace("_", " ")}, {activePrompt.exam_track}, {activePrompt.category}
                </span>
                <span className="text-xs font-semibold text-slate-600">
                  At least {activePrompt.min_words} words, about {activePrompt.recommended_minutes} minutes
                  {isPairedMode ? (activePart === "TASK_1" ? ", one third of your band" : ", two thirds of your band") : ""}
                </span>
              </div>

              <h2 className="text-lg font-bold text-slate-900">{activePrompt.title}</h2>
              <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-line">{activePrompt.prompt_text}</p>

              {/* General Training Letter Checklist */}
              {activePrompt.task_type === "TASK_1" && activePrompt.exam_track === "General" && (
                <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-3.5 text-xs text-indigo-900 space-y-1">
                  <div className="font-bold flex items-center gap-1.5">
                    <FileText className="h-3.5 w-3.5" /> General Training Letter Checklist ({activePrompt.category})
                  </div>
                  <p className="text-indigo-800">
                    Match salutation & sign-off to tone ({activePrompt.category}), cover all 3 bullet points thoroughly, and write at least 150 words.
                  </p>
                </div>
              )}

              {/* Native SVG / Table Renderer for all 6 official Academic Task 1 visuals */}
              {activePrompt.chart_data && <Task1VisualRenderer data={activePrompt.chart_data} />}
            </div>
          )}
        </div>

        {/* Right: Timed CD-IELTS Editor with Auto-Save */}
        <div className="lg:col-span-7 space-y-4">
          <div className="rounded-2xl bg-white border border-slate-200 p-5 space-y-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 font-mono text-sm font-bold tabular-nums px-2.5 py-1 rounded-lg ${
                    secondsLeft <= 300 ? "bg-rose-100 text-rose-800" : "bg-slate-100 text-slate-800"
                  }`}
                >
                  <Clock className="h-4 w-4 text-indigo-600" />
                  {formatClock(secondsLeft)}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    if (secondsLeft === 0) {
                      const resetSec =
                        isPairedMode ? 60 * 60 : (selectedSingle?.recommended_minutes || 20) * 60;
                      setSecondsLeft(resetSec);
                      setTimerRunning(true);
                    } else {
                      setTimerRunning((r) => !r);
                    }
                  }}
                  className="text-xs font-semibold px-2.5 py-1 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  {secondsLeft === 0 ? "Restart Clock" : timerRunning ? "Pause" : "Start"}
                </button>
                <ConfirmButton
                  key={isPairedMode ? `${selectedMock?.task1.id}-${activePart}` : `single-${selectedSingle?.id}`}
                  question={
                    isPairedMode ? `Clear your Task ${activePart === "TASK_1" ? 1 : 2} essay?` : "Clear this essay?"
                  }
                  confirmLabel="Clear it"
                  needsConfirm={Boolean(
                    (isPairedMode ? (activePart === "TASK_1" ? task1Essay : task2Essay) : singleEssay).trim()
                  )}
                  onConfirm={handleResetDraft}
                  className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50 cursor-pointer"
                >
                  <RotateCcw className="h-3 w-3" /> Reset Draft
                </ConfirmButton>
                {isStrictExamCbt && (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold px-2 py-0.5 rounded-md bg-slate-100 text-slate-600">
                    Spellcheck is off
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {draftSavedAt && (
                  <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                    <Save className="h-3 w-3 text-emerald-600" /> Saved {draftSavedAt}
                  </span>
                )}
                <div
                  className={`text-xs font-semibold tabular-nums px-2.5 py-1 rounded-full ${
                    activeUnderLength
                      ? "bg-amber-100 text-amber-800"
                      : activeWords >= activeMinWords
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {activeWords} / {activeMinWords} words{" "}
                  {activeUnderLength ? "(Under target)" : activeWords >= activeMinWords ? "✓" : ""}
                </div>
              </div>
            </div>

            {activeUnderLength && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                <span>
                  Under official IELTS minimum ({activeWords}/{activeMinWords} words). Submitting under length caps Task Achievement at Band 5.5 or lower.
                </span>
              </div>
            )}

            <textarea
              rows={16}
              aria-label="Your answer"
              value={activeEssay}
              spellCheck={isStrictExamCbt ? false : true}
              autoCorrect={isStrictExamCbt ? "off" : "on"}
              autoCapitalize={isStrictExamCbt ? "off" : "sentences"}
              autoComplete={isStrictExamCbt ? "off" : "on"}
              onChange={(e) => {
                setActiveEssay(e.target.value);
                if (!timerRunning && secondsLeft > 0 && e.target.value.length > 0) setTimerRunning(true);
              }}
              placeholder={
                isPairedMode
                  ? activePart === "TASK_1"
                    ? "Write your Academic Task 1 overview & key comparisons here (150+ words)..."
                    : "Write your Academic Task 2 essay here (250+ words, 2/3 score weight)..."
                  : "Write your IELTS response here (clear paragraphs separated by blank lines; drafts auto-save locally)..."
              }
              className="w-full rounded-xl border border-slate-300 bg-slate-50/50 p-4 text-[15px] leading-7 text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600"
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs text-slate-500">
                {isPairedMode
                  ? "Drafts save by themselves for each task."
                  : "Write at least 30 words to get a score."}
              </span>

              {isPairedMode ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setActivePart(activePart === "TASK_1" ? "TASK_2" : "TASK_1")}
                    className="rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                  >
                    Switch to {activePart === "TASK_1" ? "Part 2 (Task 2)" : "Part 1 (Task 1)"}
                  </button>
                  <button
                    type="button"
                    disabled={submitting || t1Words < 30 || t2Words < 30}
                    onClick={handleSubmitPair}
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                  >
                    {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                    {submitting ? "Grading Both Tasks..." : "Submit both tasks"}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={submitting || activeWords < 30}
                  onClick={handleSubmitSingle}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                >
                  {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                  {submitting ? "Evaluating Response..." : "Grade Response"}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Paired Academic Writing Evaluation Report (Official 1/3 + 2/3 Weighting) */}
      {isPairedMode && pairResult && (
        <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-6 shadow-xs">
          <div className="rounded-2xl bg-indigo-600 text-white p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-100">
                <Award className="h-4 w-4" /> Your writing band
              </div>
              <div className="text-3xl font-extrabold tabular-nums">
                Combined Band {pairResult.overall_band.toFixed(1)}
              </div>
              <div className="text-xs text-indigo-100 font-mono">
                {pairResult.formula} = ({pairResult.task1_band.toFixed(1)} + 2 × {pairResult.task2_band.toFixed(1)}) ÷ 3
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="rounded-xl bg-white/15 px-4 py-2.5 text-center backdrop-blur-xs">
                <div className="text-xs text-indigo-100">Task 1 (1/3)</div>
                <div className="text-xl font-bold tabular-nums">{pairResult.task1_band.toFixed(1)}</div>
              </div>
              <div className="rounded-xl bg-white/15 px-4 py-2.5 text-center backdrop-blur-xs">
                <div className="text-xs text-indigo-100">Task 2 (2/3)</div>
                <div className="text-xl font-bold tabular-nums">{pairResult.task2_band.toFixed(1)}</div>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 border-b border-slate-200 pb-3">
            <button
              type="button"
              onClick={() => setPairFeedbackTab("TASK_1")}
              className={`px-4 py-2 rounded-lg text-xs font-bold cursor-pointer ${
                pairFeedbackTab === "TASK_1"
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              Part 1 Feedback (task 1, band {pairResult.task1_band.toFixed(1)})
            </button>
            <button
              type="button"
              onClick={() => setPairFeedbackTab("TASK_2")}
              className={`px-4 py-2 rounded-lg text-xs font-bold cursor-pointer ${
                pairFeedbackTab === "TASK_2"
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              Part 2 Feedback (task 2, band {pairResult.task2_band.toFixed(1)})
            </button>
          </div>

          {pairFeedbackTab === "TASK_1" ? (
            <EvaluationReportCard
              key="pair-task-1"
              result={pairResult.task1}
              taskType="TASK_1"
              fallbackText={task1Essay}
              headingPrefix="Part 1 (Academic Task 1)"
            />
          ) : (
            <EvaluationReportCard
              key="pair-task-2"
              result={pairResult.task2}
              taskType="TASK_2"
              fallbackText={task2Essay}
              headingPrefix="Part 2 (Academic Task 2)"
            />
          )}
        </section>
      )}

      {/* Single Task / General Letter Evaluation Report */}
      {!isPairedMode && singleResult && (
        <section className="rounded-2xl bg-white border border-slate-200 p-6 shadow-xs">
          <EvaluationReportCard
            key={`single-${singleResult.id}`}
            result={singleResult}
            taskType={loadedReportTaskType || selectedSingle?.task_type || "TASK_2"}
            fallbackText={singleEssay}
            headingPrefix="Overall"
          />
        </section>
      )}
    </div>
  );
}
