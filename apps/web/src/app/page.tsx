"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Award,
  BookMarked,
  BookOpen,
  CalendarCheck,
  ClipboardCheck,
  Flame,
  Headphones,
  Mic,
  PenTool,
  RefreshCw,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-react";
import { api, type AnalyticsOverview, type DashboardResponse, type PhasedOverviewResponse } from "@/lib/api";

function bandBadgeColor(band: number | null): string {
  if (band === null) return "bg-slate-100 text-slate-500";
  if (band >= 7.5) return "bg-emerald-100 text-emerald-800";
  if (band >= 6.5) return "bg-indigo-100 text-indigo-800";
  if (band >= 5.5) return "bg-amber-100 text-amber-800";
  return "bg-rose-100 text-rose-800";
}

function DailyGoalRing({ pct, completed, goal }: { pct: number; completed: number; goal: number }) {
  const radius = 22;
  const circumference = 2 * Math.PI * radius;
  const clamped = Math.max(0, Math.min(100, pct));
  const offset = circumference - (clamped / 100) * circumference;
  return (
    <div className="flex items-center gap-3">
      <svg width="56" height="56" viewBox="0 0 56 56" className="shrink-0" role="img" aria-label={`Daily goal ${clamped}%`}>
        <circle cx="28" cy="28" r={radius} fill="none" stroke="#e2e8f0" strokeWidth="6" />
        <circle
          cx="28"
          cy="28"
          r={radius}
          fill="none"
          stroke={clamped >= 100 ? "#10b981" : "#4f46e5"}
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          transform="rotate(-90 28 28)"
        />
        <text x="28" y="32" textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f172a">
          {clamped}%
        </text>
      </svg>
      <div>
        <div className="text-lg font-bold text-slate-900 tabular-nums">
          {completed} / {goal}
        </div>
        <div className="text-[11px] text-slate-500">sessions today</div>
      </div>
    </div>
  );
}

