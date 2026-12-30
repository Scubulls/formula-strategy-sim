"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { lapAtX, makeLapScale, type LapScale } from "@/components/charts/lapScale";

const TOOLTIP_W = 232;

/** Stacked charts on one lap axis: shared width, hover, keyboard cursor, click-to-seek and tooltip. */
export function LapAxisArea({
  totalLaps,
  currentLap,
  hoverLap,
  onHoverLap,
  onSeekLap,
  label,
  valueText,
  tooltip,
  children,
}: {
  totalLaps: number;
  currentLap: number;
  hoverLap: number | null;
  onHoverLap: (lap: number | null) => void;
  onSeekLap: (lap: number) => void;
  label: string;
  valueText: string;
  tooltip: ReactNode;
  children: (scale: LapScale) => ReactNode;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  const [tipY, setTipY] = useState(24);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => setWidth(Math.floor(entries[0].contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const scale = useMemo(() => makeLapScale(width, totalLaps), [width, totalLaps]);

  const lapFrom = (e: { clientX: number }) =>
    ref.current ? lapAtX(scale, e.clientX - ref.current.getBoundingClientRect().left) : null;

  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    onHoverLap(lapFrom(e));
    if (ref.current) {
      const r = ref.current.getBoundingClientRect();
      setTipY(Math.min(Math.max(4, e.clientY - r.top - 40), Math.max(4, r.height - 170)));
    }
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const from = hoverLap ?? Math.min(totalLaps, Math.max(1, currentLap));
    const move: Record<string, number> = {
      ArrowLeft: from - 1,
      ArrowDown: from - 1,
      ArrowRight: from + 1,
      ArrowUp: from + 1,
      PageDown: from - 5,
      PageUp: from + 5,
      Home: 1,
      End: totalLaps,
    };
    if (e.key in move) {
      e.preventDefault();
      onHoverLap(Math.min(totalLaps, Math.max(1, move[e.key])));
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSeekLap(from);
    } else if (e.key === "Escape") {
      onHoverLap(null);
    }
  };

  const tipLeft =
    hoverLap == null
      ? 0
      : scale.x(hoverLap) + 14 + TOOLTIP_W > width
        ? Math.max(0, scale.x(hoverLap - 1) - 14 - TOOLTIP_W)
        : scale.x(hoverLap) + 14;

  return (
    <div className="overflow-x-auto">
      <div
        ref={ref}
        role="slider"
        tabIndex={0}
        aria-label={label}
        aria-valuemin={1}
        aria-valuemax={totalLaps}
        aria-valuenow={hoverLap ?? Math.min(totalLaps, Math.max(1, currentLap))}
        aria-valuetext={valueText}
        onPointerMove={onMove}
        onPointerLeave={() => onHoverLap(null)}
        onBlur={() => onHoverLap(null)}
        onClick={(e) => {
          const lap = lapFrom(e);
          if (lap != null) onSeekLap(lap);
        }}
        onKeyDown={onKey}
        className="relative min-w-[560px] cursor-pointer select-none rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-sky-400"
      >
        {width > 0 && children(scale)}
        {hoverLap != null && width > 0 && (
          <div
            className="absolute z-10 pointer-events-none rounded-lg border border-white/15 bg-[#0B0E14]/95 p-2.5 shadow-xl text-xs text-slate-300"
            style={{ left: tipLeft, top: tipY, width: TOOLTIP_W }}
          >
            {tooltip}
          </div>
        )}
      </div>
    </div>
  );
}
