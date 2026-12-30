"use client";

import { Loader2, Swords } from "lucide-react";
import { memo, useEffect, useState } from "react";
import { compoundColor, f1Api, formatLapTime } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { BattleComparison, DriverInfo } from "@/types/api";

interface BattleModeViewProps {
  drivers: DriverInfo[];
}

export const BattleModeView = memo(function BattleModeView({ drivers }: BattleModeViewProps) {
  const {
    raceId,
    selectedDriver,
    setSelectedDriver,
    battleRival,
    setBattleRival,
    aiDrawerOpen,
  } = useRaceStore();
  const { pick } = useI18n();
  const [data, setData] = useState<BattleComparison | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const rawColorA = drivers.find((d) => d.driver === selectedDriver)?.team_color || "#3671C6";
  const rawColorB = drivers.find((d) => d.driver === battleRival)?.team_color || "#EF4444";

  // Ensure unmistakable visual contrast when comparing similar-colored teams (e.g. Red Bull vs AlphaTauri)
  const hexDist = (a: string, b: string): number => {
    const parse = (h: string) => {
      const c = h.replace("#", "");
      if (c.length !== 6) return [128, 128, 128];
      return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
    };
    const [r1, g1, b1] = parse(a);
    const [r2, g2, b2] = parse(b);
    return Math.hypot(r1 - r2, g1 - g2, b1 - b2);
  };
  const colorA = rawColorA;
  const colorB = hexDist(rawColorA, rawColorB) < 115 ? "#FACC15" : rawColorB;

  // Auto-select two distinct drivers that have telemetry coverage for this race
  useEffect(() => {
    if (drivers.length < 2) return;
    const withTel = drivers.filter((d) => d.has_telemetry !== false);
    const pool = withTel.length >= 2 ? withTel : drivers;
    const hasA = pool.some((d) => d.driver === selectedDriver);
    const hasB = pool.some((d) => d.driver === battleRival);

    const nextA = hasA ? selectedDriver : pool[0].driver;
    if (!hasA) setSelectedDriver(nextA);

    if (!hasB || battleRival === nextA) {
      const alt = pool.find((d) => d.driver !== nextA);
      if (alt) setBattleRival(alt.driver);
    }
  }, [drivers, raceId, selectedDriver, battleRival, setSelectedDriver, setBattleRival]);

  useEffect(() => {
    // An old comparison must never stay on screen under new names.
    setData(null);
    setError(null);
    setHoverIdx(null);
    if (!raceId || !selectedDriver || !battleRival) return;
    if (selectedDriver === battleRival) return;
    const drvA = drivers.find((d) => d.driver === selectedDriver);
    const drvB = drivers.find((d) => d.driver === battleRival);
    if (!drvA || !drvB) return;
    if (drvA.has_telemetry === false || drvB.has_telemetry === false) {
      setError("API 400");
      return;
    }
    let active = true;
    setLoading(true);
    f1Api
      .getBattle(raceId, selectedDriver, battleRival)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load battle data");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      setLoading(false);
    };
  }, [raceId, selectedDriver, battleRival, drivers, retryKey]);

  // The API answers 400/404 when a driver has no usable lap.
  const noComparison = error != null && /^API 40[04]\b/.test(error);
  const samples = data?.samples ?? [];
  const hoverSample = hoverIdx !== null && samples[hoverIdx] ? samples[hoverIdx] : null;

  const polyline = (
    values: number[],
    minV: number,
    maxV: number,
    w: number,
    h: number
  ): string => {
    if (values.length < 2) return "";
    const span = Math.max(maxV - minV, 1e-6);
    return values
      .map((v, i) => {
        const x = (i / (values.length - 1)) * w;
        const y = h - ((v - minV) / span) * (h - 14) - 7;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  };

  const handleSvgHover = (e: React.MouseEvent<SVGSVGElement>) => {
    if (samples.length < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const frac = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    setHoverIdx(Math.round(frac * (samples.length - 1)));
  };

  const minDelta = samples.length ? Math.min(-0.2, ...samples.map((s) => s.delta_t_sec)) : -1;
  const maxDelta = samples.length ? Math.max(0.2, ...samples.map((s) => s.delta_t_sec)) : 1;

  return (
    <div
      className={`flex-1 min-w-0 w-full overflow-y-auto overflow-x-hidden p-4 sm:p-5 space-y-4 transition-[padding] duration-200 ${
        aiDrawerOpen ? "lg:pr-[416px]" : ""
      }`}
    >
      {/* Header & Driver Selectors */}
      <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-[#E10600]/20 border border-[#E10600]/50 flex items-center justify-center text-[#E10600]">
            <Swords className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold tracking-wider uppercase">
              {pick("Bire Bir Kapışma Modu", "Head-to-Head Battle Mode")}
            </h2>
            <p className="text-xs text-slate-400">
              {pick(
                "Mesafeye hizalanmış en hızlı tur telemetri grafikleri + 20 segment Pist Hakimiyeti haritası.",
                "Distance-aligned fastest-lap telemetry traces + 20-segment Track Dominance map."
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="w-3 h-3 rounded-full" style={{ backgroundColor: colorA }} />
            <select
              value={selectedDriver}
              aria-label={pick("Birinci pilot", "First driver")}
              onChange={(e) => setSelectedDriver(e.target.value)}
              className="bg-[#0B0E14] border border-white/15 rounded px-3 py-1.5 text-sm font-bold"
            >
              {drivers.map((d) => (
                <option key={d.driver} value={d.driver} disabled={d.has_telemetry === false}>
                  {d.driver} — {d.team}
                  {d.has_telemetry === false ? pick(" (telemetri yok)", " (no telemetry)") : ""}
                </option>
              ))}
            </select>
          </div>
          <span className="text-xs font-bold text-slate-500">VS</span>
          <div className="flex items-center gap-2">
            <span className="w-3 h-3 rounded-full" style={{ backgroundColor: colorB }} />
            <select
              value={battleRival}
              aria-label={pick("İkinci pilot", "Second driver")}
              onChange={(e) => setBattleRival(e.target.value)}
              className="bg-[#0B0E14] border border-white/15 rounded px-3 py-1.5 text-sm font-bold"
            >
              {drivers.map((d) => (
                <option key={d.driver} value={d.driver} disabled={d.has_telemetry === false}>
                  {d.driver} — {d.team}
                  {d.has_telemetry === false ? pick(" (telemetri yok)", " (no telemetry)") : ""}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {loading && (
        <div className="f1-glass-panel rounded-xl p-12 flex items-center justify-center gap-3 text-slate-300">
          <Loader2 className="w-5 h-5 animate-spin text-[#E10600]" />
          {pick(
            "Senkronize telemetri karşılaştırması yükleniyor...",
            "Loading synchronized telemetry comparison..."
          )}
        </div>
      )}

      {error && (
        <div role="alert" className="f1-glass-panel rounded-xl p-6 text-center space-y-2">
          <p className="text-sm font-bold text-slate-100">
            {noComparison
              ? pick(
                  `${selectedDriver} ile ${battleRival} bu yarışta karşılaştırılamıyor`,
                  `${selectedDriver} and ${battleRival} cannot be compared in this race`
                )
              : pick("Karşılaştırma yüklenemedi", "Could not load the comparison")}
          </p>
          <p className="text-xs text-slate-400">
            {noComparison
              ? pick(
                  "Pilotlardan birinin ölçülmüş tam turu yok. Yukarıdan başka bir pilot seç.",
                  "One of the drivers has no complete measured lap. Choose another driver above."
                )
              : pick(
                  "API yanıt vermedi ya da bir hata oluştu.",
                  "The API did not answer, or something went wrong."
                )}
          </p>
          {!noComparison && (
            <button
              type="button"
              onClick={() => setRetryKey((k) => k + 1)}
              className="px-4 py-2 rounded bg-[#E10600] text-white text-xs font-bold"
            >
              {pick("Tekrar dene", "Try again")}
            </button>
          )}
        </div>
      )}

      {data && !loading && (
        <>
          {/* Summary KPI Cards */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[
              { info: data.driver_a, color: colorA, tag: pick("PİLOT A", "DRIVER A") },
              { info: data.driver_b, color: colorB, tag: pick("PİLOT B", "DRIVER B") },
            ].map(({ info, color, tag }) => (
              <div
                key={tag}
                className="f1-glass-panel rounded-xl p-4 border-l-4"
                style={{ borderLeftColor: color }}
              >
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-bold tracking-widest text-slate-400">
                    {tag} • {pick("TUR", "LAP")} {info.lap_number}
                  </span>
                  <span
                    className="text-[10px] font-bold px-2 py-0.5 rounded-full border"
                    style={{
                      borderColor: compoundColor(info.compound),
                      color: compoundColor(info.compound),
                    }}
                  >
                    {info.compound}
                  </span>
                </div>
                <div className="mt-1 flex items-baseline justify-between">
                  <span className="text-2xl font-bold">{info.driver}</span>
                  <span className="font-mono f1-tabular text-lg font-bold text-white">
                    {formatLapTime(info.lap_time_sec)}
                  </span>
                </div>
                <div className="text-[11px] font-mono f1-tabular text-slate-400 mt-1">
                  {pick("En Yüksek Hız", "Top Speed")}:{" "}
                  <strong className="text-slate-200">
                    {info.top_speed} {pick("km/s", "km/h")}
                  </strong>
                </div>
              </div>
            ))}

            <div className="f1-glass-panel rounded-xl p-4 flex flex-col justify-center">
              <div className="text-[10px] font-bold tracking-widest text-slate-400">
                {pick("EN HIZLI TUR FARKI", "FASTEST LAP GAP")}
              </div>
              <div className="text-2xl font-mono f1-tabular font-bold mt-1">
                {(data.driver_a.lap_time_sec - data.driver_b.lap_time_sec) >= 0 ? "+" : ""}
                {(data.driver_a.lap_time_sec - data.driver_b.lap_time_sec).toFixed(3)}s
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                {data.driver_a.lap_time_sec <= data.driver_b.lap_time_sec
                  ? pick(`${data.driver_a.driver} tempoda önde`, `${data.driver_a.driver} leads pace`)
                  : pick(`${data.driver_b.driver} tempoda önde`, `${data.driver_b.driver} leads pace`)}
                {hoverSample && (
                  <span className="ml-2 text-sky-300 font-mono">
                    @ {hoverSample.progress_pct.toFixed(0)}% (Δt{" "}
                    {hoverSample.delta_t_sec >= 0 ? "+" : ""}
                    {hoverSample.delta_t_sec.toFixed(2)}s)
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Synchronized Charts + Track Dominance Map */}
          <div
            className={`grid grid-cols-1 gap-4 min-w-0 ${
              aiDrawerOpen
                ? "2xl:grid-cols-[minmax(0,1fr)_310px]"
                : "xl:grid-cols-[minmax(0,1fr)_320px]"
            }`}
          >
            <div className="min-w-0 space-y-3.5">
              {/* Speed Trace */}
              <div className="f1-glass-panel rounded-xl p-4 min-w-0 overflow-hidden">
                <div className="flex items-center justify-between mb-2 text-xs gap-2">
                  <span className="font-bold tracking-wider uppercase text-slate-300">
                    {pick("Hız Grafiği (KM/S)", "Speed Trace (KM/H)")}
                  </span>
                  {hoverSample ? (
                    <span className="font-mono f1-tabular text-[11px]">
                      <span style={{ color: colorA }}>
                        {data.driver_a.driver}: {hoverSample.speed_a}
                      </span>{" "}
                      vs{" "}
                      <span style={{ color: colorB }}>
                        {data.driver_b.driver}: {hoverSample.speed_b}
                      </span>
                    </span>
                  ) : (
                    <span className="font-mono text-[10px] text-slate-500">
                      <span style={{ color: colorA }}>— {data.driver_a.driver}</span>{" "}
                      <span style={{ color: colorB }}>-- {data.driver_b.driver}</span>
                    </span>
                  )}
                </div>
                <div className="flex gap-2 items-stretch">
                  <div className="w-8 shrink-0 flex flex-col justify-between text-[9px] font-mono text-slate-500 text-right py-1">
                    <span>320</span>
                    <span>240</span>
                    <span>160</span>
                    <span>80</span>
                  </div>
                  <div className="flex-1 min-w-0">
                    <svg
                      viewBox="0 0 800 180"
                      preserveAspectRatio="none"
                      className="w-full h-52 cursor-crosshair block bg-[#0B0E14]/60 rounded-lg border border-white/[0.05]"
                      onMouseMove={handleSvgHover}
                      onMouseLeave={() => setHoverIdx(null)}
                    >
                      {[80, 160, 240, 320].map((spd) => {
                        const y = 180 - ((spd - 50) / 300) * 166 - 7;
                        return (
                          <line
                            key={spd}
                            x1="0"
                            y1={y}
                            x2="800"
                            y2={y}
                            stroke="rgba(255,255,255,0.07)"
                            vectorEffect="non-scaling-stroke"
                          />
                        );
                      })}
                      <polyline
                        fill="none"
                        stroke={colorA}
                        strokeWidth="2.2"
                        vectorEffect="non-scaling-stroke"
                        points={polyline(samples.map((s) => s.speed_a), 50, 350, 800, 180)}
                      />
                      <polyline
                        fill="none"
                        stroke={colorB}
                        strokeWidth="2.2"
                        strokeDasharray="6 3"
                        vectorEffect="non-scaling-stroke"
                        points={polyline(samples.map((s) => s.speed_b), 50, 350, 800, 180)}
                      />
                      {hoverIdx !== null && (
                        <line
                          x1={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y1="0"
                          x2={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y2="180"
                          stroke="rgba(255,255,255,0.55)"
                          strokeDasharray="3 3"
                          vectorEffect="non-scaling-stroke"
                        />
                      )}
                    </svg>
                  </div>
                </div>
              </div>

              {/* Throttle Trace */}
              <div className="f1-glass-panel rounded-xl p-4 min-w-0 overflow-hidden">
                <div className="flex items-center justify-between mb-2 text-xs gap-2">
                  <span className="font-bold tracking-wider uppercase text-slate-300">
                    {pick("Gaz (%)", "Throttle (%)")}
                  </span>
                  {hoverSample && (
                    <span className="font-mono f1-tabular text-[11px]">
                      {hoverSample.throttle_a}% vs {hoverSample.throttle_b}%
                    </span>
                  )}
                </div>
                <div className="flex gap-2 items-stretch">
                  <div className="w-8 shrink-0 flex flex-col justify-between text-[9px] font-mono text-slate-500 text-right py-1">
                    <span>100</span>
                    <span>50</span>
                    <span>0</span>
                  </div>
                  <div className="flex-1 min-w-0">
                    <svg
                      viewBox="0 0 800 100"
                      preserveAspectRatio="none"
                      className="w-full h-28 cursor-crosshair block bg-[#0B0E14]/60 rounded-lg border border-white/[0.05]"
                      onMouseMove={handleSvgHover}
                      onMouseLeave={() => setHoverIdx(null)}
                    >
                      {[0, 50, 100].map((v) => {
                        const y = 100 - (v / 100) * 86 - 7;
                        return (
                          <line
                            key={v}
                            x1="0"
                            y1={y}
                            x2="800"
                            y2={y}
                            stroke="rgba(255,255,255,0.06)"
                            vectorEffect="non-scaling-stroke"
                          />
                        );
                      })}
                      <polyline
                        fill="none"
                        stroke={colorA}
                        strokeWidth="2"
                        vectorEffect="non-scaling-stroke"
                        points={polyline(samples.map((s) => s.throttle_a), 0, 100, 800, 100)}
                      />
                      <polyline
                        fill="none"
                        stroke={colorB}
                        strokeWidth="2"
                        strokeDasharray="5 3"
                        vectorEffect="non-scaling-stroke"
                        points={polyline(samples.map((s) => s.throttle_b), 0, 100, 800, 100)}
                      />
                      {hoverIdx !== null && (
                        <line
                          x1={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y1="0"
                          x2={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y2="100"
                          stroke="rgba(255,255,255,0.55)"
                          strokeDasharray="3 3"
                          vectorEffect="non-scaling-stroke"
                        />
                      )}
                    </svg>
                  </div>
                </div>
              </div>

              {/* Cumulative Delta Time */}
              <div className="f1-glass-panel rounded-xl p-4 min-w-0 overflow-hidden">
                <div className="flex items-center justify-between mb-2 text-xs gap-2">
                  <span className="font-bold tracking-wider uppercase text-slate-300">
                    {pick("Kümülatif Zaman Farkı", "Cumulative Delta Time")} (Δt = {data.driver_a.driver} − {data.driver_b.driver})
                  </span>
                  <span className="text-[10px] text-slate-400 shrink-0">
                    {pick(
                      `0 altı = ${data.driver_a.driver} önde`,
                      `Below 0 = ${data.driver_a.driver} ahead`
                    )}
                  </span>
                </div>
                <div className="flex gap-2 items-stretch">
                  <div className="w-8 shrink-0 flex flex-col justify-between text-[9px] font-mono text-slate-500 text-right py-1">
                    <span>{maxDelta >= 0 ? `+${maxDelta.toFixed(1)}` : maxDelta.toFixed(1)}</span>
                    <span>0.0</span>
                    <span>{minDelta.toFixed(1)}</span>
                  </div>
                  <div className="flex-1 min-w-0">
                    <svg
                      viewBox="0 0 800 110"
                      preserveAspectRatio="none"
                      className="w-full h-32 cursor-crosshair block bg-[#0B0E14]/60 rounded-lg border border-white/[0.05]"
                      onMouseMove={handleSvgHover}
                      onMouseLeave={() => setHoverIdx(null)}
                    >
                      <line
                        x1="0"
                        y1={110 - ((0 - minDelta) / Math.max(maxDelta - minDelta, 1e-6)) * 96 - 7}
                        x2="800"
                        y2={110 - ((0 - minDelta) / Math.max(maxDelta - minDelta, 1e-6)) * 96 - 7}
                        stroke="rgba(255,255,255,0.28)"
                        strokeDasharray="4 4"
                        vectorEffect="non-scaling-stroke"
                      />
                      <polyline
                        fill="none"
                        stroke="#38BDF8"
                        strokeWidth="2.4"
                        vectorEffect="non-scaling-stroke"
                        points={polyline(
                          samples.map((s) => s.delta_t_sec),
                          minDelta,
                          maxDelta,
                          800,
                          110
                        )}
                      />
                      {hoverIdx !== null && (
                        <line
                          x1={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y1="0"
                          x2={(hoverIdx / Math.max(1, samples.length - 1)) * 800}
                          y2="110"
                          stroke="rgba(255,255,255,0.55)"
                          strokeDasharray="3 3"
                          vectorEffect="non-scaling-stroke"
                        />
                      )}
                    </svg>
                    <div className="flex justify-between text-[9px] font-mono text-slate-500 mt-1 px-0.5">
                      <span>0%</span>
                      <span>25%</span>
                      <span>50%</span>
                      <span>75%</span>
                      <span>100%</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Track Dominance Circuit Map */}
            <div className="f1-glass-panel rounded-xl p-4 flex flex-col justify-between min-w-0 overflow-hidden">
              <div>
                <h3 className="text-xs font-bold tracking-wider uppercase text-slate-300 mb-1">
                  {pick("Pist Hakimiyeti (20 Segment)", "Track Dominance (20 Segments)")}
                </h3>
                <p className="text-[11px] text-slate-400 mb-3">
                  {pick(
                    "Her segment ortalama hızı yüksek olan pilotun rengiyle boyanır. Noktayı görmek için grafiklerin üzerine gelin.",
                    "Segment colored by higher average speed. Hover charts to locate exact point."
                  )}
                </p>
              </div>

              <svg viewBox="0 0 320 320" className="w-full max-w-[280px] aspect-square mx-auto my-auto">
                {data.track_dominance.map((seg) => {
                  const ptsStr = seg.coords
                    .map((c) => `${(c.norm_x * 280 + 20).toFixed(1)},${((1 - c.norm_y) * 280 + 20).toFixed(1)}`)
                    .join(" ");
                  return (
                    <polyline
                      key={seg.segment}
                      points={ptsStr}
                      fill="none"
                      stroke={seg.leader === "A" ? colorA : colorB}
                      strokeWidth="9"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  );
                })}
                {hoverSample && (
                  <g>
                    <circle
                      cx={hoverSample.norm_x * 280 + 20}
                      cy={(1 - hoverSample.norm_y) * 280 + 20}
                      r="9"
                      fill="#FFFFFF"
                      stroke="#E10600"
                      strokeWidth="3"
                    />
                  </g>
                )}
              </svg>

              <div className="flex items-center justify-around pt-3 border-t border-white/10 text-xs font-bold">
                <span className="flex items-center gap-2">
                  <span className="w-3 h-3 rounded-full" style={{ backgroundColor: colorA }} />
                  {data.driver_a.driver} (
                  {data.track_dominance.filter((s) => s.leader === "A").length})
                </span>
                <span className="flex items-center gap-2">
                  <span className="w-3 h-3 rounded-full" style={{ backgroundColor: colorB }} />
                  {data.driver_b.driver} (
                  {data.track_dominance.filter((s) => s.leader === "B").length})
                </span>
              </div>
            </div>
          </div>

          {/* Corner-by-Corner Driving DNA Breakdown */}
          {data.corner_breakdown && data.corner_breakdown.length > 0 && (
            <div className="f1-glass-panel rounded-xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-bold tracking-wider uppercase text-white">
                    {pick(
                      `Viraj Bazlı Sürüş DNA Analizi (${data.corner_breakdown.length} Viraj)`,
                      `Corner-by-Corner Driving DNA (${data.corner_breakdown.length} Corners)`
                    )}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {pick(
                      "Her viraj için apex minimum hızı, frenaj başlangıcı, gaza geçiş noktası ve saniye farkı.",
                      "Apex minimum speed, braking point, throttle pickup, and time delta per corner."
                    )}
                  </p>
                </div>
                <div className="flex items-center gap-3 text-[10.5px] font-bold">
                  <span style={{ color: colorA }}>
                    {data.driver_a.driver}: {data.corner_breakdown.filter((c) => c.winner === "A").length}{" "}
                    {pick("viraj", "corners")}
                  </span>
                  <span style={{ color: colorB }}>
                    {data.driver_b.driver}: {data.corner_breakdown.filter((c) => c.winner === "B").length}{" "}
                    {pick("viraj", "corners")}
                  </span>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-[11px] font-mono f1-tabular">
                  <thead className="text-[9.5px] text-slate-400 border-b border-white/10">
                    <tr>
                      <th className="py-1.5 text-left">{pick("VİRAJ", "CORNER")}</th>
                      <th className="py-1.5 text-right" style={{ color: colorA }}>
                        {data.driver_a.driver} APEX
                      </th>
                      <th className="py-1.5 text-right" style={{ color: colorB }}>
                        {data.driver_b.driver} APEX
                      </th>
                      <th className="py-1.5 text-right">{pick("HIZ FARKI", "SPEED Δ")}</th>
                      <th className="py-1.5 text-center">{pick("FREN (%)", "BRAKE (%)")}</th>
                      <th className="py-1.5 text-center">{pick("GAZA GEÇİŞ (%)", "THROTTLE (%)")}</th>
                      <th className="py-1.5 text-right">{pick("Δ SÜRE", "TIME Δ")}</th>
                      <th className="py-1.5 text-center">{pick("KAZANAN", "WINNER")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {data.corner_breakdown.map((c) => (
                      <tr key={c.corner_number} className="hover:bg-white/[0.04]">
                        <td className="py-1.5 font-bold text-white">T{c.corner_number}</td>
                        <td className="py-1.5 text-right text-slate-200">{c.min_speed_a.toFixed(1)}</td>
                        <td className="py-1.5 text-right text-slate-200">{c.min_speed_b.toFixed(1)}</td>
                        <td
                          className={`py-1.5 text-right font-bold ${
                            c.speed_delta_kmh > 0
                              ? "text-emerald-300"
                              : c.speed_delta_kmh < 0
                              ? "text-red-300"
                              : "text-slate-400"
                          }`}
                        >
                          {c.speed_delta_kmh > 0 ? "+" : ""}
                          {c.speed_delta_kmh.toFixed(1)} {pick("km/s", "km/h")}
                        </td>
                        <td className="py-1.5 text-center text-slate-400">
                          {c.brake_pct_a.toFixed(1)} / {c.brake_pct_b.toFixed(1)}
                        </td>
                        <td className="py-1.5 text-center text-slate-400">
                          {c.throttle_pickup_pct_a.toFixed(1)} / {c.throttle_pickup_pct_b.toFixed(1)}
                        </td>
                        <td
                          className={`py-1.5 text-right font-bold ${
                            c.time_delta_sec < 0
                              ? "text-emerald-300"
                              : c.time_delta_sec > 0
                              ? "text-amber-300"
                              : "text-slate-400"
                          }`}
                        >
                          {c.time_delta_sec > 0 ? "+" : ""}
                          {(c.time_delta_sec * 1000).toFixed(0)} ms
                        </td>
                        <td className="py-1.5 text-center">
                          <span
                            className="px-2 py-0.5 rounded-full text-[9px] font-bold text-[#0B0E14]"
                            style={{
                              backgroundColor:
                                c.winner === "A" ? colorA : c.winner === "B" ? colorB : "#64748B",
                            }}
                          >
                            {c.winner === "A"
                              ? data.driver_a.driver
                              : c.winner === "B"
                              ? data.driver_b.driver
                              : pick("EŞİT", "TIE")}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
});
