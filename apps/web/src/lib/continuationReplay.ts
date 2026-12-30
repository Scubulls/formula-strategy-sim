/**
 * Pure TypeScript 60 FPS position & telemetry synthesizer for simulated race continuations.
 * Maps lap-level ContinuationLapFrames smoothly along the real track centerline & pit lane.
 */

import type {
  ContinuationDriverLapState,
  ContinuationFlagType,
  ContinuationLapFrame,
  ContinuationResponse,
  TelemetrySample,
  TrackResponse,
} from "@/types/api";

interface CachedTrackPath {
  n: number;
  cumFrac: number[];
  nx: number[];
  ny: number[];
  speedFactor: number[];
}

const pathCache = new WeakMap<TrackResponse, CachedTrackPath>();

function getTrackPath(track: TrackResponse): CachedTrackPath {
  const cached = pathCache.get(track);
  if (cached) return cached;

  const pts = track.points;
  const n = pts.length;
  const cum: number[] = [0];
  let total = 0;
  for (let i = 1; i < n; i++) {
    const dx = pts[i].norm_x - pts[i - 1].norm_x;
    const dy = pts[i].norm_y - pts[i - 1].norm_y;
    total += Math.hypot(dx, dy);
    cum.push(total);
  }
  const safeTotal = total > 1e-6 ? total : 1;
  const cumFrac = cum.map((d) => d / safeTotal);
  const nx = pts.map((p) => p.norm_x);
  const ny = pts.map((p) => p.norm_y);

  // Estimate speed factor (0.38 tight hairpin .. 1.0 straight) from local turn angle
  const speedFactor: number[] = new Array(n).fill(0.92);
  for (let i = 0; i < n; i++) {
    const p0 = pts[(i - 2 + n) % n];
    const p1 = pts[i];
    const p2 = pts[(i + 2) % n];
    const v1x = p1.norm_x - p0.norm_x;
    const v1y = p1.norm_y - p0.norm_y;
    const v2x = p2.norm_x - p1.norm_x;
    const v2y = p2.norm_y - p1.norm_y;
    const m1 = Math.hypot(v1x, v1y);
    const m2 = Math.hypot(v2x, v2y);
    if (m1 > 1e-6 && m2 > 1e-6) {
      const cosA = Math.max(-1, Math.min(1, (v1x * v2x + v1y * v2y) / (m1 * m2)));
      const turn = Math.acos(cosA); // 0 straight .. PI hairpin
      speedFactor[i] = Math.max(0.35, Math.min(1.0, 1.0 - (turn / Math.PI) * 1.45));
    }
  }

  const out: CachedTrackPath = { n, cumFrac, nx, ny, speedFactor };
  pathCache.set(track, out);
  return out;
}

function samplePathAt(
  path: CachedTrackPath,
  progress: number
): { x: number; y: number; sf: number; sfNext: number } {
  const p = ((progress % 1) + 1) % 1;
  const { n, cumFrac, nx, ny, speedFactor } = path;
  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (cumFrac[mid] <= p) lo = mid;
    else hi = mid - 1;
  }
  const nxt = (lo + 1) % n;
  const span = nxt === 0 ? 1 - cumFrac[lo] : cumFrac[nxt] - cumFrac[lo];
  const frac = span > 1e-6 ? Math.min(1, Math.max(0, (p - cumFrac[lo]) / span)) : 0;
  return {
    x: nx[lo] + (nx[nxt] - nx[lo]) * frac,
    y: ny[lo] + (ny[nxt] - ny[lo]) * frac,
    sf: speedFactor[lo] + (speedFactor[nxt] - speedFactor[lo]) * frac,
    sfNext: speedFactor[(lo + 4) % n],
  };
}

function flagSpeedMultiplier(flag: ContinuationFlagType): number {
  switch (flag) {
    case "YELLOW":
      return 0.9;
    case "VSC":
      return 0.64;
    case "SC":
      return 0.44;
    case "RED":
      return 0.0;
    default:
      return 1.0;
  }
}

