"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookMarked,
  BookmarkPlus,
  Brain,
  CheckCircle2,
  ClipboardList,
  Flame,
  Loader2,
  PenLine,
  RefreshCw,
  Search,
  Sparkles,
  Volume2,
  XCircle,
} from "lucide-react";
import {
  api,
  type VocabActiveCheckResult,
  type VocabItem,
  type VocabStats,
  type VocabTestGenerated,
  type VocabTestSubmitResult,
} from "@/lib/api";

type TabId = "recall" | "test" | "produce" | "explorer";

function speakWord(text: string) {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-GB";
  u.rate = 0.92;
  window.speechSynthesis.speak(u);
}

function prettyTopic(slug: string): string {
  return slug
    .split("_")
    .map((w) => (w === "ai" ? "AI" : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(" & ");
}

export default function VocabularyPage() {
  const [tab, setTab] = useState<TabId>("recall");
  const [stats, setStats] = useState<VocabStats | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Tab 1: Active Recall Studio
  const [queue, setQueue] = useState<VocabItem[]>([]);
  const [queueLoading, setQueueLoading] = useState(true);
  const [cardIdx, setCardIdx] = useState(0);
  const [recallInput, setRecallInput] = useState("");
  const [flipped, setFlipped] = useState(false);
  const [recallTopic, setRecallTopic] = useState("all");
  const [recallType, setRecallType] = useState("all");
  const [reviewing, setReviewing] = useState(false);
  const queueSeqRef = useRef(0);

  // Tab 2: Vocabulary Testing Center
  const [testTypeFilter, setTestTypeFilter] = useState<"all" | "word" | "phrase">("all");
  const [testTopic, setTestTopic] = useState("all");
  const [testModule, setTestModule] = useState<"all" | "writing" | "speaking" | "both">("all");
  const [testMode, setTestMode] = useState<"cloze" | "band_upgrade" | "bn_to_en" | "mixed">("mixed");
  const [testCount, setTestCount] = useState<10 | 20 | 40>(10);
  const [activeTest, setActiveTest] = useState<VocabTestGenerated | null>(null);
  const [testAnswers, setTestAnswers] = useState<Record<number, string>>({});
  const [testResult, setTestResult] = useState<VocabTestSubmitResult | null>(null);
  const [testLoading, setTestLoading] = useState(false);

  // Tab 3: Active Production Lab
  const [prodItem, setProdItem] = useState<VocabItem | null>(null);
  const prodInitRef = useRef(false);
  const [prodSentence, setProdSentence] = useState("");
  const [prodResult, setProdResult] = useState<VocabActiveCheckResult | null>(null);
  const [prodChecking, setProdChecking] = useState(false);

  // Tab 4: Explorer & Phrases Vault
  const [expItems, setExpItems] = useState<VocabItem[]>([]);
  const [expTotal, setExpTotal] = useState(0);
  const [expPage, setExpPage] = useState(1);
  const [expType, setExpType] = useState<"all" | "word" | "phrase">("all");
  const [expTopic, setExpTopic] = useState("all");
  const [expStatus, setExpStatus] = useState("all");
  const [expQuery, setExpQuery] = useState("");
  const [debouncedExpQuery, setDebouncedExpQuery] = useState("");
  const [expLoading, setExpLoading] = useState(false);
  const [expError, setExpError] = useState<string | null>(null);
  const [showBangla, setShowBangla] = useState(true);
  const explorerSeqRef = useRef(0);
  const mountedRef = useRef(true);

  const loadStats = useCallback(async () => {
    try {
      const s = await api.getVocabStats();
      if (mountedRef.current) setStats(s);
    } catch (err) {
      if (mountedRef.current) {
        setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not load vocabulary stats" });
      }
    }
  }, []);

  const loadDueQueue = useCallback(async () => {
    const seq = ++queueSeqRef.current;
    setQueueLoading(true);
    try {
      const res = await api.getVocabDue({ limit: 25, topic: recallTopic, entry_type: recallType });
      if (!mountedRef.current || seq !== queueSeqRef.current) return;
      setQueue(res.items);
      setCardIdx(0);
      setFlipped(false);
      setRecallInput("");
      if (!prodInitRef.current && res.items.length > 0) {
        prodInitRef.current = true;
        setProdItem(res.items[0]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== queueSeqRef.current) return;
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not load review queue" });
    } finally {
      if (mountedRef.current && seq === queueSeqRef.current) {
        setQueueLoading(false);
      }
    }
  }, [recallTopic, recallType]);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedExpQuery(expQuery), 250);
    return () => clearTimeout(t);
  }, [expQuery]);

  const loadExplorer = useCallback(async () => {
    const seq = ++explorerSeqRef.current;
    setExpLoading(true);
    setExpError(null);
    try {
      const res = await api.getVocabItems({
        entry_type: expType === "all" ? undefined : expType,
        topic: expTopic,
        status: expStatus,
        q: debouncedExpQuery,
        page: expPage,
        page_size: 20,
      });
      if (!mountedRef.current || seq !== explorerSeqRef.current) return;
      setExpItems(res.items);
      setExpTotal(res.total);
    } catch (err) {
      if (!mountedRef.current || seq !== explorerSeqRef.current) return;
      setExpError(err instanceof Error ? err.message : "Could not load vocabulary explorer");
    } finally {
      if (mountedRef.current && seq === explorerSeqRef.current) {
        setExpLoading(false);
      }
    }
  }, [expType, expTopic, expStatus, debouncedExpQuery, expPage]);

  useEffect(() => {
    mountedRef.current = true;
    void loadStats();
    return () => {
      mountedRef.current = false;
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [loadStats]);

  useEffect(() => {
    loadDueQueue();
  }, [loadDueQueue]);

  useEffect(() => {
    if (tab === "explorer") {
      loadExplorer();
    }
  }, [tab, loadExplorer]);

  const currentCard = queue[cardIdx] || null;

  const handleRateCard = async (quality: number) => {
    if (!currentCard) return;
    setReviewing(true);
    try {
      const res = await api.reviewVocab(currentCard.id, quality);
      setNotice({
        kind: "ok",
        text: `Updated "${res.term}" → ${res.status} (next review in ${res.interval_days} day${res.interval_days === 1 ? "" : "s"}, EF ${res.ease_factor})`,
      });
      setFlipped(false);
      setRecallInput("");
      if (cardIdx + 1 < queue.length) {
        setCardIdx((i) => i + 1);
      } else {
        await loadDueQueue();
      }
      await loadStats();
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Review failed" });
    } finally {
      setReviewing(false);
    }
  };

  const handleStartTest = async () => {
    setTestLoading(true);
    setNotice(null);
    setTestResult(null);
    setTestAnswers({});
    try {
      const gen = await api.generateVocabTest({
        entry_type: testTypeFilter === "all" ? null : testTypeFilter,
        topic: testTopic === "all" ? undefined : testTopic,
        module_focus: testModule === "all" ? null : testModule,
        mode: testMode,
        count: testCount,
      });
      setActiveTest(gen);
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not generate test" });
    } finally {
      setTestLoading(false);
    }
  };

  const handleSubmitTest = async () => {
    if (!activeTest) return;
    setTestLoading(true);
    try {
      const answers = activeTest.questions.map((q) => ({
        vocab_id: q.vocab_id,
        selected_answer: testAnswers[q.vocab_id] || "",
      }));
      const res = await api.submitVocabTest({
        mode: activeTest.mode as "cloze" | "band_upgrade" | "bn_to_en" | "mixed",
        topic: activeTest.topic,
        answers,
      });
      setTestResult(res);
      await loadStats();
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Test submission failed" });
    } finally {
      setTestLoading(false);
    }
  };

  const handleEnqueueMissed = async (ids: number[]) => {
    if (!ids.length) return;
    try {
      const res = await api.enqueueVocab(ids);
      setNotice({ kind: "ok", text: `Added ${res.enqueued} missed item(s) straight to your Active Recall queue.` });
      await loadStats();
      await loadDueQueue();
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Could not enqueue items for review" });
    }
  };

  const handleActiveCheck = async () => {
    if (!prodItem || prodSentence.trim().length < 5) return;
    setProdChecking(true);
    setNotice(null);
    try {
      const res = await api.activeCheckVocab(prodItem.id, prodSentence.trim());
      setProdResult(res);
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Active check failed" });
    } finally {
      setProdChecking(false);
    }
  };

  const pickNextProductionItem = () => {
    if (queue.length === 0) return;
    const pool = prodItem && queue.length > 1 ? queue.filter((it) => it.id !== prodItem.id) : queue;
    const next = pool[Math.floor(Math.random() * pool.length)];
    setProdItem(next);
    setProdSentence("");
    setProdResult(null);
  };

  const allTopics = Array.from(new Set((stats?.topics || []).map((t) => t.topic)));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <BookMarked className="h-6 w-6 text-indigo-600" />
            IELTS Band 8–9 Vocabulary & Active Learning Studio
          </h1>
          <p className="text-sm text-slate-600">
            Real SM-2 spaced repetition, 4-mode lexical testing, active sentence production, and authentic Bangla + English meanings.
          </p>
        </div>
      </div>

      {/* Top Real-Time Verified DB Stats Bar (Never Faked) */}
      <section className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-[11px] font-bold uppercase text-slate-500">Verified Words (DB)</div>
          <div className="text-2xl font-bold text-indigo-700 tabular-nums mt-0.5">
            {stats ? stats.words_count.toLocaleString() : "—"}
          </div>
          <div className="text-[11px] text-slate-500">Goal bank: {stats?.target_words.toLocaleString() ?? "5,000"}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-[11px] font-bold uppercase text-slate-500">High-Score Phrases</div>
          <div className="text-2xl font-bold text-emerald-700 tabular-nums mt-0.5">
            {stats ? stats.phrases_count.toLocaleString() : "—"}
          </div>
          <div className="text-[11px] text-slate-500">Goal vault: {stats?.target_phrases ?? 250}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-[11px] font-bold uppercase text-slate-500">Mastered (SM-2)</div>
          <div className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
            {stats?.mastered_count ?? 0}
          </div>
          <div className="text-[11px] text-slate-500">Learning: {stats?.learning_count ?? 0}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs">
          <div className="text-[11px] font-bold uppercase text-slate-500">Due Today</div>
          <div className="text-2xl font-bold text-amber-600 tabular-nums mt-0.5">
            {stats?.due_reviews ?? 0}
          </div>
          <div className="text-[11px] text-slate-500">Tests logged: {stats?.tests_taken ?? 0}</div>
        </div>
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-xs col-span-2 lg:col-span-1">
          <div className="text-[11px] font-bold uppercase text-slate-500 flex items-center gap-1">
            <Flame className="h-3.5 w-3.5 text-orange-500" /> Active Streak
          </div>
          <div className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
            {stats?.active_streak_days ?? 0} {stats?.active_streak_days === 1 ? "day" : "days"}
          </div>
          <div className="text-[11px] text-slate-500">Persisted SQLite state</div>
        </div>
      </section>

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

      {/* 4 Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3">
        {[
          { id: "recall" as const, label: "Active Recall Studio", icon: Brain },
          { id: "test" as const, label: "Vocabulary Testing Center", icon: ClipboardList },
          { id: "produce" as const, label: "Active Production Lab", icon: PenLine },
          { id: "explorer" as const, label: `Explorer & Phrases Vault (${stats?.phrases_count ?? 0})`, icon: Search },
        ].map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold transition-colors cursor-pointer ${
                tab === t.id
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {/* ================= TAB 1: ACTIVE RECALL STUDIO ================= */}
      {tab === "recall" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Filter Recall Type"
                value={recallType}
                onChange={(e) => setRecallType(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 cursor-pointer"
              >
                <option value="all">All Types ({stats?.total_items ?? 0})</option>
                <option value="word">Academic & Spoken Words ({stats?.words_count ?? 0})</option>
                <option value="phrase">High-Score Phrases ({stats?.phrases_count ?? 0})</option>
              </select>
              <select
                aria-label="Filter Recall Topic"
                value={recallTopic}
                onChange={(e) => setRecallTopic(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 cursor-pointer"
              >
                <option value="all">All Loaded Topics</option>
                {allTopics.map((tp) => (
                  <option key={tp} value={tp}>
                    {prettyTopic(tp)}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              onClick={loadDueQueue}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 bg-white border border-slate-300 px-3 py-1.5 rounded-lg hover:bg-slate-50 cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh Queue ({queue.length})
            </button>
          </div>

          {queueLoading ? (
            <div className="rounded-2xl bg-white border border-slate-200 p-10 flex items-center justify-center gap-2 text-sm font-semibold text-indigo-700">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading active recall cards...
            </div>
          ) : !currentCard ? (
            <div className="rounded-2xl bg-white border border-slate-200 p-10 text-center space-y-2">
              <CheckCircle2 className="h-9 w-9 text-emerald-600 mx-auto" />
              <h2 className="font-bold text-slate-900">Queue Complete</h2>
              <p className="text-sm text-slate-600">No items match this filter right now. Switch topic or load fresh cards.</p>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto rounded-2xl bg-white border border-slate-200 p-6 md:p-8 space-y-6 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2.5 py-1 rounded-full font-bold bg-indigo-50 text-indigo-700">
                    {currentCard.band_level}
                  </span>
                  <span className="px-2.5 py-1 rounded-full font-semibold bg-slate-100 text-slate-700">
                    {prettyTopic(currentCard.topic)}
                  </span>
                  <span className="px-2.5 py-1 rounded-full font-semibold bg-emerald-50 text-emerald-700 capitalize">
                    {currentCard.module_focus} • {currentCard.pos}
                  </span>
                </div>
                <span className="text-slate-500 tabular-nums">
                  Card {cardIdx + 1} / {queue.length}
                </span>
              </div>

              {/* Prompt-First Active Recall Front */}
              <div className="rounded-2xl bg-slate-50 border border-slate-200 p-6 space-y-4 text-center">
                <div className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Upgrade this Band 6 Expression to Band 8–9
                </div>
                <div className="text-xl font-bold text-slate-900">
                  &ldquo;{currentCard.band6_equivalent}&rdquo;
                </div>
                <div className="text-lg font-semibold text-indigo-700 leading-relaxed">
                  বাংলা অর্থ: {currentCard.bn_meaning}
                </div>
                <div className="text-xs text-slate-600">Hint: {currentCard.en_meaning}</div>

                <div className="max-w-md mx-auto pt-2 space-y-2">
                  <input
                    type="text"
                    value={recallInput}
                    onChange={(e) => setRecallInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !flipped) setFlipped(true);
                    }}
                    placeholder="Type the Band 8–9 word or phrase before flipping..."
                    className="w-full rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm text-center text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                  />
                  {!flipped && (
                    <button
                      type="button"
                      onClick={() => setFlipped(true)}
                      className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 cursor-pointer"
                    >
                      Reveal Answer & Examples
                    </button>
                  )}
                </div>
              </div>

              {/* Flipped Back */}
              {flipped && (
                <div className="space-y-5 border-t border-slate-100 pt-5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-3">
                        <span className="text-3xl font-bold text-slate-900">{currentCard.term}</span>
                        <button
                          type="button"
                          onClick={() => speakWord(currentCard.term)}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 cursor-pointer"
                        >
                          <Volume2 className="h-4 w-4" /> Listen
                        </button>
                      </div>
                      <div className="text-sm font-mono text-slate-500 mt-0.5">{currentCard.ipa}</div>
                    </div>
                    {recallInput.trim() && (
                      <span
                        className={`px-3 py-1 rounded-full text-xs font-bold ${
                          recallInput.trim().toLowerCase() === currentCard.term_normalized
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {recallInput.trim().toLowerCase() === currentCard.term_normalized
                          ? "Exact Recall Match!"
                          : `You typed: "${recallInput.trim()}"`}
                      </span>
                    )}
                  </div>

                  {/* Collocations */}
                  <div className="space-y-1.5">
                    <div className="text-xs font-bold uppercase text-slate-500">Natural Band 8–9 Collocations</div>
                    <div className="flex flex-wrap gap-2">
                      {currentCard.collocations.map((c) => (
                        <span
                          key={c}
                          className="px-3 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-xs font-semibold text-indigo-800"
                        >
                          {c}
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* Writing & Speaking Examples */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">
                    <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-1">
                      <div className="text-[11px] font-bold uppercase text-indigo-700">Academic Writing Example</div>
                      <p className="text-slate-800 leading-relaxed">{currentCard.writing_example}</p>
                    </div>
                    <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-1">
                      <div className="text-[11px] font-bold uppercase text-emerald-700">Natural Speaking Example</div>
                      <p className="text-slate-800 leading-relaxed">{currentCard.speaking_example}</p>
                    </div>
                  </div>

                  {/* Real SM-2 Rating Controls */}
                  <div className="space-y-2">
                    <div className="text-xs font-semibold text-slate-500 text-center">
                      Rate your recall honestly (updates real SM-2 spaced repetition interval):
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                      <button
                        type="button"
                        disabled={reviewing}
                        onClick={() => handleRateCard(1)}
                        className="rounded-xl border border-rose-300 bg-rose-50 py-2.5 text-sm font-bold text-rose-800 hover:bg-rose-100 cursor-pointer"
                      >
                        Again (1d)
                      </button>
                      <button
                        type="button"
                        disabled={reviewing}
                        onClick={() => handleRateCard(3)}
                        className="rounded-xl border border-amber-300 bg-amber-50 py-2.5 text-sm font-bold text-amber-800 hover:bg-amber-100 cursor-pointer"
                      >
                        Hard
                      </button>
                      <button
                        type="button"
                        disabled={reviewing}
                        onClick={() => handleRateCard(4)}
                        className="rounded-xl border border-indigo-300 bg-indigo-50 py-2.5 text-sm font-bold text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                      >
                        Good
                      </button>
                      <button
                        type="button"
                        disabled={reviewing}
                        onClick={() => handleRateCard(5)}
                        className="rounded-xl border border-emerald-300 bg-emerald-50 py-2.5 text-sm font-bold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
                      >
                        Easy
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* ================= TAB 2: VOCABULARY TESTING CENTER ================= */}
      {tab === "test" && (
        <section className="space-y-5">
          {/* Configurable Test Builder */}
          <div className="rounded-2xl bg-white border border-slate-200 p-5 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end shadow-xs">
            <label className="text-xs font-semibold text-slate-700 space-y-1">
              <span>Bank Filter</span>
              <select
                value={testTypeFilter}
                onChange={(e) => setTestTypeFilter(e.target.value as typeof testTypeFilter)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 cursor-pointer"
              >
                <option value="all">All ({stats?.total_items ?? 0})</option>
                <option value="word">Words ({stats?.words_count ?? 0})</option>
                <option value="phrase">Phrases ({stats?.phrases_count ?? 0})</option>
              </select>
            </label>

            <label className="text-xs font-semibold text-slate-700 space-y-1">
              <span>Topic</span>
              <select
                value={testTopic}
                onChange={(e) => setTestTopic(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 cursor-pointer"
              >
                <option value="all">All Topics</option>
                {allTopics.map((tp) => (
                  <option key={tp} value={tp}>
                    {prettyTopic(tp)}
                  </option>
                ))}
              </select>
            </label>

            <label className="text-xs font-semibold text-slate-700 space-y-1">
              <span>Module</span>
              <select
                value={testModule}
                onChange={(e) => setTestModule(e.target.value as typeof testModule)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 cursor-pointer"
              >
                <option value="all">All Modules</option>
                <option value="writing">Writing</option>
                <option value="speaking">Speaking</option>
                <option value="both">Both</option>
              </select>
            </label>

            <label className="text-xs font-semibold text-slate-700 space-y-1">
              <span>Test Mode</span>
              <select
                value={testMode}
                onChange={(e) => setTestMode(e.target.value as typeof testMode)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 cursor-pointer"
              >
                <option value="mixed">Mixed (All 3 Modes)</option>
                <option value="cloze">Context Cloze (____)</option>
                <option value="band_upgrade">Band 6 → 8–9 Upgrade</option>
                <option value="bn_to_en">Bangla → English</option>
              </select>
            </label>

            <label className="text-xs font-semibold text-slate-700 space-y-1">
              <span>Questions</span>
              <select
                value={testCount}
                onChange={(e) => setTestCount(Number(e.target.value) as 10 | 20 | 40)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 cursor-pointer"
              >
                <option value={10}>10 Questions</option>
                <option value={20}>20 Questions</option>
                <option value={40}>40 Questions</option>
              </select>
            </label>

            <button
              type="button"
              disabled={testLoading}
              onClick={handleStartTest}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
            >
              {testLoading ? "Building..." : "Generate Test"}
            </button>
          </div>

          {testResult && (
            <div className="rounded-2xl bg-emerald-50 border border-emerald-200 p-5 flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="text-xs font-bold uppercase text-emerald-700">Server-Graded Lexical Score</div>
                <div className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
                  Band {testResult.band_estimate.toFixed(1)} ({testResult.correct_count} / {testResult.total_questions} Correct)
                </div>
              </div>
              {testResult.missed_vocab_ids.length > 0 && (
                <button
                  type="button"
                  onClick={() => handleEnqueueMissed(testResult.missed_vocab_ids)}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 cursor-pointer"
                >
                  <BookmarkPlus className="h-4 w-4" />
                  Add {testResult.missed_vocab_ids.length} Missed to Active Review
                </button>
              )}
            </div>
          )}

          {activeTest && !testResult && (
            <div className="space-y-4">
              {activeTest.questions.map((q) => (
                <div key={q.vocab_id} className="rounded-2xl bg-white border border-slate-200 p-5 space-y-3 shadow-xs">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-bold text-indigo-700">
                      Q{q.question_number} • {q.question_mode.replace("_", " ").toUpperCase()}
                    </span>
                    <span className="text-slate-500">
                      {prettyTopic(q.topic)} • {q.band_level}
                    </span>
                  </div>
                  <p className="text-base font-semibold text-slate-900 leading-relaxed">{q.prompt}</p>
                  <p className="text-xs text-slate-600">{q.hint}</p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {q.options.map((opt) => (
                      <label
                        key={opt}
                        className={`flex items-center gap-2.5 rounded-xl border px-3.5 py-2.5 text-sm cursor-pointer transition-colors ${
                          testAnswers[q.vocab_id] === opt
                            ? "border-indigo-600 bg-indigo-50 text-indigo-900 font-semibold"
                            : "border-slate-200 bg-slate-50 text-slate-800 hover:bg-white"
                        }`}
                      >
                        <input
                          type="radio"
                          name={`vq-${q.vocab_id}`}
                          value={opt}
                          checked={testAnswers[q.vocab_id] === opt}
                          onChange={() => setTestAnswers((prev) => ({ ...prev, [q.vocab_id]: opt }))}
                          className="accent-indigo-600"
                        />
                        <span>{opt}</span>
                      </label>
                    ))}
                  </div>
                </div>
              ))}
              <button
                type="button"
                disabled={testLoading}
                onClick={handleSubmitTest}
                className="w-full rounded-xl bg-emerald-600 py-3 text-sm font-bold text-white hover:bg-emerald-700 cursor-pointer"
              >
                Submit & Grade Test Server-Side
              </button>
            </div>
          )}

          {testResult && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {testResult.results.map((r) => (
                <div
                  key={r.vocab_id}
                  className={`rounded-2xl border p-4 space-y-2 bg-white ${
                    r.is_correct ? "border-emerald-300" : "border-rose-300 bg-rose-50/30"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900 flex items-center gap-1.5">
                      {r.is_correct ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      ) : (
                        <XCircle className="h-4 w-4 text-rose-600" />
                      )}
                      {r.term} <span className="font-mono text-xs text-slate-500">{r.ipa}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => speakWord(r.term)}
                      className="text-indigo-600 hover:text-indigo-800 cursor-pointer"
                      aria-label={`Pronounce ${r.term}`}
                    >
                      <Volume2 className="h-4 w-4" />
                    </button>
                  </div>
                  {!r.is_correct && (
                    <div className="text-xs text-rose-700">Your answer: {r.selected_answer || "(blank)"}</div>
                  )}
                  <div className="text-xs font-semibold text-indigo-700">বাংলা: {r.bn_meaning}</div>
                  <div className="text-xs text-slate-600">
                    Upgrades &ldquo;{r.band6_equivalent}&rdquo; — {r.en_meaning}
                  </div>
                  <div className="text-xs text-slate-700 italic">&ldquo;{r.writing_example}&rdquo;</div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* ================= TAB 3: ACTIVE PRODUCTION LAB ================= */}
      {tab === "produce" && (
        <section className="max-w-4xl mx-auto space-y-5">
          {!prodItem ? (
            <div className="rounded-2xl bg-white border border-slate-200 p-8 text-center text-sm text-slate-500">
              Load vocabulary items first to start Active Production practice.
            </div>
          ) : (
            <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
                <div>
                  <span className="text-xs font-bold uppercase text-indigo-600">
                    Use It to Own It • {prettyTopic(prodItem.topic)}
                  </span>
                  <div className="flex items-center gap-3 mt-1">
                    <h2 className="text-2xl font-bold text-slate-900">{prodItem.term}</h2>
                    <span className="font-mono text-xs text-slate-500">{prodItem.ipa}</span>
                    <button
                      type="button"
                      onClick={() => speakWord(prodItem.term)}
                      aria-label={`Pronounce ${prodItem.term}`}
                      className="text-indigo-600 hover:text-indigo-800 cursor-pointer"
                    >
                      <Volume2 className="h-4 w-4" />
                    </button>
                  </div>
                  <p className="text-sm text-indigo-700 font-semibold mt-1">
                    বাংলা অর্থ: {prodItem.bn_meaning} <span className="text-slate-500 font-normal">({prodItem.en_meaning})</span>
                  </p>
                </div>
                <button
                  type="button"
                  onClick={pickNextProductionItem}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" /> Next Target Word
                </button>
              </div>

              <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-2">
                <div className="text-xs font-bold text-slate-700">IELTS Micro-Prompt</div>
                <p className="text-sm text-slate-800">
                  Write 1–2 original IELTS Writing Task 2 or Speaking Part 3 sentences about{" "}
                  <strong>{prettyTopic(prodItem.topic)}</strong> using <strong>&ldquo;{prodItem.term}&rdquo;</strong> naturally.
                </p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {prodItem.collocations.map((c) => (
                    <span key={c} className="px-2.5 py-0.5 rounded-full bg-white border border-slate-200 text-xs text-slate-700">
                      {c}
                    </span>
                  ))}
                </div>
              </div>

              <textarea
                rows={4}
                value={prodSentence}
                onChange={(e) => setProdSentence(e.target.value)}
                placeholder={`Write your original IELTS sentence containing "${prodItem.term}"...`}
                className="w-full rounded-xl border border-slate-300 bg-slate-50 p-4 text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600"
              />

              <div className="flex justify-end">
                <button
                  type="button"
                  disabled={prodChecking || prodSentence.trim().length < 5}
                  onClick={handleActiveCheck}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                >
                  {prodChecking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                  {prodChecking ? "Evaluating Usage..." : "Evaluate Sentence"}
                </button>
              </div>

              {prodResult && (
                <div className="rounded-2xl bg-indigo-50/50 border border-indigo-200 p-5 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-lg font-bold text-indigo-900 tabular-nums">
                      Usage Estimate: Band {prodResult.estimated_usage_band.toFixed(1)}
                    </span>
                    <span className="text-[11px] font-mono px-2.5 py-1 rounded-full bg-white border border-indigo-200 text-indigo-700">
                      Engine: {prodResult.evaluation_mode}
                    </span>
                  </div>
                  {prodResult.strengths.length > 0 && (
                    <ul className="text-xs text-emerald-800 space-y-1">
                      {prodResult.strengths.map((s, i) => (
                        <li key={i}>• {s}</li>
                      ))}
                    </ul>
                  )}
                  {prodResult.issues.length > 0 && (
                    <ul className="text-xs text-amber-800 space-y-1">
                      {prodResult.issues.map((s, i) => (
                        <li key={i}>• {s}</li>
                      ))}
                    </ul>
                  )}
                  <div className="rounded-xl bg-white border border-indigo-100 p-3.5 text-sm text-slate-900">
                    <div className="text-[11px] font-bold uppercase text-indigo-700 mb-1">Band 9 Polish</div>
                    {prodResult.band9_polish}
                  </div>
                  <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3.5 text-sm text-emerald-950">
                    <div className="text-[11px] font-bold uppercase text-emerald-700 mb-1">বাংলা টিপস</div>
                    {prodResult.bn_tip}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* ================= TAB 4: EXPLORER & PHRASES VAULT ================= */}
      {tab === "explorer" && (
        <section className="space-y-4">
          <div className="rounded-2xl bg-white border border-slate-200 p-4 flex flex-wrap items-center gap-3 shadow-xs">
            <div className="relative flex-1 min-w-[220px]">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={expQuery}
                onChange={(e) => {
                  setExpQuery(e.target.value);
                  setExpPage(1);
                }}
                placeholder="Search English word, Band 6 word, or বাংলা অর্থ..."
                className="w-full rounded-lg border border-slate-300 pl-9 pr-3 py-2 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
              />
            </div>

            <select
              aria-label="Filter Explorer Type"
              value={expType}
              onChange={(e) => {
                setExpType(e.target.value as typeof expType);
                setExpPage(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 cursor-pointer"
            >
              <option value="all">All ({stats?.total_items ?? 0})</option>
              <option value="word">Words ({stats?.words_count ?? 0})</option>
              <option value="phrase">Phrases Vault ({stats?.phrases_count ?? 0})</option>
            </select>

            <select
              aria-label="Filter Explorer Topic"
              value={expTopic}
              onChange={(e) => {
                setExpTopic(e.target.value);
                setExpPage(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 cursor-pointer"
            >
              <option value="all">All Topics</option>
              {allTopics.map((tp) => (
                <option key={tp} value={tp}>
                  {prettyTopic(tp)}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter SM-2 Status"
              value={expStatus}
              onChange={(e) => {
                setExpStatus(e.target.value);
                setExpPage(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 cursor-pointer"
            >
              <option value="all">All Statuses</option>
              <option value="new">New</option>
              <option value="learning">Learning</option>
              <option value="review">Review</option>
              <option value="mastered">Mastered</option>
            </select>

            <button
              type="button"
              onClick={() => setShowBangla((v) => !v)}
              className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
            >
              {showBangla ? "Hide বাংলা" : "Show বাংলা"}
            </button>
          </div>

          {expError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-2">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4 shrink-0" />
                {expError}
              </span>
              <button
                type="button"
                onClick={loadExplorer}
                className="rounded-lg bg-white border border-rose-200 px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {expLoading ? (
            <div className="rounded-2xl bg-white border border-slate-200 p-10 flex items-center justify-center gap-2 text-sm font-semibold text-indigo-700">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading vocabulary entries...
            </div>
          ) : expItems.length === 0 ? (
            <div className="rounded-2xl bg-white border border-dashed border-slate-300 p-10 text-center space-y-1.5">
              <div className="text-sm font-bold text-slate-800">No vocabulary entries match your filters</div>
              <p className="text-xs text-slate-500">
                Try clearing your search query or switching topic/status filters.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {expItems.map((it) => (
                <div key={it.id} className="rounded-2xl bg-white border border-slate-200 p-5 space-y-2.5 shadow-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-lg font-bold text-slate-900">{it.term}</span>
                        <button
                          type="button"
                          onClick={() => speakWord(it.term)}
                          className="text-indigo-600 hover:text-indigo-800 cursor-pointer"
                          aria-label={`Pronounce ${it.term}`}
                        >
                          <Volume2 className="h-4 w-4" />
                        </button>
                        <span className="text-[11px] font-bold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700">
                          {it.band_level}
                        </span>
                      </div>
                      <div className="text-xs font-mono text-slate-500">
                        {it.ipa} • {it.pos} • {prettyTopic(it.topic)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleEnqueueMissed([it.id])}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:border-indigo-300 hover:text-indigo-700 cursor-pointer shrink-0"
                    >
                      <BookmarkPlus className="h-3.5 w-3.5" /> Review
                    </button>
                  </div>

                  {showBangla && <div className="text-sm font-semibold text-indigo-700">{it.bn_meaning}</div>}
                  <div className="text-xs text-slate-700">
                    <strong>Upgrades &ldquo;{it.band6_equivalent}&rdquo;:</strong> {it.en_meaning}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {it.collocations.map((c) => (
                      <span key={c} className="px-2 py-0.5 rounded bg-slate-100 text-[11px] text-slate-700">
                        {c}
                      </span>
                    ))}
                  </div>
                  <p className="text-xs text-slate-600 italic border-t border-slate-100 pt-2">{it.writing_example}</p>
                </div>
              ))}
            </div>
          )}

          {/* Pagination */}
          <div className="flex items-center justify-between text-xs text-slate-600">
            <span className="tabular-nums">
              Showing {expItems.length} of {expTotal} matching entries
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={expPage <= 1}
                onClick={() => setExpPage((p) => Math.max(1, p - 1))}
                className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white disabled:opacity-40 cursor-pointer"
              >
                Previous
              </button>
              <span className="font-semibold tabular-nums">Page {expPage}</span>
              <button
                type="button"
                disabled={expPage * 20 >= expTotal}
                onClick={() => setExpPage((p) => p + 1)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white disabled:opacity-40 cursor-pointer"
              >
                Next
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
