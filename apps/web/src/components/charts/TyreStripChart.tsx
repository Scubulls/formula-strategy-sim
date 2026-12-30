import { memo } from "react";
import { LapCursor, StatusBands } from "@/components/charts/LapMarkers";
import { GUTTER_LEFT, lapTicks, type LapScale } from "@/components/charts/lapScale";
import { compoundColor, compoundLetter } from "@/lib/api";
import type { DriverSeries, HighlightSlots, StatusSpan } from "@/lib/raceStory";

const ROW = 17;
const BAR = 11;
const AXIS = 22;

export const TyreStripChart = memo(function TyreStripChart({
  scale,
  series,
  spans,
  slots,
  currentLap,
  hoverLap,
  isEn,
}: {
  scale: LapScale;
  series: DriverSeries[];
  spans: StatusSpan[];
  slots: HighlightSlots;
  currentLap: number;
  hoverLap: number | null;
  isEn: boolean;
}) {
  const plotH = series.length * ROW;
  const height = plotH + AXIS;
  const anyPicked = slots.some(Boolean);
  return (
    <svg width={scale.width} height={height} className="block" aria-hidden="true">
      <StatusBands scale={scale} spans={spans} top={0} height={plotH} labels={false} isEn={isEn} />
      {series.map((s, i) => {
        const picked = slots.includes(s.driver);
        const top = i * ROW + (ROW - BAR) / 2;
        return (
          <g key={s.driver}>
            <text
              x={GUTTER_LEFT - 10}
              y={i * ROW + ROW / 2 + 4}
              textAnchor="end"
              fontSize={11}
              fontWeight={picked ? 700 : 400}
              fill={picked ? "#F8FAFC" : "#94A3B8"}
            >
              {s.driver}
            </text>
            {s.stints.map((st) => {
              const x0 = scale.x(st.start - 1);
              const w = Math.max(2, scale.x(st.end) - x0 - 2);
              return (
                <g key={st.start}>
                  <rect x={x0} y={top} width={w} height={BAR} rx={2} fill={compoundColor(st.compound)} opacity={!anyPicked || picked ? 1 : 0.45} />
                  {w >= 18 && (
                    <text x={x0 + w / 2} y={top + BAR - 2} textAnchor="middle" fontSize={10} fontWeight={700} fill={!anyPicked || picked ? "#0B0E14" : "#F8FAFC"}>
                      {compoundLetter(st.compound)}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        );
      })}
      {lapTicks(scale.totalLaps).map((l) => (
        <text key={l} x={scale.x(l)} y={height - 6} textAnchor="middle" fontSize={11} fill="#94A3B8" className="f1-tabular">
          {l}
        </text>
      ))}
      <LapCursor scale={scale} currentLap={currentLap} hoverLap={hoverLap} top={0} height={plotH} />
    </svg>
  );
});
