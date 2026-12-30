"use client";

import { Swords, Timer } from "lucide-react";
import { compoundColor, compoundLetter, formatLapTime, formatSectorTime } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { sectorBestAt, sectorEndTimes, type SectorBestHistory } from "@/lib/raceTime";
import { useRaceStore } from "@/store/useRaceStore";
import type { KnownState } from "@/lib/gameSession";
import type {
  DriverInfo,
  LapRecord,
  PitStopRecord,
  StintRecord,
  TelemetrySample,
} from "@/types/api";

interface RadialTelemetryGaugeProps {
  /** Leave the panel out where the game panel needs its room. */
  compact?: boolean;
  driver: DriverInfo | undefined;
  sample: TelemetrySample | null;
  laps: LapRecord[];
  stints: StintRecord[];
  pits: PitStopRecord[];
  currentLap: number;
  currentTimeSec: number;
  sectorBests: SectorBestHistory;
  /** Set while a simulated continuation is on screen: real laps end here. */
  handoffTimeSec: number | null;
  simState: KnownState | null;
}

function polarToCartesian(cx: number, cy: number, r: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return {
    x: Number((cx + r * Math.cos(rad)).toFixed(3)),
    y: Number((cy + r * Math.sin(rad)).toFixed(3)),
  };
}

function arcPath(cx: number, cy: number, r: number, startAngle: number, endAngle: number) {
  const start = polarToCartesian(cx, cy, r, endAngle);
  const end = polarToCartesian(cx, cy, r, startAngle);
  const largeArc = Math.abs(endAngle - startAngle) <= 180 ? "0" : "1";
  return `M ${start.x.toFixed(3)} ${start.y.toFixed(3)} A ${r} ${r} 0 ${largeArc} 0 ${end.x.toFixed(3)} ${end.y.toFixed(3)}`;
}

