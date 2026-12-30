export const GUTTER_LEFT = 44;
export const GUTTER_RIGHT = 44;

export interface LapScale {
  width: number;
  totalLaps: number;
  /** x of the end of a lap; 0 is the grid. */
  x: (lap: number) => number;
}

export function makeLapScale(width: number, totalLaps: number): LapScale {
  const plot = Math.max(1, width - GUTTER_LEFT - GUTTER_RIGHT);
  return { width, totalLaps, x: (lap) => GUTTER_LEFT + (lap / Math.max(1, totalLaps)) * plot };
}

/** The lap whose band [lap-1, lap] holds this x, or null outside the plot. */
export function lapAtX(scale: LapScale, px: number): number | null {
  const plot = scale.width - GUTTER_LEFT - GUTTER_RIGHT;
  const f = (px - GUTTER_LEFT) / plot;
  if (f < -0.01 || f > 1.01) return null;
  return Math.min(scale.totalLaps, Math.max(1, Math.ceil(f * scale.totalLaps)));
}

export function lapTicks(totalLaps: number): number[] {
  const step = totalLaps > 60 ? 10 : 5;
  const out = [1];
  for (let l = step; l < totalLaps - step / 2; l += step) out.push(l);
  out.push(totalLaps);
  return out;
}
