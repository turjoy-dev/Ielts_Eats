"use client";

import { useEffect, useMemo, useState } from "react";
import { Columns2, FileText, Printer, Sparkles } from "lucide-react";
import type { LineAnnotation } from "@/lib/api";

interface AnnotatedFeedbackViewProps {
  title?: string;
  submittedText: string;
  lineAnnotations: LineAnnotation[];
  band9Rewrite: string;
}

const ISSUE_STYLES: Record<
  LineAnnotation["issue_type"],
  { bg: string; badge: string; label: string }
> = {
  grammar: {
    bg: "bg-rose-100/90 text-rose-950 border-b-2 border-rose-500 hover:bg-rose-200",
    badge: "bg-rose-100 text-rose-800 border-rose-200",
    label: "Grammar",
  },
  lexical: {
    bg: "bg-indigo-100/90 text-indigo-950 border-b-2 border-indigo-500 hover:bg-indigo-200",
    badge: "bg-indigo-100 text-indigo-800 border-indigo-200",
    label: "Lexical",
  },
  coherence: {
    bg: "bg-amber-100/90 text-amber-950 border-b-2 border-amber-500 hover:bg-amber-200",
    badge: "bg-amber-100 text-amber-900 border-amber-200",
    label: "Coherence",
  },
  task: {
    bg: "bg-emerald-100/90 text-emerald-950 border-b-2 border-emerald-500 hover:bg-emerald-200",
    badge: "bg-emerald-100 text-emerald-800 border-emerald-200",
    label: "Task",
  },
};

interface SpanSegment {
  text: string;
  annotationIdx: number | null;
}

function findFirstNonOverlappingMatch(
  text: string,
  excerpt: string,
  ranges: Array<{ start: number; end: number; idx: number }>
): { start: number; end: number } | null {
  const candidates = Array.from(new Set([excerpt, excerpt.trim()].filter((c) => c.length > 0)));
  const lowerText = text.toLowerCase();

  for (const needle of candidates) {
    // Pass 1: exact case-sensitive occurrences
    let searchFrom = 0;
    while (searchFrom < text.length) {
      const pos = text.indexOf(needle, searchFrom);
      if (pos === -1) break;
      const end = Math.min(text.length, pos + needle.length);
      const overlaps = ranges.some((r) => !(end <= r.start || pos >= r.end));
      if (!overlaps && end > pos) {
        return { start: pos, end };
      }
      searchFrom = pos + 1;
    }

    // Pass 2: case-insensitive occurrences
    const lowerNeedle = needle.toLowerCase();
    searchFrom = 0;
    while (searchFrom < lowerText.length) {
      const pos = lowerText.indexOf(lowerNeedle, searchFrom);
      if (pos === -1) break;
      const start = Math.max(0, Math.min(text.length, pos));
      const end = Math.max(start, Math.min(text.length, start + needle.length));
      const overlaps = ranges.some((r) => !(end <= r.start || start >= r.end));
      if (!overlaps && end > start) {
        return { start, end };
      }
      searchFrom = pos + 1;
    }
  }
  return null;
}

function buildAnnotatedSegments(
  text: string,
  annotations: LineAnnotation[]
): { segments: SpanSegment[]; matchedCount: number } {
  if (!text) return { segments: [], matchedCount: 0 };
  if (!annotations.length) return { segments: [{ text, annotationIdx: null }], matchedCount: 0 };

  const ranges: Array<{ start: number; end: number; idx: number }> = [];
  annotations.forEach((ann, idx) => {
    if (!ann || typeof ann.original_excerpt !== "string" || !ann.original_excerpt.trim()) return;
    const match = findFirstNonOverlappingMatch(text, ann.original_excerpt, ranges);
    if (match) {
      ranges.push({ start: match.start, end: match.end, idx });
    }
  });

  ranges.sort((a, b) => a.start - b.start);
  const segs: SpanSegment[] = [];
  let cursor = 0;
  for (const r of ranges) {
    if (r.start > cursor) {
      segs.push({ text: text.slice(cursor, r.start), annotationIdx: null });
    }
    segs.push({ text: text.slice(r.start, r.end), annotationIdx: r.idx });
    cursor = r.end;
  }
  if (cursor < text.length) {
    segs.push({ text: text.slice(cursor), annotationIdx: null });
  }
  return { segments: segs, matchedCount: ranges.length };
}

