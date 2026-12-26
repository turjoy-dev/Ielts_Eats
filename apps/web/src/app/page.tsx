"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowRight, RefreshCw } from "lucide-react";
import { Tiffin } from "@/components/Tiffin";
import { api, type AnalyticsOverview, type DashboardResponse, type PhasedOverviewResponse } from "@/lib/api";
import { SKILLS, SKILL_BY_KEY, type Skill, type SkillKey } from "@/lib/skills";

// The chart library is the largest part of this page, so it loads after the rest. The blank box is its size.
const BandTrendChart = dynamic(() => import("@/components/BandTrendChart").then((m) => m.BandTrendChart), {
  ssr: false,
  loading: () => <div className="h-64" />,
});

interface NextStep {
  skill: Skill;
  heading: string;
  reason: string;
}

/** What to do now: the first skill never tried, otherwise the lowest one. */
function pickNextStep(
  bands: Record<SkillKey, number | null>,
  attempts: Record<SkillKey, number>,
  target: number,
): NextStep {
  const untried = SKILLS.filter((s) => attempts[s.key] === 0);
  if (untried.length === SKILLS.length) {
    return {
      skill: untried[0],
      heading: "Start with one listening test",
      reason: `One test in each skill gives you a starting band, and shows how far you are from ${target.toFixed(1)}.`,
    };
  }
  if (untried.length > 0) {
    const names = untried.map((s) => s.name.toLowerCase());
    const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
    return {
      skill: untried[0],
      heading: `Try ${untried[0].name.toLowerCase()} next`,
      reason: `You still need a first score in ${list}. After that we can work out your overall band.`,
    };
  }
  const lowest = SKILLS.reduce((low, s) => ((bands[s.key] ?? 0) < (bands[low.key] ?? 0) ? s : low));
  const band = bands[lowest.key] ?? 0;
  return band >= target
    ? {
        skill: lowest,
        heading: `Keep ${lowest.name.toLowerCase()} warm`,
        reason: `Every skill is at your target of ${target.toFixed(1)} or above. ${lowest.name} is the closest to slipping, at ${band.toFixed(1)}.`,
      }
    : {
        skill: lowest,
        heading: `Work on ${lowest.name.toLowerCase()} next`,
        reason: `It is your lowest skill at ${band.toFixed(1)}. Your target is ${target.toFixed(1)}.`,
      };
}

