"use client";

import { useMemo } from "react";
import { Grid } from "@/components/charts/grid";
import { Line, LineChart } from "@/components/charts/line-chart";
import { ChartTooltip } from "@/components/charts/tooltip";
import { XAxis } from "@/components/charts/x-axis";
import { YAxis } from "@/components/charts/y-axis";
import type { AnalyticsOverview } from "@/lib/api";
import { SKILL_BY_KEY } from "@/lib/skills";

/** The chart adds 10% headroom above this value, which puts the top at band 9. */
const Y_MAX = 9 / 1.1;

export function BandTrendChart({
  points,
  targetBand,
}: {
  points: AnalyticsOverview["band_trend"];
  targetBand: number;
}) {
  const data = useMemo(
    () => points.map((p) => ({ ...p, date: new Date(p.timestamp), target: targetBand })),
    [points, targetBand],
  );

  if (points.length < 2) {
    return (
      <div className="flex h-64 flex-col items-start justify-end rounded-xl border border-dashed border-slate-300 p-5">
        <p className="text-base font-semibold text-slate-900">
          {points.length === 0 ? "Your band history starts with your first test" : "One more test draws your line"}
        </p>
        <p className="mt-1 max-w-prose text-sm text-slate-600">
          Every graded test adds a point here, next to your target of {targetBand.toFixed(1)}.
        </p>
      </div>
    );
  }

  return (
    <div role="img" aria-label={`Band scores for your last ${points.length} tests, target ${targetBand.toFixed(1)}`}>
      <LineChart
        data={data}
        aspectRatio="auto"
        className="h-64"
        style={{ height: 256 }}
        margin={{ top: 12, right: 16, bottom: 32, left: 32 }}
        yScaleDomainMax={Y_MAX}
      >
        <Grid horizontal />
        <Line
          dataKey="target"
          stroke="var(--color-slate-400)"
          strokeWidth={1.5}
          strokeDasharray="5 5"
          showHighlight={false}
          animate={false}
        />
        <Line dataKey="band" stroke="var(--chart-1)" strokeWidth={2.5} fadeEdges={false} showMarkers />
        <YAxis numTicks={4} formatValue={(v) => String(v)} />
        <XAxis />
        <ChartTooltip
          rows={(point) => {
            const skill = SKILL_BY_KEY[point.module as keyof typeof SKILL_BY_KEY];
            return [
              { color: skill.color, label: skill.name, value: Number(point.band).toFixed(1) },
              { color: "var(--color-slate-400)", label: "Target", value: targetBand.toFixed(1) },
            ];
          }}
        />
      </LineChart>
    </div>
  );
}
