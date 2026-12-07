"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Award,
  BookMarked,
  CalendarCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  ClipboardCheck,
  Clock,
  Flag,
  Loader2,
  RefreshCw,
  Save,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-react";
import {
  api,
  type CheckpointRecordResponse,
  type PhasedOverviewResponse,
  type PlannerTodayResponse,
  type StudyPhaseItem,
} from "@/lib/api";

const FOUR_MODS = [
  { key: "listening" as const, label: "Listening", href: "/listening" },
  { key: "reading" as const, label: "Reading", href: "/reading" },
  { key: "writing" as const, label: "Writing", href: "/writing" },
  { key: "speaking" as const, label: "Speaking", href: "/speaking" },
];

function formatDelta(val: number | undefined): { text: string; cls: string } {
  if (val === undefined || Number.isNaN(val)) {
    return { text: "—", cls: "bg-slate-100 text-slate-500" };
  }
  if (val > 0) {
    return { text: `+${val.toFixed(1)}`, cls: "bg-emerald-100 text-emerald-800" };
  }
  if (val < 0) {
    return { text: val.toFixed(1), cls: "bg-rose-100 text-rose-800" };
  }
  return { text: "0.0", cls: "bg-slate-100 text-slate-600" };
}

export default function StudyPlannerPage() {
  const [data, setData] = useState<PlannerTodayResponse | null>(null);
  const [phased, setPhased] = useState<PhasedOverviewResponse | null>(null);
  const [selectedPhaseId, setSelectedPhaseId] = useState<number | null>(null);

  const [targetBand, setTargetBand] = useState(7.5);
  const [examDate, setExamDate] = useState("");
  const [dailyMinutes, setDailyMinutes] = useState(45);
  const [expandedWeek, setExpandedWeek] = useState<number>(1);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [phaseBusy, setPhaseBusy] = useState(false);
  const [togglingTaskId, setTogglingTaskId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  // Checkpoint quick-record modal/drawer state
  const [showCheckpointForm, setShowCheckpointForm] = useState(false);
  const [cpL, setCpL] = useState("6.5");
  const [cpR, setCpR] = useState("6.5");
  const [cpW, setCpW] = useState("6.0");
  const [cpS, setCpS] = useState("6.0");
  const [lastRecalibration, setLastRecalibration] = useState<CheckpointRecordResponse | null>(null);

  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const phaseBusyRef = useRef(false);
  const savedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showSavedBanner = (msg: string) => {
    setSavedMsg(msg);
    if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    savedTimerRef.current = setTimeout(() => {
      if (mountedRef.current) setSavedMsg(null);
    }, 5500);
  };

  const syncCheckpointDefaults = (ov: PhasedOverviewResponse) => {
    const cb = ov.current_bands;
    setCpL((cb.listening ?? 6.5).toFixed(1));
    setCpR((cb.reading ?? 6.5).toFixed(1));
    setCpW((cb.writing ?? 6.0).toFixed(1));
    setCpS((cb.speaking ?? 6.0).toFixed(1));
  };

  const loadPlanner = useCallback(async (syncForm = true) => {
    const seq = ++loadSeqRef.current;
    setError(null);
    try {
      const [res, ov] = await Promise.all([api.getPlannerToday(), api.getPhasedOverview()]);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setData(res);
      setPhased(ov);
      if (ov.active_phase) {
        setSelectedPhaseId(ov.active_phase.id);
      } else if (ov.phases.length > 0) {
        setSelectedPhaseId(ov.phases[ov.phases.length - 1].id);
      } else {
        setSelectedPhaseId(null);
      }
      if (syncForm) {
        setTargetBand(res.profile.target_band);
        setExamDate(res.profile.exam_date || "");
        setDailyMinutes(res.profile.daily_minutes);
        syncCheckpointDefaults(ov);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : "Failed to load study planner");
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void loadPlanner(true);
    return () => {
      mountedRef.current = false;
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    };
  }, [loadPlanner]);

  const handleSaveAndGenerate = async (regenerate: boolean) => {
    setBusy(true);
    setError(null);
    setSavedMsg(null);
    try {
      await api.updatePlannerProfile({
        target_band: targetBand,
        exam_date: examDate.trim(),
        daily_minutes: dailyMinutes,
      });
      if (regenerate) {
        const [fresh, ov] = await Promise.all([api.generatePlannerRoadmap(), api.getPhasedOverview()]);
        if (!mountedRef.current) return;
        setData(fresh);
        setPhased(ov);
        setExpandedWeek(1);
        showSavedBanner("Adaptive roadmap generated from your live analytics and target exam date!");
      } else {
        await loadPlanner(true);
        if (!mountedRef.current) return;
        showSavedBanner("Study goals saved.");
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not update study plan");
      }
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  };

  const handleGeneratePhasedPlan = async () => {
    if (phaseBusyRef.current) return;
    phaseBusyRef.current = true;
    setPhaseBusy(true);
    setError(null);
    setSavedMsg(null);
    try {
      const ov = await api.generatePhasedPlan();
      if (!mountedRef.current) return;
      setPhased(ov);
      if (ov.active_phase) setSelectedPhaseId(ov.active_phase.id);
      showSavedBanner(
        ov.active_phase
          ? `${ov.active_phase.phase_code} calibrated around your two weakest modules (${ov.active_phase.focus_modules
              .map((m) => m.toUpperCase())
              .join(" & ")})!`
          : "Phased coaching plan generated!"
      );
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not generate phased coaching plan");
      }
    } finally {
      phaseBusyRef.current = false;
      if (mountedRef.current) setPhaseBusy(false);
    }
  };

  const handleRecordCheckpoint = async () => {
    if (phaseBusyRef.current) return;
    phaseBusyRef.current = true;
    setPhaseBusy(true);
    setError(null);
    setSavedMsg(null);
    try {
      const lVal = Math.max(0, Math.min(9, Number(cpL) || 0));
      const rVal = Math.max(0, Math.min(9, Number(cpR) || 0));
      const wVal = Math.max(0, Math.min(9, Number(cpW) || 0));
      const sVal = Math.max(0, Math.min(9, Number(cpS) || 0));
      const res = await api.recordPhaseCheckpoint({
        listening_band: lVal,
        reading_band: rVal,
        writing_band: wVal,
        speaking_band: sVal,
      });
      if (!mountedRef.current) return;
      setLastRecalibration(res);
      setPhased(res.overview);
      if (res.recalibrated_phase) setSelectedPhaseId(res.recalibrated_phase.id);
      syncCheckpointDefaults(res.overview);
      setShowCheckpointForm(false);
      showSavedBanner(
        `Recorded Overall Band ${res.recorded_checkpoint.overall_band.toFixed(1)} and auto-recalibrated ${
          res.recalibrated_phase?.phase_code || "next phase"
        }!`
      );
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not record checkpoint mock");
      }
    } finally {
      phaseBusyRef.current = false;
      if (mountedRef.current) setPhaseBusy(false);
    }
  };

  const handleToggle = async (taskId: number) => {
    if (togglingTaskId !== null) return;
    setTogglingTaskId(taskId);
    setError(null);
    try {
      await api.togglePlannerTask(taskId);
      await loadPlanner(false);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not update task");
      }
    } finally {
      if (mountedRef.current) setTogglingTaskId(null);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse" role="status" aria-label="Loading Study Planner">
        <div className="space-y-2">
          <div className="h-7 w-96 max-w-full rounded-lg bg-slate-200" />
          <div className="h-4 w-80 max-w-full rounded bg-slate-200/80" />
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4">
          <div className="h-5 w-64 rounded bg-slate-200" />
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-24 rounded-xl bg-slate-100" />
            ))}
          </div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-6 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-36 rounded-xl bg-slate-100" />
          ))}
        </div>
      </div>
    );
  }

  const inspectedPhase: StudyPhaseItem | null =
    phased?.phases.find((p) => p.id === selectedPhaseId) || phased?.active_phase || phased?.phases[0] || null;
  const completedDiagMods = phased
    ? FOUR_MODS.filter((m) => phased.module_completion[m.key]).length
    : 0;
  const maxPhaseCount = Math.max(3, (phased?.phases.length ?? 0) + 1);
  const stepperNumbers = Array.from({ length: Math.min(maxPhaseCount, 4) }, (_, idx) => idx + 1);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <CalendarCheck className="h-6 w-6 text-indigo-600" />
            Closed-Loop IELTS Coaching &amp; Adaptive Study Planner
          </h1>
          <p className="text-sm text-slate-600">
            Diagnostic Baseline → 2-Week Weak-Module Phase → Self-Practice Auto-Credit → Checkpoint Mock → Auto-Recalibration.
          </p>
        </div>
        {data?.profile.days_until_exam !== null && data?.profile.days_until_exam !== undefined && (
          <div className="rounded-xl bg-indigo-50 border border-indigo-200 px-4 py-2 text-right self-start">
            <div className="text-[11px] font-bold uppercase text-indigo-700">Exam Countdown</div>
            <div className="text-lg font-bold text-indigo-950 tabular-nums">
              {data.profile.days_until_exam === 0
                ? "Exam day!"
                : `${data.profile.days_until_exam} ${data.profile.days_until_exam === 1 ? "day" : "days"} left`}
            </div>
          </div>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-3">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </span>
          {!data && (
            <button
              type="button"
              onClick={() => void loadPlanner(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-white border border-rose-200 px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer shrink-0"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </button>
          )}
        </div>
      )}

      {savedMsg && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{savedMsg}</span>
        </div>
      )}

      {/* 1. DIAGNOSTIC HERO & BAND GAP BARS */}
      {phased && (
        <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700">
                <Target className="h-3.5 w-3.5" />
                {phased.diagnostic_status === "completed"
                  ? "Diagnostic Baseline Verified (Live SQLite)"
                  : `Diagnostic Baseline Pending (${completedDiagMods}/4 Modules Scored)`}
              </div>
              <h2 className="text-lg font-bold text-slate-900">
                {phased.diagnostic_status === "completed"
                  ? `Current Overall Band ${phased.current_bands.overall?.toFixed(1) ?? "—"} vs Target Band ${phased.target_band.toFixed(1)}`
                  : "Complete Your 4-Module Diagnostic Mock to Calibrate Exact Band Gaps"}
              </h2>
              <p className="text-xs text-slate-600">
                {phased.diagnostic_status === "completed"
                  ? "Every band gap below is computed strictly from your verified Diagnostic or latest Checkpoint Mock — zero simulated scores."
                  : "We never fabricate baseline scores. Complete all 4 modules below (or log an existing 4-module Diagnostic scorecard) to unlock exact band-gap targeting."}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <Link
                href="/mock-exam"
                className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
              >
                <ClipboardCheck className="h-3.5 w-3.5" />
                {phased.diagnostic_status === "completed" ? "Open Full Mock Hub" : "Take Diagnostic Mock"}
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
              <button
                type="button"
                disabled={phaseBusy}
                onClick={handleGeneratePhasedPlan}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {phaseBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                {phased.active_phase ? `Recalibrate ${phased.active_phase.phase_code}` : "Generate Phase-01 Plan"}
              </button>
            </div>
          </div>

          {phased.diagnostic_status === "pending" ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {FOUR_MODS.map((m) => {
                const done = phased.module_completion[m.key];
                const band = phased.current_bands[m.key];
                return (
                  <Link
                    key={m.key}
                    href={m.href}
                    className={`rounded-xl border p-4 flex items-center justify-between transition ${
                      done
                        ? "border-emerald-200 bg-emerald-50/50 hover:border-emerald-300"
                        : "border-amber-200 bg-amber-50/40 hover:border-amber-300"
                    }`}
                  >
                    <div>
                      <div className="text-xs font-bold text-slate-900">{m.label}</div>
                      <div className="text-[11px] text-slate-600 mt-0.5 tabular-nums">
                        {done && band !== null ? `Scored: Band ${band.toFixed(1)}` : "Pending Diagnostic"}
                      </div>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                        done ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {done ? "Done" : "Start →"}
                    </span>
                  </Link>
                );
              })}
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {FOUR_MODS.map((m) => {
                const current = phased.current_bands[m.key] ?? 0;
                const baseline = phased.baseline_bands[m.key];
                const gap = phased.band_gaps[m.key] ?? 0;
                const fillPct = Math.min(100, Math.max(4, Math.round((current / Math.max(1, phased.target_band)) * 100)));
                const isFocus = phased.active_phase?.focus_modules.includes(m.key);
                return (
                  <div
                    key={m.key}
                    className={`rounded-xl border p-4 space-y-2 ${
                      isFocus ? "border-indigo-300 bg-indigo-50/40" : "border-slate-200 bg-slate-50/40"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900">{m.label}</span>
                      <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded-full tabular-nums ${
                          gap <= 0
                            ? "bg-emerald-100 text-emerald-800"
                            : isFocus
                            ? "bg-indigo-600 text-white"
                            : "bg-slate-200 text-slate-700"
                        }`}
                      >
                        {gap <= 0 ? "Target Met" : `Gap ${gap.toFixed(1)}`}
                      </span>
                    </div>
                    <div className="flex items-baseline justify-between">
                      <span className="text-2xl font-extrabold text-slate-900 tabular-nums">{current.toFixed(1)}</span>
                      <span className="text-[11px] text-slate-500 tabular-nums">
                        Target {phased.target_band.toFixed(1)}
                        {baseline !== null ? ` • Base ${baseline.toFixed(1)}` : ""}
                      </span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all ${
                          gap <= 0 ? "bg-emerald-500" : isFocus ? "bg-indigo-600" : "bg-sky-500"
                        }`}
                        style={{ width: `${fillPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* 2. INTERACTIVE PHASE STEPPER + WEEKLY MODULE PRESCRIPTION GRID + CHECKPOINT GATE */}
      {phased && (
        <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <Flag className="h-4 w-4 text-indigo-600" />
                2-Week Coaching Phases &amp; Auto-Credited Self-Practice Quotas
              </h2>
              <p className="text-xs text-slate-500">
                Every graded Reading, Listening, Writing, Speaking, or Vocab session automatically credits your active phase quotas.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowCheckpointForm((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-800 hover:bg-indigo-100 cursor-pointer self-start"
            >
              <Award className="h-3.5 w-3.5" />
              {showCheckpointForm
                ? "Close Checkpoint Recorder"
                : phased.diagnostic_status === "pending"
                ? "Log Diagnostic Mock Scores"
                : "Record Checkpoint Mock & Recalibrate"}
            </button>
          </div>

          {/* Interactive Phase Stepper */}
          <div className="flex flex-wrap items-center gap-2">
            {stepperNumbers.map((num, idx) => {
              const found = phased.phases.find((p) => p.phase_number === num);
              const isSelected = found && inspectedPhase?.id === found.id;
              return (
                <div key={num} className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!found}
                    onClick={() => found && setSelectedPhaseId(found.id)}
                    className={`rounded-xl border px-3.5 py-2 text-xs font-bold transition flex items-center gap-2 ${
                      isSelected
                        ? "border-indigo-600 bg-indigo-600 text-white shadow-xs cursor-pointer"
                        : found?.status === "completed"
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 cursor-pointer"
                        : found?.status === "checkpoint_due"
                        ? "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 cursor-pointer"
                        : found
                        ? "border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                        : "border-dashed border-slate-200 bg-slate-50 text-slate-400 cursor-not-allowed"
                    }`}
                  >
                    <span>Phase-{String(num).padStart(2, "0")}</span>
                    {found && (
                      <span
                        className={`text-[10px] px-1.5 py-0.5 rounded-full tabular-nums ${
                          isSelected ? "bg-white/20 text-white" : "bg-white/80 text-slate-700"
                        }`}
                      >
                        {found.status === "completed"
                          ? "Done"
                          : found.status === "checkpoint_due"
                          ? "Checkpoint Due"
                          : `${found.completion_pct}%`}
                      </span>
                    )}
                  </button>
                  {idx < stepperNumbers.length - 1 && (
                    <span className="text-[11px] font-semibold text-slate-400 flex items-center gap-1">
                      → <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">CP #{num}</span> →
                    </span>
                  )}
                </div>
              );
            })}
          </div>

          {/* Checkpoint Gate Status Banner */}
          {phased.checkpoint_gate.status === "due_now" && (
            <div className="rounded-xl border border-emerald-300 bg-gradient-to-r from-emerald-50 to-teal-50 px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="space-y-0.5">
                <div className="text-xs font-extrabold uppercase tracking-wider text-emerald-800 flex items-center gap-1.5">
                  <Sparkles className="h-4 w-4 text-emerald-600" />
                  2-Week Checkpoint Gate Unlocked!
                </div>
                <p className="text-xs text-emerald-950">{phased.checkpoint_gate.reason}</p>
              </div>
              <div className="flex flex-wrap gap-2 shrink-0">
                <Link
                  href="/mock-exam"
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-800"
                >
                  Take Full Checkpoint Mock <ArrowRight className="h-3.5 w-3.5" />
                </Link>
                <button
                  type="button"
                  onClick={() => setShowCheckpointForm(true)}
                  className="inline-flex items-center gap-1 rounded-lg bg-white border border-emerald-300 px-3.5 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-100 cursor-pointer"
                >
                  Enter Scores &amp; Recalibrate
                </button>
              </div>
            </div>
          )}

          {/* Inline Checkpoint Recorder Drawer */}
          {showCheckpointForm && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-5 space-y-4">
              <div>
                <div className="text-sm font-bold text-indigo-950">
                  {phased.diagnostic_status === "pending"
                    ? "Record 4-Module Diagnostic Baseline & Calibrate Phase-01"
                    : `Record Completed 4-Module Checkpoint Mock (${phased.active_phase?.phase_code || "Phase"}) & Auto-Recalibrate Next Phase`}
                </div>
                <p className="text-xs text-indigo-800/80">
                  Enter your 4 official module bands (0.0–9.0 in 0.5 steps). We will compute exact deltas vs Baseline, close the active phase, and auto-recalibrate your next phase around the new 2 weakest modules.
                </p>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  { label: "Listening Band", val: cpL, set: setCpL },
                  { label: "Reading Band", val: cpR, set: setCpR },
                  { label: "Writing Band", val: cpW, set: setCpW },
                  { label: "Speaking Band", val: cpS, set: setCpS },
                ].map((f) => (
                  <label key={f.label} className="space-y-1 text-xs font-semibold text-slate-800">
                    <span>{f.label}</span>
                    <input
                      type="number"
                      min="0"
                      max="9"
                      step="0.5"
                      value={f.val}
                      onChange={(e) => f.set(e.target.value)}
                      className="w-full rounded-lg border border-indigo-200 bg-white px-3 py-2 text-sm font-bold text-slate-900 tabular-nums"
                    />
                  </label>
                ))}
              </div>
              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCheckpointForm(false)}
                  className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={phaseBusy}
                  onClick={handleRecordCheckpoint}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                >
                  {phaseBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Award className="h-3.5 w-3.5" />}
                  Save Checkpoint &amp; Auto-Recalibrate
                </button>
              </div>
            </div>
          )}

          {/* Latest Recalibration Celebration Toast */}
          {lastRecalibration && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs text-indigo-950 flex flex-wrap items-center justify-between gap-2">
              <div>
                <strong>Auto-Recalibrated!</strong> Recorded Overall{" "}
                <strong className="tabular-nums">Band {lastRecalibration.recorded_checkpoint.overall_band.toFixed(1)}</strong>{" "}
                → Launched <strong>{lastRecalibration.recalibrated_phase?.phase_code}</strong> focusing on{" "}
                <strong>
                  {lastRecalibration.recalibrated_phase?.focus_modules.map((m) => m.toUpperCase()).join(" & ")}
                </strong>
                .
              </div>
              <button
                type="button"
                onClick={() => setLastRecalibration(null)}
                className="text-indigo-700 font-semibold hover:underline cursor-pointer"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* Active / Inspected Phase Details & Weekly Prescription Grid */}
          {inspectedPhase ? (
            <div className="space-y-4">
              <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-2.5 py-0.5 rounded-full bg-indigo-600 text-white text-xs font-bold">
                      {inspectedPhase.phase_code}
                    </span>
                    <span className="text-sm font-bold text-slate-900">{inspectedPhase.title}</span>
                    <span className="text-[11px] font-mono text-slate-500">
                      {inspectedPhase.start_date} → {inspectedPhase.end_date} (Week {inspectedPhase.current_week} of 2)
                    </span>
                  </div>
                  <span className="text-xs font-bold text-indigo-700 tabular-nums">
                    {inspectedPhase.phase_completed_sessions} / {inspectedPhase.phase_prescribed_sessions} phase reps ({inspectedPhase.completion_pct}%)
                  </span>
                </div>
                <p className="text-xs text-slate-700 leading-relaxed">{inspectedPhase.coach_note}</p>
                <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${
                      inspectedPhase.completion_pct >= 80 ? "bg-emerald-500" : "bg-indigo-600"
                    }`}
                    style={{ width: `${Math.min(100, inspectedPhase.completion_pct)}%` }}
                  />
                </div>
                <div className="text-[11px] text-slate-500">{phased.checkpoint_gate.reason}</div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
                {inspectedPhase.module_progress.map((mp) => (
                  <div
                    key={mp.module}
                    className={`rounded-xl border p-4 flex flex-col justify-between gap-3 ${
                      mp.is_focus
                        ? "border-indigo-300 bg-indigo-50/40"
                        : "border-slate-200 bg-white"
                    }`}
                  >
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-bold text-slate-900">{mp.label}</span>
                        {mp.is_focus ? (
                          <span className="px-1.5 py-0.5 rounded bg-indigo-600 text-white text-[9px] font-bold uppercase">
                            Focus 2x
                          </span>
                        ) : (
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[9px] font-semibold uppercase">
                            Maintain
                          </span>
                        )}
                      </div>
                      <div className="text-lg font-extrabold text-slate-900 tabular-nums">
                        {mp.weekly_completed} / {mp.weekly_prescribed}
                        <span className="text-[11px] font-medium text-slate-500 ml-1">this wk</span>
                      </div>
                      <div className="text-[11px] text-slate-500 tabular-nums">
                        2-Wk Total: {mp.phase_completed} / {mp.phase_prescribed} ({mp.pct}%)
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                        <div
                          className={`h-full rounded-full ${
                            mp.pct >= 100 ? "bg-emerald-500" : mp.is_focus ? "bg-indigo-600" : "bg-sky-500"
                          }`}
                          style={{ width: `${Math.min(100, mp.pct)}%` }}
                        />
                      </div>
                    </div>
                    <Link
                      href={mp.href}
                      className="inline-flex items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-600 transition"
                    >
                      Practice Now <ArrowRight className="h-3 w-3" />
                    </Link>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center space-y-3">
              <p className="text-sm text-slate-600">
                No 2-week coaching phase active yet. Generate <strong>Phase-01</strong> to get weighted weekly quotas targeting your 2 weakest IELTS modules.
              </p>
              <button
                type="button"
                disabled={phaseBusy}
                onClick={handleGeneratePhasedPlan}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-indigo-700 cursor-pointer"
              >
                <Sparkles className="h-4 w-4" /> Generate Phase-01 Coaching Plan
              </button>
            </div>
          )}
        </section>
      )}

      {/* 3. BASELINE VS CHECKPOINT BAND GROWTH CARD */}
      {phased && phased.progress_history.length > 0 && (
        <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-emerald-600" />
                Baseline vs Checkpoint Band Growth
              </h2>
              <p className="text-xs text-slate-500">
                Exact module-by-module band deltas compared against your Diagnostic Baseline and Target Band {phased.target_band.toFixed(1)}.
              </p>
            </div>
            <span className="px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-bold tabular-nums">
              Target: Band {phased.target_band.toFixed(1)}
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-500">
                  <th className="py-2 pr-3 font-bold">Milestone</th>
                  <th className="py-2 px-3 font-bold">Listening</th>
                  <th className="py-2 px-3 font-bold">Reading</th>
                  <th className="py-2 px-3 font-bold">Writing</th>
                  <th className="py-2 px-3 font-bold">Speaking</th>
                  <th className="py-2 pl-3 font-bold">Overall</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {phased.progress_history.map((row) => {
                  const isBase = row.checkpoint_type === "diagnostic";
                  const overallDelta = formatDelta(row.delta_vs_baseline?.overall);
                  return (
                    <tr key={`${row.checkpoint_type}-${row.id}`} className="hover:bg-slate-50/70">
                      <td className="py-2.5 pr-3 font-bold text-slate-900">
                        {row.label}
                        {row.created_at && (
                          <div className="text-[10px] font-normal text-slate-400">{row.created_at.slice(0, 10)}</div>
                        )}
                      </td>
                      {(["listening", "reading", "writing", "speaking"] as const).map((m) => {
                        const val = row[`${m}_band`];
                        const d = formatDelta(row.delta_vs_baseline?.[m]);
                        return (
                          <td key={m} className="py-2.5 px-3 tabular-nums">
                            <span className="font-bold text-slate-900">{val.toFixed(1)}</span>
                            {!isBase && (
                              <span className={`ml-1.5 px-1.5 py-0.5 rounded text-[10px] font-bold ${d.cls}`}>
                                {d.text}
                              </span>
                            )}
                          </td>
                        );
                      })}
                      <td className="py-2.5 pl-3 tabular-nums">
                        <span className="font-extrabold text-indigo-700">{row.overall_band.toFixed(1)}</span>
                        {!isBase && (
                          <span className={`ml-1.5 px-1.5 py-0.5 rounded text-[10px] font-bold ${overallDelta.cls}`}>
                            {overallDelta.text}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Goal Setup Header */}
      <section className="rounded-2xl bg-white border border-slate-200 p-5 space-y-4 shadow-xs">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <label className="space-y-1 text-xs font-semibold text-slate-700">
            <span>Target Band ({targetBand.toFixed(1)})</span>
            <input
              type="range"
              min="5.0"
              max="9.0"
              step="0.5"
              value={targetBand}
              onChange={(e) => setTargetBand(Number(e.target.value))}
              className="w-full accent-indigo-600 mt-2"
            />
          </label>

          <label className="space-y-1 text-xs font-semibold text-slate-700">
            <span>Exam Date (Optional)</span>
            <input
              type="date"
              value={examDate}
              onChange={(e) => setExamDate(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
            />
          </label>

          <label className="space-y-1 text-xs font-semibold text-slate-700">
            <span>Daily Study Budget</span>
            <select
              value={dailyMinutes}
              onChange={(e) => setDailyMinutes(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 cursor-pointer"
            >
              <option value={30}>30 minutes / day</option>
              <option value={45}>45 minutes / day</option>
              <option value={60}>60 minutes / day</option>
              <option value={90}>90 minutes / day</option>
              <option value={120}>120 minutes / day</option>
            </select>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="text-xs text-slate-500">
            Daily checklist progress:{" "}
            <strong className="text-slate-900 tabular-nums">
              {data?.overall_progress.completed ?? 0} / {data?.overall_progress.total ?? 0} tasks ({data?.overall_progress.pct ?? 0}%)
            </strong>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleSaveAndGenerate(false)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
            >
              <Save className="h-3.5 w-3.5" /> Save Goals
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleSaveAndGenerate(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              {data?.has_roadmap ? "Regenerate Daily Roadmap" : "Generate Daily Roadmap"}
            </button>
          </div>
        </div>
      </section>

      {/* Live SM-2 Due Vocabulary Banner */}
      <div className="rounded-2xl bg-violet-50 border border-violet-200 px-5 py-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <BookMarked className="h-5 w-5 text-violet-600 shrink-0" />
          <div className="text-xs text-violet-950">
            <strong>SM-2 Spaced Repetition Queue:</strong> You currently have{" "}
            <strong className="tabular-nums">{data?.due_vocab_cards ?? 0}</strong> Band 8–9 vocabulary card(s) due for active recall today.
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/vocab-course"
            className="inline-flex items-center gap-1 rounded-lg bg-gradient-to-r from-indigo-600 to-violet-600 px-3.5 py-1.5 text-xs font-bold text-white hover:from-indigo-700 hover:to-violet-700 shadow-xs"
          >
            <Sparkles className="h-3.5 w-3.5" /> 1–3–7 Vocab Course <ArrowRight className="h-3.5 w-3.5" />
          </Link>
          <Link
            href="/vocabulary"
            className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
          >
            Review Due Cards <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* Today's Action Queue */}
      <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-4 shadow-xs">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900 flex items-center gap-1.5">
              <Sparkles className="h-4 w-4 text-indigo-600" /> Today&apos;s Action Queue ({data?.today_date})
            </h2>
            <p className="text-xs text-slate-500">Check off tasks as you complete them — progress persists in SQLite.</p>
          </div>
        </div>

        {!data?.has_roadmap ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-8 text-center space-y-3">
            <p className="text-sm text-slate-600">
              No daily checklist generated yet. Click <strong>Generate Daily Roadmap</strong> above to build your personalized week-by-week IELTS schedule.
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleSaveAndGenerate(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 cursor-pointer"
            >
              <Sparkles className="h-4 w-4" /> Generate My Roadmap Now
            </button>
          </div>
        ) : data.today_tasks.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-600">
            All scheduled tasks for today are complete. Expand a week below or regenerate your plan.
          </div>
        ) : (
          <div className="space-y-2.5">
            {data.today_tasks.map((task) => (
              <div
                key={task.id}
                className={`rounded-xl border p-4 flex flex-wrap items-center justify-between gap-3 transition-colors ${
                  task.completed ? "border-emerald-200 bg-emerald-50/40" : "border-slate-200 bg-slate-50/40"
                }`}
              >
                <div className="flex items-start gap-3 min-w-0 flex-1">
                  <button
                    type="button"
                    disabled={togglingTaskId !== null}
                    onClick={() => handleToggle(task.id)}
                    aria-label={`Toggle ${task.title}`}
                    className="mt-0.5 text-indigo-600 hover:text-indigo-800 disabled:opacity-50 cursor-pointer shrink-0"
                  >
                    {task.completed ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                    ) : (
                      <Circle className="h-5 w-5 text-slate-400" />
                    )}
                  </button>
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-slate-900 text-white">
                        {task.module}
                      </span>
                      <span className={`text-sm font-semibold ${task.completed ? "line-through text-slate-500" : "text-slate-900"}`}>
                        {task.title}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600">{task.description}</p>
                  </div>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="inline-flex items-center gap-1 text-xs text-slate-500 tabular-nums">
                    <Clock className="h-3.5 w-3.5" /> {task.duration_minutes}m
                  </span>
                  <Link
                    href={task.href}
                    className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    Start Now <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Expandable Week-by-Week Roadmap Timeline */}
      {data && data.roadmap_weeks.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-base font-bold text-slate-900">Week-by-Week Adaptive Roadmap</h2>
          {data.roadmap_weeks.map((wk) => {
            const isOpen = expandedWeek === wk.week_number;
            const pct = wk.total_count > 0 ? Math.round((wk.completed_count / wk.total_count) * 100) : 0;
            return (
              <div key={wk.week_number} className="rounded-2xl bg-white border border-slate-200 overflow-hidden shadow-xs">
                <button
                  type="button"
                  onClick={() => setExpandedWeek(isOpen ? 0 : wk.week_number)}
                  className="w-full px-5 py-4 flex flex-wrap items-center justify-between gap-3 hover:bg-slate-50 cursor-pointer text-left"
                >
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-bold uppercase px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700">
                      Week {wk.week_number}
                    </span>
                    <span className="font-bold text-slate-900 text-sm">{wk.phase}</span>
                  </div>
                  <div className="flex items-center gap-4">
                    <span className="text-xs text-slate-500 tabular-nums">
                      {wk.completed_count}/{wk.total_count} done ({pct}%)
                    </span>
                    {isOpen ? <ChevronUp className="h-4 w-4 text-slate-500" /> : <ChevronDown className="h-4 w-4 text-slate-500" />}
                  </div>
                </button>
                {isOpen && (
                  <div className="border-t border-slate-100 px-5 py-3 divide-y divide-slate-100">
                    {wk.tasks.map((t) => (
                      <div key={t.id} className="py-2.5 flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <button
                            type="button"
                            disabled={togglingTaskId !== null}
                            onClick={() => handleToggle(t.id)}
                            className="disabled:opacity-50 cursor-pointer shrink-0"
                            aria-label={`Toggle week task ${t.title}`}
                          >
                            {t.completed ? (
                              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                            ) : (
                              <Circle className="h-4 w-4 text-slate-400" />
                            )}
                          </button>
                          <span className="text-[11px] font-mono text-slate-400">{t.scheduled_date}</span>
                          <span className={`text-xs font-semibold ${t.completed ? "line-through text-slate-400" : "text-slate-800"}`}>
                            {t.title}
                          </span>
                        </div>
                        <Link href={t.href} className="text-xs font-semibold text-indigo-600 hover:underline shrink-0">
                          Start Now →
                        </Link>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}
    </div>
  );
}
