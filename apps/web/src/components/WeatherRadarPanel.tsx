"use client";

import {
  Cloud,
  CloudDrizzle,
  CloudLightning,
  CloudRain,
  CloudSun,
  Compass,
  Droplets,
  Flag,
  Gauge,
  MapPin,
  Sun,
  Thermometer,
  Timer,
  Wind,
} from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { SourceCredit } from "@/components/DataCredits";
import { compoundLetter, f1Api } from "@/lib/api";
import { compassDir, formatDateLocalized, useI18n } from "@/lib/i18n";
import type {
  PitStopRecord,
  RaceControlEvent,
  ReplayWindow,
  TrackResponse,
  WeatherRadarFrame,
  WeatherRadarResponse,
  WeatherSample,
} from "@/types/api";

interface WeatherRadarPanelProps {
  raceId: string;
  windowInfo: ReplayWindow | null;
  track: TrackResponse | null;
  weather: WeatherSample | null;
  weatherSamples: WeatherSample[];
  pits: PitStopRecord[];
  raceControl: RaceControlEvent[];
  currentLap: number;
  currentTimeSec: number;
}

function formatCoord(val: number, pos: string, neg: string): string {
  return `${Math.abs(val).toFixed(2)}°${val >= 0 ? pos : neg}`;
}

function bilerpGrid(grid: number[][], u: number, v: number): number {
  const rows = grid.length;
  const cols = rows > 0 ? grid[0].length : 0;
  if (rows === 0 || cols === 0) return 0;
  const gx = Math.max(0, Math.min(cols - 1, u * (cols - 1)));
  const gy = Math.max(0, Math.min(rows - 1, v * (rows - 1)));
  const x0 = Math.floor(gx);
  const y0 = Math.floor(gy);
  const x1 = Math.min(cols - 1, x0 + 1);
  const y1 = Math.min(rows - 1, y0 + 1);
  const tx = gx - x0;
  const ty = gy - y0;
  const q00 = grid[y0][x0] ?? 0;
  const q10 = grid[y0][x1] ?? 0;
  const q01 = grid[y1][x0] ?? 0;
  const q11 = grid[y1][x1] ?? 0;
  return (q00 * (1 - tx) + q10 * tx) * (1 - ty) + (q01 * (1 - tx) + q11 * tx) * ty;
}

function lerpNumber(a: number | null | undefined, b: number | null | undefined, t: number): number | null {
  if (a == null && b == null) return null;
  if (a == null) return b ?? null;
  if (b == null) return a;
  return a + (b - a) * t;
}

function rainColorRgba(mm: number): [number, number, number, number] {
  if (mm < 0.05) return [0, 0, 0, 0];
  if (mm < 0.3) {
    const f = (mm - 0.05) / 0.25;
    return [56, 189, 248, Math.round(70 + f * 95)]; // light cyan
  }
  if (mm < 1.0) {
    const f = (mm - 0.3) / 0.7;
    return [Math.round(56 - f * 54), Math.round(189 - f * 57), Math.round(248 - f * 49), Math.round(165 + f * 45)]; // sky -> royal blue
  }
  if (mm < 3.0) {
    const f = (mm - 1.0) / 2.0;
    return [Math.round(34 + f * 200), Math.round(197 - f * 18), Math.round(94 - f * 86), 218]; // emerald -> yellow
  }
  const f = Math.min(1, (mm - 3.0) / 3.0);
  return [Math.round(249 - f * 10), Math.round(115 - f * 47), Math.round(22 + f * 46), 232]; // orange -> red
}

