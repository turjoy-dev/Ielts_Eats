"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  Cpu,
  Database,
  FileUp,
  Globe,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  Upload,
} from "lucide-react";
import {
  api,
  type FactoryStats,
  type FileImportResult,
  type OpenSourceBuildResult,
  type QuestionBankItem,
  type QuestionBankListResponse,
  type ScalerJobType,
  type ScalerProviderOverride,
  type ScalerStatusResponse,
} from "@/lib/api";

type ModuleKey = "reading" | "listening" | "writing" | "speaking";
type StudioTab = "open_source" | "import_file" | "manager" | "scaler";

interface ScalerPreset {
  id: string;
  label: string;
  detail: string;
  job_type: ScalerJobType;
  count: number;
}

const SCALER_PRESETS: ScalerPreset[] = [
  {
    id: "vocab_2",
    label: "Next 2 Vocab Topics",
    detail: "+500 verified Band 8–9 words (resumable checkpoints)",
    job_type: "vocab_shards",
    count: 2,
  },
  {
    id: "vocab_all",
    label: "All Remaining Vocab",
    detail: "Auto-scale remaining topics to 5,000 verified words",
    job_type: "vocab_shards",
    count: 20,
  },
  {
    id: "listening_5",
    label: "Next 5 Listening Mocks",
    detail: "+5 full 4-Part / 40-Q Listening CBT exams",
    job_type: "listening_mocks",
    count: 5,
  },
  {
    id: "reading_5",
    label: "Next 5 Reading Mocks",
    detail: "+5 full 3-Passage / 40-Q Academic Reading exams",
    job_type: "reading_mocks",
    count: 5,
  },
  {
    id: "writing_5",
    label: "Next 5 Writing Mocks",
    detail: "+5 paired Task 1 + Task 2 Academic Writing sets",
    job_type: "writing_mocks",
    count: 5,
  },
];

const TOPIC_SUGGESTIONS: Record<ModuleKey, string[]> = {
  reading: ["CRISPR Gene Editing", "Urban Heat Islands", "Ocean Acidification", "Quantum Cryptography"],
  listening: ["University Marine Biology Field Trip", "Municipal Cycling Infrastructure", "Archaeological Museum Tour"],
  writing: ["Renewable Energy", "CO2 Emissions", "Internet Adoption", "Urban Population Growth"],
  speaking: ["Sustainable Architecture", "Digital Minimalism", "Lifelong Learning", "Public Libraries"],
};

const SOURCE_BADGES: Record<string, { label: string; style: string }> = {
  built_in: { label: "Built-in Bank", style: "bg-slate-100 text-slate-700 border-slate-200" },
  open_academic_api: { label: "Open Academic API", style: "bg-indigo-50 text-indigo-700 border-indigo-200" },
  user_import: { label: "User Import", style: "bg-emerald-50 text-emerald-700 border-emerald-200" },
};

