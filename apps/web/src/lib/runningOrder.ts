import type { DriverInfo, LapRecord } from "@/types/api";

/** Session time at which each driver completed each lap, in lap order. */
export type LapCrossings = Record<string, number[]>;

export function buildLapCrossings(laps: LapRecord[]): LapCrossings {
  const byDriver: Record<string, LapRecord[]> = {};
  for (const lap of laps) (byDriver[lap.Driver] ??= []).push(lap);

  const out: LapCrossings = {};
  for (const [driver, rows] of Object.entries(byDriver)) {
    rows.sort((a, b) => a.LapNumber - b.LapNumber);
    const times: number[] = [];
    rows.forEach((lap, i) => {
      const next = rows[i + 1]?.LapStartSeconds;
      const own =
        lap.LapStartSeconds != null && lap.LapTimeSeconds != null
          ? lap.LapStartSeconds + lap.LapTimeSeconds
          : null;
      const t = next ?? own;
      if (t != null && Number.isFinite(t)) times.push(t);
    });
    out[driver] = times;
  }
  return out;
}

/**
 * Race order at session time t: most laps completed first, then who crossed the line earlier.
 * Uses the grid before the first crossing and the official classification once everyone is done.
 */
export function runningOrder(
  drivers: DriverInfo[],
  laps: LapRecord[],
  crossings: LapCrossings,
  t: number
): Record<string, number> {
  const lastCrossing = Math.max(-Infinity, ...Object.values(crossings).flat());
  const classified = !Number.isFinite(lastCrossing) || t >= lastCrossing;

  const startPos = (d: DriverInfo) => {
    // FastF1 reports a pit lane start as grid position 0.
    if (d.grid_position != null) return d.grid_position > 0 ? d.grid_position : 98;
    const lap1 = laps.find((l) => l.Driver === d.driver && l.LapNumber === 1);
    return lap1?.Position ?? d.finish_position ?? 99;
  };

  const rows = drivers.map((d) => {
    const done = (crossings[d.driver] ?? []).filter((c) => c <= t);
    return {
      driver: d.driver,
      done: done.length,
      last: done.length > 0 ? done[done.length - 1] : 0,
      start: startPos(d),
      finish: d.finish_position ?? 99,
    };
  });
  rows.sort((a, b) =>
    classified
      ? a.finish - b.finish
      : b.done - a.done || a.last - b.last || a.start - b.start
  );
  return Object.fromEntries(rows.map((r, i) => [r.driver, i + 1]));
}