function categoryStyle(category: string | undefined): {
  bg: string;
  text: string;
  border: string;
} {
  switch (category) {
    case "clear":
      return { bg: "bg-amber-500/15", text: "text-amber-300", border: "border-amber-400/30" };
    case "drizzle":
      return { bg: "bg-cyan-500/20", text: "text-cyan-300", border: "border-cyan-400/30" };
    case "rain":
      return { bg: "bg-sky-500/25", text: "text-sky-200", border: "border-sky-400/40" };
    case "storm":
      return { bg: "bg-red-500/25", text: "text-red-200", border: "border-red-400/40" };
    case "fog":
      return { bg: "bg-slate-400/20", text: "text-slate-200", border: "border-slate-400/30" };
    default:
      return { bg: "bg-slate-500/20", text: "text-slate-200", border: "border-white/15" };
  }
}

function ConditionIcon({ category, className }: { category: string | undefined; className?: string }) {
  switch (category) {
    case "clear":
      return <Sun className={className} />;
    case "drizzle":
      return <CloudDrizzle className={className} />;
    case "rain":
      return <CloudRain className={className} />;
    case "storm":
      return <CloudLightning className={className} />;
    case "cloudy":
      return <CloudSun className={className} />;
    default:
      return <Cloud className={className} />;
  }
}

