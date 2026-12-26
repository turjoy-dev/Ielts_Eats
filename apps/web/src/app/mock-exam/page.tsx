"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Award,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Database,
  Headphones,
  Lock,
  Mic,
  PenTool,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  api,
  type CheckpointRecordResponse,
  type DashboardResponse,
  type MockExamBundle,
  type MockExamCatalogResponse,
  type MockExamCatalogSlot,
  type QuestionBankListResponse,
} from "@/lib/api";

const HUB_RANGES = [
  { id: "1-10", label: "Mocks 01–10", min: 1, max: 10 },
  { id: "11-20", label: "Mocks 11–20", min: 11, max: 20 },
  { id: "21-30", label: "Mocks 21–30", min: 21, max: 30 },
  { id: "31-40", label: "Mocks 31–40", min: 31, max: 40 },
  { id: "41-50", label: "Mocks 41–50", min: 41, max: 50 },
  { id: "ALL", label: "All 50", min: 1, max: 50 },
] as const;

function roundIeltsBand(score: number): number {
  const clamped = Math.max(0, Math.min(9, score));
  return Math.floor(clamped * 2 + 0.5 + 1e-9) / 2;
}

export default function FullMockExamPage() {
  const [dash, setDash] = useState<DashboardResponse | null>(null);
  const [catalog, setCatalog] = useState<MockExamCatalogResponse | null>(null);
  const [bankItems, setBankItems] = useState<QuestionBankListResponse>({});

  // Selected official numbered slot (1..50) OR custom bundle
  const [selectedSlotNum, setSelectedSlotNum] = useState<number>(1);
  const [selectedCustomId, setSelectedCustomId] = useState<number | null>(null);

  // Search, range pagination & readiness filter
  const [rangeId, setRangeId] = useState<string>("1-10");
  const [readinessFilter, setReadinessFilter] = useState<"all" | "ready" | "pending">("all");
  const [searchQuery, setSearchQuery] = useState("");

  // Custom Bundle Creator state
  const [showBuilder, setShowBuilder] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newL, setNewL] = useState("");
  const [newR, setNewR] = useState("");
  const [newW, setNewW] = useState("");
  const [newS, setNewS] = useState("");

  const [saving, setSaving] = useState(false);
  const [checkpointBusy, setCheckpointBusy] = useState(false);
  const [recalibrationRes, setRecalibrationRes] = useState<CheckpointRecordResponse | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);
  const savingRef = useRef(false);

  const loadAll = async () => {
    setError(null);
    try {
      const [d, cat, qb] = await Promise.all([
        api.getDashboard(),
        api.getMockBundleCatalog(),
        api.getQuestionBankItems("all"),
      ]);
      setDash(d);
      setCatalog(cat);
      setBankItems(qb);
      const fullOnlyL = (qb.listening || []).filter((i) => i.pool_type !== "practice_bank");
      const fullOnlyR = (qb.reading || []).filter((i) => i.pool_type !== "practice_bank");
      const fullOnlyW = (qb.writing || []).filter((i) => i.pool_type !== "practice_bank");
      const fullOnlyS = (qb.speaking || []).filter((i) => i.pool_type !== "practice_bank");
      if (!newL && fullOnlyL[0]) setNewL(String(fullOnlyL[0].id));
      if (!newR && fullOnlyR[0]) setNewR(String(fullOnlyR[0].id));
      if (!newW && fullOnlyW[0]) setNewW(String(fullOnlyW[0].id));
      if (!newS && fullOnlyS[0]) setNewS(String(fullOnlyS[0].id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load 50-bundle Mock Exam Hub");
    }
  };

  useEffect(() => {
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const mnum = Number(params.get("mockNumber"));
      if (Number.isInteger(mnum) && mnum >= 1 && mnum <= 50) {
        setSelectedSlotNum(mnum);
        const matchingBucket = HUB_RANGES.find(
          (b) => b.id !== "ALL" && mnum >= b.min && mnum <= b.max
        );
        if (matchingBucket) setRangeId(matchingBucket.id);
      }
    }
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The address names the chosen mock, so a reload opens the same one.
  const skippedFirstAddress = useRef(false);
  useEffect(() => {
    if (!skippedFirstAddress.current) {
      skippedFirstAddress.current = true; // the first value is the default, not a choice
      return;
    }
    window.history.replaceState(null, "", `?mockNumber=${selectedSlotNum}`);
  }, [selectedSlotNum]);

  const slots = catalog?.slots || [];
  const customBundles = catalog?.custom_bundles || [];

  const filteredSlots = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const bucket = HUB_RANGES.find((b) => b.id === rangeId) || HUB_RANGES[0];
    return slots.filter((s) => {
      if (!q && (s.mock_number < bucket.min || s.mock_number > bucket.max)) return false;
      if (readinessFilter === "ready" && s.readiness !== "ready") return false;
      if (readinessFilter === "pending" && s.readiness !== "pending_shard") return false;
      if (!q) return true;
      return (
        s.title.toLowerCase().includes(q) ||
        String(s.mock_number).includes(q) ||
        (s.listening_title || "").toLowerCase().includes(q) ||
        (s.reading_title || "").toLowerCase().includes(q) ||
        (s.writing_title || "").toLowerCase().includes(q) ||
        (s.speaking_title || "").toLowerCase().includes(q)
      );
    });
  }, [slots, rangeId, readinessFilter, searchQuery]);

  const activeCustom: MockExamBundle | null =
    selectedCustomId !== null ? customBundles.find((b) => b.id === selectedCustomId) || null : null;
  const activeSlot: MockExamCatalogSlot | null =
    !activeCustom ? slots.find((s) => s.mock_number === selectedSlotNum) || slots[0] || null : null;

  const activeBundleId = activeCustom ? activeCustom.id : activeSlot?.bundle_id ?? null;
  const activeTitle = activeCustom ? activeCustom.title : activeSlot?.title || "Full Mock Exam #01";
  const activeTrack = (activeCustom ? activeCustom.exam_track : activeSlot?.exam_track) || "Academic";

  // Only results earned on this mock's own tests, or already saved for it. Bands from other tests never count here.
  const activeMock = activeCustom ?? activeSlot;
  const effectiveL = activeMock?.own_bands?.listening ?? activeMock?.listening_band ?? null;
  const effectiveR = activeMock?.own_bands?.reading ?? activeMock?.reading_band ?? null;
  const effectiveW = activeMock?.own_bands?.writing ?? activeMock?.writing_band ?? null;
  const effectiveS = activeMock?.own_bands?.speaking ?? activeMock?.speaking_band ?? null;

  const availableBands = [effectiveL, effectiveR, effectiveW, effectiveS].filter(
    (b): b is number => b !== null && b !== undefined
  );
  const completedModules = availableBands.length;
  const previewOverall =
    availableBands.length > 0
      ? roundIeltsBand(availableBands.reduce((a, b) => a + b, 0) / availableBands.length)
      : null;

  const handleSaveBundleScorecard = async () => {
    if (!activeBundleId || savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setError(null);
    setOkMsg(null);
    try {
      await api.updateMockBundleScores(activeBundleId, {
        listening_band: effectiveL,
        reading_band: effectiveR,
        writing_band: effectiveW,
        speaking_band: effectiveS,
      });
      await api.createFullMockExam({
        title: activeTitle,
        exam_track: activeTrack,
        listening_band: effectiveL,
        reading_band: effectiveR,
        writing_band: effectiveW,
        speaking_band: effectiveS,
      });
      setOkMsg(`Saved Official Overall Band Scorecard for "${activeTitle}"!`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save scorecard");
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };

  const handleRecordPhaseCheckpoint = async () => {
    if (completedModules < 4 || effectiveL === null || effectiveR === null || effectiveW === null || effectiveS === null) return;
    setCheckpointBusy(true);
    setError(null);
    setOkMsg(null);
    try {
      if (activeBundleId) {
        await api.updateMockBundleScores(activeBundleId, {
          listening_band: effectiveL,
          reading_band: effectiveR,
          writing_band: effectiveW,
          speaking_band: effectiveS,
        });
      }
      const res = await api.recordPhaseCheckpoint({
        listening_band: effectiveL,
        reading_band: effectiveR,
        writing_band: effectiveW,
        speaking_band: effectiveS,
      });
      setRecalibrationRes(res);
      setOkMsg(
        `Recorded ${res.recorded_checkpoint.checkpoint_type === "diagnostic" ? "Diagnostic Baseline" : "Phase Checkpoint"} (Overall Band ${res.recorded_checkpoint.overall_band.toFixed(1)}) & auto-recalibrated ${res.recalibrated_phase?.phase_code || "next phase"}!`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record checkpoint & recalibrate plan");
    } finally {
      setCheckpointBusy(false);
    }
  };

  const handleCreateCustomBundle = async () => {
    if (savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setError(null);
    setOkMsg(null);
    try {
      const created = await api.createMockBundle({
        title: newTitle.trim() || undefined,
        exam_track: dash?.profile.exam_type || "Academic",
        listening_test_id: newL ? Number(newL) : null,
        reading_test_id: newR ? Number(newR) : null,
        writing_prompt_id: newW ? Number(newW) : null,
        speaking_set_id: newS ? Number(newS) : null,
      });
      setNewTitle("");
      setShowBuilder(false);
      setSelectedCustomId(created.id);
      setOkMsg(`Created Custom Mock Exam Bundle #${created.bundle_number}: "${created.title}"!`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create bundle");
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };

  const handleDeleteBundle = async (bundleId: number) => {
    if (deletingId !== null) return;
    if (!window.confirm("Delete this mock bundle? This cannot be undone.")) return;
    setDeletingId(bundleId);
    setError(null);
    try {
      await api.deleteMockBundle(bundleId);
      if (selectedCustomId === bundleId) setSelectedCustomId(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete bundle");
    } finally {
      setDeletingId(null);
    }
  };

  // Strict 2026 CD-IELTS Exam Order: Listening -> Reading -> Writing -> Speaking
  // NEVER links to a missing shard!
  const stages = useMemo(() => {
    const lAppId = activeCustom ? activeCustom.listening_app_id : activeSlot?.listening_app_id ?? null;
    const rAppId = activeCustom ? activeCustom.reading_app_id : activeSlot?.reading_app_id ?? null;
    const wAppId = activeCustom ? activeCustom.writing_app_id : activeSlot?.writing_app_id ?? null;
    const wMockNum = activeCustom ? null : activeSlot?.writing_mock_number ?? null;
    const sAppId = activeCustom ? activeCustom.speaking_app_id : activeSlot?.speaking_app_id ?? null;

    return [
      {
        step: 1,
        name: "Listening (40 questions, 32 minutes)",
        assigned: (activeCustom ? activeCustom.listening_title : activeSlot?.listening_title) || null,
        band: effectiveL,
        ready: Boolean(lAppId),
        href: lAppId ? `/listening?mode=full&testId=${lAppId}` : null,
        icon: Headphones,
        desc: "Each recording plays once, then two minutes to check.",
      },
      {
        step: 2,
        name: "Academic Reading (40 questions, 60 minutes)",
        assigned: (activeCustom ? activeCustom.reading_title : activeSlot?.reading_title) || null,
        band: effectiveR,
        ready: Boolean(rAppId),
        href: rAppId ? `/reading?mode=full&testId=${rAppId}` : null,
        icon: BookOpen,
        desc: "3 Academic Passages with split-screen highlighter, notes drawer, and word-limit guards.",
      },
      {
        step: 3,
        name: "Academic Writing (tasks 1 and 2, 60 minutes)",
        assigned: (activeCustom ? activeCustom.writing_title : activeSlot?.writing_title) || null,
        band: effectiveW,
        ready: Boolean(wAppId),
        href: wMockNum
          ? `/writing?mode=full&mockNumber=${wMockNum}`
          : wAppId
          ? `/writing?mode=full&promptId=${wAppId}`
          : null,
        icon: PenTool,
        desc: "Paired Task 1 (1/3 weight, native SVG chart) + Task 2 (2/3 weight), spellcheck off.",
      },
      {
        step: 4,
        name: "Speaking (parts 1 to 3, 11–14 minutes)",
        assigned: (activeCustom ? activeCustom.speaking_title : activeSlot?.speaking_title) || null,
        band: effectiveS,
        ready: Boolean(sAppId),
        href: sAppId ? `/speaking?mode=full&topicId=${sAppId}` : null,
        icon: Mic,
        desc: "Part 1 Interview, Part 2 Cue Card (1m prep + 2m speak + rounding-off Qs), Part 3 Discussion.",
      },
    ];
  }, [activeCustom, activeSlot, effectiveL, effectiveR, effectiveW, effectiveS]);

  const totalSlots = Math.max(1, catalog?.total_slots || 50);
  const completedCount = catalog?.completed_count ?? 0;
  const readyCount = catalog?.ready_count ?? 0;
  const pendingCount = Math.max(0, totalSlots - readyCount);
  const completionPct = Math.min(100, Math.round((completedCount / totalSlots) * 100));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-slate-900">Full mock exam</h1>
          <p className="mt-1 max-w-2xl text-base text-slate-600">
            All four skills in the real exam order: listening, reading, writing, then speaking.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start">
          <button
            type="button"
            onClick={() => setShowBuilder((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" /> Build your own
          </button>
          <Link
            href="/factory"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Database className="h-3.5 w-3.5" /> Question Bank
          </Link>
          <button
            type="button"
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {/* 50-Mock Progress & Shard Readiness Banner */}
      <section className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <div className="text-sm font-bold text-slate-900 tabular-nums">
              {completedCount} of {readyCount} mock exams finished
            </div>
          </div>
          {catalog && (
            <div className="flex flex-wrap gap-2 text-xs font-semibold tabular-nums">
              <span className="px-2.5 py-1 rounded-full bg-amber-50 text-amber-800">
                Listening {catalog.shard_counts.listening}/50
              </span>
              <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800">
                Reading {catalog.shard_counts.reading}/50
              </span>
              <span className="px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-800">
                Writing {catalog.shard_counts.writing}/50
              </span>
              <span className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-800">
                Speaking {catalog.shard_counts.speaking}/50
              </span>
            </div>
          )}
        </div>
        <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
          <div
            className="h-full rounded-full bg-indigo-600 transition-[width]"
            style={{ width: `${completionPct}%` }}
          />
        </div>
        {catalog?.practice_counts && (
          <div className="pt-2 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-slate-700">
              Harder practice, with different questions from the mocks
            </span>
            <div className="flex flex-wrap gap-2 font-semibold tabular-nums">
              <Link
                href="/listening"
                className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
              >
                Listening {catalog.practice_counts.listening}/50
              </Link>
              <Link
                href="/reading"
                className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
              >
                Reading {catalog.practice_counts.reading}/50
              </Link>
              <Link
                href="/writing?mode=practice"
                className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
              >
                Writing {catalog.practice_counts.writing}/50
              </Link>
              <Link
                href="/speaking?mode=practice"
                className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
              >
                Speaking {catalog.practice_counts.speaking}/50
              </Link>
            </div>
          </div>
        )}
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {okMsg && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{okMsg}</span>
        </div>
      )}

      {/* Custom Bundle Creator Panel */}
      {showBuilder && (
        <section className="rounded-2xl bg-indigo-50/60 border border-indigo-200 p-5 space-y-4">
          <div className="font-bold text-sm text-indigo-950">Create Custom 4-Module Bundle from Question Bank</div>
          <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
            <input
              type="text"
              aria-label="Exam name"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Custom Full Mock Exam"
              className="rounded-lg border border-indigo-200 bg-white px-3 py-2 text-xs text-slate-900"
            />
            <select
              aria-label="Listening test"
              value={newL}
              onChange={(e) => setNewL(e.target.value)}
              className="rounded-lg border border-indigo-200 bg-white px-2.5 py-2 text-xs text-slate-800"
            >
              {(bankItems.listening || []).filter((i) => i.pool_type !== "practice_bank").map((i) => (
                <option key={i.id} value={i.id}>
                  Listening: {i.title}
                </option>
              ))}
            </select>
            <select
              aria-label="Reading test"
              value={newR}
              onChange={(e) => setNewR(e.target.value)}
              className="rounded-lg border border-indigo-200 bg-white px-2.5 py-2 text-xs text-slate-800"
            >
              {(bankItems.reading || []).filter((i) => i.pool_type !== "practice_bank").map((i) => (
                <option key={i.id} value={i.id}>
                  Reading: {i.title}
                </option>
              ))}
            </select>
            <select
              aria-label="Writing test"
              value={newW}
              onChange={(e) => setNewW(e.target.value)}
              className="rounded-lg border border-indigo-200 bg-white px-2.5 py-2 text-xs text-slate-800"
            >
              {(bankItems.writing || []).filter((i) => i.pool_type !== "practice_bank").map((i) => (
                <option key={i.id} value={i.id}>
                  Writing: {i.title}
                </option>
              ))}
            </select>
            <select
              aria-label="Speaking test"
              value={newS}
              onChange={(e) => setNewS(e.target.value)}
              className="rounded-lg border border-indigo-200 bg-white px-2.5 py-2 text-xs text-slate-800"
            >
              {(bankItems.speaking || []).filter((i) => i.pool_type !== "practice_bank").map((i) => (
                <option key={i.id} value={i.id}>
                  Speaking: {i.title}
                </option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowBuilder(false)}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleCreateCustomBundle}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 cursor-pointer"
            >
              Save Bundle
            </button>
          </div>
        </section>
      )}

      {/* Searchable & Paginated 50-Mock Exam Hub Grid */}
      <section className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3 shadow-xs">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex flex-wrap gap-1">
            {HUB_RANGES.map((b) => (
              <button
                key={b.id}
                type="button"
                onClick={() => setRangeId(b.id)}
                className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                  rangeId === b.id
                    ? "bg-indigo-600 text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {b.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
              {(
                [
                  { id: "all", label: "All" },
                  { id: "ready", label: `4/4 Ready (${readyCount})` },
                  { id: "pending", label: `Pending (${pendingCount})` },
                ] as const
              ).map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setReadinessFilter(f.id)}
                  className={`px-2.5 py-1 rounded-md cursor-pointer ${
                    readinessFilter === f.id ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                aria-label="Search mock exams"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search #01–#50..."
                className="rounded-lg border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 w-44 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
          </div>
        </div>

        {filteredSlots.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-6 text-center text-xs text-slate-500">
            No matching mock exam bundles found for the current filter.
          </div>
        ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          {filteredSlots.map((slot) => {
            const isSelected = !activeCustom && activeSlot?.mock_number === slot.mock_number;
            const isReady = slot.readiness === "ready";
            return (
              <button
                key={slot.mock_number}
                type="button"
                onClick={() => {
                  setSelectedCustomId(null);
                  setSelectedSlotNum(slot.mock_number);
                }}
                className={`text-left rounded-xl border p-3 transition cursor-pointer space-y-1.5 ${
                  isSelected
                    ? "border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600"
                    : isReady
                    ? "border-slate-200 bg-white hover:border-indigo-300 hover:bg-slate-50"
                    : "border-slate-200/80 bg-slate-50/60 hover:border-slate-300"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-xs font-extrabold text-slate-900 tabular-nums">
                    Mock #{String(slot.mock_number).padStart(2, "0")}
                  </span>
                  {slot.overall_band !== null ? (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-xs font-bold tabular-nums">
                      Band {slot.overall_band.toFixed(1)}
                    </span>
                  ) : isReady ? (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-bold">
                      4/4 Ready
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 text-xs font-semibold">
                      {slot.ready_modules}/4 Pending
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-600 line-clamp-1">
                  {slot.speaking_title || slot.title}
                </div>
                <div className="flex items-center gap-1 text-xs font-semibold">
                  {(["listening", "reading", "writing", "speaking"] as const).map((mod) => {
                    const ok = !slot.missing_modules.includes(mod);
                    return (
                      <span
                        key={mod}
                        className={`px-1.5 py-0.5 rounded capitalize ${
                          ok ? "bg-indigo-100 text-indigo-800" : "bg-slate-200/70 text-slate-500"
                        }`}
                      >
                        {mod[0]}
                      </span>
                    );
                  })}
                </div>
              </button>
            );
          })}
        </div>
        )}

        {/* Custom User Bundles Strip */}
        {customBundles.length > 0 && (
          <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-slate-500">Your own:</span>
            {customBundles.map((b) => (
              <div key={b.id} className="inline-flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setSelectedCustomId(b.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer border ${
                    activeCustom?.id === b.id
                      ? "bg-indigo-600 text-white border-slate-900"
                      : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  #{b.bundle_number} {b.title}
                  {b.overall_band !== null ? `, band ${b.overall_band.toFixed(1)}` : ""}
                </button>
                <button
                  type="button"
                  disabled={deletingId === b.id}
                  onClick={() => handleDeleteBundle(b.id)}
                  aria-label={`Delete custom bundle ${b.title}`}
                  className="min-h-[36px] min-w-[36px] inline-flex items-center justify-center rounded-lg border border-slate-200 text-slate-500 hover:text-rose-600 hover:bg-rose-50 disabled:opacity-50 cursor-pointer"
                  title="Delete Custom Bundle"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Selected Mock Exam 4-Stage Launch Panel (Strict 2026 Exam Order) */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-bold text-slate-900">{activeTitle}</h2>
            <p className="text-xs text-slate-500">
              Do the four parts in order, just like exam day.
            </p>
          </div>
          {activeSlot && activeSlot.readiness !== "ready" && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-800 text-xs font-semibold">
              <Clock className="h-3.5 w-3.5" />
              Pending Shards: {activeSlot.missing_modules.join(", ")}
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {stages.map((s) => {
            const Icon = s.icon;
            const done = s.band !== null;
            return (
              <div
                key={s.step}
                className={`rounded-2xl border p-5 flex flex-col justify-between gap-4 shadow-xs ${
                  s.ready ? "bg-white border-slate-200" : "bg-slate-50/70 border-dashed border-slate-300"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div
                      className={`h-10 w-10 rounded-xl flex items-center justify-center shrink-0 ${
                        s.ready ? "bg-indigo-50 text-indigo-600" : "bg-slate-200 text-slate-500"
                      }`}
                    >
                      <Icon className="h-5 w-5" />
                    </div>
                    <div>
                      <div className="text-xs font-bold text-slate-500">Stage {s.step}</div>
                      <h3 className="font-semibold text-slate-900">{s.name}</h3>
                    </div>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-full text-xs font-bold tabular-nums shrink-0 ${
                      !s.ready
                        ? "bg-amber-100 text-amber-800"
                        : done
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-slate-100 text-slate-500"
                    }`}
                  >
                    {!s.ready ? "Pending Shard" : s.band !== null ? `Band ${s.band.toFixed(1)}` : "Ready"}
                  </span>
                </div>
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-indigo-700 truncate" title={s.assigned || "Pending Shard"}>
                    {s.assigned ? `Assigned: ${s.assigned}` : "Shard not yet generated on disk"}
                  </div>
                  <p className="text-xs text-slate-600">{s.desc}</p>
                </div>
                {s.ready && s.href ? (
                  <Link
                    href={s.href}
                    className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-600 hover:text-indigo-800 cursor-pointer"
                  >
                    Start stage {s.step} <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                ) : (
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500">
                    <Lock className="h-3.5 w-3.5" /> Not available yet
                  </span>
                )}
              </div>
            );
          })}
        </div>

        {/* Record Official Overall Band Scorecard & 1-Click Phase Checkpoint Recalibration */}
        {(activeBundleId || completedModules === 4) && (
          <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="text-sm font-bold text-slate-900">Save your scores for {activeTitle}</div>
                <p className="text-xs text-slate-500">
                  {completedModules} of 4 skills scored. Overall band so far:{" "}
                  <strong className="text-indigo-700 tabular-nums">
                    {previewOverall !== null ? `Band ${previewOverall.toFixed(1)}` : "—"}
                  </strong>
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {activeBundleId && (
                  <button
                    type="button"
                    disabled={saving || completedModules === 0}
                    onClick={handleSaveBundleScorecard}
                    className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-50 cursor-pointer"
                  >
                    <Award className="h-4 w-4" />
                    {saving ? "Saving Scorecard..." : "Save scores"}
                  </button>
                )}
                {completedModules === 4 && (
                  <button
                    type="button"
                    disabled={checkpointBusy}
                    onClick={handleRecordPhaseCheckpoint}
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer shadow-xs"
                  >
                    <Sparkles className="h-4 w-4" />
                    {checkpointBusy ? "Recalibrating Plan..." : "Record as Phase Checkpoint & Recalibrate Plan"}
                  </button>
                )}
              </div>
            </div>

            {recalibrationRes && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1 text-xs text-emerald-950">
                  <div className="font-bold">
                    Study plan updated: {recalibrationRes.recalibrated_phase?.phase_code}:{" "}
                    {recalibrationRes.recalibrated_phase?.focus_modules.map((m) => m.toUpperCase()).join(" & ")} Focus
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs tabular-nums">
                    {(["listening", "reading", "writing", "speaking", "overall"] as const).map((k) => {
                      const d = recalibrationRes.recorded_checkpoint.delta_vs_baseline?.[k];
                      if (d === undefined) return null;
                      return (
                        <span key={k} className="px-2 py-0.5 rounded bg-white border border-emerald-200 font-semibold">
                          {k[0].toUpperCase() + k.slice(1)}: {d > 0 ? `+${d.toFixed(1)}` : d.toFixed(1)}
                        </span>
                      );
                    })}
                  </div>
                </div>
                <Link
                  href="/planner"
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-800 shrink-0"
                >
                  Open Recalibrated Plan <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
