import type { RaceCalibration, TelemetrySample, TrackResponse } from "@/types/api";

export interface RejoinMarker {
  norm_x: number;
  norm_y: number;
  isCleanAir: boolean;
  nearestRival: string | null;
}

/** Where a car would rejoin if it stopped now: its place on track, moved back by the pit loss. */
export function pitRejoin(
  track: TrackResponse | null,
  samples: Record<string, TelemetrySample>,
  driver: string,
  calibration: RaceCalibration | null
): RejoinMarker | null {
  const own = samples[driver];
  if (!track || track.points.length < 10 || !own) return null;
  const pts = track.points;
  const n = pts.length;
  let bestI = 0;
  let bestD = Infinity;
  for (let i = 0; i < n; i++) {
    const d = Math.hypot(pts[i].norm_x - own.norm_x, pts[i].norm_y - own.norm_y);
    if (d < bestD) {
      bestD = d;
      bestI = i;
    }
  }
  const pitLoss = calibration?.pit_loss?.green_flag_loss_sec ?? 21.0;
  const baseLap = calibration?.base_lap_time_sec ?? 82.0;
  const fracBack = Math.min(0.45, Math.max(0.12, pitLoss / Math.max(55, baseLap)));
  const { norm_x, norm_y } = pts[(bestI - Math.round(fracBack * n) + n) % n];

  let nearestRival: string | null = null;
  let nearestDist = 0.085;
  for (const [drv, s] of Object.entries(samples)) {
    if (drv === driver) continue;
    const d = Math.hypot(s.norm_x - norm_x, s.norm_y - norm_y);
    if (d < nearestDist) {
      nearestDist = d;
      nearestRival = drv;
    }
  }
  return { norm_x, norm_y, isCleanAir: nearestRival === null, nearestRival };
}