export const WeatherRadarPanel = memo(function WeatherRadarPanel({
  raceId,
  windowInfo,
  track,
  weather,
  weatherSamples,
  pits,
  raceControl,
  currentLap,
  currentTimeSec,
}: WeatherRadarPanelProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const offscreenRef = useRef<HTMLCanvasElement | null>(null);
  const { locale, isEn, pick, lapTag, fmtPct } = useI18n();
  const [radar, setRadar] = useState<WeatherRadarResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [manualFrameIdx, setManualFrameIdx] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setManualFrameIdx(null);
    f1Api
      .getWeatherRadar(raceId)
      .then((res) => {
        if (active) setRadar(res);
      })
      .catch(() => {
        if (active) setRadar(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [raceId]);

  // Compute fractional frame index synchronized with race replay
  const autoFrameFloat = useMemo(() => {
    if (!radar || radar.frames.length === 0) return 0;
    const maxIdx = radar.frames.length - 1;
    const lightsOutIdx = Math.max(
      0,
      radar.frames.findIndex((f) => f.hour_utc >= radar.race_start_utc_hour)
    );
    if (!windowInfo) return lightsOutIdx;
    const elapsed = Math.max(0, currentTimeSec - windowInfo.race_start_sec);
    const dur = Math.max(1, windowInfo.race_end_sec - windowInfo.race_start_sec);
    const progress = Math.min(1, elapsed / dur);
    // Map full race span across ~2 hours starting at lights-out hour frame
    const hoursElapsed = progress * Math.min(2.2, Math.max(1.0, maxIdx - lightsOutIdx));
    // In steps of half a minute: every new value draws the whole rain field again
    const frame = Math.round((lightsOutIdx + hoursElapsed) * 100) / 100;
    return Math.min(maxIdx, Math.max(0, frame));
  }, [radar, windowInfo, currentTimeSec]);

  const effectiveFrameFloat = manualFrameIdx != null ? manualFrameIdx : autoFrameFloat;
  const idx0 = radar ? Math.min(radar.frames.length - 1, Math.max(0, Math.floor(effectiveFrameFloat))) : 0;
  const idx1 = radar ? Math.min(radar.frames.length - 1, idx0 + 1) : 0;
  const blend = effectiveFrameFloat - idx0;

  const frameA: WeatherRadarFrame | null = radar?.frames[idx0] ?? null;
  const frameB: WeatherRadarFrame | null = radar?.frames[idx1] ?? frameA;

  // Interpolated meteorological readouts
  const blended = useMemo(() => {
    if (!frameA || !frameB) return null;
    return {
      cloudPct: lerpNumber(frameA.center.cloud_cover_pct, frameB.center.cloud_cover_pct, blend),
      rainMm: lerpNumber(frameA.center.precipitation_mm, frameB.center.precipitation_mm, blend),
      tempC: lerpNumber(frameA.center.temp_c, frameB.center.temp_c, blend),
      humidityPct: lerpNumber(frameA.center.humidity_pct, frameB.center.humidity_pct, blend),
      dewPointC: lerpNumber(frameA.center.dew_point_c, frameB.center.dew_point_c, blend),
      pressureHpa: lerpNumber(frameA.center.pressure_hpa, frameB.center.pressure_hpa, blend),
      windKmh: lerpNumber(frameA.center.wind_speed_kmh, frameB.center.wind_speed_kmh, blend),
      gustKmh: lerpNumber(frameA.center.wind_gusts_kmh, frameB.center.wind_gusts_kmh, blend),
      windDeg: lerpNumber(frameA.center.wind_direction_deg, frameB.center.wind_direction_deg, blend),
    };
  }, [frameA, frameB, blend]);

  // Prefer live FIA trackside sensor where available, enrich with Open-Meteo ERA5
  const airTemp = weather?.air_temp ?? blended?.tempC ?? null;
  const trackTemp = weather?.track_temp ?? null;
  const humidity = weather?.humidity ?? blended?.humidityPct ?? null;
  const pressure = weather?.pressure ?? blended?.pressureHpa ?? null;
  const windKmh = weather?.wind_speed != null ? weather.wind_speed * 3.6 : (blended?.windKmh ?? null);
  const windDirDeg = weather?.wind_direction ?? blended?.windDeg ?? 0;
  const rainMm = blended?.rainMm ?? (weather?.rainfall ? 0.5 : 0);
  const cloudPct = blended?.cloudPct ?? null;
  const isRainingNow = Boolean(weather?.rainfall) || (rainMm != null && rainMm >= 0.08);
  const activeFrame = blend > 0.5 ? frameB : frameA;
  const catStyle = categoryStyle(activeFrame?.category);

  // Render real 5x5 Open-Meteo spatial grid onto radar canvas (bilinear interpolation)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = 262;
    const h = 166;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    if (!offscreenRef.current) {
      offscreenRef.current = document.createElement("canvas");
      offscreenRef.current.width = 64;
      offscreenRef.current.height = 42;
    }
    const off = offscreenRef.current;
    const offCtx = off.getContext("2d");

    // Precompute real interpolated spatial field for current frame blend
    if (offCtx && frameA && frameB) {
      const gw = off.width;
      const gh = off.height;
      const img = offCtx.createImageData(gw, gh);
      const data = img.data;
      for (let py = 0; py < gh; py++) {
        const v = py / (gh - 1); // 0 = North, 1 = South
        for (let px = 0; px < gw; px++) {
          const u = px / (gw - 1); // 0 = West, 1 = East
          const ccA = bilerpGrid(frameA.grid_cloud_pct, u, v);
          const ccB = bilerpGrid(frameB.grid_cloud_pct, u, v);
          const cc = ccA + (ccB - ccA) * blend;

          const rnA = bilerpGrid(frameA.grid_rain_mm, u, v);
          const rnB = bilerpGrid(frameB.grid_rain_mm, u, v);
          const rn = rnA + (rnB - rnA) * blend;

          // Base real cloud cover layer (slate-white)
          let r = 180;
          let g = 196;
          let b = 216;
          let a = cc > 8 ? Math.round(((cc - 8) / 92) * 110) : 0;

          // Overlay Doppler rain intensity layer strictly from real mm/h data
          const [rr, rg, rb, ra] = rainColorRgba(rn);
          if (ra > 0) {
            const af = ra / 255;
            r = Math.round(r * (1 - af) + rr * af);
            g = Math.round(g * (1 - af) + rg * af);
            b = Math.round(b * (1 - af) + rb * af);
            a = Math.min(240, Math.max(a, ra));
          }

          const i = (py * gw + px) * 4;
          data[i] = r;
          data[i + 1] = g;
          data[i + 2] = b;
          data[i + 3] = a;
        }
      }
      offCtx.putImageData(img, 0, 0);
    } else if (offCtx) {
      offCtx.clearRect(0, 0, off.width, off.height);
    }

    // Wind vector arrow: meteorological direction = where wind comes FROM -> arrow points +180°
    const toRad = (((windDirDeg + 180) - 90) * Math.PI) / 180;

    let rafId = 0;
    const draw = (now: number) => {
      ctx.clearRect(0, 0, w, h);

      // Deep meteorological radar slate background
      const bg = ctx.createRadialGradient(w / 2, h / 2, 10, w / 2, h / 2, Math.max(w, h) * 0.65);
      bg.addColorStop(0, "#0E1726");
      bg.addColorStop(1, "#070B12");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);

      // Draw real spatial cloud & Doppler rain heatmap
      if (frameA && frameB) {
        ctx.save();
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(off, 0, 0, w, h);
        ctx.restore();
      }

      // Range rings (10 km and 22 km)
      ctx.strokeStyle = "rgba(148,163,184,0.22)";
      ctx.lineWidth = 1;
      for (const r of [36, 72]) {
        ctx.beginPath();
        ctx.arc(w / 2, h / 2, r, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(w / 2, 6);
      ctx.lineTo(w / 2, h - 6);
      ctx.moveTo(6, h / 2);
      ctx.lineTo(w - 6, h / 2);
      ctx.stroke();
      ctx.setLineDash([]);

      // Distance labels
      ctx.font = "600 8px ui-monospace, monospace";
      ctx.fillStyle = "rgba(203,213,225,0.55)";
      ctx.fillText("10 km", w / 2 + 26, h / 2 - 22);
      ctx.fillText(`${radar?.radius_km ?? 22} km`, w / 2 + 52, h / 2 - 50);

      // Cardinal compass letters (localized)
      ctx.font = "700 8.5px ui-monospace, monospace";
      ctx.fillStyle = "rgba(226,232,240,0.7)";
      ctx.textAlign = "center";
      ctx.fillText(isEn ? "N" : "K", w / 2, 11);
      ctx.fillText(isEn ? "S" : "G", w / 2, h - 4);
      ctx.textAlign = "left";
      ctx.fillText(isEn ? "W" : "B", 5, h / 2 + 3);
      ctx.textAlign = "right";
      ctx.fillText(isEn ? "E" : "D", w - 5, h / 2 + 3);
      ctx.textAlign = "left";

      // Subtle rotating radar sweep beam
      const sweep = (now * 0.0009) % (Math.PI * 2);
      ctx.strokeStyle = "rgba(56,189,248,0.28)";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(w / 2, h / 2);
      ctx.lineTo(w / 2 + Math.cos(sweep) * 90, h / 2 + Math.sin(sweep) * 90);
      ctx.stroke();

      // Real circuit outline centered in radar
      if (track && track.points.length > 2) {
        const padX = 88;
        const padY = 50;
        ctx.strokeStyle = "rgba(15,23,42,0.85)";
        ctx.lineWidth = 4;
        ctx.beginPath();
        track.points.forEach((p, idx) => {
          const sx = p.norm_x * (w - padX * 2) + padX;
          const sy = (1 - p.norm_y) * (h - padY * 2) + padY;
          if (idx === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        });
        ctx.closePath();
        ctx.stroke();

        ctx.strokeStyle = "#F8FAFC";
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }

      // Wind direction arrow (top-right inside radar)
      const ax = w - 24;
      const ay = 26;
      ctx.fillStyle = "rgba(11,14,20,0.65)";
      ctx.beginPath();
      ctx.arc(ax, ay, 13, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.18)";
      ctx.lineWidth = 1;
      ctx.stroke();

      const x0 = ax - Math.cos(toRad) * 8;
      const y0 = ay - Math.sin(toRad) * 8;
      const x1 = ax + Math.cos(toRad) * 8;
      const y1 = ay + Math.sin(toRad) * 8;
      ctx.strokeStyle = "#34D399";
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
      // Arrowhead
      ctx.fillStyle = "#34D399";
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x1 - Math.cos(toRad - 0.5) * 4.5, y1 - Math.sin(toRad - 0.5) * 4.5);
      ctx.lineTo(x1 - Math.cos(toRad + 0.5) * 4.5, y1 - Math.sin(toRad + 0.5) * 4.5);
      ctx.closePath();
      ctx.fill();

      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafId);
  }, [frameA, frameB, blend, track, windDirDeg, radar?.radius_km, isEn]);

  // Build real race-long temperature & rain sparkline geometry
  const timeline = radar?.trackside_timeline?.length ? radar.trackside_timeline : weatherSamples;
  const spark = useMemo(() => {
    if (!timeline || timeline.length < 2) return null;
    const sw = 246;
    const sh = 50;
    const tMin = timeline[0].session_time_sec;
    const tMax = Math.max(tMin + 1, timeline[timeline.length - 1].session_time_sec);
    const temps = timeline
      .flatMap((p) => [p.air_temp, p.track_temp])
      .filter((v): v is number => v != null && Number.isFinite(v));
    if (temps.length === 0) return null;
    const vMin = Math.floor(Math.min(...temps) - 1.5);
    const vMax = Math.ceil(Math.max(...temps) + 1.5);
    const vSpan = Math.max(1, vMax - vMin);

    const sx = (t: number) => ((t - tMin) / (tMax - tMin)) * sw;
    const sy = (v: number) => sh - 4 - ((v - vMin) / vSpan) * (sh - 8);

    const trackPts = timeline
      .filter((p) => p.track_temp != null)
      .map((p) => `${sx(p.session_time_sec).toFixed(2)},${sy(p.track_temp as number).toFixed(2)}`)
      .join(" ");
    const airPts = timeline
      .filter((p) => p.air_temp != null)
      .map((p) => `${sx(p.session_time_sec).toFixed(2)},${sy(p.air_temp as number).toFixed(2)}`)
      .join(" ");
    const rainBars = timeline
      .filter((p) => p.rainfall)
      .map((p) => sx(p.session_time_sec));
    const playheadX = Math.max(0, Math.min(sw, sx(currentTimeSec)));

    return { sw, sh, vMin, vMax, trackPts, airPts, rainBars, playheadX };
  }, [timeline, currentTimeSec]);

  const recentPits = pits
    .filter((p) => p.lap <= currentLap + 1)
    .slice(-5)
    .reverse();

  const recentEvents = raceControl
    .filter((ev) =>
      ev.session_time_sec != null
        ? ev.session_time_sec <= currentTimeSec
        : (ev.lap ?? 0) <= currentLap
    )
    .slice(-5)
    .reverse();

  return (
    <aside className="order-5 w-full lg:order-none lg:w-[286px] bg-[#0F131C]/95 border-l border-white/10 flex flex-col shrink-0 lg:overflow-y-auto p-3 space-y-2.5">
      {/* Real Historical Weather Radar Card */}
      <div className="bg-[#131722] rounded-xl border border-white/10 overflow-hidden">
        {/* Header */}
        <div className="px-3 py-2 border-b border-white/10 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[10px] font-bold tracking-wider uppercase text-slate-100 flex items-center gap-1.5">
              <CloudRain className="w-3.5 h-3.5 text-sky-400 shrink-0" />
              <span className="truncate">{pick("Hava Radarı", "Weather Radar")}</span>
            </div>
            {radar && (
              <div className="text-[8.5px] text-slate-400 flex items-center gap-1 truncate mt-0.5 font-mono">
                <MapPin className="w-2.5 h-2.5 text-[#E10600] shrink-0" />
                <span className="truncate">{isEn ? radar.circuit_name_en : radar.circuit_name}</span>
              </div>
            )}
          </div>
          <span
            className={`text-[8.5px] font-bold px-2 py-0.5 rounded-full border shrink-0 flex items-center gap-1 ${catStyle.bg} ${catStyle.text} ${catStyle.border}`}
          >
            <ConditionIcon category={activeFrame?.category} className="w-2.5 h-2.5" />
            {loading
              ? pick("YÜKLENİYOR", "LOADING")
              : activeFrame
              ? isEn ? activeFrame.condition_en : activeFrame.condition_tr
              : isRainingNow
              ? pick("YAĞIŞLI", "WET")
              : pick("KURU", "DRY")}
          </span>
        </div>

        {/* Date / Coordinates bar */}
        {radar && (
          <div className="px-2.5 py-1 bg-[#0B0E14] border-b border-white/[0.06] flex items-center justify-between text-[8.5px] font-mono text-slate-400">
            <span>
              {formatDateLocalized(radar.race_date, locale)} • {activeFrame?.time_local ?? "--:--"} {radar.tz_label}
            </span>
            <span>
              {formatCoord(radar.lat, pick("K", "N"), pick("G", "S"))},{" "}
              {formatCoord(radar.lon, pick("D", "E"), pick("B", "W"))}
            </span>
          </div>
        )}

        {/* Spatial Radar Canvas */}
        <div className="relative">
          <canvas ref={canvasRef} className="w-full h-[166px] block" />
          {/* Bottom legend strip */}
          <div className="absolute bottom-1 left-1.5 right-1.5 flex items-center justify-between pointer-events-none">
            <div className="flex items-center gap-1 bg-black/60 backdrop-blur-sm px-1.5 py-0.5 rounded text-[7.5px] font-mono text-slate-300">
              <span className="inline-block w-2 h-2 rounded-sm bg-slate-300/60" />
              <span>{pick("Bulut", "Cloud")}</span>
              <span className="ml-1 inline-block w-8 h-1.5 rounded-sm bg-gradient-to-r from-sky-400 via-emerald-400 to-red-500" />
              <span>{pick("mm/sa", "mm/h")}</span>
            </div>
            <span
              className={`px-1.5 py-0.5 rounded text-[7.5px] font-bold font-mono backdrop-blur-sm ${
                radar?.is_live_archive
                  ? "bg-emerald-500/25 text-emerald-200"
                  : "bg-amber-500/25 text-amber-200"
              }`}
            >
              {radar?.is_live_archive ? "ERA5 + FIA" : pick("FIA SENSÖR", "FIA SENSOR")}
            </span>
          </div>
        </div>

        {radar?.is_live_archive && (
          <div className="px-2.5 py-1 border-t border-white/[0.06]">
            <SourceCredit source="openmeteo" note={pick("ızgara yumuşatıldı", "grid smoothed")} />
          </div>
        )}

        {/* Hourly scrubbing pills */}
        {radar && radar.frames.length > 0 && (
          <div className="px-2 py-1.5 bg-[#0B0E14] border-t border-white/[0.06] flex items-center gap-1 overflow-x-auto">
            <button
              type="button"
              onClick={() => setManualFrameIdx(null)}
              className={`px-1.5 py-0.5 rounded text-[8.5px] font-bold shrink-0 transition ${
                manualFrameIdx === null
                  ? "bg-[#E10600] text-white"
                  : "bg-white/[0.05] text-slate-400 hover:text-white"
              }`}
            >
              {pick("Yarış", "Race")}
            </button>
            {radar.frames.map((f, i) => {
              const selected =
                manualFrameIdx === i || (manualFrameIdx === null && Math.round(autoFrameFloat) === i);
              const wet = (f.center.precipitation_mm ?? 0) >= 0.08;
              return (
                <button
                  key={f.hour_utc}
                  type="button"
                  onClick={() => setManualFrameIdx(i)}
                  className={`px-1.5 py-0.5 rounded font-mono text-[8.5px] shrink-0 flex items-center gap-0.5 transition ${
                    selected
                      ? "bg-sky-500/30 text-sky-200 border border-sky-400/50"
                      : "bg-white/[0.04] text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  {wet && <span className="w-1.5 h-1.5 rounded-full bg-sky-400 inline-block" />}
                  {f.time_local}
                </button>
              );
            })}
          </div>
        )}

        {/* 3x3 Real Meteorological Telemetry Grid */}
        <div className="grid grid-cols-3 border-t border-white/10 font-mono f1-tabular text-center divide-x divide-y divide-white/[0.07]">
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Thermometer className="w-2.5 h-2.5 text-sky-300" /> {pick("HAVA", "AIR")}
            </span>
            <strong className="text-[11px] text-slate-100">
              {airTemp != null ? `${airTemp.toFixed(1)}°` : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Thermometer className="w-2.5 h-2.5 text-amber-400" /> {pick("PİST", "TRACK")}
            </span>
            <strong className="text-[11px] text-amber-300">
              {trackTemp != null ? `${trackTemp.toFixed(1)}°` : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Droplets className="w-2.5 h-2.5 text-cyan-400" /> {pick("NEM", "HUM")}
            </span>
            <strong className="text-[11px] text-cyan-300">
              {humidity != null ? fmtPct(humidity, 0) : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 block">{pick("YAĞIŞ", "RAIN")}</span>
            <strong className={`text-[10.5px] ${isRainingNow ? "text-sky-300" : "text-emerald-300"}`}>
              {rainMm != null ? `${rainMm.toFixed(1)} mm` : "0.0 mm"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 block">{pick("BULUT", "CLOUD")}</span>
            <strong className="text-[10.5px] text-slate-200">
              {cloudPct != null ? fmtPct(cloudPct, 0) : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Gauge className="w-2.5 h-2.5 text-violet-300" /> {pick("BASINÇ", "PRESS")}
            </span>
            <strong className="text-[10px] text-violet-200">
              {pressure != null ? `${pressure.toFixed(0)} hPa` : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Wind className="w-2.5 h-2.5 text-emerald-400" /> {pick("RÜZGAR", "WIND")}
            </span>
            <strong className="text-[10px] text-emerald-300">
              {windKmh != null ? `${windKmh.toFixed(1)} km/h` : "--"}
            </strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 flex items-center justify-center gap-0.5">
              <Compass className="w-2.5 h-2.5 text-slate-400" /> {pick("YÖN", "DIR")}
            </span>
            <strong className="text-[10px] text-slate-200">{compassDir(windDirDeg, locale)}</strong>
          </div>
          <div className="py-1.5 px-1">
            <span className="text-[8px] text-slate-500 block">{pick("HAMLE / ÇİĞ", "GUST / DEW")}</span>
            <strong className="text-[9.5px] text-slate-200">
              {blended?.gustKmh != null ? `${blended.gustKmh.toFixed(0)}` : "--"}/
              {blended?.dewPointC != null ? `${blended.dewPointC.toFixed(0)}°` : "--"}
            </strong>
          </div>
        </div>

        {/* Real Race-Long Trackside Temp & Rain Sparkline */}
        {spark && (
          <div className="px-2.5 pt-1.5 pb-2 border-t border-white/[0.08] bg-[#0B0E14]/80">
            <div className="flex items-center justify-between text-[8px] font-mono text-slate-400 mb-1">
              <span className="flex items-center gap-2">
                <span className="text-amber-300">● {pick("Pist", "Track")}</span>
                <span className="text-sky-300">● {pick("Hava", "Air")}</span>
                {spark.rainBars.length > 0 && (
                  <span className="text-cyan-300">▮ {pick("Yağış", "Rain")}</span>
                )}
              </span>
              <span>
                {spark.vMin}°–{spark.vMax}°C
              </span>
            </div>
            <svg viewBox={`0 0 ${spark.sw} ${spark.sh}`} className="w-full h-[50px] block">
              {spark.rainBars.map((rx, i) => (
                <rect
                  key={i}
                  x={rx.toFixed(2)}
                  y="0"
                  width="3.5"
                  height={spark.sh}
                  fill="rgba(56,189,248,0.22)"
                />
              ))}
              {spark.airPts && (
                <polyline
                  fill="none"
                  stroke="#38BDF8"
                  strokeWidth="1.5"
                  points={spark.airPts}
                />
              )}
              {spark.trackPts && (
                <polyline
                  fill="none"
                  stroke="#F59E0B"
                  strokeWidth="1.7"
                  points={spark.trackPts}
                />
              )}
              <line
                x1={spark.playheadX.toFixed(2)}
                x2={spark.playheadX.toFixed(2)}
                y1="0"
                y2={spark.sh}
                stroke="#E10600"
                strokeWidth="1.3"
                strokeDasharray="2 2"
              />
            </svg>
            {radar?.trackside_summary && (
              <div className="mt-1 flex items-center justify-between text-[8px] font-mono text-slate-500">
                <span>
                  {radar.trackside_summary.sample_count} {pick("FIA ölçümü", "FIA samples")}
                </span>
                <span>
                  {pick("Yağışlı", "Wet")}: {fmtPct(radar.trackside_summary.rain_pct, 0)}
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Live Pit Stops Feed */}
      <div className="bg-[#131722] rounded-xl border border-white/10 p-2.5 space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-bold tracking-wider uppercase text-slate-200 flex items-center gap-1.5">
            <Timer className="w-3.5 h-3.5 text-amber-400" /> {pick("Son Pit Stoplar", "Recent Pit Stops")}
          </span>
          <span className="text-[9px] font-mono text-slate-500">
            {pick("Son", "Top")} {recentPits.length}
          </span>
        </div>
        {recentPits.length === 0 ? (
          <p className="text-[10.5px] text-slate-500">
            {pick("Bu turda henüz pit stop yok.", "No pit stops up to this lap.")}
          </p>
        ) : (
          <div className="space-y-1">
            {recentPits.map((p, idx) => (
              <div
                key={`${p.driver}-${p.lap}-${idx}`}
                className="flex items-center justify-between bg-[#0B0E14] rounded-lg px-2 py-1 border border-white/[0.06] text-[10px] font-mono f1-tabular"
              >
                <div className="flex items-center gap-1.5">
                  <span className="text-slate-500">{lapTag(p.lap)}</span>
                  <strong className="text-white font-sans">{p.driver}</strong>
                  <span className="text-slate-400 text-[9px]">
                    {compoundLetter(p.old_compound)}→{compoundLetter(p.new_compound)}
                  </span>
                </div>
                <span className="text-amber-300 font-bold">
                  {p.pit_loss_sec != null ? `${p.pit_loss_sec.toFixed(1)}s` : "--"}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Race Control Events */}
      <div className="bg-[#131722] rounded-xl border border-white/10 p-2.5 space-y-1.5 flex-1 min-h-0">
        <span className="text-[10px] font-bold tracking-wider uppercase text-slate-200 flex items-center gap-1.5">
          <Flag className="w-3.5 h-3.5 text-[#E10600]" /> {pick("Yarış Kontrol", "Race Control")}
        </span>
        <div className="space-y-1 max-h-44 overflow-y-auto pr-1">
          {recentEvents.length === 0 ? (
            <p className="text-[10.5px] text-slate-500">{pick("Mesaj yok.", "No messages.")}</p>
          ) : (
            recentEvents.map((ev, i) => (
              <div
                key={i}
                className="bg-[#0B0E14] rounded-lg px-2 py-1 border border-white/[0.05] text-[9.5px]"
              >
                <div className="flex items-center justify-between font-mono text-[8.5px] text-amber-300 font-bold">
                  <span>{ev.flag || ev.category || pick("BİLGİ", "INFO")}</span>
                  <span className="text-slate-500">{ev.lap ? lapTag(ev.lap) : ""}</span>
                </div>
                <div className="text-slate-300 leading-snug mt-0.5">{ev.message}</div>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
});
