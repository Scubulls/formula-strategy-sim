import type { LiveFrame } from "@/lib/liveFrame";
import type { TelemetrySample } from "@/types/api";

const TRAIL_POINTS = 15;

/** Measured cars at time t, between their two nearest samples. `only` limits it to some cars. */
export function sampleTelemetryAt(
  telemetry: Map<string, TelemetrySample[]>,
  t: number,
  only?: ReadonlySet<string>
): LiveFrame {
  const frame: LiveFrame = { samples: {}, trails: {} };
  for (const [driver, arr] of telemetry) {
    if (arr.length === 0 || (only && !only.has(driver))) continue;
    let lo = 0;
    let hi = arr.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (arr[mid].session_time_sec <= t) lo = mid;
      else hi = mid - 1;
    }
    const a = arr[lo];
    const b = arr[Math.min(lo + 1, arr.length - 1)];
    const dt = b.session_time_sec - a.session_time_sec;
    const frac = dt > 1e-6 ? Math.min(1, Math.max(0, (t - a.session_time_sec) / dt)) : 0;

    frame.samples[driver] = {
      ...a,
      session_time_sec: t,
      norm_x: a.norm_x + (b.norm_x - a.norm_x) * frac,
      norm_y: a.norm_y + (b.norm_y - a.norm_y) * frac,
      speed: a.speed + (b.speed - a.speed) * frac,
      rpm: a.rpm + (b.rpm - a.rpm) * frac,
      throttle: a.throttle + (b.throttle - a.throttle) * frac,
    };
    frame.trails[driver] = arr.slice(Math.max(0, lo + 1 - TRAIL_POINTS), lo + 1).map((p) => ({
      x: p.norm_x,
      y: p.norm_y,
      throttle: p.throttle,
      brake: p.brake,
    }));
  }
  return frame;
}
