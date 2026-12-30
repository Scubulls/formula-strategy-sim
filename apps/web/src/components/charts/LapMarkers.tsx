import type { LapScale } from "@/components/charts/lapScale";
import type { StatusSpan } from "@/lib/raceStory";

const STATUS_FILL: Record<StatusSpan["status"], string> = {
  vsc: "rgba(250,204,21,0.10)",
  sc: "rgba(250,204,21,0.22)",
  red: "rgba(239,68,68,0.26)",
};
const STATUS_TEXT: Record<StatusSpan["status"], [string, string]> = {
  vsc: ["VSC", "VSC"],
  sc: ["SC", "SC"],
  red: ["KIRMIZI", "RED"],
};

/** Track status shading, drawn behind the data. */
export function StatusBands({
  scale,
  spans,
  top,
  height,
  labels,
  isEn,
}: {
  scale: LapScale;
  spans: StatusSpan[];
  top: number;
  height: number;
  labels: boolean;
  isEn: boolean;
}) {
  return (
    <g>
      {spans.map((s) => {
        const x0 = scale.x(s.start - 1);
        const w = scale.x(s.end) - x0;
        return (
          <g key={`${s.status}-${s.start}`}>
            <rect x={x0} y={top} width={w} height={height} fill={STATUS_FILL[s.status]} />
            {labels && (
              <text x={x0 + w / 2} y={top - 4} textAnchor="middle" fontSize={11} fontWeight={700} fill="#CBD5E1">
                {STATUS_TEXT[s.status][isEn ? 1 : 0]}
              </text>
            )}
          </g>
        );
      })}
    </g>
  );
}

/** Replay position and hovered lap, drawn over the data. */
export function LapCursor({
  scale,
  currentLap,
  hoverLap,
  top,
  height,
}: {
  scale: LapScale;
  currentLap: number;
  hoverLap: number | null;
  top: number;
  height: number;
}) {
  return (
    <g pointerEvents="none">
      {currentLap >= 1 && currentLap <= scale.totalLaps && (
        <line x1={scale.x(currentLap)} x2={scale.x(currentLap)} y1={top} y2={top + height} stroke="#E10600" strokeWidth={1.5} />
      )}
      {hoverLap != null && (
        <>
          <rect x={scale.x(hoverLap - 1)} y={top} width={scale.x(1) - scale.x(0)} height={height} fill="rgba(255,255,255,0.07)" />
          <line x1={scale.x(hoverLap)} x2={scale.x(hoverLap)} y1={top} y2={top + height} stroke="#CBD5E1" strokeWidth={1} />
        </>
      )}
    </g>
  );
}
