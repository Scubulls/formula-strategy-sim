import type {
  ContinuationDriverLapState,
  ContinuationPitEvent,
  ContinuationResponse,
  LapRecord,
} from "@/types/api";

/** A car as known at some moment. Tyre life is null until its first simulated lap is complete. */
export type KnownState = Omit<ContinuationDriverLapState, "tyre_life_pct"> & {
  tyre_life_pct: number | null;
};

/** What became known when a car crossed the line (or stopped), with its laps done by then. */
interface Crossing {
  laps: number;
  /** When it became known. */
  at: number;
  /** When the car last crossed the line; decides the order between equal laps. */
  time: number;
  state: KnownState;
}

export type Crossings = Map<string, Crossing[]>;

const TYRES = new Set(["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET"]);

const isNum = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);

/** End time of each measured lap below `endLap`, which the car completed at `endSec`. */
function realLapEnds(rows: Map<number, LapRecord>, endLap: number, endSec: number): number[] {
  const ends: number[] = [];
  let known = 0;
  for (let lap = 1; lap <= endLap; lap++) {
    const row = rows.get(lap);
    // The next lap's start first, like the replay, so close cars do not swap at the handoff
    const own =
      rows.get(lap + 1)?.LapStartSeconds ??
      (isNum(row?.LapStartSeconds) && isNum(row?.LapTimeSeconds)
        ? row.LapStartSeconds + row.LapTimeSeconds
        : null);
    const end = lap === endLap ? endSec : isNum(own) ? Math.min(own, endSec) : null;
    if (end == null) continue;
    // Spread laps without a time evenly between their neighbours.
    for (let k = known + 1; known > 0 && k < lap; k++) {
      ends[k] = ends[known] + ((end - ends[known]) * (k - known)) / (lap - known);
    }
    ends[lap] = end;
    known = lap;
  }
  return ends;
}

/**
 * Lap frames hold end-of-lap values, so the frame of the lap being driven already tells who
 * will pit or lose a place. This lists only what each car had done, and when. It starts from the
 * measured laps, because at the handoff most cars have yet to finish the lap of the leader.
 */
export function buildCrossings(cont: ContinuationResponse, laps: LapRecord[]): Crossings {
  const measured = new Map<string, Map<number, LapRecord>>();
  for (const l of laps) {
    if (l.LapNumber > cont.from_lap) continue;
    if (!measured.has(l.Driver)) measured.set(l.Driver, new Map());
    measured.get(l.Driver)?.set(l.LapNumber, l);
  }

  const out: Crossings = new Map();
  for (const result of cont.standings) {
    const { driver } = result;
    const frames = cont.lap_frames.flatMap((f) => {
      const row = f.drivers.find((d) => d.driver === driver);
      return row ? [{ lap: f.lap, row }] : [];
    });
    if (!frames.length) continue;
    const first = frames[0].row;
    const rows = measured.get(driver) ?? new Map<number, LapRecord>();
    const lapsDone = result.laps_completed ?? cont.total_laps;
    const firstStop = cont.pit_events.find((p) => p.driver === driver && p.lap === frames[0].lap);

    // The tyres on the car while it drives the lap after `done`
    const measuredState = (done: number): KnownState => {
      let lap = Math.min(done + 1, cont.from_lap);
      // Some measured laps have no tyre: then the last one known
      while (lap > 1 && !TYRES.has(rows.get(lap)?.Compound ?? "")) lap -= 1;
      const row = rows.get(lap);
      return {
        ...first,
        compound: row?.Compound || firstStop?.old_compound || first.compound,
        tyre_age: Math.max(1, Math.round(row?.TyreLife ?? 1)),
        tyre_life_pct: null,
        in_pit: false,
        pit_loss_sec: null,
        gap_to_leader_sec: 0,
        retired: false,
      };
    };
    const list: Crossing[] = [];
    const addMeasured = (endLap: number, endSec: number) =>
      realLapEnds(rows, endLap, endSec).forEach((t, lap) => {
        list.push({ laps: lap, at: t, time: t, state: measuredState(lap) });
      });
    out.set(driver, list);

    if (first.retired && result.retired_lap != null && result.retired_lap <= cont.from_lap) {
      // Out of the real race before the simulation began
      list.push({
        laps: result.retired_lap - 1,
        at: -Infinity,
        time: result.total_race_time_sec,
        state: first,
      });
      continue;
    }
    if (!first.retired && lapsDone <= cont.from_lap) {
      // So far behind that the lap it was on at the handoff was its last
      addMeasured(lapsDone, first.cum_time_sec);
      continue;
    }
    addMeasured(cont.from_lap, first.retired ? first.cum_time_sec : first.lap_start_sec);
    for (const { lap, row } of frames) {
      const time = row.cum_time_sec;
      if (row.retired) {
        list.push({ laps: lap - 1, at: time, time, state: row });
        break;
      }
      // A lapped car that has finished repeats its last row; those are not more laps.
      if (lap > lapsDone) break;
      list.push({ laps: lap, at: time, time, state: row });
    }
  }
  return out;
}

