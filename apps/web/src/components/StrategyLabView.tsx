"use client";

import {
  BookmarkPlus,
  AlertTriangle,
  Download,
  FlaskConical,
  Gauge,
  Loader2,
  Plus,
  RotateCcw,
  Sparkles,
  Trash2,
  Zap,
} from "lucide-react";
import { memo, useEffect, useMemo, useState } from "react";
import { StrategyVerdict } from "@/components/charts/StrategyVerdict";
import { ApiError, compoundColor, f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { exportStrategyHtmlReport, exportStrategyMarkdown } from "@/lib/reportExport";
import { useRaceStore } from "@/store/useRaceStore";
import type {
  CarEngineeringSetup,
  DriverInfo,
  PresetRace,
  RaceCalibration,
  SavedStrategyScenario,
  SessionMeta,
  SimulationResponse,
  StintRecord,
  StrategyCandidateResult,
  StrategyPlanStop,
} from "@/types/api";

interface StrategyLabViewProps {
  meta: SessionMeta | null;
  drivers: DriverInfo[];
  stints: StintRecord[];
  presets: PresetRace[];
}

const COMPOUNDS = ["SOFT", "MEDIUM", "HARD"] as const;

interface Plan {
  start: string;
  stops: StrategyPlanStop[];
}

interface RivalStop {
  driver: string;
  pit_lap: number;
  compound: string;
}

interface LabSettings {
  eng: CarEngineeringSetup;
  reactiveRivals: boolean;
  mcRuns: number;
  multiTeam: boolean;
}

const DEFAULT_ENG: CarEngineeringSetup = {
  aero_trim: "balanced",
  push_mode: "balanced",
  fuel_load_kg: 105,
  pit_crew_delta_sec: 0,
  track_temp_offset_c: 0,
  inject_sc_lap: null,
  dnf_risk: 1,
  tyre_dnf_weight: 1,
};
const DEFAULT_SETTINGS: LabSettings = {
  eng: DEFAULT_ENG,
  reactiveRivals: true,
  mcRuns: 1000,
  multiTeam: false,
};

/** The featured Hungary 2022 question: only the tyre of this one stop changes. */
const FEATURED = { raceId: "2022_hungary_R", driver: "LEC", lap: 39 };

// Kept outside React so a draft survives leaving the tab. Plans and rivals are keyed race|driver.
const planDrafts = new Map<string, Plan>();
const rivalDrafts = new Map<string, RivalStop[]>();
const settingsDrafts = new Map<string, LabSettings>();
/** The inputs behind the last result, to tell when the editor has moved on. */
let lastRun: { sim: SimulationResponse; signature: string; featured: boolean } | null = null;
let runToken = 0;

function actualPlan(stints: StintRecord[], driver: string, totalLaps: number): Plan | null {
  const own = stints.filter((s) => s.Driver === driver).sort((a, b) => a.Stint - b.Stint);
  if (own.length === 0) return null;
  const known = (c: string) =>
    ["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET"].includes(c) ? c : "MEDIUM";
  return {
    start: known(own[0].Compound),
    // Same rule as the engine: real laps are never shifted, only impossible ones are left out.
    stops: own
      .slice(1)
      .map((s) => ({ pit_lap: s.StartLap - 1, compound: known(s.Compound) }))
      .filter((s) => s.pit_lap >= 1 && s.pit_lap < totalLaps),
  };
}

/** Dry races need two compounds; a plan with a wet-weather tyre is exempt. */
function isOneCompound(plan: Plan): boolean {
  const used = new Set([plan.start, ...plan.stops.map((s) => s.compound)]);
  return used.size < 2 && !used.has("INTERMEDIATE") && !used.has("WET");
}

export const StrategyLabView = memo(function StrategyLabView({
  meta,
  drivers,
  stints,
  presets,
}: StrategyLabViewProps) {
  const {
    raceId,
    selectedDriver: storeDriver,
    setSelectedDriver,
    activeSimulation: storeSimulation,
    setActiveSimulation,
    setGhostEnabled,
    setActiveTab,
    setRaceCenterMode,
    setContinuationModalOpen,
  } = useRaceStore();
  const { isEn, pick, lapTag, fmtPct } = useI18n();

  const totalLaps = meta?.total_laps ?? 70;
  const preset = presets.find((p) => p.race_id === raceId);

  // The drivers list belongs to the previous race until the new one has loaded.
  const ready = meta?.race_id === raceId;
  const selectedDriver =
    ready && drivers.length > 0 && !drivers.some((d) => d.driver === storeDriver)
      ? drivers[0].driver
      : storeDriver;
  const activeSimulation = storeSimulation?.race_id === raceId ? storeSimulation : null;
  const draftKey = `${raceId}|${selectedDriver}`;

  const [, setVersion] = useState(0);
  const redraw = () => setVersion((v) => v + 1);

  const realPlan = useMemo(
    () => (ready ? actualPlan(stints, selectedDriver, totalLaps) : null),
    [ready, stints, selectedDriver, totalLaps]
  );
  const plan = planDrafts.get(draftKey) ?? realPlan ?? { start: "MEDIUM", stops: [] };
  const { start: startCompound, stops } = plan;
  const updatePlan = (patch: Partial<Plan>) => {
    planDrafts.set(draftKey, { ...plan, ...patch });
    redraw();
  };
  const setStartCompound = (start: string) => updatePlan({ start });
  const setStops = (next: StrategyPlanStop[]) => updatePlan({ stops: next });
  const isEdited = realPlan != null && JSON.stringify(plan) !== JSON.stringify(realPlan);

  const settings = settingsDrafts.get(raceId) ?? DEFAULT_SETTINGS;
  const { eng, reactiveRivals, mcRuns, multiTeam: multiTeamEnabled } = settings;
  const updateSettings = (patch: Partial<LabSettings>) => {
    settingsDrafts.set(raceId, { ...(settingsDrafts.get(raceId) ?? DEFAULT_SETTINGS), ...patch });
    redraw();
  };
  const setEng = (next: CarEngineeringSetup) => updateSettings({ eng: next });

  const rivalStops =
    rivalDrafts.get(draftKey) ??
    drivers
      .filter((d) => d.driver !== selectedDriver)
      .slice(0, 2)
      .map((d, idx) => ({
        driver: d.driver,
        pit_lap: Math.max(5, Math.min(totalLaps - 5, Math.round(totalLaps * (idx === 0 ? 0.4 : 0.46)))),
        compound: idx === 0 ? "HARD" : "MEDIUM",
      }));
  const updateRival = (idx: number, patch: Partial<RivalStop>) => {
    rivalDrafts.set(draftKey, rivalStops.map((x, i) => (i === idx ? { ...x, ...patch } : x)));
    redraw();
  };

  const [running, setRunning] = useState(false);
  const [optimizing, setOptimizing] = useState(false);
  const [optimized, setOptimized] = useState<{ key: string; list: StrategyCandidateResult[] } | null>(null);
  const optResults = optimized?.key === draftKey ? optimized.list : [];
  const [failure, setFailure] = useState<{
    raceId: string;
    driver: string;
    kind: "wet" | "retired" | "failed";
    text: string;
  } | null>(null);
  const shownFailure =
    failure?.raceId === raceId && (failure.kind !== "retired" || failure.driver === selectedDriver)
      ? failure
      : null;
  const [calibration, setCalibration] = useState<RaceCalibration | null>(null);
  const [savedScenarios, setSavedScenarios] = useState<SavedStrategyScenario[]>([]);

  useEffect(() => {
    let active = true;
    f1Api.getCalibration(raceId).then((c) => active && setCalibration(c)).catch(() => null);
    try {
      const raw = localStorage.getItem(`apexpulse_scenarios_${raceId}`);
      setSavedScenarios(raw ? JSON.parse(raw) : []);
    } catch {
      setSavedScenarios([]);
    }
    return () => {
      active = false;
    };
  }, [raceId]);

  const handleSaveScenario = () => {
    if (!activeSimulation) return;
    const mcObj = activeSimulation.monte_carlo;
    const focusRes = activeSimulation.deterministic_results.find(
      (r) => r.driver === activeSimulation.focus_driver
    );
    const entry: SavedStrategyScenario = {
      id: `sc_${Date.now()}`,
      label: `${pick("Senaryo", "Scenario")} #${savedScenarios.length + 1} (${activeSimulation.focus_driver})`,
      driver: activeSimulation.focus_driver,
      stops_text: (focusRes?.pit_stops ?? []).map((s) => `${lapTag(s.pit_lap)}(${s.compound[0]})`).join(" ") || pick("0 Pit", "0 Stops"),
      expected_pos: mcObj?.expected_finish_position ?? focusRes?.simulated_finish_position ?? 0,
      win_prob: mcObj?.win_probability ?? 0,
      podium_prob: mcObj?.podium_probability ?? 0,
      delta_sec: focusRes?.delta_vs_baseline_sec ?? null,
      saved_at: new Date().toLocaleTimeString(isEn ? "en-US" : "tr-TR", { hour: "2-digit", minute: "2-digit" }),
    };
    const next = [entry, ...savedScenarios].slice(0, 6);
    setSavedScenarios(next);
    try {
      localStorage.setItem(`apexpulse_scenarios_${raceId}`, JSON.stringify(next));
    } catch {
      // ignore storage quota
    }
  };

  const deleteScenario = (id: string) => {
    const next = savedScenarios.filter((s) => s.id !== id);
    setSavedScenarios(next);
    try {
      localStorage.setItem(`apexpulse_scenarios_${raceId}`, JSON.stringify(next));
    } catch {
      // ignore
    }
  };

  const signatureOf = (driver: string, p: Plan, s: LabSettings, rivals: RivalStop[]) =>
    JSON.stringify([raceId, driver, p, s, s.multiTeam ? rivals : null]);

  const describeFailure = (err: unknown, driver: string, fallback: string) => {
    const detail = err instanceof ApiError ? err.detail : null;
    const code =
      typeof detail === "object" && detail !== null ? (detail as { code?: unknown }).code : null;
    const kind: "wet" | "retired" | "failed" =
      code === "wet_race" ? "wet" : code === "retired_driver" ? "retired" : "failed";
    return { raceId, driver, kind, text: err instanceof Error ? err.message : fallback };
  };

  const runSim = async (
    driver = selectedDriver,
    runPlan: Plan = plan,
    runSettings: LabSettings = settings,
    featured = false
  ) => {
    const token = ++runToken;
    const rivals = driver === selectedDriver ? rivalStops : [];
    const signature = signatureOf(driver, runPlan, runSettings, rivals);
    // A slower answer to an older question, or for another race, must not replace the current one.
    const isCurrent = () => token === runToken && useRaceStore.getState().raceId === raceId;
    setRunning(true);
    setFailure(null);
    try {
      const resp = await f1Api.simulate(raceId, {
        race_id: raceId,
        focus_driver: driver,
        strategy_plans: [
          {
            driver,
            start_compound: runPlan.start,
            stops: [...runPlan.stops].sort((a, b) => a.pit_lap - b.pit_lap),
          },
          ...(runSettings.multiTeam
            ? rivals.map((rs) => ({
                driver: rs.driver,
                stops: [{ pit_lap: rs.pit_lap, compound: rs.compound }],
              }))
            : []),
        ],
        engineering: runSettings.eng,
        reactive_rivals: runSettings.reactiveRivals,
        monte_carlo_runs: runSettings.mcRuns,
      });
      if (!isCurrent()) return;
      lastRun = { sim: resp, signature, featured };
      setActiveSimulation(resp);
      setGhostEnabled(true);
    } catch (err) {
      if (isCurrent()) {
        setFailure(describeFailure(err, driver, pick("Simülasyon başarısız oldu", "Simulation failed")));
      }
    } finally {
      if (token === runToken) setRunning(false);
    }
  };

  const runOptimize = async () => {
    const key = draftKey;
    setOptimizing(true);
    setFailure(null);
    try {
      const list = await f1Api.optimize(raceId, selectedDriver, 350);
      if (useRaceStore.getState().raceId === raceId) setOptimized({ key, list });
    } catch (err) {
      setFailure(describeFailure(err, selectedDriver, pick("Optimizasyon başarısız", "Optimization failed")));
    } finally {
      setOptimizing(false);
    }
  };

  // Keep every real stop of the driver and change only the tyre fitted at the featured one.
  const featuredPlan = (compound: string): Plan | null => {
    if (!ready || raceId !== FEATURED.raceId) return null;
    const real = actualPlan(stints, FEATURED.driver, totalLaps);
    if (!real?.stops.some((s) => s.pit_lap === FEATURED.lap)) return null;
    return {
      ...real,
      stops: real.stops.map((s) => (s.pit_lap === FEATURED.lap ? { ...s, compound } : s)),
    };
  };
  const runFeatured = (compound: string) => {
    const next = featuredPlan(compound);
    if (!next) return;
    // Standard car settings, so that the tyre is the only difference being measured.
    const nextSettings = { ...settings, eng: DEFAULT_ENG, multiTeam: false };
    planDrafts.set(`${FEATURED.raceId}|${FEATURED.driver}`, next);
    settingsDrafts.set(raceId, nextSettings);
    setSelectedDriver(FEATURED.driver);
    redraw();
    void runSim(FEATURED.driver, next, nextSettings, true);
  };

  const ownRun = lastRun && lastRun.sim === activeSimulation ? lastRun : null;
  const staleReason = !activeSimulation
    ? null
    : activeSimulation.focus_driver !== selectedDriver
      ? pick(
          `Bu sonuç ${activeSimulation.focus_driver} için. Seçili pilot ${selectedDriver}.`,
          `This result is for ${activeSimulation.focus_driver}. The selected driver is ${selectedDriver}.`
        )
      : ownRun && ownRun.signature !== signatureOf(selectedDriver, plan, settings, rivalStops)
        ? pick("Ayarlar değişti. Aşağıdaki sonuç önceki plana ait.", "Settings changed. The result below is for the previous plan.")
        : null;

  const addStop = () => {
    if (stops.length >= 3) return;
    const lastLap = stops.length ? stops[stops.length - 1].pit_lap : 15;
    const nextLap = Math.min(totalLaps - 4, lastLap + 14);
    setStops([...stops, { pit_lap: Math.max(4, nextLap), compound: "SOFT" }]);
  };

  const removeStop = (idx: number) => {
    setStops(stops.filter((_, i) => i !== idx));
  };

  const updateStop = (idx: number, patch: Partial<StrategyPlanStop>) => {
    setStops(stops.map((s, i) => (i === idx ? { ...s, ...patch } : s)));
  };

  // Build preview stint segments for user's custom strategy
  const customStints = (() => {
    const sortedStops = [...stops].sort((a, b) => a.pit_lap - b.pit_lap);
    const segs: Array<{ compound: string; start: number; end: number }> = [];
    let curStart = 1;
    let curComp = startCompound;
    for (const st of sortedStops) {
      const end = Math.max(curStart, Math.min(totalLaps, st.pit_lap));
      segs.push({ compound: curComp, start: curStart, end });
      curStart = end + 1;
      curComp = st.compound;
    }
    if (curStart <= totalLaps) {
      segs.push({ compound: curComp, start: curStart, end: totalLaps });
    }
    return segs;
  })();

  const actualDrvStints = stints
    .filter((s) => s.Driver === selectedDriver)
    .sort((a, b) => a.Stint - b.Stint);

  const trace = activeSimulation?.race_trace ?? [];
  const mc = activeSimulation?.monte_carlo ?? null;
  const focusResult = activeSimulation?.deterministic_results.find(
    (r) => r.driver === activeSimulation.focus_driver
  );

  const traceMin = trace.length
    ? Math.min(
        ...trace.flatMap((t) =>
          t.actual_gap_sec != null
            ? [t.actual_gap_sec, t.simulated_gap_sec]
            : [t.simulated_gap_sec]
        )
      ) - 2
    : -10;
  const traceMax = trace.length
    ? Math.max(
        ...trace.flatMap((t) =>
          t.actual_gap_sec != null
            ? [t.actual_gap_sec, t.simulated_gap_sec]
            : [t.simulated_gap_sec]
        )
      ) + 2
    : 10;

  const tracePath = (vals: Array<number | null>, w: number, h: number) => {
    const span = Math.max(traceMax - traceMin, 1);
    return vals
      .map((v, i) => {
        if (v == null) return null;
        const x = (i / Math.max(1, vals.length - 1)) * w;
        const y = h - ((v - traceMin) / span) * (h - 20) - 10;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .filter(Boolean)
      .join(" ");
  };

  return (
    <div className="flex-1 overflow-y-auto p-5 space-y-5">
      {preset && (
        <div className="rounded-xl p-4 bg-gradient-to-r from-[#E10600]/20 via-[#131722] to-[#131722] border border-[#E10600]/40 flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1 max-w-3xl">
            <div className="text-[10px] font-bold tracking-[0.2em] text-[#E10600] uppercase flex items-center gap-1.5">
              <Zap className="w-3.5 h-3.5" /> {pick("ÖNE ÇIKAN WHAT-IF SENARYOSU", "FEATURED WHAT-IF SCENARIO")}
            </div>
            <p className="text-sm text-slate-100 font-medium">{isEn ? preset.what_if_prompt_en : preset.what_if_prompt}</p>
          </div>
          {featuredPlan("SOFT") && (
            <div className="space-y-1.5 shrink-0">
              <div className="flex gap-2">
                {(["SOFT", "MEDIUM"] as const).map((c) => (
                  <button
                    key={c}
                    type="button"
                    disabled={running}
                    onClick={() => runFeatured(c)}
                    className="px-4 py-2 rounded-lg bg-[#E10600] hover:bg-red-600 disabled:opacity-60 text-white text-xs font-bold"
                  >
                    {pick(`${lapTag(FEATURED.lap)}: ${c === "SOFT" ? "Soft" : "Medium"} dene`, `${lapTag(FEATURED.lap)}: try ${c === "SOFT" ? "Soft" : "Medium"}`)}
                  </button>
                ))}
              </div>
              <p className="text-[11px] text-slate-300">
                {pick("Diğer gerçek pit stopları ve standart araç ayarları korunur.", "His other real stops and standard car settings stay.")}
              </p>
            </div>
          )}
        </div>
      )}

      {/* Two-Column Interactive Builder: Pit Strategy + Car Engineering Setup */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* Left: Multi-Stop Pit Strategy Editor */}
        <div className="xl:col-span-7 f1-glass-panel rounded-xl p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-bold tracking-wider uppercase text-white">
                {pick("Çoklu Pit & Lastik Strateji Editörü", "Multi-Stop Pit & Tyre Strategy Editor")}
              </h3>
              <p className="text-[11px] text-slate-400">
                {pick(
                  "Başlangıç lastiğini ve her pit stopun turunu / bileşiğini özgürce değiştir.",
                  "Customize the starting compound plus each pit stop lap and compound."
                )}
              </p>
            </div>
            <select
              value={selectedDriver}
              onChange={(e) => setSelectedDriver(e.target.value)}
              className="bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-1.5 text-xs font-bold"
            >
              {drivers.map((d) => (
                <option key={d.driver} value={d.driver}>
                  P{d.finish_position ?? "-"} {d.driver} — {d.team}
                </option>
              ))}
            </select>
          </div>

          {/* Start Compound Picker */}
          <div className="flex items-center justify-between bg-[#0B0E14] rounded-lg p-3 border border-white/10">
            <span className="text-xs font-bold text-slate-300">
              {pick("Başlangıç Lastiği (Tur 1)", "Starting Compound (Lap 1)")}
            </span>
            <div className="flex items-center gap-1.5">
              {COMPOUNDS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setStartCompound(c)}
                  className={`px-3 py-1 rounded-lg text-[11px] font-bold border transition-all ${
                    startCompound === c
                      ? "bg-white text-[#0B0E14] border-white"
                      : "bg-[#131722] text-slate-300 border-white/15 hover:border-white/40"
                  }`}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {/* Editable Stop Rows */}
          <div className="space-y-2">
            {stops.map((stop, idx) => (
              <div
                key={idx}
                className="bg-[#0B0E14] rounded-lg p-3 border border-white/10 flex flex-wrap items-center gap-3"
              >
                <span className="text-[11px] font-bold text-amber-400 w-16 shrink-0">
                  PIT #{idx + 1}
                </span>
                <div className="flex-1 min-w-[140px]">
                  <div className="flex items-center justify-between text-[10px] font-mono text-slate-400 mb-1">
                    <span>{pick("Pit Turu", "Pit Lap")}</span>
                    <strong className="text-white">{pick(`TUR ${stop.pit_lap}`, `LAP ${stop.pit_lap}`)}</strong>
                  </div>
                  <input
                    type="range"
                    // Lap 1 stays only when it is the driver's real stop; new entries start at lap 2.
                    min={stop.pit_lap === 1 ? 1 : 2}
                    max={Math.max(10, totalLaps - 1)}
                    value={stop.pit_lap}
                    onChange={(e) => updateStop(idx, { pit_lap: parseInt(e.target.value, 10) })}
                    className="w-full accent-[#E10600] cursor-pointer"
                  />
                </div>
                <div className="flex items-center gap-1">
                  {COMPOUNDS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => updateStop(idx, { compound: c })}
                      className={`w-9 py-1.5 rounded text-[10px] font-bold border ${
                        stop.compound === c
                          ? "text-[#0B0E14] border-white"
                          : "bg-[#131722] text-slate-300 border-white/15"
                      }`}
                      style={
                        stop.compound === c ? { backgroundColor: compoundColor(c) } : undefined
                      }
                    >
                      {c[0]}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => removeStop(idx)}
                  className="p-1.5 rounded text-slate-500 hover:text-red-400 hover:bg-red-500/10"
                  title={pick("Stopu Sil", "Remove Stop")}
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}

            {stops.length < 3 && (
              <button
                type="button"
                onClick={addStop}
                className="w-full py-2 rounded-lg border border-dashed border-white/20 hover:border-white/40 text-xs font-bold text-slate-300 flex items-center justify-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" /> {pick("Pit Stop Ekle", "Add Pit Stop")}
              </button>
            )}
          </div>

          {(isEdited || isOneCompound(plan)) && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-amber-200 flex items-center gap-1.5">
                {isOneCompound(plan) && (
                  <>
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                    {pick("Kuru yarışta en az iki farklı lastik tipi zorunlu.", "A dry race requires at least two compounds.")}
                  </>
                )}
              </span>
              {isEdited && (
                <button
                  type="button"
                  onClick={() => {
                    planDrafts.delete(draftKey);
                    redraw();
                  }}
                  className="flex items-center gap-1.5 text-slate-300 underline underline-offset-2 hover:text-white"
                >
                  <RotateCcw className="w-3.5 h-3.5" /> {pick("Gerçek plana dön", "Back to the real plan")}
                </button>
              )}
            </div>
          )}

          {/* Live Comparison Bars: Actual vs Custom */}
          <div className="space-y-2 pt-2 border-t border-white/10">
            <div>
              <div className="text-[10px] text-slate-400 mb-1 flex justify-between">
                <span>{pick("Gerçek Strateji", "Actual Strategy")} ({selectedDriver})</span>
                <span className="font-mono">{lapTag(1)}–{lapTag(totalLaps)}</span>
              </div>
              <div className="h-5 rounded overflow-hidden flex bg-white/[0.04]">
                {actualDrvStints.map((s) => (
                  <div
                    key={s.Stint}
                    style={{
                      width: `${(s.LapCount / Math.max(1, totalLaps)) * 100}%`,
                      backgroundColor: `${compoundColor(s.Compound)}BB`,
                    }}
                    className="h-full border-r-2 border-[#0B0E14] flex items-center justify-center text-[9px] font-bold text-[#0B0E14]"
                  >
                    {s.Compound[0]} ({s.LapCount})
                  </div>
                ))}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-emerald-400 font-semibold mb-1">
                {pick("Senin Planın (Canlı Önizleme)", "Your Plan (Live Preview)")}
              </div>
              <div className="h-5 rounded overflow-hidden flex bg-white/[0.04] ring-1 ring-emerald-500/40">
                {customStints.map((seg, i) => {
                  const len = seg.end - seg.start + 1;
                  return (
                    <div
                      key={i}
                      style={{
                        width: `${(len / Math.max(1, totalLaps)) * 100}%`,
                        backgroundColor: compoundColor(seg.compound),
                      }}
                      className="h-full border-r-2 border-[#0B0E14] flex items-center justify-center text-[9px] font-bold text-[#0B0E14]"
                    >
                      {seg.compound[0]} ({len})
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        {/* Right: Car Engineering Setup & Race Conditions */}
        <div className="xl:col-span-5 f1-glass-panel rounded-xl p-4 flex flex-col justify-between space-y-4">
          <div className="space-y-3.5">
            <div className="flex items-center gap-2">
              <Gauge className="w-4 h-4 text-sky-400" />
              <h3 className="text-xs font-bold tracking-wider uppercase text-white">
                {pick("Araç Mühendislik Ayarları & Koşullar", "Car Engineering Setup & Conditions")}
              </h3>
            </div>

            {/* Aero Trim */}
            <div className="space-y-1">
              <label className="text-[10px] font-bold text-slate-400 uppercase">
                {pick("Aero Downforce (Kanat Ayarı)", "Aero Downforce (Wing Trim)")}
              </label>
              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { id: "low", label: pick("Düşük (Hızlı)", "Low (Speed)") },
                  { id: "balanced", label: pick("Dengeli", "Balanced") },
                  { id: "high", label: pick("Yüksek (Viraj)", "High (Corners)") },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() =>
                      setEng({ ...eng, aero_trim: opt.id as CarEngineeringSetup["aero_trim"] })
                    }
                    className={`py-1.5 rounded-lg text-[10px] font-bold border ${
                      eng.aero_trim === opt.id
                        ? "bg-sky-600 text-white border-sky-500"
                        : "bg-[#0B0E14] text-slate-300 border-white/15"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Push Mode */}
            <div className="space-y-1">
              <label className="text-[10px] font-bold text-slate-400 uppercase">
                {pick("Sürüş & Lastik Koruma Modu", "Push & Tyre Management Mode")}
              </label>
              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { id: "conserve", label: pick("Koruma", "Conserve") },
                  { id: "balanced", label: pick("Dengeli", "Balanced") },
                  { id: "attack", label: pick("Atak", "Attack") },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() =>
                      setEng({ ...eng, push_mode: opt.id as CarEngineeringSetup["push_mode"] })
                    }
                    className={`py-1.5 rounded-lg text-[10px] font-bold border ${
                      eng.push_mode === opt.id
                        ? "bg-[#E10600] text-white border-[#E10600]"
                        : "bg-[#0B0E14] text-slate-300 border-white/15"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Sliders */}
            <div className="grid grid-cols-2 gap-3 text-[10px]">
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Yakıt Yükü", "Fuel Load")}</span>
                  <strong className="text-white">{eng.fuel_load_kg} kg</strong>
                </div>
                <input
                  type="range"
                  min={90}
                  max={110}
                  step={1}
                  value={eng.fuel_load_kg}
                  onChange={(e) => setEng({ ...eng, fuel_load_kg: parseInt(e.target.value, 10) })}
                  className="w-full accent-sky-500"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Pit Ekibi Farkı", "Pit Crew Delta")}</span>
                  <strong className="text-white">
                    {eng.pit_crew_delta_sec >= 0 ? "+" : ""}
                    {eng.pit_crew_delta_sec.toFixed(1)}s
                  </strong>
                </div>
                <input
                  type="range"
                  min={-1.5}
                  max={4.0}
                  step={0.5}
                  value={eng.pit_crew_delta_sec}
                  onChange={(e) => setEng({ ...eng, pit_crew_delta_sec: parseFloat(e.target.value) })}
                  className="w-full accent-amber-500"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Pist Sıcaklığı", "Track Temp")}</span>
                  <strong className="text-white">
                    {eng.track_temp_offset_c >= 0 ? "+" : ""}
                    {eng.track_temp_offset_c}°C
                  </strong>
                </div>
                <input
                  type="range"
                  min={-10}
                  max={15}
                  step={1}
                  value={eng.track_temp_offset_c}
                  onChange={(e) =>
                    setEng({ ...eng, track_temp_offset_c: parseInt(e.target.value, 10) })
                  }
                  className="w-full accent-orange-500"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Güvenlik Aracı", "Safety Car")}</span>
                  <strong className="text-white">
                    {eng.inject_sc_lap
                      ? pick(`Tur ${eng.inject_sc_lap}`, `Lap ${eng.inject_sc_lap}`)
                      : pick("Yok", "None")}
                  </strong>
                </div>
                <input
                  type="range"
                  min={0}
                  max={Math.max(10, totalLaps - 5)}
                  step={1}
                  value={eng.inject_sc_lap ?? 0}
                  onChange={(e) => {
                    const v = parseInt(e.target.value, 10);
                    setEng({ ...eng, inject_sc_lap: v >= 2 ? v : null });
                  }}
                  className="w-full accent-yellow-400"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Yarış Dışı Kalma Riski", "Retirement Risk")}</span>
                  <strong className="text-white">
                    {eng.dnf_risk === 0 ? pick("Kapalı", "Off") : `${(eng.dnf_risk ?? 1).toFixed(1)}x`}
                  </strong>
                </div>
                <input
                  type="range"
                  min={0}
                  max={5}
                  step={0.5}
                  value={eng.dnf_risk ?? 1}
                  onChange={(e) => setEng({ ...eng, dnf_risk: parseFloat(e.target.value) })}
                  className="w-full accent-red-500"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-400 font-mono mb-1">
                  <span>{pick("Lastik Ömrünün DNF Etkisi", "Tyre Life Effect on DNF")}</span>
                  <strong className="text-white">
                    {eng.tyre_dnf_weight === 0 ? pick("Kapalı", "Off") : `${(eng.tyre_dnf_weight ?? 1).toFixed(1)}x`}
                  </strong>
                </div>
                <input
                  type="range"
                  min={0}
                  max={5}
                  step={0.5}
                  value={eng.tyre_dnf_weight ?? 1}
                  onChange={(e) => setEng({ ...eng, tyre_dnf_weight: parseFloat(e.target.value) })}
                  className="w-full accent-rose-400"
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-2 border-t border-white/10 text-xs">
              <label className="flex items-center gap-2 cursor-pointer text-slate-300">
                <input
                  type="checkbox"
                  checked={reactiveRivals}
                  onChange={(e) => updateSettings({ reactiveRivals: e.target.checked })}
                  className="accent-[#E10600]"
                />
                {pick("Reaktif Rakipler (Undercut Savunması)", "Reactive Rivals (Undercut Cover)")}
              </label>
              <select
                value={mcRuns}
                onChange={(e) => updateSettings({ mcRuns: parseInt(e.target.value, 10) })}
                className="bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-[11px] font-mono"
              >
                <option value={1000}>{pick("1.000 Yarış", "1,000 Races")}</option>
                <option value={5000}>{pick("5.000 Yarış", "5,000 Races")}</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={running || !ready}
              onClick={() => runSim()}
              className="py-2.5 rounded-lg bg-[#E10600] hover:bg-red-600 disabled:opacity-50 text-white text-xs font-bold uppercase flex items-center justify-center gap-1.5"
            >
              {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <FlaskConical className="w-4 h-4" />}
              {pick("Simüle Et", "Simulate")}
            </button>
            <button
              type="button"
              disabled={optimizing || !ready}
              onClick={runOptimize}
              className="py-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-white/15 text-slate-200 text-xs font-bold flex items-center justify-center gap-1.5"
            >
              {optimizing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5 text-amber-400" />}
              {pick("En İyiyi Bul", "Find Optimal")}
            </button>
          </div>
        </div>
      </div>

      {shownFailure &&
        (shownFailure.kind === "retired" ? (
          <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-sky-400" role="alert">
            <h3 className="text-sm font-bold text-white">
              {pick(`${shownFailure.driver} bu yarışı bitiremedi`, `${shownFailure.driver} did not finish this race`)}
            </h3>
            <p className="text-sm text-slate-300 mt-1">
              {pick(
                "Araç her planda gerçekte durduğu turda yarış dışı kaldığı için en iyi strateji aranamıyor. Yarışı bitiren bir pilot seç.",
                "The car stops on the lap it really retired whatever the plan, so there is no best strategy to search for. Pick a driver who finished."
              )}
            </p>
          </div>
        ) : shownFailure.kind === "wet" ? (
          <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-sky-400 flex flex-wrap items-center justify-between gap-3" role="alert">
            <div className="max-w-3xl">
              <h3 className="text-sm font-bold text-white">{pick("Bu yarışta yağmur var", "This race had rain")}</h3>
              <p className="text-sm text-slate-300 mt-1">
                {pick(
                  "Strateji denemesi yağmurlu yarışları henüz desteklemiyor, çünkü lastik hesabı yalnızca kuru zemini biliyor. Devam Sim yağmuru hesaba katıyor: istediğin turdan yarışın devamını simüle edebilirsin.",
                  "What-if does not support wet races yet, because its tyre model only knows a dry track. Continue Sim does handle rain: it simulates the rest of the race from any lap."
                )}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setRaceCenterMode("replay");
                setActiveTab("tracker");
                setContinuationModalOpen(true);
              }}
              className="px-4 py-2 rounded-lg bg-white text-[#0B0E14] text-xs font-bold"
            >
              {pick("Devam Sim'i aç", "Open Continue Sim")}
            </button>
          </div>
        ) : (
          <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-red-400 text-sm text-slate-200" role="alert">
            {pick("Hesaplama tamamlanamadı. Tekrar dene.", "The calculation did not finish. Try again.")}
            <p className="text-[11px] font-mono text-slate-400 mt-1 break-words">{shownFailure.text}</p>
          </div>
        ))}

      {optResults.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {optResults.map((cand) => (
            <button
              key={cand.rank}
              type="button"
              onClick={() => {
                // The optimizer always works from the tyre the driver really started on.
                const next = { start: realPlan?.start ?? startCompound, stops: cand.stops };
                updatePlan(next);
                void runSim(selectedDriver, next);
              }}
              className="text-left f1-glass-panel rounded-xl p-4 border border-amber-400/25 hover:border-amber-400 transition-all"
            >
              <div className="flex items-center justify-between text-[10px] font-bold text-amber-400 uppercase tracking-widest">
                <span>{pick("ÖNERİ", "OPTION")} #{cand.rank}</span>
                <span>{pick("KAZANMA", "WIN")} {fmtPct(cand.win_probability * 100, 1)}</span>
              </div>
              <div className="text-sm font-bold mt-1">
                {cand.stops.length} pit: {[realPlan?.start ?? startCompound, ...cand.stops.map((st) => st.compound)].map((c) => c[0]).join(" → ")}{" "}
                ({cand.stops.map((st) => lapTag(st.pit_lap)).join(", ")})
              </div>
              {cand.rank > 1 && cand.equivalent_to_best && (
                <p className="text-xs text-slate-300 mt-1">
                  {pick("İlk öneriyle arasında anlamlı fark yok", "No meaningful difference from option 1")}
                </p>
              )}
              <div className="mt-2 flex items-center justify-between text-xs font-mono f1-tabular text-slate-300">
                <span>{pick("Beklenen", "Expected")}: P{cand.expected_finish_position.toFixed(2)}</span>
                <span>{pick("Podyum", "Podium")}: {fmtPct(cand.podium_probability * 100, 1)}</span>
              </div>
            </button>
          ))}
        </div>
      )}

      {activeSimulation && focusResult && (
        <div className="space-y-4">
          <StrategyVerdict
            sim={activeSimulation}
            asksWin={ownRun?.featured === true}
            staleReason={staleReason}
            running={running}
            onRerun={() => void runSim()}
            onWatch={() => {
              setGhostEnabled(true);
              setRaceCenterMode("replay");
              setActiveTab("tracker");
            }}
          />

          <div className={`grid grid-cols-1 xl:grid-cols-3 gap-4 transition-opacity ${staleReason ? "opacity-50" : ""}`}>
            <div className="xl:col-span-2 f1-glass-panel rounded-xl p-4">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-bold tracking-wider uppercase text-slate-300">
                  {pick(
                    `Yarış İzi Grafiği (${activeSimulation.focus_driver}) — Referans Tempoya Göre Fark`,
                    `Race Trace (${activeSimulation.focus_driver}) — Gap vs Reference Pace`
                  )}
                </h3>
                <div className="flex items-center gap-3 text-[10px]">
                  <span className="text-slate-400">--- {pick("Gerçek", "Actual")}</span>
                  <span className="text-emerald-400 font-bold">— {pick("Simülasyon", "Simulated")}</span>
                </div>
              </div>
              <svg viewBox="0 0 800 220" className="w-full h-56">
                <polyline
                  fill="none"
                  stroke="#94A3B8"
                  strokeWidth="2"
                  strokeDasharray="6 4"
                  points={tracePath(trace.map((t) => t.actual_gap_sec), 800, 220)}
                />
                <polyline
                  fill="none"
                  stroke="#10B981"
                  strokeWidth="2.8"
                  points={tracePath(trace.map((t) => t.simulated_gap_sec), 800, 220)}
                />
              </svg>
              <div className="flex flex-wrap gap-2 mt-2">
                {(isEn ? activeSimulation.summary_notes_en : activeSimulation.summary_notes).map((note, idx) => (
                  <span
                    key={idx}
                    className="text-[11px] bg-white/[0.06] border border-white/10 rounded-full px-3 py-1 text-slate-200"
                  >
                    {note}
                  </span>
                ))}
              </div>
            </div>

            <div className="f1-glass-panel rounded-xl p-4">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-bold tracking-wider uppercase text-slate-300">
                  {pick("Bitiş Sırası Dağılımı", "Finish Position Distribution")} ({activeSimulation.focus_driver})
                </h3>
                {mc && (
                  <span className="text-[10px] font-mono text-slate-400">
                    {mc.runs} {pick("yarış", "runs")}
                  </span>
                )}
              </div>
              {mc ? (
                <div className="space-y-2">
                  {Array.from({ length: 10 }, (_, idx) => idx + 1).map((pos) => {
                    const prob = mc.position_probabilities[String(pos)] ?? 0;
                    return (
                      <div key={pos} className="flex items-center gap-2 text-xs font-mono f1-tabular">
                        <span className="w-7 text-slate-400 font-bold">P{pos}</span>
                        <div className="flex-1 h-4 rounded bg-white/[0.05] overflow-hidden">
                          <div
                            className="h-full rounded transition-all"
                            style={{
                              width: `${Math.max(prob > 0 ? 2 : 0, prob * 100)}%`,
                              backgroundColor:
                                pos === 1 ? "#A855F7" : pos <= 3 ? "#10B981" : "#0EA5E9",
                            }}
                          />
                        </div>
                        <span className="w-12 text-right text-slate-200">
                          {fmtPct(prob * 100, 1)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-slate-400">
                  {pick("Simülasyonu çalıştır.", "Run simulation first.")}
                </p>
              )}
            </div>
          </div>

          {/* Action Exports + Save Scenario */}
          <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleSaveScenario}
                className="px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-amber-200 text-xs font-bold flex items-center gap-1.5"
              >
                <BookmarkPlus className="w-3.5 h-3.5" /> {pick("Senaryoyu Kaydet", "Save Scenario")}
              </button>
              <button
                type="button"
                onClick={() => exportStrategyHtmlReport(meta, activeSimulation, calibration, focusResult.pit_stops, isEn)}
                className="px-3 py-1.5 rounded-lg bg-emerald-600/25 hover:bg-emerald-600/35 border border-emerald-400/40 text-emerald-200 text-xs font-bold flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" /> {pick("Rapor İndir (HTML/PDF)", "Export Report (HTML/PDF)")}
              </button>
              <button
                type="button"
                onClick={() => exportStrategyMarkdown(meta, activeSimulation, calibration, focusResult.pit_stops, isEn)}
                className="px-3 py-1.5 rounded-lg bg-white/[0.08] hover:bg-white/[0.15] border border-white/15 text-slate-200 text-xs font-semibold flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" /> {pick("Markdown İndir", "Export Markdown")}
              </button>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={multiTeamEnabled}
                onChange={(e) => updateSettings({ multiTeam: e.target.checked })}
                className="accent-[#E10600]"
              />
              {pick(
                "Çoklu Takım Strateji Savaşı (+2 Rakip Pit Müdahalesi)",
                "Multi-Team Strategy Battle (+2 Rival Pit Overrides)"
              )}
            </label>
          </div>

          {multiTeamEnabled && rivalStops.length > 0 && (
            <div className="f1-glass-panel rounded-xl p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
              {rivalStops.map((rs, i) => (
                <div key={rs.driver} className="bg-[#0B0E14] rounded-lg p-2.5 border border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <strong className="text-white">{pick("Rakip", "Rival")} {i + 1}: {rs.driver}</strong>
                  <div className="flex items-center gap-2 font-mono">
                    <span>{pick("Tur", "Lap")}</span>
                    <input
                      type="number"
                      min={2}
                      max={totalLaps - 2}
                      value={rs.pit_lap}
                      onChange={(e) => {
                        const v = Number(e.target.value) || 20;
                        updateRival(i, { pit_lap: v });
                      }}
                      className="w-14 bg-[#131722] border border-white/15 rounded px-1.5 py-0.5 text-white text-center"
                    />
                    <select
                      value={rs.compound}
                      onChange={(e) =>
                        updateRival(i, { compound: e.target.value })
                      }
                      className="bg-[#131722] border border-white/15 rounded px-1.5 py-0.5 text-white"
                    >
                      {COMPOUNDS.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Tyre Degradation Curve Lab */}
          {calibration && calibration.compounds.length > 0 && (
            <div className="f1-glass-panel rounded-xl p-4 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                    {pick(
                      "Lastik Aşınma Eğrisi Laboratuvarı (Kalibre Fizik Modeli)",
                      "Tyre Degradation Curve Lab (Calibrated Physics Model)"
                    )}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {pick(
                      "Her hamur için 1–35 tur aralığında temel fark + doğrusal aşınma + uçurum (cliff) etkisi.",
                      "Base offset + linear degradation + cliff penalty across 1–35 tyre laps for each compound."
                    )}
                  </p>
                </div>
                <div className="flex items-center gap-3 text-[10px] font-mono">
                  {calibration.compounds.map((c) => (
                    <span key={c.compound} className="flex items-center gap-1" style={{ color: compoundColor(c.compound) }}>
                      ● {c.compound} ({pick("Cliff", "Cliff")} {lapTag(c.cliff_start_lap)})
                    </span>
                  ))}
                </div>
              </div>
              <svg viewBox="0 0 640 160" className="w-full h-[160px] bg-[#0B0E14] rounded-lg border border-white/[0.06]">
                {[0, 1, 2, 3, 4].map((step) => {
                  const y = 140 - step * 30;
                  return (
                    <g key={step}>
                      <line x1="36" x2="624" y1={y} y2={y} stroke="rgba(255,255,255,0.06)" />
                      <text x="8" y={y + 3} fontSize="9" fill="#64748B" fontFamily="monospace">
                        +{step.toFixed(0)}s
                      </text>
                    </g>
                  );
                })}
                {calibration.compounds.map((c) => {
                  const pts = Array.from({ length: 35 }, (_, i) => {
                    const age = i + 1;
                    const over = Math.max(0, age - c.cliff_start_lap);
                    const delta = c.base_offset_sec + c.linear_deg_sec_per_lap * (age - 1) + c.quadratic_cliff_sec * over * over;
                    const x = 36 + (i / 34) * 588;
                    const y = Math.max(10, Math.min(148, 130 - delta * 26));
                    return `${x.toFixed(2)},${y.toFixed(2)}`;
                  }).join(" ");
                  const cx = 36 + (Math.min(34, Math.max(0, c.cliff_start_lap - 1)) / 34) * 588;
                  return (
                    <g key={c.compound}>
                      <line x1={cx.toFixed(2)} x2={cx.toFixed(2)} y1="10" y2="145" stroke={compoundColor(c.compound)} strokeDasharray="3 3" strokeOpacity="0.4" />
                      <polyline fill="none" stroke={compoundColor(c.compound)} strokeWidth="2.4" points={pts} />
                    </g>
                  );
                })}
              </svg>
            </div>
          )}

          {/* Saved Scenarios Side-by-Side Comparison */}
          {savedScenarios.length > 0 && (
            <div className="f1-glass-panel rounded-xl p-4 space-y-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                {pick("Kaydedilen Senaryolar Kıyaslaması", "Saved Scenarios Comparison")} ({savedScenarios.length})
              </h3>
              <div className="overflow-x-auto">
                <table className="w-full text-[11px] font-mono f1-tabular">
                  <thead className="text-[9.5px] text-slate-400 border-b border-white/10">
                    <tr>
                      <th className="py-1 text-left">{pick("SENARYO", "SCENARIO")}</th>
                      <th className="py-1 text-left">{pick("PİLOT", "DRIVER")}</th>
                      <th className="py-1 text-left">{pick("STRATEJİ", "STRATEGY")}</th>
                      <th className="py-1 text-right">{pick("BEK. SIRA", "EXP. POS")}</th>
                      <th className="py-1 text-right">{pick("GALİB.", "WIN")}</th>
                      <th className="py-1 text-right">{pick("PODYUM", "PODIUM")}</th>
                      <th className="py-1 text-right">{pick("Δ SÜRE", "TIME Δ")}</th>
                      <th className="py-1 text-center">{pick("SİL", "DEL")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {savedScenarios.map((sc) => (
                      <tr key={sc.id} className="hover:bg-white/[0.03]">
                        <td className="py-1.5 font-sans text-white">{sc.label}</td>
                        <td className="py-1.5 text-slate-200">{sc.driver}</td>
                        <td className="py-1.5 text-amber-300">{sc.stops_text}</td>
                        <td className="py-1.5 text-right text-white">P{sc.expected_pos.toFixed(2)}</td>
                        <td className="py-1.5 text-right text-purple-300">{fmtPct(sc.win_prob * 100, 1)}</td>
                        <td className="py-1.5 text-right text-emerald-300">{fmtPct(sc.podium_prob * 100, 1)}</td>
                        <td className="py-1.5 text-right text-slate-300">
                          {sc.delta_sec != null ? `${sc.delta_sec > 0 ? "+" : ""}${sc.delta_sec.toFixed(2)}s` : "—"}
                        </td>
                        <td className="py-1.5 text-center">
                          <button type="button" onClick={() => deleteScenario(sc.id)} className="text-slate-500 hover:text-red-400">
                            <Trash2 className="w-3.5 h-3.5 inline" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
});