function BandTrendSvgChart({
  points,
  targetBand,
}: {
  points: AnalyticsOverview["band_trend"];
  targetBand: number;
}) {
  if (!points.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-8 text-center space-y-1.5">
        <TrendingUp className="h-6 w-6 text-slate-400 mx-auto" />
        <div className="text-sm font-semibold text-slate-700">No graded attempts recorded yet</div>
        <p className="text-xs text-slate-500">
          Complete any Reading, Listening, Writing, or Speaking practice to see your real Band 0–9 trajectory here.
        </p>
      </div>
    );
  }

  const W = 560;
  const H = 180;
  const padX = 36;
  const padY = 20;
  const plotW = W - padX * 2;
  const plotH = H - padY * 2;

  const yFor = (band: number) => padY + plotH - (Math.max(0, Math.min(9, band)) / 9) * plotH;
  const xFor = (i: number) => (points.length === 1 ? padX + plotW / 2 : padX + (i / (points.length - 1)) * plotW);

  const polyPoints = points.map((p, i) => `${xFor(i).toFixed(1)},${yFor(p.band).toFixed(1)}`).join(" ");
  const targetY = yFor(targetBand);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="Chronological IELTS Band Trend Chart">
      {[3, 5, 7, 9].map((tick) => {
        const y = yFor(tick);
        return (
          <g key={tick}>
            <line x1={padX} y1={y} x2={W - padX} y2={y} stroke="#e2e8f0" strokeDasharray="3 3" />
            <text x="8" y={y + 3} fontSize="10" fill="#64748b">
              {tick}.0
            </text>
          </g>
        );
      })}
      {/* Target Band dashed reference line */}
      <line x1={padX} y1={targetY} x2={W - padX} y2={targetY} stroke="#10b981" strokeWidth="1.5" strokeDasharray="5 4" />
      <text x={W - padX - 68} y={Math.max(12, targetY - 4)} fontSize="9.5" fill="#047857" fontWeight="600">
        Target {targetBand.toFixed(1)}
      </text>

      {points.length > 1 && (
        <polyline fill="none" stroke="#4f46e5" strokeWidth="2.5" strokeLinejoin="round" points={polyPoints} />
      )}

      {points.map((p, i) => (
        <g key={`${p.timestamp}-${i}`}>
          <circle cx={xFor(i)} cy={yFor(p.band)} r="4" fill="#4f46e5" stroke="#ffffff" strokeWidth="1.5">
            <title>{`${p.date} • ${p.module.toUpperCase()} • Band ${p.band.toFixed(1)} (${p.label})`}</title>
          </circle>
        </g>
      ))}
    </svg>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardResponse | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsOverview | null>(null);
  const [phased, setPhased] = useState<PhasedOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [goalInput, setGoalInput] = useState<number>(2);
  const [savingGoal, setSavingGoal] = useState(false);
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);

  const loadDashboard = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      const [d, a, ph] = await Promise.all([
        api.getDashboard(),
        api.getAnalyticsOverview(),
        api.getPhasedOverview().catch(() => null),
      ]);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setData(d);
      setAnalytics(a);
      setPhased(ph);
      setGoalInput(a.streak.daily_goal_sessions);
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setLoadError(err instanceof Error ? err.message : "Could not load dashboard");
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void loadDashboard();
    return () => {
      mountedRef.current = false;
    };
  }, [loadDashboard]);

  const handleGoalChange = async (nextSessions: number) => {
    const prevGoal = goalInput;
    setGoalInput(nextSessions);
    setSavingGoal(true);
    setLoadError(null);
    try {
      await api.updateAnalyticsGoal({ daily_goal_sessions: nextSessions });
      const fresh = await api.getAnalyticsOverview();
      if (!mountedRef.current) return;
      setAnalytics(fresh);
      setGoalInput(fresh.streak.daily_goal_sessions);
    } catch (err) {
      if (!mountedRef.current) return;
      setGoalInput(prevGoal);
      setLoadError(err instanceof Error ? err.message : "Could not update daily session goal");
    } finally {
      if (mountedRef.current) setSavingGoal(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-28 rounded-2xl bg-slate-200" />
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-32 rounded-2xl bg-slate-200" />
          ))}
        </div>
      </div>
    );
  }

  const modules = [
    {
      key: "speaking" as const,
      title: "AI Speaking Studio",
      subtitle: "Part 1, 2 & 3 Voice Examiner + Inline Markup",
      href: "/speaking",
      icon: Mic,
      accent: "text-indigo-600 bg-indigo-50",
    },
    {
      key: "writing" as const,
      title: "AI Writing Studio",
      subtitle: "Task 1 & 2 Rubric + Interactive Line Markup",
      href: "/writing",
      icon: PenTool,
      accent: "text-emerald-600 bg-emerald-50",
    },
    {
      key: "reading" as const,
      title: "Reading CBT Mock",
      subtitle: "Split-Screen Passages + Highlighter + Band Score",
      href: "/reading",
      icon: BookOpen,
      accent: "text-amber-600 bg-amber-50",
    },
    {
      key: "listening" as const,
      title: "Listening CBT Mock",
      subtitle: "4-Section Multi-Voice Audio + Transcript Review",
      href: "/listening",
      icon: Headphones,
      accent: "text-sky-600 bg-sky-50",
    },
  ];

  return (
    <div className="space-y-6">
      {loadError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-3">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {loadError}
          </span>
          <button
            type="button"
            onClick={loadDashboard}
            className="inline-flex items-center gap-1 rounded-lg bg-white border border-rose-200 px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Retry
          </button>
        </div>
      )}

      {/* Hero Header */}
      <section className="rounded-2xl bg-white border border-slate-200 p-6 flex flex-col md:flex-row md:items-center md:justify-between gap-4 shadow-xs">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 bg-indigo-50 px-2.5 py-1 rounded-full">
            <Sparkles className="h-3.5 w-3.5" />
            {data?.profile.exam_type || "Academic"} Track • Live SQLite Analytics
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Welcome back, {data?.profile.name || "IELTS Candidate"}
          </h1>
          <p className="text-sm text-slate-600">
            Every KPI, trend line, and weak-area recommendation below is computed strictly from your persisted practice history.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Link
            href="/planner"
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <CalendarCheck className="h-4 w-4" /> Today&apos;s Study Plan
          </Link>
          <Link
            href="/mock-exam"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            <ClipboardCheck className="h-4 w-4 text-indigo-600" /> Full Mock Hub
          </Link>
        </div>
      </section>

      {/* Closed-Loop Phased Coaching Strip */}
      {phased && (
        <section
          className={`rounded-2xl border px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 shadow-xs ${
            phased.checkpoint_gate.status === "due_now"
              ? "bg-emerald-50 border-emerald-200"
              : "bg-indigo-50/50 border-indigo-200/80"
          }`}
        >
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <span
              className={`px-2.5 py-0.5 rounded-full font-bold uppercase ${
                phased.checkpoint_gate.status === "due_now"
                  ? "bg-emerald-600 text-white"
                  : phased.active_phase
                  ? "bg-indigo-600 text-white"
                  : "bg-amber-100 text-amber-800"
              }`}
            >
              {phased.checkpoint_gate.status === "due_now"
                ? `${phased.active_phase?.phase_code} Checkpoint Due`
                : phased.active_phase
                ? `${phased.active_phase.phase_code} Active • ${phased.active_phase.completion_pct}%`
                : phased.diagnostic_status === "completed"
                ? "Diagnostic Ready"
                : "Diagnostic Pending"}
            </span>
            <span className="text-slate-700 font-medium">
              {phased.active_phase
                ? `Focus: ${phased.active_phase.focus_modules
                    .map((m) => m[0].toUpperCase() + m.slice(1))
                    .join(" & ")} • ${phased.checkpoint_gate.reason}`
                : phased.checkpoint_gate.reason}
            </span>
          </div>
          <Link
            href="/planner"
            className="inline-flex items-center gap-1 text-xs font-bold text-indigo-700 hover:text-indigo-900 shrink-0"
          >
            Open Phased Coaching <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </section>
      )}

      {/* 4 Real-Data KPI Cards */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-2xl bg-white border border-slate-200 p-5 shadow-xs space-y-1">
          <div className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
            <Award className="h-4 w-4 text-indigo-600" /> Overall Band (0.5)
          </div>
          <div className="text-3xl font-bold text-indigo-700 tabular-nums">
            {analytics?.overall_band !== null && analytics?.overall_band !== undefined
              ? analytics.overall_band.toFixed(1)
              : "—"}
          </div>
          <div className="text-xs text-slate-500">
            Target: <strong className="text-slate-700">{(analytics?.target_band ?? 7.5).toFixed(1)}</strong> •{" "}
            {analytics?.total_attempts ?? 0} total graded attempts
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200 p-5 shadow-xs space-y-1">
          <div className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
            <Flame className="h-4 w-4 text-orange-500" /> Active Study Streak
          </div>
          <div className="text-3xl font-bold text-slate-900 tabular-nums">
            {analytics?.streak.current_streak_days ?? 0}{" "}
            <span className="text-base font-semibold text-slate-500">
              {analytics?.streak.current_streak_days === 1 ? "day" : "days"}
            </span>
          </div>
          <div className="text-xs text-slate-500">
            {analytics?.streak.active_days_total ?? 0} active study day(s) recorded
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200 p-5 shadow-xs space-y-2">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wider text-slate-500">
            <span>Daily Goal</span>
            <select
              aria-label="Daily Session Goal"
              disabled={savingGoal}
              value={goalInput}
              onChange={(e) => handleGoalChange(Number(e.target.value))}
              className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-semibold text-slate-700 cursor-pointer"
            >
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  {n}/day
                </option>
              ))}
            </select>
          </div>
          <DailyGoalRing
            pct={analytics?.streak.goal_progress_pct ?? 0}
            completed={analytics?.streak.today_completed_sessions ?? 0}
            goal={analytics?.streak.daily_goal_sessions ?? 2}
          />
        </div>

        <div className="rounded-2xl bg-white border border-slate-200 p-5 shadow-xs space-y-1">
          <div className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
            <BookMarked className="h-4 w-4 text-emerald-600" /> Vocab Mastered
          </div>
          <div className="text-3xl font-bold text-emerald-700 tabular-nums">
            {analytics?.vocab.mastered_count ?? 0}
          </div>
          <div className="text-xs text-slate-500">
            {analytics?.vocab.due_reviews ?? 0} due today • {analytics?.vocab.total_items ?? 0} in DB
          </div>
        </div>
      </section>

      {/* Band Trend Chart + 4-Module Breakdown + Weak-Area Spotlight */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-slate-900">Real Band Score Trajectory (Last 30 Attempts)</h2>
              <p className="text-xs text-slate-500">Hover points to inspect date, module, and graded band.</p>
            </div>
            <span className="text-xs font-semibold text-indigo-700 tabular-nums">
              {analytics?.band_trend.length ?? 0} data point(s)
            </span>
          </div>
          <BandTrendSvgChart
            points={analytics?.band_trend || []}
            targetBand={analytics?.target_band ?? 7.5}
          />
        </div>

        <div className="lg:col-span-5 space-y-4">
          {/* 4-Module Breakdown Bars */}
          <div className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
            <h2 className="text-sm font-bold text-slate-900">4-Module Breakdown</h2>
            <div className="space-y-2.5">
              {(["listening", "reading", "writing", "speaking"] as const).map((mod) => {
                const st = analytics?.modules[mod];
                const avg = st?.average_band ?? null;
                const pct = avg !== null ? Math.round((avg / 9) * 100) : 0;
                return (
                  <div key={mod} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold capitalize text-slate-800">{mod}</span>
                      <span className="text-slate-600 tabular-nums">
                        {avg !== null
                          ? `Avg ${avg.toFixed(1)} • Best ${st?.best_band != null ? st.best_band.toFixed(1) : "—"}`
                          : "Not tested"}{" "}
                        ({st?.attempts ?? 0})
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-indigo-600 transition-all"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Weak-Area Spotlight */}
          {analytics?.weakest_area && (
            <div className="rounded-2xl bg-amber-50/70 border border-amber-200 p-5 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-amber-800 flex items-center gap-1.5">
                  <Target className="h-4 w-4 text-amber-600" /> Weak-Area Spotlight
                </span>
                {analytics.weakest_area.current_band !== null && (
                  <span className="text-xs font-bold px-2 py-0.5 rounded-full bg-amber-200 text-amber-950 tabular-nums">
                    Band {analytics.weakest_area.current_band.toFixed(1)}
                  </span>
                )}
              </div>
              <div className="text-sm font-bold text-slate-900">{analytics.weakest_area.criterion}</div>
              <p className="text-xs text-slate-700 leading-relaxed">{analytics.weakest_area.recommendation}</p>
              <div className="flex flex-wrap items-center gap-4 pt-0.5">
                <Link
                  href={analytics.weakest_area.href}
                  className="inline-flex items-center gap-1.5 text-xs font-bold text-indigo-700 hover:text-indigo-900"
                >
                  Practice Weakest Area Now <ArrowRight className="h-3.5 w-3.5" />
                </Link>
                <Link
                  href="/mistakes"
                  className="inline-flex items-center gap-1.5 text-xs font-bold text-rose-700 hover:text-rose-900"
                >
                  Open Smart Mistake Bank <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* 1-3-7 Active Recall Vocabulary Course Promo Strip */}
      <section className="rounded-2xl vocab-3d-hero-glass text-white p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-sky-300">
            <Sparkles className="h-3.5 w-3.5 text-amber-300" /> 3D Active Recall Course
          </div>
          <h2 className="text-lg font-extrabold tracking-tight">
            7–30 Day 1–3–7 Vocabulary &amp; Paragraph Mastery Studio
          </h2>
          <p className="text-xs text-indigo-100">
            3D flip flashcards, strictly optionless 24h IELTS Cloze paragraphs, and Day 3 &amp; Day 7 AI Examiner paragraph audits with Bangla coaching.
          </p>
        </div>
        <Link
          href="/vocab-course"
          className="inline-flex items-center gap-2 rounded-xl bg-white text-slate-900 px-5 py-2.5 text-xs font-extrabold hover:bg-indigo-50 transition shadow-md shrink-0 self-start md:self-auto"
        >
          Launch 1–3–7 Vocab Course <ArrowRight className="h-4 w-4 text-indigo-600" />
        </Link>
      </section>

      {/* 4 Module Launch Cards */}
      <section className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {modules.map((m) => {
          const Icon = m.icon;
          const band = data?.module_bands[m.key] ?? null;
          const count = data?.counts[m.key] ?? 0;
          return (
            <Link
              key={m.key}
              href={m.href}
              className="group rounded-2xl bg-white border border-slate-200 p-5 hover:border-indigo-300 hover:shadow-md transition-all flex flex-col justify-between gap-4 cursor-pointer"
            >
              <div className="flex items-start justify-between">
                <div className={`h-10 w-10 rounded-xl flex items-center justify-center ${m.accent}`}>
                  <Icon className="h-5 w-5" />
                </div>
                <span className={`px-2.5 py-1 rounded-full text-xs font-bold tabular-nums ${bandBadgeColor(band)}`}>
                  {band !== null ? `Band ${band.toFixed(1)}` : "Not Tested"}
                </span>
              </div>
              <div>
                <h2 className="font-semibold text-slate-900 group-hover:text-indigo-700 transition-colors">
                  {m.title}
                </h2>
                <p className="text-xs text-slate-500 mt-1 leading-relaxed">{m.subtitle}</p>
              </div>
              <div className="flex items-center justify-between text-xs pt-2 border-t border-slate-100">
                <span className="text-slate-500 tabular-nums">{count} completed</span>
                <span className="font-semibold text-indigo-600 flex items-center gap-1 group-hover:translate-x-0.5 transition-transform">
                  Start <ArrowRight className="h-3.5 w-3.5" />
                </span>
              </div>
            </Link>
          );
        })}
      </section>

      {/* Recent Activity Table */}
      <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-3 shadow-xs">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-bold text-slate-900">Recent Practice Activity</h2>
          <Link href="/planner" className="text-xs font-semibold text-indigo-600 hover:underline">
            View Adaptive Roadmap →
          </Link>
        </div>
        {!analytics?.recent_activity.length ? (
          <p className="text-sm text-slate-500 py-4">
            No completed sessions yet. Launch any module above to log your first real IELTS score.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-2">Date</th>
                  <th className="px-3 py-2">Module</th>
                  <th className="px-3 py-2">Session</th>
                  <th className="px-3 py-2">Detail</th>
                  <th className="px-3 py-2">Band</th>
                  <th className="px-3 py-2 text-right">Review</th>
                </tr>
              </thead>
              <tbody>
                {analytics.recent_activity.map((act, idx) => (
                  <tr key={`${act.timestamp}-${idx}`} className="border-t border-slate-100">
                    <td className="px-3 py-2.5 text-xs text-slate-500 tabular-nums">{act.date}</td>
                    <td className="px-3 py-2.5">
                      <span className="text-[11px] font-bold uppercase px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                        {act.module}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 font-medium text-slate-900 max-w-xs truncate">{act.label}</td>
                    <td className="px-3 py-2.5 text-xs text-slate-600">{act.detail}</td>
                    <td className="px-3 py-2.5 font-bold text-indigo-700 tabular-nums">{act.band.toFixed(1)}</td>
                    <td className="px-3 py-2.5 text-right">
                      <Link href={act.href} className="text-xs font-semibold text-indigo-600 hover:underline">
                        {act.report_id ? "Open Report →" : "Practice →"}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