function lastCrossing(list: Crossing[] | undefined, t: number): Crossing | null {
  let last: Crossing | null = null;
  for (const c of list ?? []) {
    if (c.at > t) break;
    last = c;
  }
  return last;
}

/** What is known about each car at time t, in running order. */
export function knownStatesAt(crossings: Crossings, t: number): Record<string, KnownState> {
  const cars = [...crossings.values()].flatMap((list) => {
    const last = lastCrossing(list, t);
    return last ? [last] : [];
  });
  cars.sort(
    (a, b) =>
      Number(a.state.retired) - Number(b.state.retired) ||
      b.laps - a.laps ||
      a.time - b.time ||
      a.state.pos - b.state.pos
  );
  return Object.fromEntries(cars.map((c, i) => [c.state.driver, { ...c.state, pos: i + 1 }]));
}

/**
 * The last lap odds may rest on at time t. The engine reads the race at the end of a lap, so
 * both the game driver and the leader must have completed it, or the odds tell what comes next.
 */
export function lastSettledLap(
  cont: ContinuationResponse,
  crossings: Crossings,
  driver: string,
  t: number
): number {
  const own = lastCrossing(crossings.get(driver), t)?.laps ?? 0;
  const leader = Math.max(0, ...[...crossings.values()].map((l) => lastCrossing(l, t)?.laps ?? 0));
  return Math.max(cont.from_lap, Math.min(own, leader));
}

/** When a simulated stop is over: the car crosses the line at the end of its in-lap. */
export function pitDoneSec(cont: ContinuationResponse, pit: ContinuationPitEvent): number {
  const frame = cont.lap_frames.find((f) => f.lap === pit.lap);
  return frame?.drivers.find((d) => d.driver === pit.driver)?.cum_time_sec ?? pit.session_time_sec;
}

/** When the last running car takes the flag. */
export function gameEndSec(cont: ContinuationResponse): number {
  const last = cont.lap_frames[cont.lap_frames.length - 1];
  return Math.max(
    cont.simulated_finish_time_sec,
    ...(last?.drivers ?? []).filter((d) => !d.retired).map((d) => d.cum_time_sec)
  );
}

function lapStartSec(cont: ContinuationResponse, lap: number): number {
  // Lapped cars that stop earlier keep an older lap in this frame.
  const driven = new Set(
    cont.standings.filter((s) => (s.laps_completed ?? cont.total_laps) >= lap).map((s) => s.driver)
  );
  const starts = (cont.lap_frames.find((f) => f.lap === lap)?.drivers ?? [])
    .filter((d) => !d.retired && driven.has(d.driver))
    .map((d) => d.lap_start_sec);
  return Math.min(Infinity, ...starts);
}

/** First lap no car has started yet, so changing it cannot rewrite anything already seen. */
export function firstOpenLap(cont: ContinuationResponse, t: number): number {
  const open = cont.lap_frames.find((f) => lapStartSec(cont, f.lap) > t);
  return open?.lap ?? cont.total_laps + 1;
}

/** The clock must not pass this point until the order for `lap` has been worked out. */
export function orderDeadlineSec(cont: ContinuationResponse, lap: number): number {
  return lapStartSec(cont, lap) - 0.05;
}
