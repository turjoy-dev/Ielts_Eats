"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { createScope, createTimeline, stagger, type Scope } from "animejs";
import { SKILLS, type SkillKey } from "@/lib/skills";

/* Geometry, in SVG units. One tier is as tall as one list row, so they line up. */
const LID = 64;
const TIER = 88;
const BASE = 16;
const LEFT = 30;
const RIGHT = 190;
const MID = (LEFT + RIGHT) / 2;
const CURVE = 9;
const HEIGHT = LID + TIER * SKILLS.length + BASE;
/** Usable depth inside a tier: band 9 fills it. */
const DEPTH = TIER - 14;

const useIsoLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

function tierPath(top: number, bottom: number) {
  return `M${LEFT} ${top} Q${MID} ${top + CURVE * 2} ${RIGHT} ${top} V${bottom} Q${MID} ${bottom + CURVE * 2} ${LEFT} ${bottom} Z`;
}

function arc(y: number) {
  return `M${LEFT} ${y} Q${MID} ${y + CURVE * 2} ${RIGHT} ${y}`;
}

const levelY = (band: number) => TIER - (Math.max(0, Math.min(9, band)) / 9) * DEPTH;

export interface TiffinProps {
  bands: Record<SkillKey, number | null>;
  attempts: Record<SkillKey, number>;
  targetBand: number;
}

/**
 * The four exam skills as a four-tier tiffin carrier. Each tier fills with its
 * enamel colour up to the learner's band; the dashed notch is the target band.
 */
