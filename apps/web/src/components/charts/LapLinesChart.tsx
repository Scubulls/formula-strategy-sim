import { memo, useId, useMemo } from "react";
import { LapCursor, StatusBands } from "@/components/charts/LapMarkers";
import { GUTTER_LEFT, GUTTER_RIGHT, lapTicks, type LapScale } from "@/components/charts/lapScale";
import { highlightColor, type DriverSeries, type HighlightSlots, type StatusSpan } from "@/lib/raceStory";

export type LineMode = "position" | "gap";

const TOP = 20;
const AXIS = 22;

interface Props {
  scale: LapScale;
  series: DriverSeries[];
  spans: StatusSpan[];
  mode: LineMode;
  slots: HighlightSlots;
  currentLap: number;
  hoverLap: number | null;
  isEn: boolean;
}

interface Drawn {
  s: DriverSeries;
  color: string | null;
  points: Array<{ lap: number; y: number }>;
  d: string;
}

function niceStep(max: number): number {
  return [2, 5, 10, 15, 20, 30, 60].find((s) => max / s <= 6) ?? 120;
}

export const LapLinesChart = memo(function LapLinesChart({
  scale,
  series,
  spans,
  mode,
  slots,
  currentLap,
  hoverLap,
  isEn,
}: Props) {
  const clipId = useId();
  const n = Math.max(2, series.length, ...series.flatMap((s) => [...s.byLap.values()].map((c) => c.position)));
  const plotH = mode === "position" ? n * 18 : 340;
  const height = TOP + plotH + AXIS;

  const gapMax = useMemo(() => {
    const pool = series.filter((s) => slots.includes(s.driver));
    const vals = (pool.length ? pool : series).flatMap((s) =>
      [...s.byLap.values()].map((c) => c.gap_to_leader_sec ?? 0)
    );
    return Math.max(10, ...vals) * 1.05;
  }, [series, slots]);

  const y = (v: number) =>
    mode === "position" ? TOP + ((v - 0.5) / n) * plotH : TOP + (v / gapMax) * plotH;

  const drawn: Drawn[] = series
    .map((s) => {
      const points: Drawn["points"] = [];
      let d = "";
      let prev = -9;
      const add = (lap: number, v: number) => {
        const py = y(v);
        points.push({ lap, y: py });
        d += `${prev === lap - 1 ? "L" : "M"}${scale.x(lap).toFixed(1)},${py.toFixed(1)}`;
        prev = lap;
      };
      if (mode === "position" && s.grid) add(0, s.grid);
      for (let lap = 1; lap <= s.lastLap; lap++) {
        const c = s.byLap.get(lap);
        const v = mode === "position" ? c?.position : c?.laps_down ? null : c?.gap_to_leader_sec;
        if (v != null) add(lap, v);
      }
      return { s, color: highlightColor(slots, s.driver), points, d };
    })
    .sort((a, b) => Number(a.color != null) - Number(b.color != null));

  // Gap mode: name only the highlighted lines, nudged apart where they end close together.
  const gapLabels = drawn
    .filter((l) => l.color && l.points.length && l.points[l.points.length - 1].y <= TOP + plotH)
    .map((l) => ({ driver: l.s.driver, y: l.points[l.points.length - 1].y }))
    .sort((a, b) => a.y - b.y);
  gapLabels.forEach((l, i) => {
    if (i > 0) l.y = Math.max(l.y, gapLabels[i - 1].y + 13);
  });

  const yTicks =
    mode === "position"
      ? Array.from({ length: n }, (_, i) => i + 1)
      : Array.from({ length: Math.floor(gapMax / niceStep(gapMax)) + 1 }, (_, i) => i * niceStep(gapMax));

  return (
    <svg width={scale.width} height={height} className="block" aria-hidden="true">
      <defs>
        <clipPath id={clipId}>
          <rect x={GUTTER_LEFT - 6} y={TOP - 6} width={scale.width - GUTTER_LEFT - GUTTER_RIGHT + 12} height={plotH + 7} />
        </clipPath>
      </defs>
      <StatusBands scale={scale} spans={spans} top={TOP} height={plotH} labels isEn={isEn} />
      {yTicks.map((t) => (
        <g key={t}>
          {(mode === "gap" || t % 5 === 0 || t === 1) && (
            <line x1={GUTTER_LEFT} x2={scale.width - GUTTER_RIGHT} y1={y(t)} y2={y(t)} stroke="rgba(255,255,255,0.06)" />
          )}
          <text x={GUTTER_LEFT - 10} y={y(t) + 4} textAnchor="end" fontSize={11} fill="#94A3B8" className="f1-tabular">
            {mode === "position" ? t : t === 0 ? "0" : `+${t}`}
          </text>
        </g>
      ))}
      {lapTicks(scale.totalLaps).map((l) => (
        <text key={l} x={scale.x(l)} y={height - 6} textAnchor="middle" fontSize={11} fill="#94A3B8" className="f1-tabular">
          {l}
        </text>
      ))}
      <g clipPath={`url(#${clipId})`}>
        {drawn.map(({ s, color, points, d }) => {
          const last = points[points.length - 1];
          return (
            <g key={s.driver} opacity={color ? 1 : 0.32}>
              <path d={d} fill="none" stroke={color ?? "#94A3B8"} strokeWidth={color ? 2.25 : 1.25} strokeLinejoin="round" strokeLinecap="round" />
              {s.retired && last && (
                <path
                  d={`M${scale.x(last.lap) - 3.5},${last.y - 3.5}l7,7m0,-7l-7,7`}
                  stroke={color ?? "#CBD5E1"}
                  strokeWidth={2}
                  fill="none"
                />
              )}
              {color &&
                points
                  .filter((p) => s.byLap.get(p.lap)?.pitted)
                  .map((p) => (
                    <circle key={p.lap} cx={scale.x(p.lap)} cy={p.y} r={4} fill="#131722" stroke={color} strokeWidth={2} />
                  ))}
            </g>
          );
        })}
        {hoverLap != null &&
          drawn
            .filter((l) => l.color)
            .map((l) => {
              const p = l.points.find((q) => q.lap === hoverLap);
              return p ? (
                <circle key={l.s.driver} cx={scale.x(p.lap)} cy={p.y} r={4.5} fill={l.color ?? undefined} stroke="#131722" strokeWidth={2} />
              ) : null;
            })}
      </g>
      {mode === "position"
        ? drawn
            .filter((l) => !l.s.retired && l.points.length > 0)
            .map((l) => (
              <text
                key={l.s.driver}
                x={scale.width - GUTTER_RIGHT + 8}
                // Lines end on different laps; the final places keep the names from overlapping.
                y={(l.s.finish ? y(l.s.finish) : l.points[l.points.length - 1].y) + 4}
                fontSize={11}
                fontWeight={l.color ? 700 : 400}
                fill={l.color ? "#F8FAFC" : "#94A3B8"}
              >
                {l.s.driver}
              </text>
            ))
        : gapLabels.map((l) => (
            <text key={l.driver} x={scale.width - GUTTER_RIGHT + 8} y={l.y + 4} fontSize={11} fontWeight={700} fill="#F8FAFC">
              {l.driver}
            </text>
          ))}
      <LapCursor scale={scale} currentLap={currentLap} hoverLap={hoverLap} top={TOP} height={plotH} />
    </svg>
  );
});
