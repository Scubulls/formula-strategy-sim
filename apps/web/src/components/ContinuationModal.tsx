"use client";

import {
  AlertTriangle,
  CloudRain,
  Flag,
  Gamepad2,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Timer,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Modal } from "@/components/Modal";
import { compoundColor, compoundLetter, f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type {
  ContinuationFlagMode,
  ContinuationRequest,
  ContinuationResponse,
  ContinuationWeatherMode,
  DriverInfo,
  ReplayWindow,
} from "@/types/api";

interface ContinuationModalProps {
  windowInfo: ReplayWindow | null;
  currentLap: number;
  drivers: DriverInfo[];
  /** Last lap each driver completed in the real race. */
  lastLapByDriver: Record<string, number>;
  /** False while a game is still being played: its result must stay hidden. */
  resultsVisible: boolean;
  /** `request` is set when a game starts. */
  onStartPlayback: (cont: ContinuationResponse, request: ContinuationRequest | null) => void;
}

const GAME_PREFS_KEY = "apexpulse_game_mode";

const MC_RUNS = 500;

const FLAG_BADGE_STYLE: Record<string, string> = {
  YELLOW: "bg-yellow-500/20 text-yellow-300 border-yellow-400/40",
  VSC: "bg-amber-500/20 text-amber-300 border-amber-400/40",
  SC: "bg-orange-500/25 text-orange-200 border-orange-400/45",
  RED: "bg-red-500/25 text-red-200 border-red-400/50",
};

export function ContinuationModal({
  windowInfo,
  currentLap,
  drivers,
  lastLapByDriver,
  resultsVisible,
  onStartPlayback,
}: ContinuationModalProps) {
  const {
    raceId,
    selectedDriver,
    continuationModalOpen,
    setContinuationModalOpen,
    activeContinuation,
  } = useRaceStore();

  const { isEn, pick, lapTag, fmtPct } = useI18n();
  const totalLaps = windowInfo?.total_laps ?? 58;
  const coveredLap = windowInfo?.telemetry_covered_lap ?? currentLap;
  const defaultFrom = Math.max(1, Math.min(totalLaps - 1, currentLap));

  const [fromLap, setFromLap] = useState(defaultFrom);
  const [flagMode, setFlagMode] = useState<ContinuationFlagMode>("realistic");
  const [weatherMode, setWeatherMode] = useState<ContinuationWeatherMode>("actual");
  const [seed, setSeed] = useState(42);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ContinuationResponse | null>(null);
  const [seedChosen, setSeedChosen] = useState(false);

  // Game Mode is optional and off until the user turns it on; the choice is remembered.
  const [gameOn, setGameOn] = useState(false);
  const [manualPit, setManualPit] = useState(true);
  const [gameDriver, setGameDriver] = useState(selectedDriver);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(GAME_PREFS_KEY) ?? "{}");
      setGameOn(saved.on === true);
      setManualPit(saved.manualPit !== false);
    } catch {
      // ignore storage errors
    }
  }, []);
  const saveGamePrefs = (on: boolean, manual: boolean) => {
    setGameOn(on);
    setManualPit(manual);
    try {
      localStorage.setItem(GAME_PREFS_KEY, JSON.stringify({ on, manualPit: manual }));
    } catch {
      // ignore storage errors
    }
  };
  const isOut = (driver: string) => (lastLapByDriver[driver] ?? 0) < fromLap;

  // Fill the form only at the moment the dialog opens; the replay may keep running behind it.
  const wasOpenRef = useRef(false);
  const runIdRef = useRef(0);
  useEffect(() => {
    if (continuationModalOpen && !wasOpenRef.current) {
      setFromLap(defaultFrom);
      setResult(resultsVisible && activeContinuation?.race_id === raceId ? activeContinuation : null);
      setGameDriver(selectedDriver);
      setSeedChosen(false);
      setError(null);
    }
    if (!continuationModalOpen && wasOpenRef.current) {
      // A reply that arrives after closing must not land in the next session.
      runIdRef.current += 1;
      setRunning(false);
    }
    wasOpenRef.current = continuationModalOpen;
  }, [continuationModalOpen, defaultFrom, activeContinuation, raceId, resultsVisible, selectedDriver]);

  if (!continuationModalOpen) return null;

  const runSim = async (overrideSeed?: number) => {
    // A game gets a fresh race each time unless the user typed a seed to replay one.
    const usedSeed =
      overrideSeed ?? (gameOn && !seedChosen ? Math.floor(Math.random() * 9000) + 100 : seed);
    setSeed(usedSeed);
    const request: ContinuationRequest = {
      race_id: raceId,
      from_lap: fromLap,
      focus_driver: gameOn ? gameDriver : selectedDriver,
      flag_mode: flagMode,
      weather_mode: weatherMode,
      monte_carlo_runs: MC_RUNS,
      random_seed: usedSeed,
      ...(gameOn
        ? {
            game: {
              driver: gameDriver,
              manual_pit: manualPit,
              orders: [],
              odds_from_lap: fromLap,
            },
          }
        : {}),
    };
    const runId = ++runIdRef.current;
    setRunning(true);
    setError(null);
    try {
      const resp = await f1Api.continueSimulation(raceId, request);
      if (runId !== runIdRef.current) return;
      if (!gameOn) {
        setResult(resp);
      } else if (resp.game) {
        onStartPlayback(resp, request);
        setContinuationModalOpen(false);
      } else {
        setError(
          pick(
            "Çalışan API oyun modunu henüz tanımıyor. Uygulamayı kapatıp BASLAT.bat ile yeniden aç.",
            "The running API does not know Game Mode yet. Close the app and reopen it with BASLAT.bat."
          )
        );
      }
    } catch (err) {
      if (runId !== runIdRef.current) return;
      setError(
        err instanceof Error
          ? err.message
          : pick("Simülasyon başlatılamadı.", "Failed to start simulation.")
      );
    } finally {
      if (runId === runIdRef.current) setRunning(false);
    }
  };

  const close = () => setContinuationModalOpen(false);

  return (
    <Modal
      onClose={close}
      title={
        <>
          <Sparkles className="w-4 h-4 text-[#E10600]" />
          {pick("Yarışın devamını simüle et", "Simulate the rest of the race")}
        </>
      }
      description={
        windowInfo?.is_partial_telemetry
                ? pick(
                    `İstediğin turdan başlat: öncesi gerçek yarış, sonrası simülasyon. Bu yarışta ölçülmüş araç konumu ${coveredLap}. tura kadar var, sonrası gerçek tur sürelerinden hesaplanıyor.`,
                    `Start from any lap: the real race before it, the simulation after it. Measured car positions run to lap ${coveredLap}; later ones are worked out from real lap times.`
                  )
                : pick(
                    "Herhangi bir turdan damalı bayrağa kadar gerçekçi lastik aşınması ve olasılıksal bayraklarla devam simüle et.",
                    "Simulate from any lap to the checkered flag with realistic tyre degradation and probabilistic flags."
                  )
      }
      footer={
        <>
          <span className="text-[10px] text-slate-500 font-mono">
            {gameOn && !result
              ? pick("Emirler bir sonraki turdan itibaren geçerli olur", "Orders apply from the next lap")
              : result
              ? `${pick("Hazır", "Ready")}: ${lapTag(result.from_lap)} → ${lapTag(result.total_laps)} • Seed ${result.random_seed}`
              : pick("Önce simülasyonu çalıştırın", "Run simulation first")}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={close}
              className="px-3 py-1.5 rounded-lg text-xs text-slate-300 hover:text-white hover:bg-white/10"
            >
              {pick("Kapat", "Close")}
            </button>
            {gameOn && !result && (
              <button
                type="button"
                disabled={running || isOut(gameDriver)}
                onClick={() => void runSim()}
                className="px-4 py-1.5 rounded-lg bg-[#E10600] hover:bg-[#c80500] disabled:opacity-40 text-white text-xs font-bold flex items-center gap-1.5"
              >
                <Gamepad2 className="w-3.5 h-3.5" />
                {running ? pick("Hazırlanıyor…", "Preparing…") : pick("Oyunu başlat", "Start game")}
              </button>
            )}
            {(!gameOn || result) && <button
              type="button"
              disabled={!result}
              onClick={() => {
                if (result) {
                  onStartPlayback(result, null);
                  close();
                }
              }}
              className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-xs font-bold flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              {pick("Haritada Canlı Oynat", "Play Live on Map")} ({lapTag(result?.from_lap ?? fromLap)} → {lapTag(result?.total_laps ?? totalLaps)})
            </button>}
          </div>
        </>
      }
    >
          {/* Game Mode switch */}
          <div
            className={`rounded-xl p-3 border space-y-3 ${
              gameOn ? "bg-[#E10600]/10 border-[#E10600]/50" : "bg-[#131722] border-white/10"
            }`}
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <div id="game-mode-label" className="text-xs font-bold text-white flex items-center gap-1.5">
                  <Gamepad2 className="w-4 h-4" /> {pick("Oyun Modu", "Game Mode")}
                </div>
                <p className="text-[11px] text-slate-400 mt-0.5">
                  {pick(
                    "Bir pilotu canlı yönet: tempo ve pit kararlarını sen ver. Sonuç bitişe kadar gizli kalır.",
                    "Manage one driver live: you decide pace and pit stops. The result stays hidden until the flag."
                  )}
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={gameOn}
                aria-labelledby="game-mode-label"
                onClick={() => {
                  setResult(null);
                  setError(null);
                  saveGamePrefs(!gameOn, manualPit);
                }}
                className={`relative w-11 h-6 rounded-full shrink-0 transition-colors ${
                  gameOn ? "bg-[#E10600]" : "bg-slate-600"
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white transition-transform ${
                    gameOn ? "translate-x-5" : ""
                  }`}
                />
              </button>
            </div>
            {gameOn && (
              <div className="flex flex-wrap items-end gap-4">
                <label className="text-[11px] text-slate-300 space-y-1">
                  <span className="block font-bold">{pick("Yönettiğin pilot", "Your driver")}</span>
                  <select
                    value={gameDriver}
                    onChange={(e) => setGameDriver(e.target.value)}
                    className="bg-[#0B0E14] border border-white/15 rounded-lg px-2.5 py-1.5 text-xs font-bold text-white"
                  >
                    {drivers.map((d) => (
                      <option key={d.driver} value={d.driver} disabled={isOut(d.driver)}>
                        {d.driver} — {d.team}
                        {isOut(d.driver) ? pick(" (yarış dışı)", " (out)") : ""}
                      </option>
                    ))}
                  </select>
                </label>
                <div role="group" aria-label={pick("Pit kararı", "Pit decision")} className="text-[11px] text-slate-300 space-y-1">
                  <span className="block font-bold">{pick("Pit kararı", "Pit decision")}</span>
                  <div className="flex gap-1">
                    {(
                      [
                        [true, pick("Ben veririm", "I decide")],
                        [false, pick("Otomatik", "Automatic")],
                      ] as const
                    ).map(([value, label]) => (
                      <button
                        key={label}
                        type="button"
                        aria-pressed={manualPit === value}
                        onClick={() => saveGamePrefs(true, value)}
                        className={`px-3 py-1.5 rounded-lg text-[11px] font-bold border ${
                          manualPit === value
                            ? "bg-[#E10600] text-white border-[#E10600]"
                            : "bg-[#0B0E14] text-slate-300 border-white/10 hover:border-white/25"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                {isOut(gameDriver) && (
                  <p role="alert" className="text-[11px] text-amber-300">
                    {pick(
                      `${gameDriver} bu turda yarış dışı. Başka bir pilot ya da daha erken bir tur seç.`,
                      `${gameDriver} is already out by this lap. Pick another driver or an earlier lap.`
                    )}
                  </p>
                )}
              </div>
            )}
            {!resultsVisible && (
              <p className="text-[11px] text-amber-200">
                {pick(
                  "Bir oyun sürüyor. Buradan yeni bir yarış başlatırsan oyun biter.",
                  "A game is running. Starting a new race here ends it."
                )}
              </p>
            )}
          </div>

          {/* Controls */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {/* Start Lap */}
            <div className="bg-[#131722] rounded-xl p-3 border border-white/10 space-y-1.5">
              <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-400">
                <span>{pick("Başlangıç Turu", "Start Lap")}</span>
                <span className="font-mono text-white">
                  {lapTag(fromLap)} → {lapTag(totalLaps)}
                </span>
              </div>
              <input
                type="range"
                min={1}
                max={Math.max(2, totalLaps - 1)}
                value={fromLap}
                onChange={(e) => setFromLap(Number(e.target.value))}
                className="w-full accent-[#E10600] cursor-pointer"
              />
              <div className="flex justify-between text-[9px] font-mono text-slate-500">
                <span>{lapTag(1)}</span>
                <span>{pick("Telemetri sınırı", "Telemetry limit")}: {lapTag(coveredLap)}</span>
                <span>{lapTag(totalLaps)}</span>
              </div>
              {fromLap < totalLaps * 0.25 && (
                <p className="text-[11px] leading-snug text-amber-200">
                  {pick(
                    "Bu kadar erken bir turdan tahmin zayıftır: 2025–2026 yarışlarında, kimsenin yer değiştirmediğini varsaymaktan daha iyi çıkmadı.",
                    "Forecasts from this early are weak: on 2025–2026 races they did no better than assuming nobody changes place."
                  )}
                </p>
              )}
            </div>

            {/* Flag Probability Mode */}
            <div className="bg-[#131722] rounded-xl p-3 border border-white/10 space-y-1.5">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 flex items-center gap-1">
                <Flag className="w-3 h-3 text-amber-400" /> {pick("Bayrak İhtimal Modeli", "Flag Probability Model")}
              </div>
              <div className="grid grid-cols-3 gap-1">
                {(
                  [
                    ["realistic", pick("Gerçekçi", "Realistic")],
                    ["green_only", pick("Temiz (0)", "Green (0)")],
                    ["historical", pick("Tarihsel", "Historical")],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFlagMode(key)}
                    className={`py-1.5 rounded-lg text-[10px] font-bold border transition ${
                      flagMode === key
                        ? "bg-[#E10600] text-white border-[#E10600]"
                        : "bg-[#0B0E14] text-slate-300 border-white/10 hover:border-white/25"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <p className="text-[9px] text-slate-500 leading-tight">
                {flagMode === "realistic"
                  ? pick(
                      "Pist riski + yağmur + yakın trafik + lastik ömrüne bağlı gerçek olasılık.",
                      "Real hazard model driven by circuit risk, rain, close traffic, and tyre cliff."
                    )
                  : flagMode === "green_only"
                  ? pick(
                      "Hiç SC/VSC/Kırmızı bayrak çıkmaz; saf tempo ve strateji.",
                      "No SC/VSC/Red flags; pure pace and tyre strategy."
                    )
                  : pick(
                      "Yalnızca gerçek yarış kaydındaki bayraklar kullanılır.",
                      "Uses only the flags recorded in the actual race log."
                    )}
              </p>
            </div>

            {/* Weather Mode */}
            <div className="bg-[#131722] rounded-xl p-3 border border-white/10 space-y-1.5">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 flex items-center gap-1">
                <CloudRain className="w-3 h-3 text-sky-400" /> {pick("Hava Durumu", "Weather")}
              </div>
              <div className="grid grid-cols-3 gap-1">
                {(
                  [
                    ["actual", pick("Gerçek", "Actual")],
                    ["dry", pick("Kuru", "Dry")],
                    ["wet", pick("Yağışlı", "Wet")],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setWeatherMode(key)}
                    className={`py-1.5 rounded-lg text-[10px] font-bold border transition ${
                      weatherMode === key
                        ? "bg-sky-600 text-white border-sky-500"
                        : "bg-[#0B0E14] text-slate-300 border-white/10 hover:border-white/25"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <p className="text-[9px] text-slate-500 leading-tight">
                {weatherMode === "actual"
                  ? pick(
                      "ERA5 + FIA yağış verisiyle otomatik Inter/Wet geçişleri.",
                      "Automatic Inter/Wet crossovers from ERA5 + FIA rainfall data."
                    )
                  : weatherMode === "dry"
                  ? pick(
                      "Zorunlu 2 kuru hamur kuralı geçerli kuru yarış.",
                      "Dry race enforcing the mandatory FIA 2-compound rule."
                    )
                  : pick(
                      "Islak zemin: yüksek bayrak riski ve Inter/Wet pit kararları.",
                      "Wet track: elevated flag risk with Inter/Wet pit calls."
                    )}
              </p>
            </div>
          </div>

          {/* Action Row */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[10.5px] font-mono text-slate-400">
              <span>{pick("Senaryo Seed:", "Scenario Seed:")}</span>
              <input
                type="number"
                value={seed}
                onChange={(e) => {
                  setSeed(Number(e.target.value) || 1);
                  setSeedChosen(true);
                }}
                className="w-20 bg-[#0B0E14] border border-white/15 rounded-lg px-2 py-1 text-white text-[11px]"
              />
              {!gameOn && (
              <button
                type="button"
                onClick={() => runSim(Math.floor(Math.random() * 9000) + 100)}
                disabled={running}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/[0.06] hover:bg-white/[0.12] text-slate-200 text-[10.5px] font-semibold"
              >
                <RefreshCw className={`w-3 h-3 ${running ? "animate-spin" : ""}`} />
                {pick("Yeni Senaryo Üret", "New Scenario")}
              </button>
              )}
            </div>

            {!gameOn && (
            <button
              type="button"
              onClick={() => runSim()}
              disabled={running}
              className="px-4 py-2 rounded-xl bg-[#E10600] hover:bg-[#c80500] disabled:opacity-60 text-white text-xs font-bold flex items-center gap-1.5 shadow-lg"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {running
                ? pick("Hesaplanıyor (500 MC)...", "Running (500 MC)...")
                : pick("Devamını Simüle Et", "Simulate Remainder")}
            </button>
            )}
          </div>

          {result && (
            <p className="text-[10.5px] text-slate-400">
              {pick(
                `Tahminin dayanağı: ${[
                  `${lapTag(result.from_lap)} sonuna kadarki turlar`,
                  result.uses_qualifying ? "bu hafta sonunun sıralama turları" : null,
                  result.history_races ? `önceki ${result.history_races} yarış` : null,
                ]
                  .filter(Boolean)
                  .join(", ")}. Yarışın gerçek devamını bilmiyor.`,
                `The forecast rests on: ${[
                  `laps up to ${lapTag(result.from_lap)}`,
                  result.uses_qualifying ? "this weekend's qualifying" : null,
                  result.history_races ? `${result.history_races} earlier races` : null,
                ]
                  .filter(Boolean)
                  .join(", ")}. It does not know how the race went on.`
              )}
            </p>
          )}

          {error && (
            <div className="rounded-xl bg-red-500/15 border border-red-500/40 px-3 py-2 text-xs text-red-200">
              {error}
            </div>
          )}

          {/* Simulation Output & Transparent Flag Audit */}
          {result && (
            <div className="space-y-3">
              {/* Hazard Probability Audit */}
              <div className="bg-[#131722] rounded-xl p-3.5 border border-white/10 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] font-bold text-white flex items-center gap-1.5">
                    {result.hazard_audit.mc_clean_green_pct >= 55 ? (
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                    ) : (
                      <AlertTriangle className="w-4 h-4 text-amber-400" />
                    )}
                    {pick("Bayrak Olasılık Denetimi (500 Monte Carlo)", "Flag Probability Audit (500 Monte Carlo)")}
                  </span>
                  <span className="text-[9.5px] font-mono px-2 py-0.5 rounded-full bg-white/[0.06] text-slate-300">
                    {pick("Pist Riski", "Circuit Risk")}: <strong>{result.hazard_audit.circuit_risk_tier}</strong> •{" "}
                    {pick("Hava", "Weather")}: <strong>{result.hazard_audit.weather_multiplier.toFixed(2)}x</strong> •{" "}
                    {result.runtime_ms.toFixed(0)} ms
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center font-mono f1-tabular">
                  <div className="bg-[#0B0E14] rounded-lg p-2 border border-emerald-500/25">
                    <div className="text-[8.5px] text-emerald-400 font-bold">{pick("YEŞİL BİTİŞ", "CLEAN GREEN")}</div>
                    <div className="text-sm font-bold text-white">
                      {fmtPct(result.hazard_audit.mc_clean_green_pct, 1)}
                    </div>
                  </div>
                  <div className="bg-[#0B0E14] rounded-lg p-2 border border-amber-500/25">
                    <div className="text-[8.5px] text-amber-400 font-bold">{pick("VSC İHTİMALİ", "VSC CHANCE")}</div>
                    <div className="text-sm font-bold text-white">
                      {fmtPct(result.hazard_audit.mc_vsc_pct, 1)}
                    </div>
                  </div>
                  <div className="bg-[#0B0E14] rounded-lg p-2 border border-orange-500/25">
                    <div className="text-[8.5px] text-orange-400 font-bold">{pick("SC İHTİMALİ", "SC CHANCE")}</div>
                    <div className="text-sm font-bold text-white">
                      {fmtPct(result.hazard_audit.mc_sc_pct, 1)}
                    </div>
                  </div>
                  <div className="bg-[#0B0E14] rounded-lg p-2 border border-red-500/25">
                    <div className="text-[8.5px] text-red-400 font-bold">{pick("KIRMIZI BAYRAK", "RED FLAG")}</div>
                    <div className="text-sm font-bold text-white">
                      {fmtPct(result.hazard_audit.mc_red_flag_pct, 1)}
                    </div>
                  </div>
                </div>

                <p className="text-[10.5px] text-slate-300">
                  {isEn
                    ? `Across 500 Monte Carlo runs (${result.hazard_audit.circuit_risk_tier} risk circuit, ${result.hazard_audit.weather_multiplier.toFixed(2)}x weather multiplier), ${fmtPct(result.hazard_audit.mc_clean_green_pct, 1)} finished green with no SC/VSC/Red Flag.`
                    : result.hazard_audit.explanation_tr}
                </p>

                {/* Exact Flag Events Triggered in this Scenario */}
                {result.flag_events.length === 0 ? (
                  <div className="bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-3 py-1.5 text-[10.5px] text-emerald-200">
                    {pick(
                      "✓ Bu senaryoda pist tamamen yeşil kaldı (0 SC, 0 VSC, 0 kırmızı bayrak).",
                      "✓ Track remained green throughout this scenario (0 SC, 0 VSC, 0 Red Flags)."
                    )}
                  </div>
                ) : (
                  <div className="space-y-1">
                    {result.flag_events.map((ev, i) => (
                      <div
                        key={i}
                        className="flex flex-wrap items-center justify-between gap-2 bg-[#0B0E14] rounded-lg px-2.5 py-1.5 border border-white/[0.06] text-[10px]"
                      >
                        <div className="flex items-center gap-2">
                          <span
                            className={`px-1.5 py-0.5 rounded border text-[8.5px] font-bold font-mono ${
                              FLAG_BADGE_STYLE[ev.flag_type] || "bg-slate-600 text-white"
                            }`}
                          >
                            {ev.flag_type}
                          </span>
                          <span className="font-mono text-slate-400">
                            {lapTag(ev.lap)}
                            {ev.end_lap > ev.lap ? `–${lapTag(ev.end_lap)}` : ""}
                          </span>
                          <span className="text-slate-200">
                            {isEn ? `${ev.flag_type} triggered on lap ${ev.lap}` : ev.cause_tr}
                          </span>
                        </div>
                        <span className="font-mono text-[9px] text-slate-400">
                          {pick("Tur olasılığı", "Lap probability")}: {fmtPct(ev.trigger_probability_pct, 2)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Standings Preview (Top 10) */}
              <div className="bg-[#131722] rounded-xl p-3.5 border border-white/10">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[11px] font-bold text-white flex items-center gap-1.5">
                    <Timer className="w-3.5 h-3.5 text-amber-400" />
                    {pick("Simüle Bitiş Sıralaması (Top 10)", "Simulated Finish Order (Top 10)")} •{" "}
                    {result.pit_events.length} {pick("Pit Stop", "Pit Stops")}
                  </span>
                </div>
                <p className="text-[10.5px] text-slate-400 mb-2">
                  {pick(
                    `Sıra, pit ve fark tek bir örnek yarıştan; yüzdeler aynı yarışın ${MC_RUNS} kez simüle edilmesinden gelir. Bu yüzden birinci sıradaki pilot en yüksek yüzdeye sahip olmayabilir.`,
                    `Order, stops and gaps come from one sample race; the percentages come from simulating it ${MC_RUNS} times. So the driver in first may not have the highest chance.`
                  )}
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full text-[10.5px] font-mono f1-tabular">
                    <thead className="text-[9px] text-slate-400 border-b border-white/10">
                      <tr className="text-[9.5px] font-sans font-bold">
                        <th scope="colgroup" colSpan={6} className="pb-1 text-left text-slate-200">
                          {pick("Bu senaryo", "This scenario")}
                        </th>
                        <th
                          scope="colgroup"
                          colSpan={3}
                          className="pb-1 pl-3 text-center text-sky-200 border-l border-white/15"
                        >
                          {pick(`${MC_RUNS} senaryoda olasılık`, `Chance across ${MC_RUNS} scenarios`)}
                        </th>
                      </tr>
                      <tr>
                        <th className="py-1 text-left">P</th>
                        <th className="py-1 text-left">{pick("PİLOT", "DRIVER")}</th>
                        <th className="py-1 text-center">Δ</th>
                        <th className="py-1 text-left">{pick("PİT", "PITS")}</th>
                        <th className="py-1 text-center">{pick("SON LASTİK", "FINAL TYRE")}</th>
                        <th className="py-1 text-right">{pick("FARK", "GAP")}</th>
                        <th className="py-1 pl-3 text-right border-l border-white/15">{pick("GALİB.", "WIN")}</th>
                        <th className="py-1 text-right">{pick("PODYUM", "PODIUM")}</th>
                        <th className="py-1 text-right">DNF</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.04]">
                      {result.standings.slice(0, 10).map((row) => {
                        const diff = row.start_pos_at_handoff - row.simulated_finish_pos;
                        return (
                          <tr key={row.driver} className="hover:bg-white/[0.03]">
                            <td className="py-1 font-bold text-white">{row.simulated_finish_pos}</td>
                            <td className="py-1 font-sans font-bold text-slate-100">{row.driver}</td>
                            <td
                              className={`py-1 text-center text-[9.5px] ${
                                diff > 0
                                  ? "text-emerald-400"
                                  : diff < 0
                                  ? "text-red-400"
                                  : "text-slate-500"
                              }`}
                            >
                              {diff > 0 ? `+${diff}` : diff < 0 ? `${diff}` : "—"}
                            </td>
                            <td className="py-1 text-slate-300 text-[9.5px]">
                              {row.pit_stops.length === 0
                                ? "—"
                                : row.pit_stops
                                    .map((s) => `${lapTag(s.pit_lap)}(${compoundLetter(s.compound)})`)
                                    .join(" ")}
                            </td>
                            <td className="py-1 text-center">
                              <span
                                className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[9px] border"
                                style={{
                                  borderColor: compoundColor(row.final_compound),
                                  color: compoundColor(row.final_compound),
                                }}
                              >
                                {compoundLetter(row.final_compound)} {fmtPct(row.final_tyre_life_pct, 0)}
                              </span>
                            </td>
                            <td className="py-1 text-right text-slate-300">
                              {row.simulated_finish_pos === 1
                                ? pick("LİDER", "LEADER")
                                : row.retired_lap != null
                                ? `DNF ${lapTag(row.retired_lap)}`
                                : row.laps_completed && row.laps_completed < result.total_laps
                                ? pick(
                                    `+${result.total_laps - row.laps_completed} tur`,
                                    `+${result.total_laps - row.laps_completed} lap`
                                  )
                                : `+${row.gap_to_winner_sec.toFixed(1)}s`}
                            </td>
                            <td className="py-1 pl-3 text-right text-amber-300 border-l border-white/15">
                              {fmtPct(row.win_prob * 100, 0)}
                            </td>
                            <td className="py-1 text-right text-sky-300">
                              {fmtPct(row.podium_prob * 100, 0)}
                            </td>
                            <td className="py-1 text-right text-slate-400">
                              {fmtPct(row.dnf_prob * 100, 0)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
    </Modal>
  );
}