/**
 * When each running car starts its first simulated lap. The simulation begins as the leader
 * crosses the line; every other car first has to finish the lap it is on, which is measured.
 */
const joinCache = new WeakMap<ContinuationResponse, Map<string, number>>();

function joinTimes(cont: ContinuationResponse): Map<string, number> {
  let times = joinCache.get(cont);
  if (!times) {
    times = new Map(
      (cont.lap_frames[0]?.drivers ?? [])
        .filter((d) => !d.retired)
        .map((d) => [d.driver, d.lap_start_sec])
    );
    joinCache.set(cont, times);
  }
  return times;
}

export function carsStillToJoin(cont: ContinuationResponse, t: number): Set<string> {
  return new Set([...joinTimes(cont)].filter(([, start]) => t < start).map(([driver]) => driver));
}

/** From here on the simulation has every car, and measured positions are no longer needed. */
export function allJoinedSec(cont: ContinuationResponse): number {
  return Math.max(cont.handoff_time_sec, ...joinTimes(cont).values());
}

export interface ContinuationReplaySnapshot {
  samplesByDriver: Record<string, TelemetrySample>;
  trailsByDriver: Record<string, Array<{ x: number; y: number; throttle: number; brake: number }>>;
  activeLap: number;
  activeFlag: ContinuationFlagType;
  activeFrame: ContinuationLapFrame | null;
  driverStateMap: Record<string, ContinuationDriverLapState>;
}

