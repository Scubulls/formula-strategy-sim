"use client";

import { useEffect, useRef, useState } from "react";
import type { TelemetrySample } from "@/types/api";

export interface TrailPoint {
  x: number;
  y: number;
  throttle: number;
  brake: number;
}

export interface LiveFrame {
  samples: Record<string, TelemetrySample>;
  trails: Record<string, TrailPoint[]>;
}

/** `settled`: the rest of the page is shown at this same moment, so nobody may skip it. */
type Listener = (settled: boolean) => void;

/**
 * The cars at the replay's exact moment, outside React.
 *
 * Playback publishes here on every screen frame. The map and the speed dial listen directly;
 * every other panel gets the same data through page state, a few times per second.
 */
export class LiveFrames {
  current: LiveFrame = { samples: {}, trails: {} };
  private listeners = new Set<Listener>();

  publish(frame: LiveFrame, settled: boolean): void {
    this.current = frame;
    for (const listener of this.listeners) listener(settled);
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }
}

export function useLiveFrames(): LiveFrames {
  const ref = useRef<LiveFrames | null>(null);
  if (!ref.current) ref.current = new LiveFrames();
  return ref.current;
}

const DIAL_INTERVAL_MS = 33;

/** One car's telemetry, refreshed about 30 times per second while playing. */
export function useLiveSample(live: LiveFrames, driver: string): TelemetrySample | null {
  const [, refresh] = useState(0);
  useEffect(() => {
    let last = 0;
    return live.subscribe((settled) => {
      const now = performance.now();
      if (!settled && now - last < DIAL_INTERVAL_MS) return;
      last = now;
      refresh((n) => n + 1);
    });
  }, [live]);
  return live.current.samples[driver] ?? null;
}
