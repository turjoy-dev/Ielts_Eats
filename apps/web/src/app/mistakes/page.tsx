"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  BookMarked,
  BookOpen,
  CheckCircle2,
  Eye,
  EyeOff,
  Flame,
  Headphones,
  Loader2,
  Mic,
  PenTool,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import {
  api,
  type MistakeItem,
  type MistakeModule,
  type MistakeRetryResponse,
  type MistakesListResponse,
} from "@/lib/api";
import { localDay } from "@/lib/localDay";

const PAGE_SIZE = 40;

const MODULE_TABS: Array<{ id: "all" | MistakeModule; label: string }> = [
  { id: "all", label: "All Modules" },
  { id: "reading", label: "Reading" },
  { id: "listening", label: "Listening" },
  { id: "writing", label: "Writing" },
  { id: "speaking", label: "Speaking" },
  { id: "vocabulary", label: "Vocabulary" },
];

function moduleBadge(mod: MistakeModule): string {
  switch (mod) {
    case "reading":
      return "bg-amber-100 text-amber-900";
    case "listening":
      return "bg-sky-100 text-sky-900";
    case "writing":
      return "bg-emerald-100 text-emerald-900";
    case "speaking":
      return "bg-indigo-100 text-indigo-900";
    case "vocabulary":
      return "bg-violet-100 text-violet-900";
  }
}