export function RadialTelemetryGauge({
  compact = false,
  driver,
  sample,
  laps,
  stints,
  pits,
  currentLap,
  currentTimeSec,
  sectorBests,
  handoffTimeSec,
  simState,
}: RadialTelemetryGaugeProps) {
  const { setActiveTab, setBattleRival, selectedDriver } = useRaceStore();
  const { isEn, pick, lapTag } = useI18n();

  const speed = sample ? Math.round(sample.speed) : 0;
  const rpm = sample ? Math.round(sample.rpm) : 0;
  const gear = sample ? sample.gear : 0;
  const throttle = sample ? Math.min(100, Math.max(0, sample.throttle)) : 0;
  const brake = sample ? (sample.brake > 0 ? 100 : 0) : 0;
  const drsActive = Boolean(sample?.drs_active);

  const drvLaps = laps.filter((l) => l.Driver === selectedDriver);
  // Nothing here may reveal real laps still ahead of the replay (or beyond a simulation handoff).
  const realNow = handoffTimeSec ?? currentTimeSec;
  const startedLaps = drvLaps
    .filter((l) =>
      l.LapStartSeconds != null ? l.LapStartSeconds <= realNow + 0.05 : l.LapNumber <= currentLap
    )
    .sort((a, b) => a.LapNumber - b.LapNumber);
  // The driver's own lap: lapped cars are behind the race lap.
  const curLapObj = startedLaps[startedLaps.length - 1];
  const doneLaps = startedLaps.filter((l) =>
    l.LapStartSeconds != null && l.LapTimeSeconds != null
      ? l.LapStartSeconds + l.LapTimeSeconds <= realNow
      : l.LapNumber < (curLapObj?.LapNumber ?? currentLap)
  );
  const validTimed = doneLaps.filter((l) => l.LapTimeSeconds && l.LapTimeSeconds > 40);
  const bestLapSec = validTimed.length
    ? Math.min(...validTimed.map((l) => l.LapTimeSeconds as number))
    : null;

  // A sector counts once its timing line has been crossed. Simulated laps have no sector times.
  const sectorDone = (lap: LapRecord, i: number) => {
    const end = sectorEndTimes(lap)[i];
    return end != null && end <= realNow;
  };
  const sectorTimes = [0, 1, 2].map((i) =>
    curLapObj && handoffTimeSec == null && sectorDone(curLapObj, i)
      ? ([curLapObj.Sector1Seconds, curLapObj.Sector2Seconds, curLapObj.Sector3Seconds][i] ?? null)
      : null
  );
  const personalBestS = [0, 1, 2].map((i) =>
    Math.min(
      Infinity,
      ...startedLaps
        .filter((l) => sectorDone(l, i))
        .map((l) => [l.Sector1Seconds, l.Sector2Seconds, l.Sector3Seconds][i])
        .filter((v): v is number => v != null && v > 5)
    )
  );

  const activeStint =
    stints.find(
      (s) => s.Driver === selectedDriver && currentLap >= s.StartLap && currentLap <= s.EndLap
    ) || stints.filter((s) => s.Driver === selectedDriver).pop();
  const compound = simState?.compound || activeStint?.Compound || curLapObj?.Compound || "MEDIUM";
  const tyreAge =
    simState?.tyre_age ??
    (activeStint
      ? Math.max(1, Math.min(currentLap, activeStint.EndLap) - activeStint.StartLap + 1)
      : 1);
  const drvPits = pits.filter((p) => p.driver === selectedDriver);

  const sparkLaps = doneLaps
    .filter((l) => l.LapTimeSeconds && l.LapTimeSeconds > 40 && l.LapTimeSeconds < 140)
    .slice(-10);
  const sMin = sparkLaps.length
    ? Math.min(...sparkLaps.map((l) => l.LapTimeSeconds as number)) - 0.5
    : 75;
  const sMax = sparkLaps.length
    ? Math.max(...sparkLaps.map((l) => l.LapTimeSeconds as number)) + 0.5
    : 90;
  const sparkPoints = sparkLaps
    .map((l, idx) => {
      const x = (idx / Math.max(1, sparkLaps.length - 1)) * 210 + 4;
      const y = 34 - (((l.LapTimeSeconds as number) - sMin) / Math.max(sMax - sMin, 1)) * 28;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  const cx = 130;
  const cy = 128;
  const throttleSpan = 120 * (throttle / 100);
  const brakeSpan = 120 * (brake / 100);
  const rpmRatio = Math.min(1, Math.max(0, rpm / 13500));

  const sectorColor = (secIdx: number, val: number | null | undefined) => {
    if (!val || val <= 0) return "#334155";
    if (val <= sectorBestAt(sectorBests, secIdx, realNow) + 0.005) return "#A855F7";
    if (val <= personalBestS[secIdx] + 0.005) return "#22C55E";
    return "#EAB308";
  };

  return (
    <section
      className={`order-4 w-full lg:order-none lg:w-[262px] bg-[#131722]/95 border-r border-white/10 flex flex-col justify-between p-3.5 shrink-0 lg:overflow-y-auto gap-3 ${
        compact ? "lg:hidden xl:flex" : ""
      }`}
    >
      <div className="space-y-3">
        <div className="flex items-start justify-between gap-2 pb-2.5 border-b border-white/10">
          <div className="flex items-center gap-2.5 min-w-0">
            <div
              className="w-9 h-9 rounded-full flex items-center justify-center font-bold text-xs border-2 shrink-0 bg-[#0B0E14]"
              style={{ borderColor: driver?.team_color || "#3671C6" }}
            >
              {driver?.driver_number || driver?.driver?.slice(0, 2) || "--"}
            </div>
            <div className="min-w-0">
              <div className="text-sm font-bold tracking-wide leading-tight truncate">
                {driver?.full_name || selectedDriver}
              </div>
              <div className="text-[10.5px] text-slate-400 truncate">
                {driver?.team || pick("Formula 1 Takımı", "Formula 1 Team")}
              </div>
            </div>
          </div>

          <div className="flex flex-col items-end gap-0.5 shrink-0">
            <span
              className="w-6 h-6 rounded-full border-2 flex items-center justify-center text-[10px] font-bold"
              style={{
                borderColor: compoundColor(compound),
                color: compoundColor(compound),
              }}
            >
              {compoundLetter(compound)}
            </span>
            <span className="text-[9px] font-mono f1-tabular text-slate-400">{lapTag(tyreAge)}</span>
          </div>
        </div>

        <div className="relative flex items-center justify-center">
          {!sample && driver?.has_telemetry === false && (
            <div className="absolute inset-0 z-10 flex items-center justify-center bg-[#131722]/85 backdrop-blur-[2px] rounded-xl p-3 text-center">
              <div className="text-[11px] font-semibold text-amber-300 leading-snug">
                {pick(
                  "Bu pilot için telemetri penceresi indirilmedi.",
                  "Telemetry window is not available for this driver."
                )}
                <div className="text-[10px] text-slate-400 font-normal mt-1">
                  {pick(
                    "Üstteki başka bir pilotu seçebilirsin.",
                    "Select another driver from the tower."
                  )}
                </div>
              </div>
            </div>
          )}
          <svg viewBox="0 0 260 238" className="w-full max-w-[220px] overflow-visible">
            {Array.from({ length: 24 }).map((_, i) => {
              const angle = -135 + (i / 23) * 270;
              const p = polarToCartesian(cx, cy, 108, angle);
              const lit = i / 23 <= rpmRatio;
              const color = i >= 18 ? "#A855F7" : i >= 12 ? "#EF4444" : "#22C55E";
              return (
                <circle
                  key={i}
                  cx={p.x}
                  cy={p.y}
                  r={lit ? 3.2 : 2.3}
                  fill={lit ? color : "rgba(255,255,255,0.12)"}
                />
              );
            })}
            <path
              d={arcPath(cx, cy, 88, -150, -30)}
              fill="none"
              stroke="rgba(255,255,255,0.08)"
              strokeWidth={14}
              strokeLinecap="round"
            />
            <path
              d={arcPath(cx, cy, 88, 30, 150)}
              fill="none"
              stroke="rgba(255,255,255,0.08)"
              strokeWidth={14}
              strokeLinecap="round"
            />
            {throttle > 0 && (
              <path
                d={arcPath(cx, cy, 88, -150, -150 + throttleSpan)}
                fill="none"
                stroke="#0EA5E9"
                strokeWidth={14}
                strokeLinecap="round"
              />
            )}
            {brake > 0 && (
              <path
                d={arcPath(cx, cy, 88, 150 - brakeSpan, 150)}
                fill="none"
                stroke="#EF4444"
                strokeWidth={14}
                strokeLinecap="round"
              />
            )}
            <text
              x={cx}
              y={cy - 10}
              fill="#F8FAFC"
              fontSize="44"
              fontWeight="700"
              textAnchor="middle"
              className="font-mono f1-tabular"
            >
              {speed}
            </text>
            <text
              x={cx}
              y={cy + 8}
              fill="#94A3B8"
              fontSize="10"
              fontWeight="600"
              letterSpacing="0.2em"
              textAnchor="middle"
            >
              {pick("KM/S", "KMH")}
            </text>
            <text
              x={cx}
              y={cy + 30}
              fill="#E2E8F0"
              fontSize="15"
              fontWeight="600"
              textAnchor="middle"
              className="font-mono f1-tabular"
            >
              {rpm}
            </text>
            <text
              x={cx}
              y={cy + 43}
              fill="#64748B"
              fontSize="9"
              letterSpacing="0.18em"
              textAnchor="middle"
            >
              RPM
            </text>
            <rect
              x={cx - 24}
              y={cy + 55}
              width="48"
              height="18"
              rx="9"
              fill={drsActive ? "rgba(16,185,129,0.22)" : "rgba(255,255,255,0.06)"}
              stroke={drsActive ? "#10B981" : "rgba(255,255,255,0.16)"}
            />
            <text
              x={cx}
              y={cy + 67.5}
              fill={drsActive ? "#34D399" : "#64748B"}
              fontSize="9.5"
              fontWeight="700"
              letterSpacing="0.16em"
              textAnchor="middle"
            >
              DRS
            </text>
            <text
              x={cx}
              y={cy + 92}
              fill="#F8FAFC"
              fontSize="12"
              fontWeight="700"
              letterSpacing="0.12em"
              textAnchor="middle"
              className="font-mono f1-tabular"
            >
              {pick("VİTES", "GEAR")} {gear === 0 ? "N" : gear}
            </text>
          </svg>
        </div>

        <div className="space-y-2 pt-2 border-t border-white/10">
          {[0, 1, 2].map((idx) => {
            const val = sectorTimes[idx];
            const col = sectorColor(idx, val);
            return (
              <div key={idx} className="space-y-0.5">
                <div className="flex items-center justify-between text-[10.5px]">
                  <span className="text-slate-400 font-semibold">{pick("SEKTÖR", "SECTOR")} {idx + 1}</span>
                  <span className="font-mono f1-tabular font-semibold" style={{ color: val ? col : "#64748B" }}>
                    {formatSectorTime(val)}
                  </span>
                </div>
                <div
                  className="h-1 rounded-full"
                  style={{ backgroundColor: val ? col : "rgba(255,255,255,0.08)" }}
                />
              </div>
            );
          })}
          <div className="flex items-center justify-between pt-1.5 text-[11px]">
            <span className="text-slate-400">{pick("En İyi Tur", "Best Lap")}</span>
            <span className="font-mono f1-tabular font-bold text-emerald-400">
              {formatLapTime(bestLapSec)}
            </span>
          </div>
        </div>

        <div className="bg-[#0B0E14] rounded-lg p-2.5 border border-white/10 space-y-1.5">
          <div className="flex items-center justify-between text-[10px] font-bold text-amber-400 uppercase tracking-wider">
            <span className="flex items-center gap-1">
              <Timer className="w-3 h-3" /> {pick("Pit Geçmişi", "Pit History")}
            </span>
            <span className="font-mono text-slate-400">
              {drvPits.length} {isEn ? (drvPits.length === 1 ? "Stop" : "Stops") : "Pit"}
            </span>
          </div>
          {drvPits.length === 0 ? (
            <div className="text-[10.5px] text-slate-500">
              {pick("Kayıtlı pit stop yok.", "No recorded pit stops.")}
            </div>
          ) : (
            <div className="space-y-1">
              {drvPits.map((p) => (
                <div
                  key={`${p.lap}-${p.stop_number}`}
                  className="flex items-center justify-between text-[10.5px] font-mono f1-tabular"
                >
                  <span className="text-slate-300">
                    {lapTag(p.lap)} {compoundLetter(p.old_compound)}→{compoundLetter(p.new_compound)}
                  </span>
                  <span className="text-amber-300 font-bold">
                    {p.pit_loss_sec != null ? `${p.pit_loss_sec.toFixed(1)}s` : "--"}
                    {p.est_stationary_sec != null && (
                      <span className="text-slate-500 font-normal ml-1">
                        (~{p.est_stationary_sec.toFixed(1)}s)
                      </span>
                    )}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        {sparkLaps.length >= 2 && (
          <div className="bg-[#0B0E14] rounded-lg p-2.5 border border-white/10">
            <div className="text-[9.5px] font-bold text-slate-400 uppercase tracking-wider mb-1">
              {pick(`Son ${sparkLaps.length} Tur Temposu`, `Last ${sparkLaps.length} Laps Pace`)}
            </div>
            <svg viewBox="0 0 218 40" className="w-full h-10">
              <polyline fill="none" stroke="#38BDF8" strokeWidth="1.8" points={sparkPoints} />
            </svg>
          </div>
        )}
      </div>

      <button
        type="button"
        onClick={() => {
          setBattleRival(selectedDriver === "VER" ? "LEC" : "VER");
          setActiveTab("battle");
        }}
        className="w-full py-2.5 rounded-xl bg-[#E10600] text-white font-bold text-xs tracking-wider uppercase flex items-center justify-center gap-2 f1-battle-pulse border border-red-300/50 shrink-0"
      >
        <Swords className="w-4 h-4" />
        {pick("Kapışma Moduna Geç", "Enter Battle Mode")}
      </button>
    </section>
  );
}
