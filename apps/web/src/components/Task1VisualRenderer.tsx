"use client";

import { ArrowDown, Compass, RefreshCw } from "lucide-react";
import type { Task1VisualData } from "@/lib/api";

const PALETTE = [
  "#0f6470", // indigo-600
  "#e2a12c", // sky-500
  "#4c9230", // emerald-500
  "#c6412f", // amber-500
  "#5c665f", // pink-500
  "#8a6bb0", // violet-500
];

const MAP_CATEGORY_STYLE: Record<string, { fill: string; stroke: string; label: string }> = {
  industrial: { fill: "#cbd5e1", stroke: "#475569", label: "Industrial" },
  residential: { fill: "#fde68a", stroke: "#b45309", label: "Residential" },
  green: { fill: "#bbf7d0", stroke: "#15803d", label: "Green / Park" },
  water: { fill: "#bae6fd", stroke: "#0369a1", label: "Water / Marine" },
  commercial: { fill: "#ddd6fe", stroke: "#6d28d9", label: "Civic / Commercial" },
  transport: { fill: "#fecdd3", stroke: "#be123c", label: "Transport" },
  academic: { fill: "#c7d2fe", stroke: "#3730a3", label: "Academic" },
};

function toFiniteNumber(val: unknown, fallback = 0): number {
  if (val === null || val === undefined || val === "") return fallback;
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function niceMax(rawMax: number): number {
  if (!Number.isFinite(rawMax) || rawMax <= 0) return 10;
  const mag = Math.pow(10, Math.floor(Math.log10(rawMax)));
  if (!Number.isFinite(mag) || mag <= 0) return 10;
  const norm = rawMax / mag;
  const step = norm <= 1.2 ? 1.2 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
  const candidate = step * mag;
  if (!Number.isFinite(candidate) || candidate <= 0) return rawMax;
  if (candidate < 1) {
    return Math.round(candidate * 100) / 100 || rawMax;
  }
  return Math.ceil(candidate) || rawMax;
}

function formatTick(val: number): string {
  if (!Number.isFinite(val)) return "0";
  const rounded = Math.round(val * 100) / 100;
  return String(Object.is(rounded, -0) ? 0 : rounded);
}

function LineGraphSvg({
  data,
}: {
  data: Extract<Task1VisualData, { type: "line_graph" }>;
}) {
  const width = 460;
  const height = 240;
  const pad = { top: 20, right: 20, bottom: 34, left: 44 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const xLabels = Array.isArray(data.x_labels) ? data.x_labels : [];
  const series = (Array.isArray(data.series) ? data.series : []).map((s) => ({
    name: String(s?.name ?? "Series"),
    values: Array.isArray(s?.values) ? s.values.map((v) => toFiniteNumber(v, 0)) : [],
  }));

  const allVals = series.flatMap((s) => s.values);
  const rawMin = allVals.length > 0 ? Math.min(0, ...allVals) : 0;
  const rawMax = allVals.length > 0 ? Math.max(0, ...allVals) : 0;
  const minVal = rawMin < 0 ? -niceMax(Math.abs(rawMin)) : 0;
  const maxVal = rawMax > 0 ? niceMax(rawMax) : rawMin < 0 ? 0 : 10;
  const span = Math.max(maxVal - minVal, 1e-6);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => minVal + span * t);

  const maxPoints = Math.max(
    xLabels.length,
    ...series.map((s) => s.values.length),
    0
  );
  const xPos = (idx: number) =>
    maxPoints <= 1 ? pad.left + plotW / 2 : pad.left + (idx / (maxPoints - 1)) * plotW;
  const yPos = (val: number) => {
    const safe = toFiniteNumber(val, 0);
    const ratio = (safe - minVal) / span;
    const clamped = Number.isFinite(ratio) ? Math.max(0, Math.min(1, ratio)) : 0;
    return pad.top + plotH - clamped * plotH;
  };
  const zeroY = yPos(0);

  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 flex items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800">{data.caption}</span>
        {data.unit && (
          <span className="text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
            Unit: {data.unit}
          </span>
        )}
      </div>
      <div className="p-3 space-y-2.5">
        <div className="flex flex-wrap gap-3 text-xs font-semibold text-slate-700">
          {series.map((s, idx) => (
            <span key={`${s.name}-${idx}`} className="inline-flex items-center gap-1.5">
              <span
                className="h-2.5 w-2.5 rounded-full shrink-0"
                style={{ backgroundColor: PALETTE[idx % PALETTE.length] }}
              />
              {s.name}
            </span>
          ))}
        </div>
        {/* On a narrow phone the chart scrolls sideways so its labels stay readable. */}
        <div className="overflow-x-auto">
          <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto min-w-[520px]" role="img" aria-label={data.caption}>
            {yTicks.map((tv, tIdx) => {
              const y = yPos(tv);
              return (
                <g key={`yt-${tIdx}`}>
                  <line x1={pad.left} y1={y} x2={width - pad.right} y2={y} stroke="#e2e8f0" strokeDasharray="3 3" />
                  <text x={pad.left - 7} y={y + 3} textAnchor="end" fontSize="12" fill="#64748b">
                    {formatTick(tv)}
                  </text>
                </g>
              );
            })}
            <line x1={pad.left} y1={pad.top} x2={pad.left} y2={height - pad.bottom} stroke="#94a3b8" />
            <line x1={pad.left} y1={zeroY} x2={width - pad.right} y2={zeroY} stroke="#94a3b8" />
  
            {xLabels.map((lbl, idx) => (
              <text
                key={`${lbl}-${idx}`}
                x={xPos(idx)}
                y={height - 12}
                textAnchor="middle"
                fontSize="12"
                fontWeight="600"
                fill="#475569"
              >
                {lbl}
              </text>
            ))}
  
            {series.map((s, sIdx) => {
              const color = PALETTE[sIdx % PALETTE.length];
              const pts = s.values.map((v, i) => `${xPos(i).toFixed(1)},${yPos(v).toFixed(1)}`).join(" ");
              return (
                <g key={`${s.name}-${sIdx}`}>
                  {s.values.length >= 2 && (
                    <polyline fill="none" stroke={color} strokeWidth="2.4" points={pts} strokeLinejoin="round" />
                  )}
                  {s.values.map((v, i) => (
                    <g key={`${s.name}-${sIdx}-${i}`}>
                      <circle cx={xPos(i)} cy={yPos(v)} r="3.6" fill="#ffffff" stroke={color} strokeWidth="2">
                        <title>{`${s.name} (${xLabels[i] ?? `#${i + 1}`}): ${v}${data.unit ? ` ${data.unit}` : ""}`}</title>
                      </circle>
                    </g>
                  ))}
                </g>
              );
            })}
          </svg>
        </div>
        <div className="overflow-x-auto border-t border-slate-100 pt-2">
          <table className="w-full text-xs text-left">
            <thead>
              <tr className="text-slate-500">
                <th className="py-1 pr-2 font-semibold">Series</th>
                {xLabels.map((x, idx) => (
                  <th key={`${x}-${idx}`} className="py-1 px-1.5 font-semibold text-right tabular-nums">
                    {x}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {series.map((s, idx) => (
                <tr key={`${s.name}-${idx}`} className="border-t border-slate-100">
                  <td className="py-1 pr-2 font-semibold text-slate-800 whitespace-nowrap">
                    <span
                      className="inline-block h-2 w-2 rounded-full mr-1.5"
                      style={{ backgroundColor: PALETTE[idx % PALETTE.length] }}
                    />
                    {s.name}
                  </td>
                  {xLabels.map((_, i) => (
                    <td key={i} className="py-1 px-1.5 text-right tabular-nums text-slate-700">
                      {i < s.values.length ? `${s.values[i]}${data.unit === "%" ? "%" : ""}` : "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function BarChartSvg({
  data,
}: {
  data: Extract<Task1VisualData, { type: "bar_chart" }>;
}) {
  const width = 460;
  const height = 245;
  const pad = { top: 20, right: 16, bottom: 44, left: 44 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const categories = Array.isArray(data.categories) ? data.categories : [];
  const series = (Array.isArray(data.series) ? data.series : []).map((s) => ({
    name: String(s?.name ?? "Series"),
    values: Array.isArray(s?.values) ? s.values.map((v) => toFiniteNumber(v, 0)) : [],
  }));

  const allVals = series.flatMap((s) => s.values);
  const rawMin = allVals.length > 0 ? Math.min(0, ...allVals) : 0;
  const rawMax = allVals.length > 0 ? Math.max(0, ...allVals) : 0;
  const minVal = rawMin < 0 ? -niceMax(Math.abs(rawMin)) : 0;
  const maxVal = rawMax > 0 ? niceMax(rawMax) : rawMin < 0 ? 0 : 10;
  const span = Math.max(maxVal - minVal, 1e-6);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => minVal + span * t);

  const nCats = Math.max(categories.length, 1);
  const nSer = Math.max(series.length, 1);
  const groupW = plotW / nCats;
  const barGap = 2;
  const innerGroupW = groupW * 0.76;
  const barW = Math.max(2, (innerGroupW - barGap * (nSer - 1)) / nSer);
  const yPos = (val: number) => {
    const safe = toFiniteNumber(val, 0);
    const ratio = (safe - minVal) / span;
    const clamped = Number.isFinite(ratio) ? Math.max(0, Math.min(1, ratio)) : 0;
    return pad.top + plotH - clamped * plotH;
  };
  const zeroY = yPos(0);

  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 flex items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800">{data.caption}</span>
        {data.unit && (
          <span className="text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
            Unit: {data.unit}
          </span>
        )}
      </div>
      <div className="p-3 space-y-2.5">
        <div className="flex flex-wrap gap-3 text-xs font-semibold text-slate-700">
          {series.map((s, idx) => (
            <span key={`${s.name}-${idx}`} className="inline-flex items-center gap-1.5">
              <span
                className="h-2.5 w-2.5 rounded-xs shrink-0"
                style={{ backgroundColor: PALETTE[idx % PALETTE.length] }}
              />
              {s.name}
            </span>
          ))}
        </div>
        {/* On a narrow phone the chart scrolls sideways so its labels stay readable. */}
        <div className="overflow-x-auto">
          <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto min-w-[520px]" role="img" aria-label={data.caption}>
            {yTicks.map((tv, tIdx) => {
              const y = yPos(tv);
              return (
                <g key={`yt-${tIdx}`}>
                  <line x1={pad.left} y1={y} x2={width - pad.right} y2={y} stroke="#e2e8f0" strokeDasharray="3 3" />
                  <text x={pad.left - 7} y={y + 3} textAnchor="end" fontSize="12" fill="#64748b">
                    {formatTick(tv)}
                  </text>
                </g>
              );
            })}
            <line x1={pad.left} y1={pad.top} x2={pad.left} y2={height - pad.bottom} stroke="#94a3b8" />
            <line x1={pad.left} y1={zeroY} x2={width - pad.right} y2={zeroY} stroke="#94a3b8" />
  
            {categories.map((cat, cIdx) => {
              const catText = String(cat ?? "");
              const gx = pad.left + cIdx * groupW + (groupW - innerGroupW) / 2;
              const labelText = catText.length > 14 ? `${catText.slice(0, 13)}…` : catText;
              return (
                <g key={`${catText}-${cIdx}`}>
                  {series.map((s, sIdx) => {
                    const val = toFiniteNumber(s.values[cIdx], 0);
                    const bx = gx + sIdx * (barW + barGap);
                    const valY = yPos(val);
                    const by = Math.min(valY, zeroY);
                    const bh = Math.max(1, Math.abs(zeroY - valY));
                    return (
                      <rect
                        key={`${catText}-${cIdx}-${s.name}-${sIdx}`}
                        x={bx}
                        y={by}
                        width={barW}
                        height={bh}
                        rx="2"
                        fill={PALETTE[sIdx % PALETTE.length]}
                      >
                        <title>{`${catText} — ${s.name}: ${val}${data.unit ? ` ${data.unit}` : ""}`}</title>
                      </rect>
                    );
                  })}
                  <text
                    x={pad.left + cIdx * groupW + groupW / 2}
                    y={height - 18}
                    textAnchor="middle"
                    fontSize="11"
                    fontWeight="600"
                    fill="#334155"
                  >
                    {labelText}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
        <div className="overflow-x-auto border-t border-slate-100 pt-2">
          <table className="w-full text-xs text-left">
            <thead>
              <tr className="text-slate-500">
                <th className="py-1 pr-2 font-semibold">Category</th>
                {series.map((s, sIdx) => (
                  <th key={`${s.name}-${sIdx}`} className="py-1 px-1.5 font-semibold text-right tabular-nums">
                    {s.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {categories.map((cat, cIdx) => (
                <tr key={`${cat}-${cIdx}`} className="border-t border-slate-100">
                  <td className="py-1 pr-2 font-semibold text-slate-800 whitespace-nowrap">{cat}</td>
                  {series.map((s, sIdx) => (
                    <td key={`${s.name}-${sIdx}`} className="py-1 px-1.5 text-right tabular-nums text-slate-700">
                      {cIdx < s.values.length ? s.values[cIdx] : "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function PieChartSvg({
  data,
}: {
  data: Extract<Task1VisualData, { type: "pie_chart" }>;
}) {
  const charts = Array.isArray(data.charts) ? data.charts : [];
  const uniqueLabels = Array.from(
    new Set(charts.flatMap((c) => (Array.isArray(c?.slices) ? c.slices.map((s) => String(s?.label ?? "")) : [])))
  );
  const colorMap = new Map(uniqueLabels.map((lbl, i) => [lbl, PALETTE[i % PALETTE.length]]));

  const renderSinglePie = (
    chart: { title: string; slices: Array<{ label: string; value: number }> },
    chartIdx: number
  ) => {
    const slices = (Array.isArray(chart?.slices) ? chart.slices : []).map((s) => ({
      label: String(s?.label ?? "Other"),
      value: Math.max(0, toFiniteNumber(s?.value, 0)),
    }));
    const total = slices.reduce((acc, s) => acc + s.value, 0);
    const cx = 80;
    const cy = 80;
    const r = 64;
    let cumulative = -Math.PI / 2;

    return (
      <div
        key={`${chart?.title ?? "pie"}-${chartIdx}`}
        className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 flex flex-col items-center gap-2"
      >
        <div className="text-xs font-bold text-slate-800 text-center">{chart?.title || `Chart ${chartIdx + 1}`}</div>
        <svg viewBox="0 0 160 160" className="w-36 h-36" role="img" aria-label={chart?.title || data.caption}>
          {total <= 0 ? (
            <circle cx={cx} cy={cy} r={r} fill="#e2e8f0" stroke="#ffffff" strokeWidth="1.5">
              <title>No non-zero values</title>
            </circle>
          ) : (
            slices.map((sl, sIdx) => {
              const frac = sl.value / total;
              if (!Number.isFinite(frac) || frac <= 0) return null;
              const fill = colorMap.get(sl.label) || PALETTE[sIdx % PALETTE.length];
              const pct = frac * 100;

              // Full-circle (100%) slice cannot be drawn with a single SVG arc where start === end
              if (frac >= 0.9999) {
                return (
                  <g key={`${sl.label}-${sIdx}`}>
                    <circle cx={cx} cy={cy} r={r} fill={fill} stroke="#ffffff" strokeWidth="1.5">
                      <title>{`${sl.label}: ${sl.value}%`}</title>
                    </circle>
                    <text
                      x={cx}
                      y={cy - r * 0.62 + 3}
                      textAnchor="middle"
                      fontSize="11"
                      fontWeight="700"
                      fill="#ffffff"
                    >
                      {sl.value}%
                    </text>
                  </g>
                );
              }

              const startAngle = cumulative;
              const endAngle = cumulative + frac * Math.PI * 2;
              cumulative = endAngle;
              const x1 = cx + r * Math.cos(startAngle);
              const y1 = cy + r * Math.sin(startAngle);
              const x2 = cx + r * Math.cos(endAngle);
              const y2 = cy + r * Math.sin(endAngle);
              const largeArc = frac > 0.5 ? 1 : 0;
              const midAngle = (startAngle + endAngle) / 2;
              const lx = cx + r * 0.62 * Math.cos(midAngle);
              const ly = cy + r * 0.62 * Math.sin(midAngle);
              return (
                <g key={`${sl.label}-${sIdx}`}>
                  <path
                    d={`M ${cx} ${cy} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`}
                    fill={fill}
                    stroke="#ffffff"
                    strokeWidth="1.5"
                  >
                    <title>{`${sl.label}: ${sl.value}%`}</title>
                  </path>
                  {pct >= 8 && (
                    <text
                      x={lx}
                      y={ly + 3}
                      textAnchor="middle"
                      fontSize="11"
                      fontWeight="700"
                      fill="#ffffff"
                    >
                      {sl.value}%
                    </text>
                  )}
                </g>
              );
            })
          )}
          <circle cx={cx} cy={cy} r="22" fill="#ffffff" />
        </svg>
        <div className="w-full space-y-1 text-xs">
          {slices.map((sl, sIdx) => (
            <div key={`${sl.label}-${sIdx}`} className="flex items-center justify-between gap-2 text-slate-700">
              <span className="inline-flex items-center gap-1.5 truncate">
                <span
                  className="h-2 w-2 rounded-xs shrink-0"
                  style={{ backgroundColor: colorMap.get(sl.label) || PALETTE[sIdx % PALETTE.length] }}
                />
                <span className="truncate">{sl.label}</span>
              </span>
              <span className="font-bold tabular-nums text-slate-900">{sl.value}%</span>
            </div>
          ))}
        </div>
      </div>
    );
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 text-xs font-bold text-slate-800">
        {data.caption}
      </div>
      <div className="p-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
        {charts.map((c, idx) => renderSinglePie(c, idx))}
      </div>
    </div>
  );
}

function TableVisual({
  data,
}: {
  data: Extract<Task1VisualData, { type: "table" }>;
}) {
  const columns = Array.isArray(data.columns) ? data.columns : [];
  const rows = Array.isArray(data.rows) ? data.rows : [];
  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="bg-slate-50 px-3.5 py-2 text-xs font-bold text-slate-800 border-b border-slate-200">
        {data.caption}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50/70 text-slate-600">
            <tr>
              {columns.map((c, idx) => (
                <th key={`${c}-${idx}`} className="px-3 py-2 font-semibold border-b border-slate-200 whitespace-nowrap">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-b border-slate-100 last:border-0 hover:bg-slate-50/50">
                {(Array.isArray(r) ? r : []).map((cell, j) => (
                  <td
                    key={j}
                    className={`px-3 py-2 tabular-nums ${j === 0 ? "font-semibold text-slate-900" : "text-slate-700"}`}
                  >
                    {cell ?? "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ProcessDiagramVisual({
  data,
}: {
  data: Extract<Task1VisualData, { type: "process" }>;
}) {
  const steps = Array.isArray(data.steps) ? data.steps : [];
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800">{data.caption}</span>
        {data.is_cycle && (
          <span className="inline-flex items-center gap-1 text-xs font-bold capitalize px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
            <RefreshCw className="h-3 w-3" /> Closed-Loop Cycle
          </span>
        )}
      </div>
      <ol className="space-y-1.5 text-xs text-slate-700">
        {steps.map((step, i, arr) => {
          const text = String(step ?? "").replace(/^\d+\.\s*/, "");
          return (
            <li key={i} className="space-y-1">
              <div className="rounded-lg bg-white border border-slate-200 px-3 py-2 shadow-2xs flex items-start gap-2.5">
                <span className="h-5 w-5 rounded-full bg-indigo-600 text-white text-xs font-bold flex items-center justify-center shrink-0 mt-0.5">
                  {i + 1}
                </span>
                <span className="leading-relaxed">{text}</span>
              </div>
              {i < arr.length - 1 && (
                <div className="flex justify-center">
                  <ArrowDown className="h-3.5 w-3.5 text-indigo-400" />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {data.is_cycle && (
        <div className="text-xs font-semibold text-emerald-700 text-center pt-1">
          ↻ Continuous closed-loop cycle returns to Stage 1
        </div>
      )}
    </div>
  );
}

function MapComparisonSvg({
  data,
}: {
  data: Extract<Task1VisualData, { type: "map_comparison" }>;
}) {
  const defaultCoords = [
    { x: 50, y: 18 },
    { x: 80, y: 48 },
    { x: 50, y: 50 },
    { x: 50, y: 82 },
    { x: 20, y: 48 },
    { x: 22, y: 20 },
  ];

  const zones = Array.isArray(data.zones) ? data.zones : [];
  const usedCategories = Array.from(
    new Set(
      zones.flatMap((z) => [z?.category_before || "industrial", z?.category_after || "commercial"])
    )
  );

  const renderPlan = (year: string, mode: "before" | "after") => (
    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 space-y-1.5">
      <div className="flex items-center justify-between text-xs font-bold text-slate-800 px-1">
        <span>Site Plan — {year}</span>
        <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500">
          <Compass className="h-3 w-3 text-indigo-500" /> N ↑
        </span>
      </div>
      <svg viewBox="0 0 260 190" className="w-full h-auto rounded-md bg-white border border-slate-200" role="img" aria-label={`${data.caption} (${year})`}>
        {/* Subtle grid */}
        <line x1="130" y1="8" x2="130" y2="182" stroke="#f1f5f9" strokeDasharray="3 3" />
        <line x1="8" y1="95" x2="252" y2="95" stroke="#f1f5f9" strokeDasharray="3 3" />

        {zones.map((z, idx) => {
          const fallback = defaultCoords[idx % defaultCoords.length];
          const clampedX = Math.max(0, Math.min(100, toFiniteNumber(z?.x, fallback.x)));
          const clampedY = Math.max(0, Math.min(100, toFiniteNumber(z?.y, fallback.y)));
          const cx = (clampedX / 100) * 164 + 48;
          const cy = (clampedY / 100) * 144 + 22;
          const catKey = (mode === "before" ? z?.category_before : z?.category_after) || "commercial";
          const st = MAP_CATEGORY_STYLE[catKey] || MAP_CATEGORY_STYLE.commercial;
          const position = String(z?.position ?? `Zone ${idx + 1}`);
          const desc = String((mode === "before" ? z?.before : z?.after) ?? "");
          const shortDesc = desc.length > 22 ? `${desc.slice(0, 20)}…` : desc;
          return (
            <g key={`${mode}-${position}-${idx}`}>
              <rect
                x={cx - 46}
                y={cy - 18}
                width="92"
                height="36"
                rx="6"
                fill={st.fill}
                stroke={st.stroke}
                strokeWidth="1.4"
              >
                <title>{`${position} (${year}): ${desc}`}</title>
              </rect>
              <text x={cx} y={cy - 3} textAnchor="middle" fontSize="7.5" fontWeight="700" fill="#0f172a">
                {position}
              </text>
              <text x={cx} y={cy + 8} textAnchor="middle" fontSize="6.5" fill="#334155">
                {shortDesc}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );

  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 flex items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800">{data.caption}</span>
        <span className="text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
          {data.before_year} to {data.after_year}
        </span>
      </div>
      <div className="p-3 space-y-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {renderPlan(data.before_year, "before")}
          {renderPlan(data.after_year, "after")}
        </div>
        <div className="flex flex-wrap gap-2 text-xs font-semibold text-slate-600">
          {usedCategories.map((c) => {
            const st = MAP_CATEGORY_STYLE[c] || MAP_CATEGORY_STYLE.commercial;
            return (
              <span key={c} className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-200 bg-slate-50">
                <span className="h-2 w-2 rounded-xs" style={{ backgroundColor: st.fill, border: `1px solid ${st.stroke}` }} />
                {st.label}
              </span>
            );
          })}
        </div>
        <div className="overflow-x-auto border-t border-slate-100 pt-2">
          <table className="w-full text-xs text-left">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 pr-2 font-semibold">Zone</th>
                <th className="py-1 px-2 font-semibold">{data.before_year}</th>
                <th className="py-1 pl-2 font-semibold">{data.after_year}</th>
              </tr>
            </thead>
            <tbody>
              {zones.map((z, idx) => (
                <tr key={`${z?.position ?? "zone"}-${idx}`} className="border-t border-slate-100">
                  <td className="py-1.5 pr-2 font-semibold text-slate-900 whitespace-nowrap">{z?.position ?? `Zone ${idx + 1}`}</td>
                  <td className="py-1.5 px-2 text-slate-600">{z?.before ?? "—"}</td>
                  <td className="py-1.5 pl-2 text-indigo-900 font-medium">{z?.after ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export function Task1VisualRenderer({ data }: { data: Task1VisualData | null }) {
  if (!data) return null;
  switch (data.type) {
    case "line_graph":
      return <LineGraphSvg data={data} />;
    case "bar_chart":
      return <BarChartSvg data={data} />;
    case "pie_chart":
      return <PieChartSvg data={data} />;
    case "table":
      return <TableVisual data={data} />;
    case "process":
      return <ProcessDiagramVisual data={data} />;
    case "map_comparison":
      return <MapComparisonSvg data={data} />;
    default:
      return null;
  }
}