export function sampleContinuationAtTime(
  continuation: ContinuationResponse,
  track: TrackResponse | null,
  tSec: number
): ContinuationReplaySnapshot {
  const frames = continuation.lap_frames;
  if (!frames.length) {
    return {
      samplesByDriver: {},
      trailsByDriver: {},
      activeLap: continuation.from_lap,
      activeFlag: "GREEN",
      activeFrame: null,
      driverStateMap: {},
    };
  }

  // Pick leader's active frame for global lap / flag display
  let leaderFrame = frames[0];
  for (const f of frames) {
    const lead = f.drivers.find((d) => !d.retired);
    if (lead && lead.lap_start_sec <= tSec + 0.01) {
      leaderFrame = f;
    } else if (lead && lead.lap_start_sec > tSec) {
      break;
    }
  }

  const samplesByDriver: Record<string, TelemetrySample> = {};
  const trailsByDriver: Record<
    string,
    Array<{ x: number; y: number; throttle: number; brake: number }>
  > = {};
  const driverStateMap: Record<string, ContinuationDriverLapState> = {};

  if (!track || track.points.length < 3) {
    for (const d of leaderFrame.drivers) {
      driverStateMap[d.driver] = d;
    }
    return {
      samplesByDriver,
      trailsByDriver,
      activeLap: leaderFrame.lap,
      activeFlag: leaderFrame.flag,
      activeFrame: leaderFrame,
      driverStateMap,
    };
  }

  const path = getTrackPath(track);
  const pitLane = track.pit_lane;
  const driverNames = leaderFrame.drivers.map((d) => d.driver);

  // Build per-driver lookup index across frames for accurate individual lap interpolation
  for (const drv of driverNames) {
    let chosenState: ContinuationDriverLapState | null = null;
    let chosenFlag: ContinuationFlagType = leaderFrame.flag;
    // Whether the lap before the chosen one ended in the pits
    let leavingPits = false;
    let previous: ContinuationDriverLapState | null = null;

    for (const f of frames) {
      const ds = f.drivers.find((item) => item.driver === drv);
      if (!ds) continue;
      const pittedBefore: boolean = previous?.in_pit ?? false;
      previous = ds;
      if (ds.retired) {
        // A car that retires during the simulation keeps running until its last completed lap
        if (f !== frames[0] && tSec < ds.cum_time_sec) continue;
        chosenState = ds;
        chosenFlag = f.flag;
        leavingPits = pittedBefore;
        break;
      }
      if (tSec >= ds.lap_start_sec && tSec <= ds.cum_time_sec) {
        chosenState = ds;
        chosenFlag = f.flag;
        leavingPits = pittedBefore;
        break;
      }
      if (ds.cum_time_sec < tSec) {
        chosenState = ds;
        chosenFlag = f.flag;
        leavingPits = pittedBefore;
      }
    }

    if (!chosenState) continue;
    driverStateMap[drv] = chosenState;
    if (chosenState.retired) continue;

    const dur = Math.max(1, chosenState.lap_time_sec);
    const progress = Math.min(1, Math.max(0, (tSec - chosenState.lap_start_sec) / dur));
    const flagMult = flagSpeedMultiplier(chosenFlag);

    // Into the pit lane at the end of the in-lap, out of it at the start of the next lap
    const enteringNow = chosenState.in_pit && progress >= 0.9;
    const leavingNow = leavingPits && progress <= 0.08;
    let inPitLaneNow = false;
    let nx = 0.5;
    let ny = 0.5;
    let sf = 0.8;
    let sfNext = 0.8;

    if (pitLane && (enteringNow || leavingNow)) {
      inPitLaneNow = true;
      const u = enteringNow ? (progress - 0.9) / 0.1 : progress / 0.08;
      if (enteringNow) {
        nx = pitLane.entry.norm_x + (pitLane.box.norm_x - pitLane.entry.norm_x) * u;
        ny = pitLane.entry.norm_y + (pitLane.box.norm_y - pitLane.entry.norm_y) * u;
      } else {
        nx = pitLane.box.norm_x + (pitLane.exit.norm_x - pitLane.box.norm_x) * u;
        ny = pitLane.box.norm_y + (pitLane.exit.norm_y - pitLane.box.norm_y) * u;
      }
      sf = 0.25;
      sfNext = 0.25;
    } else {
      const pt = samplePathAt(path, progress);
      nx = pt.x;
      ny = pt.y;
      sf = pt.sf;
      sfNext = pt.sfNext;
    }

    const baseSpeed = inPitLaneNow ? 80 : Math.max(68, sf * 324) * flagMult;
    const isBraking = !inPitLaneNow && chosenFlag !== "RED" && sfNext < sf - 0.16;
    const throttle = inPitLaneNow
      ? 24
      : chosenFlag === "RED"
      ? 0
      : isBraking
      ? 8
      : Math.min(100, Math.max(35, Math.round(sf * 108 * Math.min(1, flagMult + 0.15))));
    const gear = baseSpeed < 10 ? 0 : Math.min(8, Math.max(1, Math.round(baseSpeed / 40)));
    const rpm = baseSpeed < 10 ? 4000 : Math.round(8200 + (baseSpeed % 42) * 95);

    samplesByDriver[drv] = {
      session_time_sec: tSec,
      driver: drv,
      x: nx,
      y: ny,
      z: 0,
      norm_x: nx,
      norm_y: ny,
      speed: Math.round(baseSpeed * 10) / 10,
      rpm,
      gear,
      throttle,
      brake: isBraking ? 1 : 0,
      drs: !inPitLaneNow && chosenFlag === "GREEN" && sf > 0.94 ? 12 : 0,
      drs_active: !inPitLaneNow && chosenFlag === "GREEN" && sf > 0.94,
    };

    // Short dynamic tail along track centerline behind car
    if (!inPitLaneNow && chosenFlag !== "RED") {
      const trail: Array<{ x: number; y: number; throttle: number; brake: number }> = [];
      for (let k = 8; k >= 0; k--) {
        const tp = samplePathAt(path, progress - k * 0.0055);
        trail.push({
          x: tp.x,
          y: tp.y,
          throttle: tp.sf > 0.72 ? 95 : 40,
          brake: tp.sf < 0.56 ? 1 : 0,
        });
      }
      trailsByDriver[drv] = trail;
    }
  }

  return {
    samplesByDriver,
    trailsByDriver,
    activeLap: leaderFrame.lap,
    activeFlag: leaderFrame.flag,
    activeFrame: leaderFrame,
    driverStateMap,
  };
}
