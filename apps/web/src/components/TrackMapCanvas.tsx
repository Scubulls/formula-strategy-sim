"use client";

import { Compass, Crosshair, RotateCcw, Tag, Wind, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";
import type { LiveFrames } from "@/lib/liveFrame";
import { pitRejoin } from "@/lib/pitRejoin";
import { useRaceStore, type LabelMode } from "@/store/useRaceStore";
import type {
  ContinuationFlagType,
  DriverInfo,
  PitStopRecord,
  RaceCalibration,
  SimulationResponse,
  TrackResponse,
  WeatherSample,
} from "@/types/api";

interface TrackMapCanvasProps {
  track: TrackResponse | null;
  drivers: DriverInfo[];
  positions: Record<string, number>;
  live: LiveFrames;
  calibration: RaceCalibration | null;
  pits: PitStopRecord[];
  weather: WeatherSample | null;
  currentLap: number;
  totalLaps: number;
  simulation: SimulationResponse | null;
  ghostEnabled: boolean;
  continuationFlag?: ContinuationFlagType | null;
  continuationFlagCause?: string | null;
  isSimContinuationActive?: boolean;
  /** Cars on the map still belong to an earlier moment. */
  positionsPending?: boolean;
}

interface LabelBox {
  driver: string;
  dotX: number;
  dotY: number;
  lx: number;
  ly: number;
  color: string;
  selected: boolean;
}

function resolveLabelCollisions(boxes: LabelBox[], w: number, h: number): void {
  const pillW = 38;
  const pillH = 17;
  for (let iter = 0; iter < 16; iter++) {
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i];
        const b = boxes[j];
        const dx = b.lx - a.lx;
        const dy = b.ly - a.ly;
        const overlapX = pillW + 6 - Math.abs(dx);
        const overlapY = pillH + 5 - Math.abs(dy);
        if (overlapX > 0 && overlapY > 0) {
          const pushX = (dx >= 0 ? overlapX : -overlapX) * 0.5;
          const pushY = (dy >= 0 ? overlapY : -overlapY) * 0.5;
          if (Math.abs(pushX) < Math.abs(pushY)) {
            if (!a.selected) a.lx -= pushX;
            if (!b.selected) b.lx += pushX;
          } else {
            if (!a.selected) a.ly -= pushY;
            if (!b.selected) b.ly += pushY;
          }
        }
      }
    }
    for (const box of boxes) {
      box.lx = Math.max(28, Math.min(w - 28, box.lx));
      box.ly = Math.max(20, Math.min(h - 20, box.ly));
    }
  }
}

