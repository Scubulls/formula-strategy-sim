import type { LapRecord } from "@/types/api";

type SectorTimes = [number | null, number | null, number | null];

const isNum = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);

/** starts[n] = session time at which the first car began lap n. Index 0 is unused. */
export function buildLapStarts(laps: LapRecord[]): number[] {
  const starts: number[] = [];
  for (const l of laps) {
    if (!isNum(l.LapStartSeconds)) continue;
    const known = starts[l.LapNumber];
    if (known === undefined || l.LapStartSeconds < known) starts[l.LapNumber] = l.LapStartSeconds;
  }
  return starts;
}

/** The lap the race leader is on, or null when no lap has a start time. */
export function raceLapAt(starts: number[], t: number): number | null {
  let lap: number | null = null;
  starts.forEach((start, n) => {
    if (lap === null || (start <= t + 0.05 && n > lap)) lap = n;
  });
  return lap;
}

/** Session time at which each sector of a lap was completed; null when it cannot be known. */
export function sectorEndTimes(lap: LapRecord): SectorTimes {
  const { LapStartSeconds: start, LapTimeSeconds: total } = lap;
  const [s1, s2, s3] = [lap.Sector1Seconds, lap.Sector2Seconds, lap.Sector3Seconds];
  if (!isNum(start)) return [null, null, null];

  const lapEnd = isNum(total) ? start + total : isNum(s1) && isNum(s2) && isNum(s3) ? start + s1 + s2 + s3 : null;
  const end1 = isNum(s1)
    ? start + s1
    : lapEnd != null && isNum(s2) && isNum(s3)
      ? lapEnd - s3 - s2
      : null;
  const end2 =
    end1 != null && isNum(s2) ? end1 + s2 : lapEnd != null && isNum(s3) ? lapEnd - s3 : null;
  return [end1, end2, lapEnd];
}

/** Best sector times set before each moment, so colours never use laps still to come. */
export type SectorBestHistory = Array<Array<{ t: number; best: number }>>;

export function buildSectorBests(laps: LapRecord[]): SectorBestHistory {
  const events: Array<Array<{ t: number; best: number }>> = [[], [], []];
  for (const lap of laps) {
    const ends = sectorEndTimes(lap);
    [lap.Sector1Seconds, lap.Sector2Seconds, lap.Sector3Seconds].forEach((v, i) => {
      const t = ends[i];
      if (isNum(v) && v > 5 && t != null) events[i].push({ t, best: v });
    });
  }
  return events.map((list) => {
    list.sort((a, b) => a.t - b.t);
    let best = Infinity;
    const improvements: Array<{ t: number; best: number }> = [];
    for (const e of list) {
      if (e.best < best) {
        best = e.best;
        improvements.push(e);
      }
    }
    return improvements;
  });
}

export function sectorBestAt(history: SectorBestHistory, sector: number, t: number): number {
  let best = Infinity;
  for (const e of history[sector] ?? []) {
    if (e.t > t) break;
    best = e.best;
  }
  return best;
}