export default function SmartMistakeBankPage() {
  const [data, setData] = useState<MistakesListResponse | null>(null);
  const [moduleFilter, setModuleFilter] = useState<"all" | MistakeModule>("all");
  const [statusFilter, setStatusFilter] = useState<"open" | "resolved">("open");
  const [errorTypeFilter, setErrorTypeFilter] = useState<string | null>(null);
  // How many cards are on screen; a change of filter starts from the first page again.
  const filterKey = `${moduleFilter}|${errorTypeFilter}|${statusFilter}`;
  const [shown, setShown] = useState({ key: "", size: PAGE_SIZE });
  const limit = shown.key === filterKey ? shown.size : PAGE_SIZE;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Per-card inline Retry Now state (hides answer key until checked)
  const [retryModeKeys, setRetryModeKeys] = useState<Record<string, boolean>>({});
  const [retryInputs, setRetryInputs] = useState<Record<string, string>>({});
  const [retryResults, setRetryResults] = useState<Record<string, MistakeRetryResponse>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const busyRef = useRef(false);

  const loadMistakes = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setError(null);
    try {
      const res = await api.getMistakes(
        {
          module: moduleFilter,
          error_type: errorTypeFilter,
          status: statusFilter,
          limit,
        },
        controller.signal
      );
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setData(res);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : "Could not load mistake bank");
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) setLoading(false);
    }
  }, [moduleFilter, errorTypeFilter, statusFilter, limit]);

  useEffect(() => {
    mountedRef.current = true;
    void loadMistakes();
    return () => {
      mountedRef.current = false;
      if (abortRef.current) abortRef.current.abort();
    };
  }, [loadMistakes]);

  const enterRetryMode = (item: MistakeItem) => {
    setRetryModeKeys((prev) => ({ ...prev, [item.mistake_key]: true }));
    setRetryInputs((prev) => ({ ...prev, [item.mistake_key]: "" }));
    setRetryResults((prev) => {
      const next = { ...prev };
      delete next[item.mistake_key];
      return next;
    });
  };

  const exitRetryMode = (key: string) => {
    setRetryModeKeys((prev) => ({ ...prev, [key]: false }));
  };

  const handleSubmitRetry = async (item: MistakeItem) => {
    const answer = (retryInputs[item.mistake_key] || "").trim();
    if (!answer || busyRef.current) return;
    busyRef.current = true;
    setBusyKey(item.mistake_key);
    setError(null);
    try {
      const res = await api.retryMistake(item.mistake_key, answer);
      if (!mountedRef.current) return;
      setRetryResults((prev) => ({ ...prev, [item.mistake_key]: res }));
      await loadMistakes();
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not grade retry answer");
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) setBusyKey(null);
    }
  };

  const handleToggleResolve = async (item: MistakeItem) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusyKey(item.mistake_key);
    setError(null);
    try {
      await api.resolveMistake(item.mistake_key, !item.resolved);
      await loadMistakes();
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not update resolution state");
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) setBusyKey(null);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse" role="status" aria-label="Loading Smart Mistake Bank">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="h-7 w-80 max-w-full rounded-lg bg-slate-200" />
            <div className="h-4 w-96 max-w-full rounded bg-slate-200/80" />
          </div>
          <div className="flex gap-2">
            <div className="h-9 w-20 rounded-xl bg-slate-200" />
            <div className="h-9 w-24 rounded-xl bg-slate-200" />
          </div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-5 grid grid-cols-2 sm:grid-cols-5 gap-3">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-24 rounded-xl bg-slate-100" />
          ))}
        </div>
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-40 rounded-2xl bg-white border border-slate-200" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-slate-900">Mistakes</h1>
          <p className="mt-1 max-w-2xl text-base text-slate-600">
            Every answer you got wrong, with the correct one and why. Retry each until it sticks.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start">
          <div className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2 text-xs font-bold text-rose-800 tabular-nums">
            {data?.total_open ?? 0} Open
          </div>
          <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2 text-xs font-bold text-emerald-800 tabular-nums">
            {data?.total_resolved ?? 0} Resolved
          </div>
          <button
            type="button"
            onClick={() => void loadMistakes()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Top Weak-Pattern Summary Bar */}
      {data && (
        <section className="rounded-2xl bg-white border border-slate-200 p-5 space-y-4 shadow-xs">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {(["reading", "listening", "writing", "speaking", "vocabulary"] as const).map((mod) => {
              const openCnt = data.counts_by_module[mod] ?? 0;
              const resCnt = data.resolved_counts_by_module[mod] ?? 0;
              const isSelected = moduleFilter === mod;
              return (
                <button
                  key={mod}
                  type="button"
                  onClick={() => {
                    setModuleFilter(isSelected ? "all" : mod);
                    setErrorTypeFilter(null);
                  }}
                  className={`rounded-xl border p-3.5 text-left transition cursor-pointer ${
                    isSelected
                      ? "border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600"
                      : "border-slate-200 bg-slate-50/50 hover:border-slate-300"
                  }`}
                >
                  <div className="text-xs font-bold capitalize text-slate-500">{mod}</div>
                  <div className="text-2xl font-extrabold text-slate-900 tabular-nums mt-0.5">{openCnt}</div>
                  <div className="text-xs text-slate-500 tabular-nums">
                    open, <span className="text-emerald-700 font-semibold">{resCnt} resolved</span>
                  </div>
                </button>
              );
            })}
          </div>

          {data.top_weak_patterns.length > 0 && (
            <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-slate-700 flex items-center gap-1 mr-1">
                <Flame className="h-3.5 w-3.5 text-rose-500" /> Top Weak Patterns:
              </span>
              {data.top_weak_patterns.map((p) => {
                const active = moduleFilter === p.module && errorTypeFilter === p.error_type;
                return (
                  <button
                    key={`${p.module}-${p.error_type}`}
                    type="button"
                    onClick={() => {
                      if (active) {
                        setErrorTypeFilter(null);
                      } else {
                        setModuleFilter(p.module);
                        setErrorTypeFilter(p.error_type);
                        setStatusFilter("open");
                      }
                    }}
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold border transition cursor-pointer tabular-nums ${
                      active
                        ? "bg-rose-600 text-white border-rose-600"
                        : "bg-rose-50 text-rose-800 border-rose-200 hover:bg-rose-100"
                    }`}
                  >
                    <span>{p.label}:</span>
                    <span>{p.count}</span>
                  </button>
                );
              })}
              {errorTypeFilter && (
                <button
                  type="button"
                  onClick={() => setErrorTypeFilter(null)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200 cursor-pointer"
                >
                  <X className="h-3 w-3" /> Clear Pattern Filter
                </button>
              )}
            </div>
          )}
        </section>
      )}

      {/* Interactive Module Tabs + Open/Resolved Toggle */}
      <section className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {MODULE_TABS.map((t) => {
            const active = moduleFilter === t.id;
            const badgeCnt =
              t.id === "all"
                ? statusFilter === "open"
                  ? data?.total_open ?? 0
                  : data?.total_resolved ?? 0
                : statusFilter === "open"
                ? data?.counts_by_module[t.id] ?? 0
                : data?.resolved_counts_by_module[t.id] ?? 0;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setModuleFilter(t.id);
                  setErrorTypeFilter(null);
                }}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold transition cursor-pointer tabular-nums ${
                  active
                    ? "bg-indigo-600 text-white shadow-xs"
                    : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
                }`}
              >
                {t.label} ({badgeCnt})
              </button>
            );
          })}
        </div>

        <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold self-start">
          <button
            type="button"
            onClick={() => setStatusFilter("open")}
            className={`px-3.5 py-1.5 rounded-lg transition cursor-pointer ${
              statusFilter === "open" ? "bg-white text-rose-700 shadow-xs" : "text-slate-600"
            }`}
          >
            Open ({data?.total_open ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setStatusFilter("resolved")}
            className={`px-3.5 py-1.5 rounded-lg transition cursor-pointer ${
              statusFilter === "resolved" ? "bg-white text-emerald-700 shadow-xs" : "text-slate-600"
            }`}
          >
            Resolved ({data?.total_resolved ?? 0})
          </button>
        </div>
      </section>

      {/* Main Mistake List OR Clean Zero-Fake-Data Empty State */}
      {data && data.total_mistakes === 0 ? (
        <section className="rounded-2xl bg-white border border-dashed border-slate-300 p-10 text-center space-y-4">
          <div className="h-12 w-12 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center mx-auto">
            <Sparkles className="h-6 w-6" />
          </div>
          <div className="space-y-1 max-w-lg mx-auto">
            <h2 className="text-lg font-bold text-slate-900">No mistakes yet</h2>
            <p className="text-xs text-slate-600 leading-relaxed">
              Take a test or a vocabulary paragraph. Anything you miss lands here, ready to retry.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
            <Link
              href="/reading"
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-50 border border-amber-200 px-3.5 py-2 text-xs font-bold text-amber-900 hover:bg-amber-100"
            >
              <BookOpen className="h-3.5 w-3.5" /> Reading
            </Link>
            <Link
              href="/listening"
              className="inline-flex items-center gap-1.5 rounded-xl bg-sky-50 border border-sky-200 px-3.5 py-2 text-xs font-bold text-sky-900 hover:bg-sky-100"
            >
              <Headphones className="h-3.5 w-3.5" /> Listening
            </Link>
            <Link
              href="/writing"
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-100"
            >
              <PenTool className="h-3.5 w-3.5" /> Writing
            </Link>
            <Link
              href="/speaking"
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-50 border border-indigo-200 px-3.5 py-2 text-xs font-bold text-indigo-900 hover:bg-indigo-100"
            >
              <Mic className="h-3.5 w-3.5" /> Speaking
            </Link>
            <Link
              href="/vocab-course"
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-50 border border-violet-200 px-3.5 py-2 text-xs font-bold text-violet-900 hover:bg-violet-100"
            >
              <BookMarked className="h-3.5 w-3.5" /> 1–3–7 Vocab Cloze
            </Link>
          </div>
        </section>
      ) : data && data.items.length === 0 ? (
        <section className="rounded-2xl bg-emerald-50/60 border border-emerald-200 p-8 text-center space-y-2">
          <CheckCircle2 className="h-7 w-7 text-emerald-600 mx-auto" />
          <h2 className="text-base font-bold text-emerald-950">
            {statusFilter === "open" ? "Nothing left to fix here" : "Nothing resolved here yet"}
          </h2>
          <p className="text-xs text-emerald-800">
            {statusFilter === "open"
              ? "Switch tabs or view your Resolved tab to inspect mastered errors."
              : "Switch to Open mistakes and pass an inline retry (or mark annotations reviewed) to build your mastery log."}
          </p>
        </section>
      ) : (
        <section className="space-y-3">
          {(data?.items || []).map((item) => {
            const inRetry = Boolean(retryModeKeys[item.mistake_key]);
            const retryRes = retryResults[item.mistake_key];
            const isBusy = busyKey === item.mistake_key;
            const hideAnswer = inRetry && !retryRes;

            const tfngQuickOptions =
              item.question_type === "TFNG"
                ? ["TRUE", "FALSE", "NOT GIVEN"]
                : item.question_type === "YNNG"
                ? ["YES", "NO", "NOT GIVEN"]
                : item.options;

            return (
              <article
                key={item.mistake_key}
                className={`rounded-2xl border p-5 space-y-3.5 shadow-xs transition ${
                  retryRes?.is_correct || item.resolved
                    ? "border-emerald-200 bg-emerald-50/30"
                    : "border-slate-200 bg-white"
                }`}
              >
                {/* Card Header */}
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`px-2 py-0.5 rounded-md text-xs font-extrabold capitalize ${moduleBadge(item.module)}`}>
                        {item.module}
                      </span>
                      <span className="px-2 py-0.5 rounded-md bg-slate-200 text-slate-800 text-xs font-bold capitalize">
                        {item.error_label}
                      </span>
                      {item.question_number !== null && (
                        <span className="text-xs font-bold text-slate-600 tabular-nums">Q{item.question_number}</span>
                      )}
                      {item.retry_attempts > 0 && (
                        <span className="text-xs text-slate-500 tabular-nums">
                          {item.retry_attempts} retry {item.retry_attempts === 1 ? "attempt" : "attempts"}
                        </span>
                      )}
                    </div>
                    <div className="text-sm font-bold text-slate-900">
                      {item.title}{" "}
                      <span className="text-xs font-medium text-slate-500">{item.context_label}</span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    {item.retryable && !item.resolved && (
                      <button
                        type="button"
                        onClick={() => (inRetry ? exitRetryMode(item.mistake_key) : enterRetryMode(item))}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                          inRetry
                            ? "bg-slate-200 text-slate-800 hover:bg-slate-300"
                            : "bg-indigo-600 text-white hover:bg-indigo-700"
                        }`}
                      >
                        {inRetry ? (
                          <>
                            <Eye className="h-3.5 w-3.5" /> Show Answer
                          </>
                        ) : (
                          <>
                            <EyeOff className="h-3.5 w-3.5" /> Retry Now
                          </>
                        )}
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleToggleResolve(item)}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold border transition disabled:opacity-50 cursor-pointer ${
                        item.resolved
                          ? "bg-white border-slate-300 text-slate-700 hover:bg-slate-50"
                          : "bg-emerald-50 border-emerald-200 text-emerald-800 hover:bg-emerald-100"
                      }`}
                    >
                      {isBusy ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : item.resolved ? (
                        <RotateCcw className="h-3.5 w-3.5" />
                      ) : (
                        <CheckCircle2 className="h-3.5 w-3.5" />
                      )}
                      {item.resolved ? "Reopen" : "Mark Resolved"}
                    </button>
                  </div>
                </div>

                {/* Question / Prompt / Excerpt Body */}
                <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-3.5 space-y-2 text-xs">
                  <div className="font-semibold text-slate-900 leading-relaxed">{item.prompt}</div>

                  {item.module === "vocabulary" && (
                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                      {item.en_meaning && <span>Meaning: <strong>{item.en_meaning}</strong></span>}
                      {item.bn_meaning && (
                        <span className="px-2 py-0.5 rounded bg-violet-100 text-violet-900 font-semibold">
                          <span lang="bn">বাংলা</span>: <span lang="bn">{item.bn_meaning}</span>
                        </span>
                      )}
                    </div>
                  )}

                  {/* Writing & Speaking Annotation View */}
                  {!item.retryable && (
                    <div className="space-y-2 pt-1">
                      {item.original_excerpt && (
                        <div className="rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-rose-900">
                          <span className="text-xs font-bold text-rose-600 block">What you wrote</span>
                          <span className="line-through decoration-rose-400">{item.original_excerpt}</span>
                        </div>
                      )}
                      {item.suggested_fix && (
                        <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-emerald-950">
                          <span className="text-xs font-bold text-emerald-700 block">Fix</span>
                          <span className="font-semibold">{item.suggested_fix}</span>
                        </div>
                      )}
                      {item.band9_alternative && item.band9_alternative !== item.suggested_fix && (
                        <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-3 py-2 text-indigo-950">
                          <span className="text-xs font-bold text-indigo-700 block">Band 9 version</span>
                          <span className="font-semibold">{item.band9_alternative}</span>
                        </div>
                      )}
                      {item.explanation && (
                        <p className="text-slate-600 leading-relaxed">
                          <strong>Examiner Note:</strong> {item.explanation}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                {/* Inline Blind Retry Box (Reading / Listening / Vocabulary) */}
                {item.retryable && inRetry && (
                  <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 space-y-3">
                    <div className="text-xs font-bold text-indigo-950 flex items-center gap-1.5">
                      <EyeOff className="h-3.5 w-3.5 text-indigo-600" />
                      Inline Retry Mode (Answer Key Hidden — Graded with Official IELTS Normalization)
                    </div>

                    {tfngQuickOptions.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {tfngQuickOptions.map((opt) => (
                          <button
                            key={opt}
                            type="button"
                            onClick={() => setRetryInputs((prev) => ({ ...prev, [item.mistake_key]: opt }))}
                            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                              retryInputs[item.mistake_key] === opt
                                ? "bg-indigo-600 text-white border-indigo-600"
                                : "bg-white text-slate-800 border-indigo-200 hover:bg-indigo-50"
                            }`}
                          >
                            {opt}
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="flex flex-col sm:flex-row gap-2">
                      <input
                        type="text"
                        value={retryInputs[item.mistake_key] || ""}
                        onChange={(e) =>
                          setRetryInputs((prev) => ({ ...prev, [item.mistake_key]: e.target.value }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleSubmitRetry(item);
                          }
                        }}
                        placeholder={
                          item.module === "vocabulary"
                            ? "Type the exact Band 8–9 word or phrase..."
                            : "Type your corrected IELTS answer..."
                        }
                        className="flex-1 rounded-lg border border-indigo-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                      <button
                        type="button"
                        disabled={isBusy || !(retryInputs[item.mistake_key] || "").trim()}
                        onClick={() => void handleSubmitRetry(item)}
                        className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer shrink-0"
                      >
                        {isBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
                        Check Retry
                      </button>
                    </div>

                    {retryRes && (
                      <div
                        className={`rounded-lg border p-3 text-xs space-y-1.5 ${
                          retryRes.is_correct
                            ? "border-emerald-300 bg-emerald-50 text-emerald-950"
                            : "border-rose-300 bg-rose-50 text-rose-950"
                        }`}
                      >
                        <div className="font-bold flex items-center gap-1.5">
                          {retryRes.is_correct ? (
                            <>
                              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                              Correct! Moved to resolved.
                            </>
                          ) : (
                            <>
                              <AlertCircle className="h-4 w-4 text-rose-600" />
                              Not quite yet — accepted answer:{" "}
                              <span className="underline">{retryRes.accepted_answers.join(" / ")}</span>
                            </>
                          )}
                        </div>
                        {retryRes.explanation && <p className="leading-relaxed">{retryRes.explanation}</p>}
                        {retryRes.band9_alternative && (
                          <p className="text-indigo-900">
                            <strong>Band 9 Example:</strong> {retryRes.band9_alternative}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* Answer Key & Explanation (hidden while blind retry is active!) */}
                {item.retryable && !hideAnswer && (
                  <div className="space-y-2 text-xs">
                    <div className="flex flex-wrap items-center gap-3">
                      {item.user_answer && (
                        <span className="px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-rose-800">
                          Your Answer: <strong className="line-through">{item.user_answer}</strong>
                        </span>
                      )}
                      {item.accepted_answers.length > 0 && (
                        <span className="px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900">
                          Accepted: <strong>{item.accepted_answers.join(" / ")}</strong>
                        </span>
                      )}
                    </div>
                    {item.explanation && (
                      <p className="text-slate-600 leading-relaxed">
                        <strong>Evidence / Explanation:</strong> {item.explanation}
                      </p>
                    )}
                    {item.collocations.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs font-bold text-slate-500">Collocations:</span>
                        {item.collocations.map((c) => (
                          <span key={c} className="px-2 py-0.5 rounded bg-violet-50 text-violet-800 text-xs font-medium">
                            {c}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Card Footer */}
                <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                  <span>{item.created_at ? `Logged ${localDay(item.created_at)}` : "Saved"}</span>
                  <Link
                    href={item.practice_href}
                    className="inline-flex items-center gap-1 font-bold text-indigo-600 hover:text-indigo-800"
                  >
                    Open Source Module <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
              </article>
            );
          })}
          {data && data.total_filtered > data.items.length && limit < 1000 && (
            <button
              type="button"
              onClick={() => setShown({ key: filterKey, size: Math.min(1000, limit + PAGE_SIZE) })}
              className="mx-auto block min-h-11 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Show more ({data.total_filtered - data.items.length} left)
            </button>
          )}
        </section>
      )}
    </div>
  );
}