export function Tiffin({ bands, attempts, targetBand }: TiffinProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const scopeRef = useRef<Scope | null>(null);
  const [active, setActive] = useState<number | null>(null);

  useIsoLayoutEffect(() => {
    const root = rootRef.current;
    if (!root || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    scopeRef.current = createScope({ root }).add(() => {
      const timeline = createTimeline({ defaults: { ease: "outExpo", duration: 620 } })
        .add(".tiffin-tier", {
          translateY: [-46, 0],
          opacity: [0, 1],
          delay: stagger(85, { reversed: true }),
        })
        .add(".tiffin-lid", { translateY: [-54, 0], opacity: [0, 1] }, "-=420")
        .add(".tiffin-handle", { translateY: [-26, 0], opacity: [0, 1], duration: 460 }, "-=430");
      // A new learner has no bands yet, so there are no levels to fill.
      if (root.querySelector(".tiffin-level")) {
        timeline.add(
          ".tiffin-level",
          { translateY: [TIER, 0], duration: 1100, ease: "outQuart", delay: stagger(110, { reversed: true }) },
          "-=300",
        );
      }
    });

    return () => scopeRef.current?.revert();
  }, []);

  const clear = () => setActive(null);

  return (
    <div
      ref={rootRef}
      className="tiffin grid grid-cols-[112px_minmax(0,1fr)] gap-x-3 lg:grid-cols-[224px_minmax(0,1fr)] lg:gap-x-6"
      data-active={active ?? undefined}
    >
      <svg
        viewBox={`0 0 220 ${HEIGHT}`}
        preserveAspectRatio="none"
        className="w-full"
        style={{ height: HEIGHT }}
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="tiffin-brass" x1="0" x2="1">
            <stop offset="0" stopColor="#8a6a2e" />
            <stop offset="0.16" stopColor="#fbeec4" />
            <stop offset="0.34" stopColor="#e0bd6e" />
            <stop offset="0.72" stopColor="#c9a154" />
            <stop offset="1" stopColor="#6f5220" />
          </linearGradient>
          {/* Same light on every tier, laid over the enamel */}
          <linearGradient id="tiffin-light" x1="0" x2="1">
            <stop offset="0" stopColor="#2d1d0f" stopOpacity="0.26" />
            <stop offset="0.12" stopColor="#ffffff" stopOpacity="0.12" />
            <stop offset="0.2" stopColor="#ffffff" stopOpacity="0.5" />
            <stop offset="0.3" stopColor="#ffffff" stopOpacity="0.06" />
            <stop offset="0.7" stopColor="#2d1d0f" stopOpacity="0" />
            <stop offset="1" stopColor="#2d1d0f" stopOpacity="0.3" />
          </linearGradient>
          <clipPath id="tiffin-tier-clip">
            <path d={tierPath(0, TIER)} />
          </clipPath>
        </defs>

        <ellipse cx={MID} cy={HEIGHT - 5} rx={92} ry={5} fill="#141d1a" opacity="0.12" />

        {/* Tiers are drawn bottom to top so each one sits on the tier below */}
        {[...SKILLS.keys()].reverse().map((i) => {
          const skill = SKILLS[i];
          const band = bands[skill.key];
          return (
            <g key={skill.key} transform={`translate(0 ${LID + i * TIER})`}>
              <g className="tiffin-tier">
                <g className="tiffin-tier-nudge" data-tier={i}>
                  <path d={tierPath(0, TIER)} fill="url(#tiffin-brass)" />
                  <g clipPath="url(#tiffin-tier-clip)">
                    {band !== null && (
                      <g className="tiffin-level">
                        <path
                          d={`${arc(levelY(band))} V${TIER + CURVE * 2} H${LEFT} Z`}
                          fill={skill.color}
                        />
                      </g>
                    )}
                    <path
                      d={arc(levelY(targetBand))}
                      fill="none"
                      stroke="#141d1a"
                      strokeOpacity="0.55"
                      strokeWidth="1.5"
                      strokeDasharray="4 4"
                      vectorEffect="non-scaling-stroke"
                    />
                    <path d={tierPath(0, TIER)} fill="url(#tiffin-light)" />
                  </g>
                  {/* Enamel rim keeps every tier identifiable, even when empty */}
                  <path d={arc(3)} fill="none" stroke={skill.color} strokeWidth="6" vectorEffect="non-scaling-stroke" />
                  <path
                    d={arc(TIER - 1)}
                    fill="none"
                    stroke="#2d1d0f"
                    strokeOpacity="0.22"
                    strokeWidth="1.5"
                    vectorEffect="non-scaling-stroke"
                  />
                </g>
              </g>
            </g>
          );
        })}

        <g className="tiffin-lid">
          <path
            d={`M${LEFT} ${LID} V${LID - 10} C${LEFT + 6} ${LID - 30} ${RIGHT - 6} ${LID - 30} ${RIGHT} ${LID - 10} V${LID} Q${MID} ${LID + CURVE * 2} ${LEFT} ${LID} Z`}
            fill="url(#tiffin-brass)"
          />
          <path
            d={`M${LEFT} ${LID - 10} Q${MID} ${LID + 8} ${RIGHT} ${LID - 10}`}
            fill="none"
            stroke="#ffffff"
            strokeOpacity="0.7"
            strokeWidth="1.5"
            vectorEffect="non-scaling-stroke"
          />
        </g>

        {/* Carrying frame: two side straps and the grip */}
        <g className="tiffin-handle" fill="none" vectorEffect="non-scaling-stroke">
          <path
            d={`M19 ${HEIGHT - 12} V34 Q19 8 48 8 H172 Q201 8 201 34 V${HEIGHT - 12}`}
            stroke="#8d6c30"
            strokeWidth="6"
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={`M18 ${HEIGHT - 14} V34 Q18 7 48 7 H172`}
            stroke="#f6e3ab"
            strokeWidth="1.5"
            vectorEffect="non-scaling-stroke"
          />
          <path d="M78 8 H142" stroke="#0b363d" strokeWidth="11" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </g>
      </svg>

      <ul style={{ paddingTop: LID }} className="min-w-0">
        {SKILLS.map((skill, i) => {
          const band = bands[skill.key];
          const count = attempts[skill.key];
          return (
            <li key={skill.key} style={{ height: TIER }} className="border-t border-slate-200 last:border-b">
              <Link
                href={skill.href}
                onPointerEnter={() => setActive(i)}
                onPointerLeave={clear}
                onFocus={() => setActive(i)}
                onBlur={clear}
                className="group flex h-full items-center gap-3 rounded-lg px-2 transition-colors hover:bg-white lg:gap-4 lg:px-3"
              >
                <span className="min-w-0 flex-1">
                  <span className="block text-base font-semibold text-slate-900 lg:text-lg">{skill.name}</span>
                  <span className="hidden text-sm leading-snug text-slate-600 lg:block">{skill.summary}</span>
                  <span className="block text-xs text-slate-600 lg:hidden">
                    {count === 0 ? "Not tried yet" : count === 1 ? "1 test done" : `${count} tests done`}
                  </span>
                </span>
                <span className="shrink-0 text-right">
                  {band !== null ? (
                    <>
                      <span className="block text-2xl font-semibold leading-none text-slate-900 tabular-nums">
                        {band.toFixed(1)}
                      </span>
                      <span className="mt-1 hidden text-xs text-slate-600 tabular-nums lg:block">
                        {count === 1 ? "1 test" : `${count} tests`}
                      </span>
                    </>
                  ) : (
                    <span className="hidden text-sm text-slate-600 lg:block">Not tried yet</span>
                  )}
                </span>
                <ChevronRight
                  aria-hidden="true"
                  className="h-5 w-5 shrink-0 text-slate-400 transition-[color,transform] duration-200 group-hover:translate-x-0.5 group-hover:text-indigo-600"
                />
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