export default function MockFactoryPage() {
  const [tab, setTab] = useState<StudioTab>("open_source");
  const [stats, setStats] = useState<FactoryStats | null>(null);
  const [bankItems, setBankItems] = useState<QuestionBankListResponse>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Tab 1: Open-License Academic Builder
  const [osModule, setOsModule] = useState<ModuleKey>("writing");
  const [osSource, setOsSource] = useState<"auto" | "wikipedia" | "arxiv" | "worldbank">("auto");
  const [osDifficulty, setOsDifficulty] = useState<"Band 7-8" | "Band 8-9">("Band 7-8");
  const [osWritingTask, setOsWritingTask] = useState<"TASK_1" | "TASK_2">("TASK_1");
  const [osListeningPart, setOsListeningPart] = useState<number>(1);
  const [osTopic, setOsTopic] = useState("Renewable Energy");
  const [building, setBuilding] = useState(false);
  const [lastBuilt, setLastBuilt] = useState<OpenSourceBuildResult | null>(null);

  // Tab 2: Local File Importer (.json / .txt / .md / .pdf)
  const [fileModule, setFileModule] = useState<ModuleKey>("reading");
  const [fileTitle, setFileTitle] = useState("");
  const [fileDifficulty, setFileDifficulty] = useState<"Band 7-8" | "Band 8-9">("Band 7-8");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [importingFile, setImportingFile] = useState(false);
  const [filePreview, setFilePreview] = useState<FileImportResult | null>(null);

  // Tab 3: Question Bank Manager + Quick Bundle Creator
  const [mgrFilter, setMgrFilter] = useState<"all" | ModuleKey>("all");
  const [bundleTitle, setBundleTitle] = useState("");
  const [bundleListeningId, setBundleListeningId] = useState<string>("");
  const [bundleReadingId, setBundleReadingId] = useState<string>("");
  const [bundleWritingId, setBundleWritingId] = useState<string>("");
  const [bundleSpeakingId, setBundleSpeakingId] = useState<string>("");
  const [creatingBundle, setCreatingBundle] = useState(false);
  const [deletingKey, setDeletingKey] = useState<string | null>(null);

  // Tab 4: Live Dataset Scaler & Background Job Monitor
  const [scalerStatus, setScalerStatus] = useState<ScalerStatusResponse | null>(null);
  const [scalerJobType, setScalerJobType] = useState<ScalerJobType>("vocab_shards");
  const [scalerCount, setScalerCount] = useState<number>(2);
  const [scalerProvider, setScalerProvider] = useState<ScalerProviderOverride>("auto");
  const [scalerActionBusy, setScalerActionBusy] = useState(false);
  const logContainerRef = useRef<HTMLDivElement | null>(null);
  const prevScalerStateRef = useRef<string>("idle");

  const mountedRef = useRef(true);
  const actionBusyRef = useRef(false);

  const syncSelectedId = (
    setter: React.Dispatch<React.SetStateAction<string>>,
    list: QuestionBankItem[] | undefined
  ) => {
    setter((prev) => {
      const items = list || [];
      if (prev && items.some((it) => String(it.id) === prev)) return prev;
      return items[0] ? String(items[0].id) : "";
    });
  };

  const refreshAll = useCallback(async () => {
    setLoadError(null);
    try {
      const [s, items, scaler] = await Promise.all([
        api.getFactoryStats(),
        api.getQuestionBankItems("all"),
        api.getScalerStatus().catch(() => null),
      ]);
      if (!mountedRef.current) return;
      setStats(s);
      setBankItems(items);
      if (scaler) {
        setScalerStatus(scaler);
        prevScalerStateRef.current = scaler.state;
      }
      syncSelectedId(setBundleListeningId, items.listening);
      syncSelectedId(setBundleReadingId, items.reading);
      syncSelectedId(setBundleWritingId, items.writing);
      syncSelectedId(setBundleSpeakingId, items.speaking);
    } catch (err) {
      if (!mountedRef.current) return;
      setLoadError(err instanceof Error ? err.message : "Could not load Question Bank inventory");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void refreshAll();
    return () => {
      mountedRef.current = false;
    };
  }, [refreshAll]);

  // Poll GET /api/factory/scaler/status every 2.5s ONLY while a job is actively running
  useEffect(() => {
    if (scalerStatus?.state !== "running") return;

    let cancelled = false;
    let activeController: AbortController | null = null;

    const pollOnce = async () => {
      if (cancelled) return;
      activeController?.abort();
      const controller = new AbortController();
      activeController = controller;
      try {
        const next = await api.getScalerStatus(controller.signal);
        if (cancelled || !mountedRef.current) return;
        const wasRunning = prevScalerStateRef.current === "running";
        prevScalerStateRef.current = next.state;
        setScalerStatus(next);
        if (wasRunning && next.state !== "running") {
          void refreshAll();
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
      }
    };

    const timer = window.setInterval(() => {
      void pollOnce();
    }, 2500);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
      activeController?.abort();
    };
  }, [scalerStatus?.state, refreshAll]);

  // Keep live terminal scrolled to newest output line
  useEffect(() => {
    const el = logContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [scalerStatus?.logs.length]);

  const handleStartScaler = async () => {
    if (scalerActionBusy) return;
    setScalerActionBusy(true);
    setNotice(null);
    try {
      const clampedCount = Math.max(1, Math.min(50, Math.round(scalerCount) || 1));
      const next = await api.startScalerJob({
        job_type: scalerJobType,
        count: clampedCount,
        provider_override: scalerProvider,
      });
      if (!mountedRef.current) return;
      prevScalerStateRef.current = next.state;
      setScalerStatus(next);
      setNotice({
        kind: "ok",
        text: `Background build started (${scalerJobType}, batch=${clampedCount}, provider=${next.effective_provider ?? scalerProvider}).`,
      });
    } catch (err) {
      if (!mountedRef.current) return;
      setNotice({
        kind: "err",
        text: err instanceof Error ? err.message : "Could not start background scaler job",
      });
    } finally {
      if (mountedRef.current) setScalerActionBusy(false);
    }
  };

  const handleStopScaler = async () => {
    if (scalerActionBusy) return;
    setScalerActionBusy(true);
    setNotice(null);
    try {
      const next = await api.stopScalerJob();
      if (!mountedRef.current) return;
      prevScalerStateRef.current = next.state;
      setScalerStatus(next);
      setNotice({
        kind: "ok",
        text: "Background build paused safely. All completed shards & atomic checkpoints are preserved.",
      });
      void refreshAll();
    } catch (err) {
      if (!mountedRef.current) return;
      setNotice({
        kind: "err",
        text: err instanceof Error ? err.message : "Could not stop background scaler job",
      });
    } finally {
      if (mountedRef.current) setScalerActionBusy(false);
    }
  };

  const handleBuildOpenSource = async () => {
    if (osTopic.trim().length < 2 || actionBusyRef.current) return;
    actionBusyRef.current = true;
    setBuilding(true);
    setNotice(null);
    setLastBuilt(null);
    try {
      const res = await api.buildFromOpenSource({
        module: osModule,
        topic: osTopic.trim(),
        source: osSource,
        difficulty: osDifficulty,
        writing_task_type: osWritingTask,
        listening_section_part: osListeningPart,
      });
      if (!mountedRef.current) return;
      setLastBuilt(res);
      setNotice({
        kind: "ok",
        text: `Validated & saved "${res.title}" (${res.questions_imported} item(s)) to data/question_bank.db!`,
      });
      await refreshAll();
    } catch (err) {
      if (mountedRef.current) {
        setNotice({ kind: "err", text: err instanceof Error ? err.message : "Open-source build failed" });
      }
    } finally {
      actionBusyRef.current = false;
      if (mountedRef.current) setBuilding(false);
    }
  };

  const handleFileAction = async (previewOnly: boolean) => {
    if (!selectedFile) return;
    setImportingFile(true);
    setNotice(null);
    try {
      const res = await api.importLocalFile({
        module: fileModule,
        file: selectedFile,
        title: fileTitle.trim() || undefined,
        difficulty: fileDifficulty,
        preview_only: previewOnly,
      });
      setFilePreview(res);
      if (!previewOnly && res.saved) {
        setNotice({
          kind: "ok",
          text: `Imported & validated "${res.saved.title}" from ${res.filename} into Question Bank!`,
        });
        await refreshAll();
      }
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "File import failed" });
    } finally {
      setImportingFile(false);
    }
  };

  const handleDeleteItem = async (item: QuestionBankItem) => {
    const key = `${item.module}-${item.id}`;
    if (deletingKey !== null) return;
    setDeletingKey(key);
    setNotice(null);
    try {
      await api.deleteQuestionBankItem(item.module, item.id);
      if (!mountedRef.current) return;
      setNotice({ kind: "ok", text: `Removed custom ${item.module} item "${item.title}" from Question Bank.` });
      await refreshAll();
    } catch (err) {
      if (mountedRef.current) {
        setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not delete item" });
      }
    } finally {
      if (mountedRef.current) setDeletingKey(null);
    }
  };

  const handleCreateBundle = async () => {
    setCreatingBundle(true);
    setNotice(null);
    try {
      const created = await api.createMockBundle({
        title: bundleTitle.trim() || undefined,
        exam_track: "Academic",
        listening_test_id: bundleListeningId ? Number(bundleListeningId) : null,
        reading_test_id: bundleReadingId ? Number(bundleReadingId) : null,
        writing_prompt_id: bundleWritingId ? Number(bundleWritingId) : null,
        speaking_set_id: bundleSpeakingId ? Number(bundleSpeakingId) : null,
      });
      setBundleTitle("");
      setNotice({
        kind: "ok",
        text: `Created "${created.title}" (Bundle #${created.bundle_number})! Launch it from the Full Mock Exam Hub.`,
      });
      await refreshAll();
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not create bundle" });
    } finally {
      setCreatingBundle(false);
    }
  };

  const visibleItems: QuestionBankItem[] = (() => {
    const all = [
      ...(bankItems.reading || []),
      ...(bankItems.listening || []),
      ...(bankItems.writing || []),
      ...(bankItems.speaking || []),
    ];
    return mgrFilter === "all" ? all : all.filter((i) => i.module === mgrFilter);
  })();

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Database className="h-6 w-6 text-indigo-600" />
            Question Bank Studio &amp; Mock Factory
          </h1>
          <p className="text-sm text-slate-600">
            Build unlimited Cambridge-difficulty tests from open-license academic APIs (Wikipedia CC-BY-SA, arXiv OA, World Bank Open Data) or import your local study files—strictly validated before saving to <code className="font-mono text-xs">data/question_bank.db</code>.
          </p>
        </div>
        <Link
          href="/mock-exam"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-50 border border-indigo-200 px-4 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100 self-start shrink-0"
        >
          <ClipboardCheck className="h-4 w-4" />
          Open Mock Exam Hub ({stats?.mock_bundles_count ?? 0}{" "}
          {(stats?.mock_bundles_count ?? 0) === 1 ? "Bundle" : "Bundles"})
        </Link>
      </div>

      {loadError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-3">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{loadError}</span>
          </span>
          <button
            type="button"
            onClick={() => void refreshAll()}
            className="inline-flex items-center gap-1 rounded-lg bg-white border border-rose-200 px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer shrink-0"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Retry
          </button>
        </div>
      )}

      {/* Live Unified Bank Stats */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-bold uppercase text-slate-500">Reading Bank</div>
          <div className="text-2xl font-bold text-amber-700 tabular-nums mt-0.5">{stats?.reading.total_tests ?? "—"}</div>
          <div className="text-xs text-slate-500">Total Qs: {stats?.reading.total_questions ?? 0}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-bold uppercase text-slate-500">Listening Bank</div>
          <div className="text-2xl font-bold text-sky-700 tabular-nums mt-0.5">{stats?.listening.total_tests ?? "—"}</div>
          <div className="text-xs text-slate-500">Total Qs: {stats?.listening.total_questions ?? 0}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-bold uppercase text-slate-500">Writing Bank</div>
          <div className="text-2xl font-bold text-indigo-700 tabular-nums mt-0.5">{stats?.writing.total_prompts ?? "—"}</div>
          <div className="text-xs text-slate-500">
            T1: {stats?.writing.task_1_count ?? 0} • T2: {stats?.writing.task_2_count ?? 0}
          </div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-bold uppercase text-slate-500">Speaking Bank</div>
          <div className="text-2xl font-bold text-emerald-700 tabular-nums mt-0.5">{stats?.speaking.total_topics ?? "—"}</div>
          <div className="text-xs text-slate-500">
            {(stats?.speaking.part1_questions ?? 0) + (stats?.speaking.part2_cue_cards ?? 0) + (stats?.speaking.part3_questions ?? 0)} total Qs
          </div>
        </div>
      </div>

      {notice && (
        <div
          className={`rounded-xl border px-4 py-3 text-sm flex items-center gap-2 ${
            notice.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {notice.kind === "ok" ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <AlertCircle className="h-4 w-4 shrink-0" />}
          <span>{notice.text}</span>
        </div>
      )}

      {/* 4 Studio Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Content Factory Tabs">
        {[
          { id: "open_source" as const, label: "1. Build from Real Academic Sources", icon: Globe },
          { id: "import_file" as const, label: "2. Import Local Study File", icon: FileUp },
          { id: "manager" as const, label: "3. Question Bank Manager & Bundles", icon: Layers },
          { id: "scaler" as const, label: "4. Auto-Scale Dataset (5K Vocab & 50 Mocks)", icon: Cpu },
        ].map((t) => {
          const Icon = t.icon;
          const isRunningBadge = t.id === "scaler" && scalerStatus?.state === "running";
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 ${
                tab === t.id
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{t.label}</span>
              {isRunningBadge && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2 py-0.5 text-[11px] font-bold text-emerald-100">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  Live
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ================= TAB 1: BUILD FROM REAL ACADEMIC SOURCES ================= */}
      {tab === "open_source" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <section className="lg:col-span-7 rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
            <div className="flex items-center gap-2">
              <Sparkles className="h-5 w-5 text-indigo-600" />
              <h2 className="text-lg font-bold text-slate-900">Open-License Academic Test Builder</h2>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Fetches verified open-license sources (Wikipedia CC-BY-SA, arXiv Open Access abstracts, or World Bank Open Data API v2) and adapts them through your active AI provider + strict validator gate. Zero copyrighted scraping.
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>IELTS Module</span>
                <select
                  value={osModule}
                  onChange={(e) => {
                    const m = e.target.value as ModuleKey;
                    setOsModule(m);
                    setOsTopic(TOPIC_SUGGESTIONS[m][0]);
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                >
                  <option value="reading">Reading CBT (750–900w Academic Passage A–F)</option>
                  <option value="listening">Listening CBT (Script with IELTS Distractor Traps)</option>
                  <option value="writing">Writing (World Bank Task 1 Data / Academic Task 2)</option>
                  <option value="speaking">Speaking (Full 3-Part Topic Set, 0 Duplicates)</option>
                </select>
              </label>

              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>Target Difficulty</span>
                <select
                  value={osDifficulty}
                  onChange={(e) => setOsDifficulty(e.target.value as "Band 7-8" | "Band 8-9")}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                >
                  <option value="Band 7-8">Band 7–8 (Official Academic Standard)</option>
                  <option value="Band 8-9">Band 8–9 (High-Rigour Cambridge)</option>
                </select>
              </label>

              {osModule === "writing" && (
                <label className="text-xs font-semibold text-slate-700 space-y-1">
                  <span>Writing Task Type</span>
                  <select
                    value={osWritingTask}
                    onChange={(e) => setOsWritingTask(e.target.value as "TASK_1" | "TASK_2")}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                  >
                    <option value="TASK_1">Task 1 Academic (Real World Bank Open Data Table)</option>
                    <option value="TASK_2">Task 2 Academic Essay (Grounded in Wikipedia/arXiv)</option>
                  </select>
                </label>
              )}

              {osModule === "listening" && (
                <label className="text-xs font-semibold text-slate-700 space-y-1">
                  <span>Listening Section Format</span>
                  <select
                    value={osListeningPart}
                    onChange={(e) => setOsListeningPart(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                  >
                    <option value={1}>Section 1 — Everyday Social Dialogue (2 Speakers)</option>
                    <option value={2}>Section 2 — Everyday Monologue (1 Speaker)</option>
                    <option value={3}>Section 3 — Academic Discussion (2–3 Speakers)</option>
                    <option value={4}>Section 4 — Academic Lecture (1 Speaker)</option>
                  </select>
                </label>
              )}

              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>Open-License Source API</span>
                <select
                  value={osSource}
                  onChange={(e) => setOsSource(e.target.value as typeof osSource)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                >
                  <option value="auto">Auto (Best Match per Module)</option>
                  <option value="wikipedia">Wikipedia REST API (CC BY-SA 4.0)</option>
                  <option value="arxiv">arXiv Open Access Abstracts</option>
                  <option value="worldbank">World Bank Open Data API (CC BY 4.0)</option>
                </select>
              </label>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-semibold text-slate-700 space-y-1">
                <span>Academic Topic / Real-World Indicator</span>
                <input
                  type="text"
                  value={osTopic}
                  onChange={(e) => setOsTopic(e.target.value)}
                  placeholder="e.g., CRISPR Gene Editing, Urban Heat Islands, Renewable Energy..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </label>
              <div className="flex flex-wrap gap-1.5">
                {TOPIC_SUGGESTIONS[osModule].map((sug) => (
                  <button
                    key={sug}
                    type="button"
                    onClick={() => setOsTopic(sug)}
                    className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 hover:bg-indigo-50 hover:text-indigo-700 cursor-pointer"
                  >
                    {sug}
                  </button>
                ))}
              </div>
            </div>

            <button
              type="button"
              disabled={building || osTopic.trim().length < 2}
              onClick={handleBuildOpenSource}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
            >
              {building ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
              {building ? "Fetching Open Source & Validating..." : "Generate & Validate into Question Bank"}
            </button>
          </section>

          <aside className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
            <div className="flex items-center gap-2 font-bold text-slate-900">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              Strict Quality Validator Gate
            </div>
            {lastBuilt ? (
              <div className="space-y-3 text-xs">
                <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 space-y-1">
                  <div className="font-bold text-emerald-900">PASSED &amp; SAVED TO QUESTION BANK</div>
                  <div className="text-sm font-bold text-slate-900">{lastBuilt.title}</div>
                  <div className="text-emerald-800">
                    Module: <strong className="uppercase">{lastBuilt.module}</strong> • Items: {lastBuilt.questions_imported} •{" "}
                    {lastBuilt.difficulty}
                  </div>
                </div>
                <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 space-y-1">
                  <div className="font-bold text-slate-700">Verified Source Attribution</div>
                  <div className="text-slate-600 break-words">{lastBuilt.source_attribution}</div>
                </div>
                {lastBuilt.validation.warnings.length > 0 && (
                  <div className="rounded-xl bg-amber-50 border border-amber-200 p-3 space-y-1 text-amber-900">
                    <div className="font-bold">Validator Notes</div>
                    {lastBuilt.validation.warnings.map((w, i) => (
                      <div key={i}>• {w}</div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <ul className="space-y-2 text-xs text-slate-600 leading-relaxed">
                <li>• <strong>Reading:</strong> Enforces labeled Paragraphs A–F, academic length, 0 duplicate prompts, and 100% verbatim passage-backed <code className="font-mono">FILL_BLANK</code> answers.</li>
                <li>• <strong>Listening:</strong> Verifies multi-speaker turns, classic IELTS distractor corrections, and 100% transcript-backed keys.</li>
                <li>• <strong>Writing Task 1:</strong> Uses real World Bank Open Data multi-country numeric time series (works even offline once fetched!).</li>
                <li>• <strong>Speaking:</strong> Guarantees exact 4-bullet Part 2 Cue Cards and zero duplicate questions across the entire bank.</li>
              </ul>
            )}
          </aside>
        </div>
      )}

      {/* ================= TAB 2: IMPORT LOCAL STUDY FILE ================= */}
      {tab === "import_file" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <section className="lg:col-span-7 rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
            <div className="flex items-center gap-2">
              <Upload className="h-5 w-5 text-emerald-600" />
              <h2 className="text-lg font-bold text-slate-900">Import Your Local Study Files</h2>
            </div>
            <p className="text-xs text-slate-600">
              Upload your own locally saved sample papers or notes (<code className="font-mono">.json</code>, <code className="font-mono">.txt</code>, <code className="font-mono">.md</code>, or <code className="font-mono">.pdf</code>) for personal offline practice. Preview schema validation before saving.
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>Target Module</span>
                <select
                  value={fileModule}
                  onChange={(e) => {
                    setFileModule(e.target.value as ModuleKey);
                    setFilePreview(null);
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                >
                  <option value="reading">Reading</option>
                  <option value="listening">Listening</option>
                  <option value="writing">Writing</option>
                  <option value="speaking">Speaking</option>
                </select>
              </label>

              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>Custom Title (Optional)</span>
                <input
                  type="text"
                  value={fileTitle}
                  onChange={(e) => setFileTitle(e.target.value)}
                  placeholder="Defaults to filename"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
                />
              </label>

              <label className="text-xs font-semibold text-slate-700 space-y-1">
                <span>Difficulty Tag</span>
                <select
                  value={fileDifficulty}
                  onChange={(e) => setFileDifficulty(e.target.value as "Band 7-8" | "Band 8-9")}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
                >
                  <option value="Band 7-8">Band 7–8</option>
                  <option value="Band 8-9">Band 8–9</option>
                </select>
              </label>
            </div>

            {/* Drag-and-Drop File Dropzone */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                const f = e.dataTransfer.files?.[0];
                if (f) {
                  setSelectedFile(f);
                  setFilePreview(null);
                }
              }}
              className={`rounded-2xl border-2 border-dashed p-8 text-center space-y-3 transition-colors ${
                dragActive ? "border-indigo-500 bg-indigo-50/50" : "border-slate-300 bg-slate-50/60"
              }`}
            >
              <FileUp className="h-8 w-8 text-indigo-500 mx-auto" />
              <div className="text-sm font-semibold text-slate-800">
                {selectedFile ? `Selected: ${selectedFile.name} (${Math.ceil(selectedFile.size / 1024)} KB)` : "Drag & drop .json, .txt, .md, or .pdf here"}
              </div>
              <label className="inline-block rounded-lg bg-white border border-slate-300 px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer">
                Choose File
                <input
                  type="file"
                  accept=".json,.txt,.md,.pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    setSelectedFile(f);
                    setFilePreview(null);
                    e.currentTarget.value = "";
                  }}
                />
              </label>
            </div>

            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                disabled={!selectedFile || importingFile}
                onClick={() => handleFileAction(true)}
                className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
              >
                {importingFile ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4 text-indigo-600" />}
                Validate &amp; Preview
              </button>
              <button
                type="button"
                disabled={!selectedFile || importingFile}
                onClick={() => handleFileAction(false)}
                className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
              >
                {importingFile ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                Save to Question Bank
              </button>
            </div>
          </section>

          <aside className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 p-6 space-y-3 shadow-xs">
            <h3 className="font-bold text-slate-900 text-sm">Live Validation Preview</h3>
            {!filePreview ? (
              <p className="text-xs text-slate-500 leading-relaxed">
                Select a study file and click <strong>Validate &amp; Preview</strong> to inspect normalized JSON structure and verify zero missing answer keys before saving.
              </p>
            ) : (
              <div className="space-y-3 text-xs">
                <div
                  className={`rounded-xl border p-3.5 font-semibold ${
                    filePreview.validation.valid
                      ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                      : "bg-rose-50 border-rose-200 text-rose-900"
                  }`}
                >
                  {filePreview.validation.valid
                    ? `Validation PASSED (${filePreview.filename})`
                    : `Validation FAILED (${filePreview.validation.errors.length} issue(s))`}
                </div>
                {filePreview.validation.errors.length > 0 && (
                  <ul className="space-y-1 text-rose-800 bg-rose-50/50 border border-rose-200 rounded-xl p-3">
                    {filePreview.validation.errors.map((e, i) => (
                      <li key={i}>• {e}</li>
                    ))}
                  </ul>
                )}
                {filePreview.validation.warnings.length > 0 && (
                  <ul className="space-y-1 text-amber-800 bg-amber-50/50 border border-amber-200 rounded-xl p-3">
                    {filePreview.validation.warnings.map((w, i) => (
                      <li key={i}>• {w}</li>
                    ))}
                  </ul>
                )}
                <pre className="rounded-xl bg-slate-900 text-slate-100 p-3 text-[11px] overflow-x-auto max-h-64">
                  {JSON.stringify(filePreview.parsed_preview, null, 2)}
                </pre>
              </div>
            )}
          </aside>
        </div>
      )}

      {/* ================= TAB 3: QUESTION BANK MANAGER & BUNDLE BUILDER ================= */}
      {tab === "manager" && (
        <div className="space-y-6">
          {/* Quick Full Mock Exam Bundle Creator */}
          <section className="rounded-2xl bg-white border border-slate-200 p-5 space-y-4 shadow-xs">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-bold text-slate-900">
                <Plus className="h-5 w-5 text-indigo-600" />
                Assemble New Full Mock Exam Bundle (#{(stats?.mock_bundles_count ?? 0) + 1})
              </div>
              <Link href="/mock-exam" className="text-xs font-semibold text-indigo-600 hover:underline">
                View All Bundles →
              </Link>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
              <input
                type="text"
                value={bundleTitle}
                onChange={(e) => setBundleTitle(e.target.value)}
                placeholder={`Full Mock Exam #${(stats?.mock_bundles_count ?? 0) + 1}`}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              <select
                aria-label="Bundle Listening Test"
                value={bundleListeningId}
                onChange={(e) => setBundleListeningId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-800"
              >
                {(bankItems.listening || []).map((i) => (
                  <option key={i.id} value={i.id}>
                    L: {i.title}
                  </option>
                ))}
              </select>
              <select
                aria-label="Bundle Reading Test"
                value={bundleReadingId}
                onChange={(e) => setBundleReadingId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-800"
              >
                {(bankItems.reading || []).map((i) => (
                  <option key={i.id} value={i.id}>
                    R: {i.title}
                  </option>
                ))}
              </select>
              <select
                aria-label="Bundle Writing Prompt"
                value={bundleWritingId}
                onChange={(e) => setBundleWritingId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-800"
              >
                {(bankItems.writing || []).map((i) => (
                  <option key={i.id} value={i.id}>
                    W: {i.title}
                  </option>
                ))}
              </select>
              <select
                aria-label="Bundle Speaking Set"
                value={bundleSpeakingId}
                onChange={(e) => setBundleSpeakingId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-800"
              >
                {(bankItems.speaking || []).map((i) => (
                  <option key={i.id} value={i.id}>
                    S: {i.title}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                disabled={creatingBundle}
                onClick={handleCreateBundle}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {creatingBundle ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                Create Full Mock Exam Bundle
              </button>
            </div>
          </section>

          {/* Filter & Browse All Unified Bank Items */}
          <section className="rounded-2xl bg-white border border-slate-200 p-5 space-y-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 font-bold text-slate-900">
                <BookOpen className="h-4 w-4 text-indigo-600" />
                Unified Question Bank ({visibleItems.length} validated items)
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(["all", "reading", "listening", "writing", "speaking"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMgrFilter(m)}
                    className={`px-3 py-1 rounded-lg text-xs font-semibold capitalize cursor-pointer ${
                      mgrFilter === m ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>

            {loading ? (
              <div className="py-8 flex items-center justify-center gap-2 text-xs font-semibold text-indigo-700">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading question bank items...
              </div>
            ) : visibleItems.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-xs text-slate-500">
                No question bank items found for this filter yet.
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {visibleItems.map((item) => {
                  const badge = SOURCE_BADGES[item.source_type] || SOURCE_BADGES.built_in;
                  const itemKey = `${item.module}-${item.id}`;
                  const isDeleting = deletingKey === itemKey;
                  return (
                    <div key={itemKey} className="py-3 flex flex-wrap items-center justify-between gap-3">
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-slate-900 text-white">
                            {item.module}
                          </span>
                          <span className="text-sm font-semibold text-slate-900 truncate">{item.title}</span>
                          <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border ${badge.style}`}>
                            {badge.label}
                          </span>
                          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700">
                            {item.difficulty}
                          </span>
                        </div>
                        <div className="text-[11px] text-slate-500 truncate">{item.source_attribution}</div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {item.source_type !== "built_in" && (
                          <button
                            type="button"
                            disabled={deletingKey !== null}
                            onClick={() => handleDeleteItem(item)}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50 cursor-pointer"
                          >
                            {isDeleting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                            {isDeleting ? "Deleting..." : "Delete"}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}

      {/* ================= TAB 4: AUTO-SCALE DATASET (5K VOCAB & 50 MOCKS) ================= */}
      {tab === "scaler" && (
        <div className="space-y-6">
          {/* Live Inventory Progress Grid */}
          <section className="rounded-2xl bg-white border border-slate-200 p-6 shadow-xs space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <Cpu className="h-5 w-5 text-indigo-600" />
                  <h2 className="text-lg font-bold text-slate-900">
                    Live Dataset Inventory &amp; Zero-Cost Auto-Scaler
                  </h2>
                </div>
                <p className="text-xs text-slate-600 mt-1">
                  Scale your 5,000 Band 8–9 Vocabulary shards and 50 Full Academic Mocks directly in the background with atomic checkpoints.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-800 tabular-nums">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                  Speaking: {scalerStatus?.inventory.speaking.current ?? 50}/{scalerStatus?.inventory.speaking.target ?? 50} Complete ✓
                </span>
                <button
                  type="button"
                  onClick={() => void refreshAll()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh Counts
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {(() => {
                const inv = scalerStatus?.inventory;
                const cards = [
                  {
                    key: "vocab",
                    title: "Vocabulary (5K Goal)",
                    current: inv?.vocab.current ?? 0,
                    target: inv?.vocab.target ?? 5000,
                    accent: "bg-violet-600",
                    textAccent: "text-violet-700",
                    sub: `${inv?.vocab.completed_topics ?? 0}/${inv?.vocab.total_topics ?? 20} topics • ${inv?.vocab.phrases_current ?? 0}/${inv?.vocab.phrases_target ?? 250} phrases`,
                    extra:
                      inv && inv.vocab.checkpoint_words > 0
                        ? `+${inv.vocab.checkpoint_words} in checkpoint`
                        : null,
                  },
                  {
                    key: "listening",
                    title: "Listening Full Mocks",
                    current: inv?.listening.current ?? 0,
                    target: inv?.listening.target ?? 50,
                    accent: "bg-sky-600",
                    textAccent: "text-sky-700",
                    sub: `${inv?.listening.remaining ?? 0} remaining • ${inv?.listening.practice_bank_current ?? 0} hard practice`,
                    extra: null,
                  },
                  {
                    key: "reading",
                    title: "Reading Full Mocks",
                    current: inv?.reading.current ?? 0,
                    target: inv?.reading.target ?? 50,
                    accent: "bg-amber-600",
                    textAccent: "text-amber-700",
                    sub: `${inv?.reading.remaining ?? 0} remaining • ${inv?.reading.practice_bank_current ?? 0} hard practice`,
                    extra: null,
                  },
                  {
                    key: "writing",
                    title: "Writing Full Mocks",
                    current: inv?.writing.current ?? 0,
                    target: inv?.writing.target ?? 50,
                    accent: "bg-indigo-600",
                    textAccent: "text-indigo-700",
                    sub: `${inv?.writing.remaining ?? 0} paired Task 1+2 sets remaining`,
                    extra: null,
                  },
                ];

                return cards.map((card) => {
                  const pct = card.target > 0 ? Math.min(100, Math.round((card.current / card.target) * 100)) : 0;
                  return (
                    <div key={card.key} className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold uppercase tracking-wide text-slate-600">{card.title}</span>
                        <span className={`text-xs font-bold tabular-nums ${card.textAccent}`}>{pct}%</span>
                      </div>
                      <div className="text-2xl font-extrabold text-slate-900 tabular-nums">
                        {card.current.toLocaleString()}
                        <span className="text-sm font-semibold text-slate-500"> / {card.target.toLocaleString()}</span>
                      </div>
                      <div
                        className="h-2 w-full overflow-hidden rounded-full bg-slate-200"
                        role="progressbar"
                        aria-valuenow={card.current}
                        aria-valuemin={0}
                        aria-valuemax={card.target}
                        aria-label={card.title}
                      >
                        <div
                          className={`h-full rounded-full transition-transform duration-300 origin-left ${card.accent}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <div className="text-[11px] text-slate-600 tabular-nums">
                        {card.sub}
                        {card.extra ? ` • ${card.extra}` : ""}
                      </div>
                    </div>
                  );
                });
              })()}
            </div>
          </section>

          {/* 1-Click Job Launcher & Live Terminal */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 p-6 shadow-xs space-y-5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-5 w-5 text-indigo-600" />
                  <h3 className="text-base font-bold text-slate-900">1-Click Job Launcher</h3>
                </div>
                <span className="text-[11px] font-semibold text-slate-600">
                  Active AI: {scalerStatus?.ai.active_provider_label ?? "Local Ollama"}
                </span>
              </div>

              {/* Quick Presets */}
              <div className="space-y-2">
                <div className="text-xs font-bold uppercase tracking-wide text-slate-500">Quick Presets</div>
                <div className="grid grid-cols-1 gap-2">
                  {SCALER_PRESETS.map((preset) => {
                    const selected =
                      scalerJobType === preset.job_type && scalerCount === preset.count;
                    return (
                      <button
                        key={preset.id}
                        type="button"
                        disabled={scalerStatus?.state === "running"}
                        onClick={() => {
                          setScalerJobType(preset.job_type);
                          setScalerCount(preset.count);
                        }}
                        className={`w-full text-left rounded-xl border px-3.5 py-2.5 transition-colors cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 ${
                          selected
                            ? "border-indigo-500 bg-indigo-50/80 ring-1 ring-indigo-500"
                            : "border-slate-200 bg-white hover:bg-slate-50"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-bold text-slate-900">{preset.label}</span>
                          <span className="text-[11px] font-semibold text-indigo-700 tabular-nums">
                            {preset.job_type === "vocab_shards" ? `${preset.count} topics` : `${preset.count} tests`}
                          </span>
                        </div>
                        <div className="text-xs text-slate-600 mt-0.5">{preset.detail}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Fine-tune Target + Provider */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                <label className="text-xs font-semibold text-slate-700 space-y-1">
                  <span>Batch Count (1–50)</span>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    disabled={scalerStatus?.state === "running"}
                    value={scalerCount}
                    onChange={(e) => {
                      const val = Number.parseInt(e.target.value, 10);
                      setScalerCount(Number.isNaN(val) ? 1 : Math.max(1, Math.min(50, val)));
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 tabular-nums disabled:opacity-60"
                  />
                </label>

                <label className="text-xs font-semibold text-slate-700 space-y-1">
                  <span>AI Provider Engine</span>
                  <select
                    disabled={scalerStatus?.state === "running"}
                    value={scalerProvider}
                    onChange={(e) => setScalerProvider(e.target.value as ScalerProviderOverride)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer disabled:opacity-60"
                  >
                    <option value="auto">Auto-Failover Chain ($0 Free)</option>
                    <option value="gemini">Google Gemini (Free Tier)</option>
                    <option value="groq">Groq (Ultra-Fast Free Tier)</option>
                    <option value="openrouter">OpenRouter (Free Models)</option>
                    <option value="ollama">Local Ollama (Offline / Batch 10)</option>
                  </select>
                </label>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 space-y-1">
                <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
                  Single-Job Lock &amp; Checkpoint Safety
                </div>
                <p>
                  Only one generator runs at a time to protect GPU VRAM and SQLite WAL integrity. Stopping mid-run keeps every finished shard and atomic checkpoint intact for instant resume.
                </p>
              </div>

              {/* Start / Pause-Stop Controls */}
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={scalerActionBusy || scalerStatus?.state === "running"}
                  onClick={() => void handleStartScaler()}
                  className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2"
                >
                  {scalerActionBusy && scalerStatus?.state !== "running" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Play className="h-4 w-4" />
                  )}
                  Start Background Build
                </button>

                <button
                  type="button"
                  disabled={scalerActionBusy || scalerStatus?.state !== "running"}
                  onClick={() => void handleStopScaler()}
                  className="inline-flex items-center justify-center gap-2 rounded-xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-sm font-bold text-rose-800 hover:bg-rose-100 disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 focus-visible:ring-offset-2"
                >
                  {scalerActionBusy && scalerStatus?.state === "running" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Square className="h-4 w-4" />
                  )}
                  Pause / Stop Safely
                </button>
              </div>
            </section>

            {/* Dark Monospace Live Terminal Log Feed */}
            <section className="lg:col-span-7 rounded-2xl bg-slate-950 border border-slate-800 p-5 shadow-sm flex flex-col min-h-[420px]">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-800">
                <div className="flex items-center gap-2">
                  <Terminal className="h-4 w-4 text-emerald-400" />
                  <span className="text-sm font-bold text-slate-100">Live Generator Console</span>
                  {(() => {
                    const st = scalerStatus?.state ?? "idle";
                    const styles: Record<string, string> = {
                      idle: "bg-slate-800 text-slate-300 border-slate-700",
                      running: "bg-emerald-950 text-emerald-300 border-emerald-700",
                      completed: "bg-indigo-950 text-indigo-300 border-indigo-700",
                      cancelled: "bg-amber-950 text-amber-300 border-amber-700",
                      failed: "bg-rose-950 text-rose-300 border-rose-700",
                    };
                    return (
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold uppercase ${styles[st] ?? styles.idle}`}
                      >
                        {st === "running" && <Loader2 className="h-3 w-3 animate-spin" />}
                        {st}
                      </span>
                    );
                  })()}
                </div>

                <div className="flex items-center gap-3 text-xs text-slate-400 tabular-nums">
                  {scalerStatus?.job_type && (
                    <span className="font-mono text-slate-300">{scalerStatus.job_type}</span>
                  )}
                  <span>Elapsed: {(scalerStatus?.elapsed_sec ?? 0).toFixed(1)}s</span>
                  {scalerStatus?.exit_code !== null && scalerStatus?.exit_code !== undefined && (
                    <span>Exit: {scalerStatus.exit_code}</span>
                  )}
                </div>
              </div>

              <div
                ref={logContainerRef}
                role="log"
                aria-live="polite"
                aria-label="Dataset scaler live output"
                className="mt-3 flex-1 overflow-y-auto rounded-xl bg-slate-900/90 border border-slate-800 p-3.5 font-mono text-xs leading-relaxed text-slate-200 max-h-[340px] space-y-1"
              >
                {scalerStatus && scalerStatus.logs.length > 0 ? (
                  scalerStatus.logs.map((line, idx) => (
                    <div
                      key={`${idx}-${line.slice(0, 24)}`}
                      className={
                        line.includes("[FAIL") || line.includes("[ERROR") || line.includes("FAIL (")
                          ? "text-rose-300 whitespace-pre-wrap break-words"
                          : line.includes("[OK") || line.includes("SAVED") || line.includes("completed cleanly")
                            ? "text-emerald-300 whitespace-pre-wrap break-words"
                            : line.startsWith("[SCALER]")
                              ? "text-sky-300 whitespace-pre-wrap break-words"
                              : "text-slate-200 whitespace-pre-wrap break-words"
                      }
                    >
                      {line}
                    </div>
                  ))
                ) : (
                  <div className="text-slate-400">
                    Idle — pick a quick preset (e.g., Next 2 Vocab Topics or Next 5 Listening Mocks) and click{" "}
                    <span className="text-slate-200 font-semibold">Start Background Build</span> to stream real-time progress here.
                  </div>
                )}
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                <span>
                  {scalerStatus?.state === "running"
                    ? "Auto-polling status every 2.5s (stops automatically when finished)"
                    : "Polling paused while idle — zero wasted requests"}
                </span>
                <span>Ring buffer: {scalerStatus?.logs.length ?? 0}/200 lines</span>
              </div>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
