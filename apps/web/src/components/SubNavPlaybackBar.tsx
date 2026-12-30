"use client";

import { CloudRain, Eye, EyeOff, Pause, Play, Radio, RotateCcw, Sparkles, Wifi, X } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { ReplayWindow } from "@/types/api";

interface SubNavPlaybackBarProps {
  windowInfo: ReplayWindow | null;
  displayTimeSec: number;
  currentLap: number;
  /** Game Mode: the furthest moment reached. The bar must not hint at the real finish time. */
  gameReachedSec: number | null;
  onSeek: (t: number) => void;
}

const SPEEDS = [1, 5, 15, 30];

function formatClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`
    : `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

export function SubNavPlaybackBar({
  windowInfo,
  displayTimeSec,
  currentLap,
  gameReachedSec,
  onSeek,
}: SubNavPlaybackBarProps) {
  const {
    isPlaying,
    togglePlaying,
    playbackSpeed,
    setPlaybackSpeed,
    activeSimulation,
    activeContinuation,
    setActiveContinuation,
    setContinuationModalOpen,
    ghostEnabled,
    setGhostEnabled,
    activeTab,
    raceCenterMode,
    setRaceCenterMode,
    radarOpen,
    setRadarOpen,
  } = useRaceStore();
  const { pick, lapTag } = useI18n();

  const start = windowInfo?.race_start_sec ?? 0;
  const inGame = gameReachedSec != null;
  const end = inGame
    ? Math.max(windowInfo?.race_end_sec ?? 0, gameReachedSec)
    : activeContinuation
    ? Math.max(windowInfo?.race_end_sec ?? 0, activeContinuation.simulated_finish_time_sec)
    : (windowInfo?.race_end_sec ?? 5400);
  const elapsed = Math.max(0, displayTimeSec - start);
  const duration = Math.max(1, end - start);
  const approxLap = currentLap;
  const inSimZone =
    activeContinuation != null && displayTimeSec > activeContinuation.handoff_time_sec;
  const estimatedPositions =
    !inSimZone &&
    windowInfo?.is_partial_telemetry === true &&
    (displayTimeSec > windowInfo.telemetry_max_sec || displayTimeSec < windowInfo.telemetry_min_sec - 1);

  if (activeTab !== "tracker") {
    return null;
  }

  return (
    <div className="min-h-11 flex-wrap md:flex-nowrap py-1.5 md:py-0 bg-[#F8FAFC] text-[#0B0E14] flex items-center justify-between px-3 sm:px-4 border-b border-slate-300/80 shrink-0 text-xs gap-3">
      {/* Unified Race Center Mode Switch */}
      <div className="flex items-center gap-1 bg-slate-200 p-0.5 rounded-lg shrink-0">
        <button
          type="button"
          onClick={() => setRaceCenterMode("replay")}
          className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[10.5px] font-bold tracking-wider transition-all ${
            raceCenterMode === "replay"
              ? "bg-[#0B0E14] text-white shadow"
              : "text-slate-700 hover:bg-slate-300/70"
          }`}
        >
          <Radio className="w-3 h-3" /> {pick("YARIŞ HARİTASI", "REPLAY MAP")}
        </button>
        <button
          type="button"
          onClick={() => setRaceCenterMode("live")}
          className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[10.5px] font-bold tracking-wider transition-all ${
            raceCenterMode === "live"
              ? "bg-[#E10600] text-white shadow"
              : "text-slate-700 hover:bg-slate-300/70"
          }`}
        >
          <Wifi className="w-3 h-3" /> {pick("CANLI OPENF1", "LIVE OPENF1")}
        </button>
      </div>

      {/* Replay Scrubber (only visible in Replay mode) */}
      {raceCenterMode === "replay" ? (
        <>
          <div className="order-last flex w-full items-center gap-2 md:order-none md:w-auto md:flex-1 max-w-3xl">
            <button
              type="button"
              onClick={togglePlaying}
              className="w-7 h-7 rounded-full bg-[#0B0E14] text-white flex items-center justify-center hover:bg-[#E10600] transition-colors shrink-0"
              aria-label={isPlaying ? pick("Duraklat", "Pause") : pick("Oynat", "Play")}
            >
              {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5 ml-0.5" />}
            </button>

            <button
              type="button"
              onClick={() => onSeek(start)}
              className="p-1.5 rounded hover:bg-slate-200 text-slate-700 shrink-0"
              title={pick("Starta Dön", "Reset to Start")}
              aria-label={pick("Starta Dön", "Reset to Start")}
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>

            <span className="text-[11px] font-mono f1-tabular font-bold text-[#E10600] shrink-0">
              {lapTag(approxLap)}/{windowInfo?.total_laps ?? "--"}
            </span>

            <span className="font-mono f1-tabular text-[11px] font-semibold w-12 text-right shrink-0">
              {formatClock(elapsed)}
            </span>

            <input
              type="range"
              aria-label={pick("Yarış zamanı", "Race time")}
              aria-valuetext={`${lapTag(currentLap)}, ${formatClock(elapsed)}`}
              min={start}
              max={end}
              step={0.5}
              value={Math.min(end, Math.max(start, displayTimeSec))}
              onChange={(e) => onSeek(parseFloat(e.target.value))}
              className="flex-1 accent-[#E10600] cursor-pointer h-1.5 bg-slate-300 rounded-lg"
            />

            <span className="font-mono f1-tabular text-[11px] text-slate-500 w-12 shrink-0 hidden sm:inline">
              {formatClock(duration)}
            </span>
            <button
              type="button"
              onClick={() => setPlaybackSpeed(SPEEDS[(SPEEDS.indexOf(playbackSpeed) + 1) % SPEEDS.length])}
              aria-label={pick(`Hız ${playbackSpeed}x, değiştir`, `Speed ${playbackSpeed}x, change`)}
              className="sm:hidden h-7 w-10 shrink-0 rounded bg-[#E10600] text-[11px] font-bold text-white"
            >
              {playbackSpeed}x
            </button>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <div className="hidden sm:flex items-center rounded bg-slate-200 p-0.5">
              {SPEEDS.map((spd) => (
                <button
                  key={spd}
                  type="button"
                  onClick={() => setPlaybackSpeed(spd)}
                  aria-pressed={playbackSpeed === spd}
                  className={`px-2 py-0.5 text-[10px] font-bold rounded transition-colors ${
                    playbackSpeed === spd
                      ? "bg-[#E10600] text-white"
                      : "text-slate-700 hover:bg-slate-300"
                  }`}
                >
                  {spd}x
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setContinuationModalOpen(true)}
              aria-label={pick("Devam simülasyonu", "Continue simulation")}
              className={`flex items-center gap-1 px-2 py-1 rounded text-[10px] font-bold border transition-colors ${
                activeContinuation
                  ? "bg-emerald-600 text-white border-emerald-600"
                  : "bg-[#0B0E14] text-white border-[#0B0E14] hover:bg-[#E10600] hover:border-[#E10600]"
              }`}
              title={inGame ? pick("Oyun ayarları", "Game settings") : pick(
                "Kalan turları lastik ömrü, pit ve bayrak ihtimalleriyle simüle et",
                "Simulate remaining laps with tyre life, pit strategy, and flag hazards"
              )}
            >
              <Sparkles className="w-3 h-3" />
              <span className="sm:hidden">{inGame ? pick("OYUN", "GAME") : pick("SİM", "SIM")}</span>
              <span className="hidden sm:inline md:hidden lg:inline">
                {activeContinuation
                  ? `${inGame ? pick("OYUN", "GAME") : pick("SİM", "SIM")}: ${lapTag(activeContinuation.from_lap)}→${lapTag(activeContinuation.total_laps)}`
                  : pick("DEVAM SİM", "CONTINUE SIM")}
              </span>
            </button>

            {activeContinuation && (
              <button
                type="button"
                onClick={() => setActiveContinuation(null)}
                className="p-1 rounded bg-slate-200 hover:bg-red-100 text-slate-700 hover:text-red-600"
                title={inGame ? pick("Oyundan çık", "Leave the game") : pick("Simülasyon devamını kapat", "Close race continuation")}
                aria-label={inGame ? pick("Oyundan çık", "Leave the game") : pick("Simülasyon devamını kapat", "Close race continuation")}
              >
                <X className="w-3 h-3" />
              </button>
            )}

            {estimatedPositions && (
              <span
                className="hidden md:inline px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300 text-[9px] font-bold tracking-wider whitespace-nowrap"
                title={pick(
                  "Bu bölümde ölçülmüş araç konumu yok. Konum ve hız, gerçek tur ve sektör sürelerinden hesaplanıyor.",
                  "No measured car positions here. Position and speed are worked out from real lap and sector times."
                )}
              >
                {pick("HESAPLANAN KONUM", "ESTIMATED POSITION")}
              </span>
            )}

            {inSimZone && (
              <span className="hidden xl:inline px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-800 border border-emerald-300 text-[9px] font-bold tracking-wider">
                {pick("SİMÜLASYON", "SIMULATION")}
              </span>
            )}

            {/* Its rain chart shows the whole race, so a game goes without */}
            {!inGame && (
              <button
                type="button"
                onClick={() => setRadarOpen(!radarOpen)}
                className={`flex items-center gap-1 px-2 py-1 rounded text-[10px] font-bold border transition-colors ${
                  radarOpen
                    ? "bg-sky-600 text-white border-sky-600"
                    : "bg-slate-200 text-slate-700 border-slate-300"
                }`}
                title={pick("Hava Radarı & Pit Akışını Aç/Kapat", "Toggle Weather Radar & Pit Feed")}
                aria-label={pick("Hava radarı", "Weather radar")}
                aria-pressed={radarOpen}
              >
                <CloudRain className="w-3 h-3" />
                <span className="hidden md:inline">RADAR</span>
              </button>
            )}

            {activeSimulation && (
              <button
                type="button"
                onClick={() => setGhostEnabled(!ghostEnabled)}
                className={`flex items-center gap-1 px-2 py-1 rounded text-[10px] font-bold uppercase tracking-wider transition-colors ${
                  ghostEnabled
                    ? "bg-emerald-600 text-white"
                    : "bg-slate-200 text-slate-700 hover:bg-slate-300"
                }`}
              >
                {ghostEnabled ? <Eye className="w-3 h-3" /> : <EyeOff className="w-3 h-3" />}
                {pick("HAYALET", "GHOST")}
              </button>
            )}
          </div>
        </>
      ) : (
        <div className="text-[11px] text-slate-600 font-medium hidden sm:block">
          {pick(
            "Gerçek zamanlı OpenF1 SSE zamanlama kulesi, FIA mini-sektörler, hava durumu & takım radyosu",
            "Real-time OpenF1 SSE timing tower, FIA mini-sectors, weather & playable team radio"
          )}
        </div>
      )}
    </div>
  );
}