export function AnnotatedFeedbackView({
  title = "Interactive Line-by-Line Examiner Markup",
  submittedText,
  lineAnnotations,
  band9Rewrite,
}: AnnotatedFeedbackViewProps) {
  const [viewMode, setViewMode] = useState<"annotated" | "side_by_side">("annotated");
  const [selectedIdx, setSelectedIdx] = useState<number>(0);

  const safeAnnotations = useMemo(
    () => (Array.isArray(lineAnnotations) ? lineAnnotations : []),
    [lineAnnotations]
  );

  useEffect(() => {
    setSelectedIdx(0);
  }, [submittedText, safeAnnotations]);

  const { segments, matchedCount } = useMemo(
    () => buildAnnotatedSegments(submittedText || "", safeAnnotations),
    [submittedText, safeAnnotations]
  );

  const safeSelectedIdx =
    safeAnnotations.length === 0 ? 0 : Math.min(Math.max(0, selectedIdx), safeAnnotations.length - 1);
  const activeAnn = safeAnnotations[safeSelectedIdx] || null;

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
        <div className="space-y-0.5">
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
            <Sparkles className="h-4 w-4 text-indigo-600" />
            {title}
          </h3>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
            <span>
              {matchedCount === safeAnnotations.length
                ? `${safeAnnotations.length} verified inline excerpt(s)`
                : `${matchedCount} inline / ${safeAnnotations.length} total annotation(s)`}
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-xs bg-rose-500" /> Grammar
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-xs bg-indigo-500" /> Lexical
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-xs bg-amber-500" /> Coherence
            </span>
          </div>
        </div>

        <div className="no-print flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setViewMode("annotated")}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md cursor-pointer ${
                viewMode === "annotated" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
              }`}
            >
              <FileText className="h-3.5 w-3.5" /> Inline Markup
            </button>
            <button
              type="button"
              onClick={() => setViewMode("side_by_side")}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md cursor-pointer ${
                viewMode === "side_by_side" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
              }`}
            >
              <Columns2 className="h-3.5 w-3.5" /> Side-by-Side Band 9
            </button>
          </div>

          <button
            type="button"
            onClick={() => {
              if (typeof window !== "undefined" && typeof window.print === "function") {
                window.print();
              }
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <Printer className="h-3.5 w-3.5" /> Print / Export PDF
          </button>
        </div>
      </div>

      {viewMode === "annotated" ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Submitted Text with Verbatim Clickable Highlights */}
          <div className="lg:col-span-7 rounded-xl bg-slate-50 border border-slate-200 p-4 text-sm leading-7 text-slate-800 whitespace-pre-line">
            {segments.map((seg, i) => {
              if (seg.annotationIdx === null) {
                return <span key={i}>{seg.text}</span>;
              }
              const annIdx = seg.annotationIdx;
              const ann = safeAnnotations[annIdx];
              if (!ann) {
                return <span key={i}>{seg.text}</span>;
              }
              const style = ISSUE_STYLES[ann.issue_type] || ISSUE_STYLES.grammar;
              const isSelected = annIdx === safeSelectedIdx;
              return (
                <button
                  key={i}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => setSelectedIdx(annIdx)}
                  className={`inline rounded px-1 py-0.5 text-left font-medium transition-all cursor-pointer ${style.bg} ${
                    isSelected ? "ring-2 ring-slate-900/40" : ""
                  }`}
                  title={`${style.label}: Click to inspect fix`}
                >
                  {seg.text}
                </button>
              );
            })}
          </div>

          {/* Interactive Inspector Side Panel */}
          <div className="lg:col-span-5 space-y-3">
            {activeAnn ? (
              <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3 shadow-xs">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`text-[11px] font-bold uppercase px-2.5 py-0.5 rounded-full border ${
                      (ISSUE_STYLES[activeAnn.issue_type] || ISSUE_STYLES.grammar).badge
                    }`}
                  >
                    {(ISSUE_STYLES[activeAnn.issue_type] || ISSUE_STYLES.grammar).label} Issue
                  </span>
                  <span className="text-[11px] font-mono text-slate-500">
                    {safeSelectedIdx + 1} / {safeAnnotations.length}
                  </span>
                </div>

                <div className="space-y-1 text-xs">
                  <div className="text-slate-500 font-semibold">Original Excerpt</div>
                  <div className="rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-rose-900 line-through">
                    {activeAnn.original_excerpt}
                  </div>
                </div>

                <div className="space-y-1 text-xs">
                  <div className="text-slate-500 font-semibold">Examiner Explanation</div>
                  <p className="text-slate-700 leading-relaxed">{activeAnn.explanation}</p>
                </div>

                <div className="space-y-1 text-xs">
                  <div className="text-slate-500 font-semibold">Suggested Fix</div>
                  <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-emerald-900 font-semibold">
                    {activeAnn.suggested_fix}
                  </div>
                </div>

                <div className="space-y-1 text-xs">
                  <div className="text-slate-500 font-semibold">Band 9 Alternative</div>
                  <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-3 py-2 text-indigo-950 font-semibold">
                    {activeAnn.band9_alternative}
                  </div>
                </div>

                {safeAnnotations.length > 1 && (
                  <div className="no-print flex flex-wrap gap-1.5 pt-2 border-t border-slate-100">
                    {safeAnnotations.map((la, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => setSelectedIdx(idx)}
                        className={`px-2 py-0.5 rounded text-[11px] font-semibold cursor-pointer ${
                          idx === safeSelectedIdx
                            ? "bg-slate-900 text-white"
                            : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                        }`}
                      >
                        #{idx + 1} {la.issue_type}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5 text-xs text-slate-500">
                No surface-level errors flagged directly in this excerpt. Switch to <strong>Side-by-Side Band 9</strong> to compare stylistic phrasing.
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-600">Your Submitted Answer</div>
            <p className="text-sm text-slate-800 leading-7 whitespace-pre-line">{submittedText}</p>
          </div>
          <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-indigo-800">Band 9.0 Model Rewrite</div>
            <p className="text-sm text-slate-900 leading-7 whitespace-pre-line">{band9Rewrite || "—"}</p>
          </div>
        </div>
      )}
    </div>
  );
}
