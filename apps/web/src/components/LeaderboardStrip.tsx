"use client";

import { memo } from "react";
import { compoundColor, compoundLetter } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { KnownState } from "@/lib/gameSession";
import type {
  DriverInfo,
  PitStopRecord,
  StintRecord,
  TelemetrySample,
} from "@/types/api";

interface LeaderboardStripProps {
  drivers: DriverInfo[];
  stints: StintRecord[];
  pits: PitStopRecord[];
  samplesByDriver: Record<string, TelemetrySample>;
  currentLap: number;
  /** Running order at the current replay time (driver code -> position). */
  positions: Record<string, number>;
  continuationStates?: Record<string, KnownState> | null;
}

export const LeaderboardStrip = memo(function LeaderboardStrip({
  drivers,
  stints,
  pits,
  samplesByDriver,
  currentLap,
  positions,
  continuationStates,
}: LeaderboardStripProps) {
  const { selectedDriver, setSelectedDriver } = useRaceStore();
  const { pick } = useI18n();

  const sorted = [...drivers].sort((a, b) => {
    const posA = continuationStates?.[a.driver]?.pos ?? positions[a.driver] ?? 99;
    const posB = continuationStates?.[b.driver]?.pos ?? positions[b.driver] ?? 99;
    return posA - posB;
  });

  const activeStint = (drv: string) =>
    stints.find((s) => s.Driver === drv && currentLap >= s.StartLap && currentLap <= s.EndLap) ||
    stints.filter((s) => s.Driver === drv).pop();

  const driverPits = (drv: string) => pits.filter((p) => p.driver === drv && p.lap <= currentLap);

  const activePitFlash = (drv: string) =>
    pits.find((p) => p.driver === drv && (p.lap === currentLap || p.lap === currentLap - 1));

  return (
    <aside className="order-3 w-full lg:order-none lg:w-[214px] bg-[#0F131C]/95 border-r border-white/10 flex flex-col lg:overflow-y-auto shrink-0 select-none">
      <div className="px-2.5 py-1.5 text-[9px] font-bold tracking-[0.12em] text-slate-400 border-b border-white/10 grid grid-cols-[20px_1fr_42px_32px_34px] gap-1 items-center lg:sticky lg:top-0 bg-[#0F131C] z-10">
        <span className="text-center">P</span>
        <span>{pick("PİLOT", "DRIVER")}</span>
        <span className="text-right">{pick("PİT", "PIT")}</span>
        <span className="text-center">{pick("LAS", "TYRE")}</span>
        <span className="text-right">{pick("KM/S", "KMH")}</span>
      </div>
      <div className="flex flex-col divide-y divide-white/[0.04]">
        {sorted.map((drv, idx) => {
          const isSelected = drv.driver === selectedDriver;
          const contSt = continuationStates?.[drv.driver];
          const st = activeStint(drv.driver);
          const comp = contSt?.compound || st?.Compound || "MEDIUM";
          const tyreAge = contSt?.tyre_age ?? (st ? Math.max(1, Math.min(currentLap, st.EndLap) - st.StartLap + 1) : 1);
          const tyreLifePct = contSt?.tyre_life_pct;
          const donePits = driverPits(drv.driver);
          const flashPit = activePitFlash(drv.driver);
          const spd = samplesByDriver[drv.driver]?.speed;
          const pos = contSt?.pos ?? positions[drv.driver] ?? idx + 1;

          return (
            <button
              key={drv.driver}
              type="button"
              onClick={() => setSelectedDriver(drv.driver)}
              className={`grid grid-cols-[20px_1fr_42px_32px_34px] gap-1 items-center h-[33px] px-2 transition-all text-left ${
                isSelected
                  ? "bg-white text-[#0B0E14] shadow-[0_0_16px_rgba(255,255,255,0.22)]"
                  : flashPit
                  ? "bg-amber-500/15 text-slate-100"
                  : "text-slate-200 hover:bg-white/[0.07]"
              }`}
            >
              <span
                className={`text-[10px] font-mono f1-tabular font-bold text-center ${
                  isSelected ? "text-[#0B0E14]" : "text-slate-400"
                }`}
              >
                {pos}
              </span>

              <div className="flex items-center gap-1.5 min-w-0">
                <span
                  className="w-[3px] h-4 rounded-full shrink-0"
                  style={{ backgroundColor: drv.team_color || "#94A3B8" }}
                />
                <span className="text-[11px] font-bold tracking-wider truncate">
                  {drv.driver}
                </span>
              </div>

              <div className="text-right font-mono f1-tabular">
                {flashPit && flashPit.pit_loss_sec != null ? (
                  <span
                    className={`text-[8.5px] font-bold px-1 py-0.5 rounded ${
                      isSelected ? "bg-amber-500 text-black" : "bg-amber-500/25 text-amber-300"
                    }`}
                  >
                    {flashPit.pit_loss_sec.toFixed(1)}s
                  </span>
                ) : (
                  <span className={`text-[9.5px] ${isSelected ? "text-slate-600" : "text-slate-400"}`}>
                    {donePits.length > 0 ? `${donePits.length}P` : "—"}
                  </span>
                )}
              </div>

              <div
                className="flex items-center justify-center gap-0.5"
                title={
                  tyreLifePct != null
                    ? pick(
                        `Kalan lastik ömrü: %${tyreLifePct.toFixed(0)}`,
                        `Remaining tyre life: ${tyreLifePct.toFixed(0)}%`
                      )
                    : undefined
                }
              >
                <span
                  className="w-3.5 h-3.5 rounded-full text-[8px] font-bold flex items-center justify-center shrink-0 border"
                  style={{
                    borderColor: compoundColor(comp),
                    color: isSelected ? "#0B0E14" : compoundColor(comp),
                    backgroundColor: isSelected ? `${compoundColor(comp)}45` : "transparent",
                  }}
                >
                  {compoundLetter(comp)}
                </span>
                <span
                  className={`text-[8px] font-mono f1-tabular ${
                    tyreLifePct != null && tyreLifePct < 30
                      ? "text-red-400 font-bold"
                      : isSelected
                      ? "text-slate-600"
                      : "text-slate-400"
                  }`}
                >
                  {tyreLifePct != null ? `${Math.round(tyreLifePct)}%` : tyreAge}
                </span>
              </div>

              <span
                className={`text-[9.5px] font-mono f1-tabular text-right font-semibold ${
                  isSelected ? "text-[#0B0E14]" : spd ? "text-sky-300" : "text-slate-600"
                }`}
              >
                {spd ? Math.round(spd) : "--"}
              </span>
            </button>
          );
        })}
      </div>
    </aside>
  );
});