function plural(n: number, word: string) {
  return `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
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
      <div className="animate-pulse space-y-8" aria-busy="true" aria-label="Loading your dashboard">
        <div className="grid gap-10 xl:grid-cols-[5fr_6fr]">
          <div className="space-y-4 self-center">
            <div className="h-10 w-4/5 rounded-lg bg-slate-200" />
            <div className="h-5 w-3/5 rounded bg-slate-200" />
            <div className="h-12 w-52 rounded-xl bg-slate-200" />
          </div>
          <div className="h-[432px] rounded-2xl bg-slate-200" />
        </div>
        <div className="h-32 rounded-2xl bg-slate-200" />
      </div>
    );
  }

  const target = analytics?.target_band ?? 7.5;
  const bands = Object.fromEntries(
    SKILLS.map((s) => [s.key, data?.module_bands[s.key] ?? analytics?.modules[s.key]?.average_band ?? null]),
  ) as Record<SkillKey, number | null>;
  const attempts = Object.fromEntries(
    SKILLS.map((s) => [s.key, analytics?.modules[s.key]?.attempts ?? data?.counts[s.key] ?? 0]),
  ) as Record<SkillKey, number>;
  const next = pickNextStep(bands, attempts, target);
  const goal = analytics?.streak.daily_goal_sessions ?? 2;
  const doneToday = analytics?.streak.today_completed_sessions ?? 0;
  const overall = analytics?.overall_band ?? null;
  const weakest = analytics?.weakest_area;

  return (
    <div className="space-y-8">
      {loadError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {loadError}
          </span>
          <button
            type="button"
            onClick={loadDashboard}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 text-sm font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer"
          >
            <RefreshCw className="h-4 w-4" /> Try again
          </button>
        </div>
      )}

      <section className="grid items-center gap-x-12 gap-y-8 xl:grid-cols-[5fr_6fr]">
        <div>
          <h1 className="text-4xl font-semibold leading-[1.08] text-slate-900 sm:text-5xl">{next.heading}</h1>
          <p className="mt-4 max-w-md text-lg leading-relaxed text-slate-700">{next.reason}</p>
          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Link
              href={next.skill.href}
              className="group inline-flex min-h-12 items-center gap-2 rounded-xl bg-indigo-600 px-5 text-base font-semibold text-white transition-colors hover:bg-indigo-700"
            >
              {next.skill.action}
              <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-0.5" />
            </Link>
            <Link
              href="/planner"
              className="inline-flex min-h-12 items-center rounded-xl border border-slate-300 bg-white px-5 text-base font-medium text-slate-900 transition-colors hover:border-slate-400"
            >
              See today&apos;s plan
            </Link>
          </div>
          {overall !== null && (
            <p className="mt-8 text-base text-slate-700">
              Your overall band is <strong className="font-semibold text-slate-900">{overall.toFixed(1)}</strong>, from{" "}
              {plural(analytics?.total_attempts ?? 0, "test")}.
            </p>
          )}
        </div>
        <Tiffin bands={bands} attempts={attempts} targetBand={target} />
      </section>

      <section
        aria-label="Your progress"
        className="grid divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white sm:grid-cols-3 sm:divide-x sm:divide-y-0"
      >
        <div className="p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm text-slate-600">Tests today</h2>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              Goal
              <select
                aria-label="Daily goal, tests per day"
                disabled={savingGoal}
                value={goalInput}
                onChange={(e) => handleGoalChange(Number(e.target.value))}
                className="min-h-8 rounded-lg border border-slate-300 bg-white px-2 text-sm font-medium text-slate-900 cursor-pointer disabled:opacity-60"
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n} a day
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="mt-2 text-3xl font-semibold text-slate-900 tabular-nums">
            {doneToday} <span className="text-lg font-normal text-slate-600">of {goal}</span>
          </p>
          <div className="mt-3 flex gap-1.5" aria-hidden="true">
            {Array.from({ length: goal }, (_, i) => (
              <span key={i} className="h-2 flex-1 overflow-hidden rounded-full bg-slate-200">
                <span
                  className="block h-full origin-left rounded-full bg-emerald-500 transition-transform duration-500"
                  style={{ transform: `scaleX(${i < doneToday ? 1 : 0})` }}
                />
              </span>
            ))}
          </div>
        </div>
        <div className="p-5">
          <h2 className="text-sm text-slate-600">Study streak</h2>
          <p className="mt-2 text-3xl font-semibold text-slate-900 tabular-nums">
            {analytics?.streak.current_streak_days ?? 0}{" "}
            <span className="text-lg font-normal text-slate-600">
              {analytics?.streak.current_streak_days === 1 ? "day" : "days"}
            </span>
          </p>
          <p className="mt-2 text-sm text-slate-600">
            {analytics?.streak.active_days_total
              ? `${plural(analytics.streak.active_days_total, "study day")} so far`
              : "Finish a test today to begin one"}
          </p>
        </div>
        <Link href="/vocabulary" className="group p-5 transition-colors hover:bg-slate-50 sm:rounded-r-2xl">
          <h2 className="text-sm text-slate-600">Words learned</h2>
          <p className="mt-2 text-3xl font-semibold text-slate-900 tabular-nums">
            {(analytics?.vocab.mastered_count ?? 0).toLocaleString()}{" "}
            <span className="text-lg font-normal text-slate-600">
              of {(analytics?.vocab.total_items ?? 0).toLocaleString()}
            </span>
          </p>
          <p className="mt-2 text-sm text-slate-600 group-hover:text-slate-900">
            {analytics?.vocab.due_reviews
              ? `${plural(analytics.vocab.due_reviews, "word")} to review today`
              : "Nothing to review today"}
          </p>
        </Link>
      </section>

      <section className="grid gap-5 lg:grid-cols-[2fr_1fr]">
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
            <h2 className="text-lg font-semibold text-slate-900">Band scores over time</h2>
            {(analytics?.band_trend.length ?? 0) > 1 && (
              <p className="flex items-center gap-2 text-sm text-slate-600">
                <span aria-hidden="true" className="w-5 border-t-2 border-dashed border-slate-400" />
                Target {target.toFixed(1)}
              </p>
            )}
          </div>
          <BandTrendChart points={analytics?.band_trend ?? []} targetBand={target} />
        </div>

        <div className="flex flex-col gap-5">
          {weakest && (analytics?.total_attempts ?? 0) > 0 && (
            <div className="flex flex-1 flex-col rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
              <h2 className="text-lg font-semibold text-slate-900">Where to gain marks</h2>
              <p className="mt-3 text-base font-medium text-slate-900">
                {weakest.criterion}
                {weakest.current_band !== null && `, band ${weakest.current_band.toFixed(1)}`}
              </p>
              <p className="mt-1 text-sm leading-relaxed text-slate-700">{weakest.recommendation}</p>
              <div className="mt-auto flex flex-wrap gap-x-5 pt-4 text-sm font-semibold">
                <Link href={weakest.href} className="inline-flex min-h-10 items-center text-indigo-700 hover:underline">
                  Practise this
                </Link>
                <Link href="/mistakes" className="inline-flex min-h-10 items-center text-indigo-700 hover:underline">
                  Review mistakes
                </Link>
              </div>
            </div>
          )}
          {phased && (
            <Link
              href="/planner"
              className={`group rounded-2xl border p-5 transition-colors sm:p-6 ${
                phased.checkpoint_gate.status === "due_now"
                  ? "border-emerald-300 bg-emerald-50 hover:border-emerald-400"
                  : "border-slate-200 bg-white hover:border-slate-400"
              }`}
            >
              <h2 className="text-lg font-semibold text-slate-900">
                {phased.checkpoint_gate.status === "due_now"
                  ? "Checkpoint test is due"
                  : phased.active_phase
                    ? `Phase ${phased.active_phase.phase_code}, ${phased.active_phase.completion_pct}% done`
                    : phased.diagnostic_status === "completed"
                      ? "Your coaching plan is ready"
                      : "Coaching plan"}
              </h2>
              <p className="mt-1 text-sm leading-relaxed text-slate-700">
                {phased.active_phase &&
                  `Focus on ${phased.active_phase.focus_modules
                    .map((m) => SKILL_BY_KEY[m as SkillKey]?.name.toLowerCase() ?? m)
                    .join(" and ")}. `}
                {phased.checkpoint_gate.reason}
              </p>
            </Link>
          )}
        </div>
      </section>

      <section className="flex flex-col justify-between gap-5 rounded-2xl bg-indigo-900 p-6 text-white md:flex-row md:items-center sm:p-8">
        <div>
          <h2 className="text-2xl font-semibold">Learn words that stay learned</h2>
          <p className="mt-2 max-w-2xl text-base leading-relaxed text-indigo-100">
            Meet new words on day 1, use them in a paragraph on day 3, and prove them again on day 7. Meanings and
            coaching come in Bangla too.
          </p>
        </div>
        <Link
          href="/vocab-course"
          className="inline-flex min-h-12 shrink-0 items-center self-start rounded-xl bg-white px-5 text-base font-semibold text-indigo-900 transition-colors hover:bg-indigo-100 md:self-auto"
        >
          Open the 1-3-7 course
        </Link>
      </section>

      <section>
        <h2 className="text-lg font-semibold text-slate-900">Recent practice</h2>
        {!analytics?.recent_activity.length ? (
          <p className="mt-2 text-base text-slate-600">
            Finished tests appear here with their band and a link to the full report.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white">
            {analytics.recent_activity.map((act, idx) => (
              <li key={`${act.timestamp}-${idx}`}>
                <Link
                  href={act.href}
                  className="flex items-center gap-4 px-4 py-3 transition-colors hover:bg-slate-50 sm:px-6"
                >
                  <span
                    aria-hidden="true"
                    className="h-8 w-1.5 shrink-0 rounded-full"
                    style={{ backgroundColor: SKILL_BY_KEY[act.module].color }}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-base font-medium text-slate-900">{act.label}</span>
                    <span className="block truncate text-sm text-slate-600">
                      {SKILL_BY_KEY[act.module].name}, {act.date}
                      {act.detail && <span className="hidden sm:inline">. {act.detail}</span>}
                    </span>
                  </span>
                  <span className="hidden text-sm font-medium text-indigo-700 sm:block">
                    {act.report_id ? "Open report" : "Practise again"}
                  </span>
                  {act.band === null ? (
                    <span className="text-right text-sm text-slate-600">Practice</span>
                  ) : (
                    <span className="w-10 text-right text-xl font-semibold text-slate-900 tabular-nums">
                      {act.band.toFixed(1)}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
