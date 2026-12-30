"use client";

import { useRef } from "react";
import { f1Api } from "@/lib/api";
import type { TelemetrySample } from "@/types/api";

/** Seconds of already played telemetry kept in memory for short rewinds. */
const KEEP_BEHIND_SEC = 200;
const LEAD_IN_SEC = 5;
const RETRY_DELAY_MS = 2000;

/**
 * Sliding window of car telemetry for one race.
 *
 * `range` always describes the time span that is really in `samples`, so callers can ask
 * `covers(t)` instead of guessing. One request runs at a time per race. The latest seek wins,
 * and replies that belong to an older seek or to another race are thrown away.
 */
export class TelemetryBuffer {
  samples = new Map<string, TelemetrySample[]>();

  private raceId: string | null = null;
  private range: { start: number; end: number } | null = null;
  private inFlight: Promise<void> | null = null;
  private epoch = 0;
  private seekId = 0;
  private retryAt = 0;

  /** Start over for a race; anything still loading for the previous one is ignored. */
  reset(raceId: string): void {
    this.raceId = raceId;
    this.epoch += 1;
    this.seekId += 1;
    this.samples = new Map();
    this.range = null;
    this.inFlight = null;
    this.retryAt = 0;
  }

  covers(t: number): boolean {
    return this.range != null && t >= this.range.start && t <= this.range.end;
  }

  /** Load the window around t. Resolves true only if t is ready and still the latest seek. */
  async seek(t: number, windowSec: number): Promise<boolean> {
    const epoch = this.epoch;
    if (this.covers(t)) {
      this.seekId += 1;
      return true;
    }
    const id = ++this.seekId;
    while (this.inFlight) {
      await this.inFlight;
      if (epoch !== this.epoch || id !== this.seekId) return false;
    }
    if (!this.covers(t)) {
      await this.load(Math.max(0, t - LEAD_IN_SEC), t + windowSec, true);
    }
    return epoch === this.epoch && id === this.seekId && this.covers(t);
  }

  /** Called while playing: keeps the window ahead of t, or reloads it after a jump. */
  ensure(t: number, lookaheadSec: number, windowSec: number): void {
    if (this.inFlight || performance.now() < this.retryAt) return;
    if (!this.range || !this.covers(t)) {
      void this.load(Math.max(0, t - LEAD_IN_SEC), t + windowSec, true);
    } else if (t > this.range.end - lookaheadSec) {
      void this.load(this.range.end, this.range.end + windowSec, false);
    }
  }

  private load(start: number, end: number, replace: boolean): Promise<void> {
    const raceId = this.raceId;
    if (!raceId) return Promise.resolve();
    const epoch = this.epoch;
    const seekId = this.seekId;

    const run = f1Api
      .getTelemetrySlice(raceId, start, end)
      .then((res) => {
        if (epoch !== this.epoch || seekId !== this.seekId) return;
        this.apply(res.samples, start, end, replace);
      })
      .catch(() => {
        if (epoch === this.epoch) this.retryAt = performance.now() + RETRY_DELAY_MS;
      })
      .finally(() => {
        if (this.inFlight === run) this.inFlight = null;
      });
    this.inFlight = run;
    return run;
  }

  private apply(rows: TelemetrySample[], start: number, end: number, replace: boolean): void {
    const next = replace ? new Map<string, TelemetrySample[]>() : this.samples;
    const incoming = new Map<string, TelemetrySample[]>();
    for (const s of rows) {
      const arr = incoming.get(s.driver);
      if (arr) arr.push(s);
      else incoming.set(s.driver, [s]);
    }
    for (const [driver, arr] of incoming) {
      arr.sort((a, b) => a.session_time_sec - b.session_time_sec);
      const old = next.get(driver);
      const last = old?.[old.length - 1]?.session_time_sec ?? -Infinity;
      next.set(driver, [...(old ?? []), ...arr.filter((s) => s.session_time_sec > last)]);
    }

    const from = replace || !this.range ? start : this.range.start;
    const keepFrom = Math.max(from, start - KEEP_BEHIND_SEC);
    if (keepFrom > from) {
      for (const [driver, arr] of next) {
        const kept = arr.filter((s) => s.session_time_sec >= keepFrom);
        if (kept.length > 0) next.set(driver, kept);
        else next.delete(driver);
      }
    }
    this.samples = next;
    this.range = { start: keepFrom, end };
  }
}

export function useTelemetryBuffer(): TelemetryBuffer {
  const ref = useRef<TelemetryBuffer | null>(null);
  if (!ref.current) ref.current = new TelemetryBuffer();
  return ref.current;
}