export function TrackMapCanvas({
  track,
  drivers,
  positions,
  live,
  calibration,
  pits,
  weather,
  currentLap,
  totalLaps,
  simulation,
  ghostEnabled,
  continuationFlag,
  continuationFlagCause,
  isSimContinuationActive,
  positionsPending,
}: TrackMapCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const { selectedDriver, setSelectedDriver, labelMode, setLabelMode } = useRaceStore();
  const { locale, pick } = useI18n();

  const [zoom, setZoom] = useState(1.0);
  const [followSelected, setFollowSelected] = useState(false);
  const [showRejoin, setShowRejoin] = useState(true);

  const [size, setSize] = useState({ w: 0, h: 0 });

  // Redraw whenever the panel changes size, also while the replay is paused.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const measure = () => {
      const w = container.clientWidth;
      const h = container.clientHeight;
      setSize((prev) => (prev.w === w && prev.h === h ? prev : { w, h }));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  const smoothLabelsRef = useRef<Map<string, { lx: number; ly: number }>>(new Map());
  const driverMetaRef = useRef<Record<string, { color: string; pos: number }>>({});

  useEffect(() => {
    const map: Record<string, { color: string; pos: number }> = {};
    for (const d of drivers) {
      map[d.driver] = { color: d.team_color || "#94A3B8", pos: positions[d.driver] ?? 99 };
    }
    driverMetaRef.current = map;
  }, [drivers, positions]);

  // The still part of the map (track, pit lane, corners), kept until something in its key changes.
  const stillRef = useRef<{ canvas: HTMLCanvasElement; key: unknown[] } | null>(null);

  const draw = () => {
    const canvas = canvasRef.current;
    const { w, h } = size;
    if (!canvas || w === 0 || h === 0) return;
    const { samples: samplesByDriver, trails: trailsByDriver } = live.current;

    const dpr = window.devicePixelRatio || 1;
    const pxW = Math.max(1, Math.floor(w * dpr));
    const pxH = Math.max(1, Math.floor(h * dpr));
    // Setting the size, even to the same value, makes the browser build a new canvas
    if (canvas.width !== pxW) canvas.width = pxW;
    if (canvas.height !== pxH) canvas.height = pxH;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!track || track.points.length < 2) return;

    const pad = 44;
    const viewScale = Math.min(w - pad * 2, h - pad * 2) * zoom;
    const centerNormX =
      followSelected && samplesByDriver[selectedDriver]
        ? samplesByDriver[selectedDriver].norm_x
        : 0.5;
    const centerNormY =
      followSelected && samplesByDriver[selectedDriver]
        ? samplesByDriver[selectedDriver].norm_y
        : 0.5;

    const toScreen = (nx: number, ny: number): [number, number] => [
      w * 0.5 + (nx - centerNormX) * viewScale,
      h * 0.5 - (ny - centerNormY) * viewScale,
    ];

    const pts = track.points;

    const activePitNow = pits.some((p) => p.lap === currentLap);

    const drawStill = (ctx: CanvasRenderingContext2D) => {
      ctx.strokeStyle = "rgba(255,255,255,0.025)";
      ctx.lineWidth = 1;
      for (let gx = 0; gx < w; gx += 48) {
        ctx.beginPath();
        ctx.moveTo(gx, 0);
        ctx.lineTo(gx, h);
        ctx.stroke();
      }
      for (let gy = 0; gy < h; gy += 48) {
        ctx.beginPath();
        ctx.moveTo(0, gy);
        ctx.lineTo(w, gy);
        ctx.stroke();
      }

      ctx.save();
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      pts.forEach((p, idx) => {
        const [sx, sy] = toScreen(p.norm_x, p.norm_y);
        if (idx === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      });
      ctx.closePath();
      ctx.strokeStyle = "rgba(255,255,255,0.12)";
      ctx.lineWidth = Math.max(12, 16 * zoom);
      ctx.stroke();
      ctx.strokeStyle = "#1E2534";
      ctx.lineWidth = Math.max(9, 12 * zoom);
      ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255,0.22)";
      ctx.lineWidth = 1.4;
      ctx.stroke();

      ctx.strokeStyle = "#10B981";
      ctx.lineWidth = 3;
      ctx.setLineDash([6, 5]);
      let inDrs = false;
      ctx.beginPath();
      pts.forEach((p) => {
        const [sx, sy] = toScreen(p.norm_x, p.norm_y);
        if (p.drs_active) {
          if (!inDrs) {
            ctx.moveTo(sx, sy);
            inDrs = true;
          } else {
            ctx.lineTo(sx, sy);
          }
        } else {
          inDrs = false;
        }
      });
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();

      if (track.pit_lane) {
        const pl = track.pit_lane;
        const [teX, teY] = toScreen(pl.track_entry.norm_x, pl.track_entry.norm_y);
        const [inX, inY] = toScreen(pl.entry.norm_x, pl.entry.norm_y);
        const [bxX, bxY] = toScreen(pl.box.norm_x, pl.box.norm_y);
        const [exX, exY] = toScreen(pl.exit.norm_x, pl.exit.norm_y);
        const [txX, txY] = toScreen(pl.track_exit.norm_x, pl.track_exit.norm_y);

        ctx.save();
        ctx.strokeStyle = activePitNow ? "#FBBF24" : "rgba(251,191,36,0.65)";
        ctx.lineWidth = activePitNow ? 3.5 : 2.5;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(teX, teY);
        ctx.lineTo(inX, inY);
        ctx.lineTo(bxX, bxY);
        ctx.lineTo(exX, exY);
        ctx.lineTo(txX, txY);
        ctx.stroke();
        ctx.setLineDash([]);

        const drawPitBadge = (px: number, py: number, label: string, highlight = false) => {
          ctx.fillStyle = highlight ? "#F59E0B" : "#1E293B";
          ctx.strokeStyle = "#F59E0B";
          ctx.lineWidth = 1.2;
          const bw = label.length * 5.6 + 10;
          ctx.beginPath();
          ctx.roundRect(px - bw / 2, py - 8, bw, 15, 4);
          ctx.fill();
          ctx.stroke();
          ctx.font = "700 8px var(--font-mono), monospace";
          ctx.fillStyle = highlight ? "#0B0E14" : "#FDE68A";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(label, px, py);
        };
        drawPitBadge(inX, inY + 14, pick("PİT GİRİŞ", "PIT IN"));
        drawPitBadge(
          bxX,
          bxY - 14,
          activePitNow ? pick("PİT BOX • AKTİF", "PIT BOX • ACTIVE") : pick("PİT BOX", "PIT BOX"),
          activePitNow
        );
        drawPitBadge(exX, exY + 14, pick("PİT ÇIKIŞ", "PIT EXIT"));
        ctx.restore();
      }

      const [sfX, sfY] = toScreen(pts[0].norm_x, pts[0].norm_y);
      ctx.save();
      ctx.fillStyle = "#FFFFFF";
      ctx.strokeStyle = "#E10600";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(sfX, sfY, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();

      if (labelMode !== "minimal") {
        ctx.save();
        ctx.font = "600 8.5px var(--font-mono), monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const seenCorners = new Set<number>();
        for (const c of track.corners) {
          if (seenCorners.has(c.number)) continue;
          seenCorners.add(c.number);
          const [cx, cy] = toScreen(c.norm_x, c.norm_y);
          ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
          ctx.strokeStyle = "rgba(255,255,255,0.16)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(cx, cy - 11, 7.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = "#94A3B8";
          ctx.fillText(String(c.number).padStart(2, "0"), cx, cy - 10.5);
        }
        ctx.restore();
      }
    };

    if (followSelected) {
      // The view moves with the car, so nothing stands still
      ctx.save();
      drawStill(ctx);
      ctx.restore();
    } else {
      const key = [track, w, h, dpr, zoom, labelMode, locale, activePitNow];
      let still = stillRef.current;
      if (!still || still.key.some((v, i) => v !== key[i])) {
        const layer = still?.canvas ?? document.createElement("canvas");
        layer.width = pxW;
        layer.height = pxH;
        const layerCtx = layer.getContext("2d");
        if (!layerCtx) return;
        layerCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        drawStill(layerCtx);
        still = { canvas: layer, key };
        stillRef.current = still;
      }
      ctx.drawImage(still.canvas, 0, 0, pxW / dpr, pxH / dpr);
    }

    ctx.save();
    const selTrail = trailsByDriver[selectedDriver];
    if (selTrail && selTrail.length > 1) {
      for (let i = 1; i < selTrail.length; i++) {
        const [x0, y0] = toScreen(selTrail[i - 1].x, selTrail[i - 1].y);
        const [x1, y1] = toScreen(selTrail[i].x, selTrail[i].y);
        const alpha = i / selTrail.length;
        ctx.strokeStyle =
          selTrail[i].brake > 0
            ? `rgba(239,68,68,${alpha * 0.9})`
            : `rgba(14,165,233,${alpha * 0.9})`;
        ctx.lineWidth = 4.2 * alpha + 1.5;
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.stroke();
      }
    }

    const allSamples = Object.values(samplesByDriver);
    const shouldShowLabel = (drv: string): boolean => {
      if (drv === selectedDriver) return true;
      if (labelMode === "minimal") return false;
      if (labelMode === "all") return true;
      const meta = driverMetaRef.current[drv];
      return Boolean(meta && meta.pos <= 5);
    };

    const boxes: LabelBox[] = [];
    for (const sample of allSamples) {
      const [sx, sy] = toScreen(sample.norm_x, sample.norm_y);
      const isSel = sample.driver === selectedDriver;
      const meta = driverMetaRef.current[sample.driver];
      if (shouldShowLabel(sample.driver)) {
        const vx = sx - w * 0.5;
        const vy = sy - h * 0.5;
        const vLen = Math.hypot(vx, vy) || 1;
        boxes.push({
          driver: sample.driver,
          dotX: sx,
          dotY: sy,
          lx: sx + (vx / vLen) * (isSel ? 28 : 22),
          ly: sy + (vy / vLen) * (isSel ? 28 : 22),
          color: meta?.color || "#94A3B8",
          selected: isSel,
        });
      }
    }

    resolveLabelCollisions(boxes, w, h);

    for (const box of boxes) {
      const prev = smoothLabelsRef.current.get(box.driver);
      if (prev && Math.hypot(prev.lx - box.lx, prev.ly - box.ly) < 120) {
        box.lx = prev.lx + (box.lx - prev.lx) * 0.22;
        box.ly = prev.ly + (box.ly - prev.ly) * 0.22;
      }
      smoothLabelsRef.current.set(box.driver, { lx: box.lx, ly: box.ly });
    }

    if (
      ghostEnabled &&
      simulation &&
      simulation.ghost_samples.length > 0 &&
      samplesByDriver[simulation.focus_driver]
    ) {
      const ghostFocus = simulation.focus_driver;
      const gLap =
        simulation.ghost_samples.find((g) => g.lap === currentLap) ||
        simulation.ghost_samples[simulation.ghost_samples.length - 1];
      const deltaSec = gLap?.delta_sec ?? 0;
      const fracDelta = -deltaSec / 85.0;
      const actualSample = samplesByDriver[ghostFocus];
      let bestIdx = 0;
      let bestD = Infinity;
      for (let i = 0; i < pts.length; i++) {
        const dx = pts[i].norm_x - actualSample.norm_x;
        const dy = pts[i].norm_y - actualSample.norm_y;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD) {
          bestD = d2;
          bestIdx = i;
        }
      }
      const ghostIdx = (bestIdx + Math.round(fracDelta * pts.length) + pts.length * 10) % pts.length;
      const gp = pts[ghostIdx];
      const [gx, gy] = toScreen(gp.norm_x, gp.norm_y);

      ctx.save();
      ctx.strokeStyle = "#10B981";
      ctx.lineWidth = 2.5;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.arc(gx, gy, 11, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "rgba(16,185,129,0.28)";
      ctx.fill();
      ctx.restore();
    }

    for (const sample of allSamples) {
      const [sx, sy] = toScreen(sample.norm_x, sample.norm_y);
      const isSel = sample.driver === selectedDriver;
      const color = driverMetaRef.current[sample.driver]?.color || "#94A3B8";
      if (isSel) {
        const grad = ctx.createRadialGradient(sx, sy, 4, sx, sy, 22);
        grad.addColorStop(0, `${color}AA`);
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(sx, sy, 22, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.fillStyle = color;
      ctx.strokeStyle = isSel ? "#FFFFFF" : "#0B0E14";
      ctx.lineWidth = isSel ? 2.5 : 1.4;
      ctx.beginPath();
      ctx.arc(sx, sy, isSel ? 7 : 4.6, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    const orderedBoxes = [...boxes].sort((a, b) => Number(a.selected) - Number(b.selected));
    for (const box of orderedBoxes) {
      ctx.strokeStyle = box.selected ? "rgba(255,255,255,0.7)" : "rgba(255,255,255,0.26)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(box.dotX, box.dotY);
      ctx.lineTo(box.lx, box.ly);
      ctx.stroke();

      const pillW = box.selected ? 40 : 32;
      const pillH = box.selected ? 18 : 14;
      ctx.fillStyle = box.selected ? "#FFFFFF" : "rgba(15, 23, 42, 0.9)";
      ctx.strokeStyle = box.selected ? "#FFFFFF" : box.color;
      ctx.lineWidth = box.selected ? 1.5 : 1;
      ctx.beginPath();
      ctx.roundRect(box.lx - pillW / 2, box.ly - pillH / 2, pillW, pillH, 5);
      ctx.fill();
      ctx.stroke();

      ctx.font = box.selected
        ? "700 10px var(--font-display), sans-serif"
        : "700 8.5px var(--font-display), sans-serif";
      ctx.fillStyle = box.selected ? "#0B0E14" : "#F1F5F9";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(box.driver, box.lx, box.ly + 0.5);
    }

    // Live Pit Rejoin Ghost Marker ("PIT ÇIKIŞ")
    const rejoinMarker = showRejoin
      ? pitRejoin(track, samplesByDriver, selectedDriver, calibration)
      : null;
    if (rejoinMarker) {
      const [rx, ry] = toScreen(rejoinMarker.norm_x, rejoinMarker.norm_y);
      const rc = rejoinMarker.isCleanAir ? "#22D3EE" : "#F97316";
      ctx.save();
      ctx.strokeStyle = rc;
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.arc(rx, ry, 11, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = rc;
      ctx.beginPath();
      ctx.arc(rx, ry, 4, 0, Math.PI * 2);
      ctx.fill();

      const tagText = rejoinMarker.isCleanAir
        ? pick("PIT ÇIKIŞ • TEMİZ", "PIT REJOIN • CLEAN")
        : `${pick("PIT ÇIKIŞ", "PIT REJOIN")} • ${rejoinMarker.nearestRival ?? pick("TRAFİK", "TRAFFIC")}`;
      ctx.font = "700 8px ui-monospace, monospace";
      const tw = ctx.measureText(tagText).width + 10;
      ctx.fillStyle = "rgba(11,14,20,0.92)";
      ctx.strokeStyle = rc;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(rx - tw / 2, ry - 26, tw, 13, 4);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = rc;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(tagText, rx, ry - 19.5);
      ctx.restore();
    }
    ctx.restore();
  };
  const drawRef = useRef(draw);

  useEffect(() => {
    drawRef.current = draw;
    draw();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    size,
    track,
    positions,
    live,
    calibration,
    pits,
    selectedDriver,
    zoom,
    followSelected,
    simulation,
    ghostEnabled,
    currentLap,
    labelMode,
    showRejoin,
    locale,
  ]);

  // While playing, the cars move without React.
  useEffect(() => live.subscribe(() => drawRef.current()), [live]);

  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!canvasRef.current || !containerRef.current || !track) return;
    const samplesByDriver = live.current.samples;
    const rect = canvasRef.current.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const w = containerRef.current.clientWidth;
    const h = containerRef.current.clientHeight;
    const viewScale = Math.min(w - 88, h - 88) * zoom;
    const cx =
      followSelected && samplesByDriver[selectedDriver]
        ? samplesByDriver[selectedDriver].norm_x
        : 0.5;
    const cy =
      followSelected && samplesByDriver[selectedDriver]
        ? samplesByDriver[selectedDriver].norm_y
        : 0.5;

    let closest: string | null = null;
    let bestD = 22;
    for (const s of Object.values(samplesByDriver)) {
      const sx = w * 0.5 + (s.norm_x - cx) * viewScale;
      const sy = h * 0.5 - (s.norm_y - cy) * viewScale;
      const d = Math.hypot(mx - sx, my - sy);
      if (d < bestD) {
        bestD = d;
        closest = s.driver;
      }
    }
    if (closest) setSelectedDriver(closest);
  };

  const cycleLabelMode = () => {
    const order: LabelMode[] = ["smart", "all", "minimal"];
    setLabelMode(order[(order.indexOf(labelMode) + 1) % order.length]);
  };

  return (
    <div ref={containerRef} className="relative flex-1 bg-[#0B0E14] overflow-hidden lg:min-h-[420px]">
      <canvas
        ref={canvasRef}
        onClick={handleCanvasClick}
        className="w-full h-full block cursor-crosshair"
      />

      {positionsPending && (
        <div
          role="status"
          className="absolute top-12 left-1/2 -translate-x-1/2 z-10 px-3 py-1 rounded-full border border-white/15 bg-[#0F131C]/90 text-[10px] font-bold text-slate-200 pointer-events-none whitespace-nowrap"
        >
          {pick("Araç konumları yükleniyor…", "Loading car positions…")}
        </div>
      )}

      {isSimContinuationActive && continuationFlag && (
        <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 flex items-center gap-2 px-3 py-1 rounded-full border shadow-lg backdrop-blur-md text-[10px] font-bold tracking-wider pointer-events-none bg-[#0F131C]/90 border-white/15">
          <span className="text-sky-300 font-mono">{pick("SİMÜLASYON", "SIMULATION")}</span>
          <span className="text-slate-600">|</span>
          <span
            className={
              continuationFlag === "RED"
                ? "text-red-400"
                : continuationFlag === "SC"
                ? "text-orange-400"
                : continuationFlag === "VSC"
                ? "text-amber-300"
                : continuationFlag === "YELLOW"
                ? "text-yellow-300"
                : "text-emerald-400"
            }
          >
            {continuationFlag === "RED"
              ? pick("KIRMIZI BAYRAK", "RED FLAG")
              : continuationFlag === "SC"
              ? pick("GÜVENLİK ARACI (SC)", "SAFETY CAR (SC)")
              : continuationFlag === "VSC"
              ? pick("SANAL GÜVENLİK ARACI (VSC)", "VIRTUAL SAFETY CAR (VSC)")
              : continuationFlag === "YELLOW"
              ? pick("SARI BAYRAK", "YELLOW FLAG")
              : pick("YEŞİL BAYRAK", "GREEN FLAG")}
          </span>
          {continuationFlagCause && continuationFlag !== "GREEN" && (
            <span className="hidden md:inline font-normal text-slate-300 truncate max-w-[260px]">
              • {continuationFlagCause}
            </span>
          )}
        </div>
      )}

      <div className="absolute top-3 left-3 flex flex-col gap-2">
        <div className="f1-glass-panel rounded-lg p-2 flex flex-col items-center gap-1 w-12">
          <div className="relative w-8 h-8 flex items-center justify-center">
            <Compass className="w-7 h-7 text-slate-500" />
            <div
              className="absolute w-0.5 h-3.5 bg-[#E10600] rounded-full origin-bottom -top-0"
              style={{ transform: `translateY(2px) rotate(${weather?.wind_direction ?? 0}deg)` }}
            />
          </div>
          <span className="text-[9px] font-mono f1-tabular text-slate-300 flex items-center gap-0.5">
            <Wind className="w-2.5 h-2.5 text-sky-400" />
            {weather?.wind_speed != null ? weather.wind_speed.toFixed(1) : "--"}
          </span>
        </div>

        <button
          type="button"
          onClick={() => {
            setZoom(1.0);
            setFollowSelected(false);
          }}
          className="f1-glass-panel w-12 h-9 rounded-lg flex items-center justify-center text-slate-200 hover:text-white"
          title={pick("Görünümü Sıfırla", "Reset View")}
          aria-label={pick("Görünümü Sıfırla", "Reset View")}
        >
          <RotateCcw className="w-4 h-4" />
        </button>
      </div>

      <div className="absolute top-3 right-3 flex flex-col gap-2 items-end">
        <button
          type="button"
          onClick={cycleLabelMode}
          className="f1-glass-panel px-2.5 h-9 rounded-lg flex items-center gap-1.5 text-[10px] font-bold text-slate-200 hover:text-white"
          title={pick("Pilot Etiket Yoğunluğu", "Driver Label Density")}
        >
          <Tag className="w-3.5 h-3.5 text-sky-400" />
          {labelMode === "smart"
            ? pick("Etiket: Akıllı", "Labels: Smart")
            : labelMode === "all"
            ? pick("Etiket: Tümü", "Labels: All")
            : pick("Etiket: Sade", "Labels: Minimal")}
        </button>
        <button
          type="button"
          onClick={() => setShowRejoin((v) => !v)}
          className={`f1-glass-panel px-2.5 h-8 rounded-lg flex items-center gap-1.5 text-[9.5px] font-bold transition-colors ${
            showRejoin ? "text-cyan-300 border-cyan-400/50" : "text-slate-400"
          }`}
          title={pick("Canlı Pit Çıkış Hayalet Noktasını Göster/Gizle", "Toggle Live Pit Rejoin Ghost Marker")}
        >
          {showRejoin
            ? pick("Pit Çıkış: Açık", "Pit Rejoin: On")
            : pick("Pit Çıkış: Kapalı", "Pit Rejoin: Off")}
        </button>
        <button
          type="button"
          onClick={() => setFollowSelected((v) => !v)}
          className={`f1-glass-panel w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
            followSelected ? "text-[#E10600] border-[#E10600]/60" : "text-slate-200 hover:text-white"
          }`}
          title={pick("Seçili Pilotu Takip Et", "Follow Selected Driver")}
          aria-label={pick("Seçili Pilotu Takip Et", "Follow Selected Driver")}
        >
          <Crosshair className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={() => setZoom((z) => Math.min(3.0, z + 0.3))}
          className="f1-glass-panel w-9 h-9 rounded-lg flex items-center justify-center text-slate-200 hover:text-white"
          title={pick("Yakınlaştır", "Zoom In")}
          aria-label={pick("Yakınlaştır", "Zoom In")}
        >
          <ZoomIn className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={() => setZoom((z) => Math.max(0.8, z - 0.3))}
          className="f1-glass-panel w-9 h-9 rounded-lg flex items-center justify-center text-slate-200 hover:text-white"
          title={pick("Uzaklaştır", "Zoom Out")}
          aria-label={pick("Uzaklaştır", "Zoom Out")}
        >
          <ZoomOut className="w-4 h-4" />
        </button>
      </div>

      <div className="absolute bottom-3 left-3 f1-glass-panel rounded-lg px-3 py-1.5 hidden sm:flex items-center gap-3 text-[10px] text-slate-300">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-0.5 bg-[#10B981] inline-block" /> DRS
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-0.5 bg-amber-400 inline-block" /> {pick("PİT YOLU", "PIT LANE")}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-[#0EA5E9] inline-block" /> {pick("Gaz", "Throttle")}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-[#EF4444] inline-block" /> {pick("Fren", "Brake")}
        </span>
      </div>

      <div className="absolute bottom-3 right-3 bg-white text-[#0B0E14] rounded px-3 py-1.5 shadow-lg">
        <div className="text-[9px] font-bold tracking-wider text-[#E10600]">{pick("TUR", "LAP")}</div>
        <div className="text-xs font-mono f1-tabular font-bold">
          {currentLap}/{totalLaps}
        </div>
      </div>
    </div>
  );
}
