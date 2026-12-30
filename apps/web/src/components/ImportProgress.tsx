"use client";

import { Loader2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { IngestProgress } from "@/types/api";

/** Downloads before the time left can be guessed: the first small tables say little about it. */
const MIN_DOWNLOADS_FOR_ESTIMATE = 14;

interface ImportProgressProps {
  label: string;
  progress: IngestProgress | null;
  elapsedSec: number;
}

export function ImportProgress({ label, progress, elapsedSec }: ImportProgressProps) {
  const { pick, fmtPct } = useI18n();
  const percent = progress ? Math.min(99, Math.round((100 * progress.done) / progress.total)) : 0;

  let step = pick("bağlanılıyor", "connecting");
  if (progress?.stage === "tables") {
    step = pick("tur ve lastik verileri", "lap and tyre data");
  } else if (progress?.stage === "telemetry") {
    step = pick(
      `araç konumları ${progress.cars_done}/${progress.cars_total}`,
      `car positions ${progress.cars_done}/${progress.cars_total}`
    );
  } else if (progress?.stage === "saving") {
    step = pick("kaydediliyor", "saving");
  }

  let left: string | null = null;
  if (progress?.stage === "telemetry" && progress.done >= MIN_DOWNLOADS_FOR_ESTIMATE) {
    const sec = (elapsedSec / progress.done) * (progress.total - progress.done);
    const rounded = Math.max(10, Math.ceil(sec / 10) * 10);
    left =
      rounded < 60
        ? pick(`yaklaşık ${rounded} sn kaldı`, `about ${rounded} s left`)
        : pick(`yaklaşık ${Math.ceil(rounded / 60)} dk kaldı`, `about ${Math.ceil(rounded / 60)} min left`);
  }

  return (
    <>
      <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" aria-hidden="true" />
      <span className="min-w-0 truncate">
        {pick(`${label} indiriliyor`, `Downloading ${label}`)}
        <span className="text-slate-400"> · {step}</span>
      </span>
      <div
        role="progressbar"
        aria-label={pick(`${label} indiriliyor`, `Downloading ${label}`)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        className="h-1.5 w-20 sm:w-48 rounded-full bg-white/15 overflow-hidden shrink-0"
      >
        <div
          className="h-full rounded-full bg-emerald-400 transition-[width] duration-500"
          style={{ width: `${percent}%` }}
        />
      </div>
      <span className="font-mono f1-tabular shrink-0">{fmtPct(percent, 0)}</span>
      {left && <span className="hidden sm:inline text-slate-400 shrink-0">{left}</span>}
    </>
  );
}
