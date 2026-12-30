"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AiEngineerDrawer } from "@/components/AiEngineerDrawer";
import { BattleModeView } from "@/components/BattleModeView";
import { ContinuationModal } from "@/components/ContinuationModal";
import { DestructorsLedgerView } from "@/components/DestructorsLedgerView";
import { GamePanel } from "@/components/GamePanel";
import { LeaderboardStrip } from "@/components/LeaderboardStrip";
import { LiveOpenF1View } from "@/components/LiveOpenF1View";
import { ModelValidationView } from "@/components/ModelValidationView";
import { PitWallRadioBar } from "@/components/PitWallRadioBar";
import { RaceStoryView } from "@/components/RaceStoryView";
import { RadialTelemetryGauge } from "@/components/RadialTelemetryGauge";
import { SeasonsCatalogView } from "@/components/SeasonsCatalogView";
import { SettingsModal } from "@/components/SettingsModal";
import { StrategyLabView } from "@/components/StrategyLabView";
import { SubNavPlaybackBar } from "@/components/SubNavPlaybackBar";
import { TopBroadcastBar } from "@/components/TopBroadcastBar";
import { TrackMapCanvas } from "@/components/TrackMapCanvas";
import { WeatherRadarPanel } from "@/components/WeatherRadarPanel";
import { f1Api } from "@/lib/api";
import { sampleContinuationAtTime } from "@/lib/continuationReplay";
import { addOrder } from "@/lib/gameMode";
import { forgetGame, readSavedGame, saveGame } from "@/lib/gameSave";
import {
  buildCrossings,
  firstOpenLap,
  gameEndSec,
  knownStatesAt,
  lastSettledLap,
  orderDeadlineSec,
  pitDoneSec,
  type Crossings,
  type KnownState,
} from "@/lib/gameSession";
import { useI18n } from "@/lib/i18n";
import { buildLapStarts, buildSectorBests, raceLapAt } from "@/lib/raceTime";
import { buildLapCrossings, runningOrder } from "@/lib/runningOrder";
import { readUrlState, writeUrlState } from "@/lib/urlState";
import { useTelemetryBuffer } from "@/lib/useTelemetryBuffer";
import { useRaceStore } from "@/store/useRaceStore";
import type {
  ContinuationDriverLapState,
  ContinuationFlagType,
  ContinuationRequest,
  ContinuationResponse,
  DriverInfo,
  GameOrder,
  LapRecord,
  OllamaHealth,
  PitStopRecord,
  PresetRace,
  RaceCalibration,
  RaceControlEvent,
  ReplayWindow,
  SessionMeta,
  StintRecord,
  TelemetrySample,
  TrackResponse,
  WeatherSample,
} from "@/types/api";

const CHUNK_SEC = 45;

/** At high speed the replay needs a longer runway than one normal chunk. */
const chunkFor = (speed: number) => Math.max(CHUNK_SEC, speed * 3);
const lookaheadFor = (speed: number) => Math.max(18, speed * 1.5);

interface RaceData {
  raceId: string;
  meta: SessionMeta | null;
  windowInfo: ReplayWindow | null;
  drivers: DriverInfo[];
  track: TrackResponse | null;
  laps: LapRecord[];
  stints: StintRecord[];
  pits: PitStopRecord[];
  raceControl: RaceControlEvent[];
  weatherSamples: WeatherSample[];
  calibration: RaceCalibration | null;
}

/** Game Mode odds are worked out again after this many race laps without an order. */
const ODDS_REFRESH_LAPS = 5;

const EMPTY_RACE: RaceData = {
  raceId: "",
  meta: null,
  windowInfo: null,
  drivers: [],
  track: null,
  laps: [],
  stints: [],
  pits: [],
  raceControl: [],
  weatherSamples: [],
  calibration: null,
};

export default function HomePage() {
  const {
    raceId,
    setRaceId,
    activeTab,
    setActiveTab,
    raceCenterMode,
    setRaceCenterMode,
    selectedDriver,
    setSelectedDriver,
    isPlaying,
    playbackSpeed,
    setPlaybackSpeed,
    radarOpen,
    setRadarOpen,
    activeSimulation,
    activeContinuation,
    setActiveContinuation,
    activeGame,
    setLocale,
    setIsPlaying,
    ghostEnabled,
    racesVersion,
    aiHealthVersion,
  } = useRaceStore();
  const { isEn, pick, fmtPct } = useI18n();

  // Capital letters follow the page language: Turkish would write "PROBABİLİTY"
  useEffect(() => {
    document.documentElement.lang = isEn ? "en" : "tr";
  }, [isEn]);

  const [races, setRaces] = useState<SessionMeta[]>([]);
  const [presets, setPresets] = useState<PresetRace[]>([]);
  const [aiHealth, setAiHealth] = useState<OllamaHealth | null>(null);
  const [loadedRace, setLoadedRace] = useState<RaceData>(EMPTY_RACE);
  // Never show one race's data under another race's name while the new one loads.
  const raceReady = loadedRace.raceId === raceId;
  const {
    meta,
    windowInfo,
    drivers,
    track,
    laps,
    stints,
    pits,
    raceControl,
    weatherSamples,
    calibration,
  } = raceReady ? loadedRace : EMPTY_RACE;
  const [bootError, setBootError] = useState<string | null>(null);
  const [raceError, setRaceError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const timeRef = useRef<number>(0);
  const telemetry = useTelemetryBuffer();
  const pendingLapRef = useRef<number | null>(null);
  const [urlReady, setUrlReady] = useState(false);
  const [positionsPending, setPositionsPending] = useState(false);

  const [displayTimeSec, setDisplayTimeSec] = useState(0);
  const [samplesByDriver, setSamplesByDriver] = useState<Record<string, TelemetrySample>>({});
  const [trailsByDriver, setTrailsByDriver] = useState<
    Record<string, Array<{ x: number; y: number; throttle: number; brake: number }>>
  >({});
  const [contDriverStates, setContDriverStates] = useState<Record<
    string,
    ContinuationDriverLapState
  > | null>(null);
  const [contFlag, setContFlag] = useState<ContinuationFlagType | null>(null);
  const [contLapOverride, setContLapOverride] = useState<number | null>(null);

  const trackRef = useRef<TrackResponse | null>(null);
  const contRef = useRef<ContinuationResponse | null>(null);
  const crossingsRef = useRef<Crossings | null>(null);

  // Game Mode: how far the user has seen, and the order now being worked out.
  const reachedRef = useRef(0);
  const holdRef = useRef<number | null>(null);
  const orderSeqRef = useRef(0);
  const pendingRequestRef = useRef<ContinuationRequest | null>(null);
  const oddsRefreshRef = useRef(false);
  const beforeGameRef = useRef<{ speed: number; radar: boolean } | null>(null);
  const [gameBusy, setGameBusy] = useState(false);
  const [gameError, setGameError] = useState<string | null>(null);
  useEffect(() => {
    trackRef.current = track;
  }, [track]);

  // Open the view named in the address bar before the first race is requested.
  useEffect(() => {
    const url = readUrlState(window.location.search);
    if (url.race) setRaceId(url.race);
    if (url.tab) setActiveTab(url.tab);
    if (url.driver) setSelectedDriver(url.driver);
    pendingLapRef.current = url.lap ?? null;
    setUrlReady(true);
  }, [setRaceId, setActiveTab, setSelectedDriver]);

  useEffect(() => {
    try {
      const saved = localStorage.getItem("apexpulse_locale");
      if (saved === "en" || saved === "tr") {
        setLocale(saved);
      }
    } catch {
      // ignore storage errors
    }
  }, [setLocale]);

  useEffect(() => {
    if (!urlReady) return;
    Promise.all([f1Api.getRaces(), f1Api.getPresets()])
      .then(([rResp, pResp]) => {
        setBootError(null);
        setRaces(rResp.races);
        setPresets(pResp.presets);
        const current = useRaceStore.getState().raceId;
        if (rResp.races.length > 0 && !rResp.races.some((r) => r.race_id === current)) {
          pendingLapRef.current = null;
          setRaceId(rResp.races[0].race_id);
        }
      })
      .catch((err) => {
        setBootError(err instanceof Error ? err.message : "Backend API unreachable");
      });
  }, [urlReady, racesVersion, reloadKey, setRaceId]);

  useEffect(() => {
    f1Api
      .getAiStatus()
      .then((ai) => setAiHealth(ai))
      .catch(() => null);
  }, [aiHealthVersion]);

  const sampleAtTime = useCallback((t: number) => {
    const cont = contRef.current;
    if (cont && t > cont.handoff_time_sec) {
      const snap = sampleContinuationAtTime(cont, trackRef.current, t);
      setSamplesByDriver(snap.samplesByDriver);
      setTrailsByDriver(snap.trailsByDriver);
      setContDriverStates(snap.driverStateMap);
      setContFlag(snap.activeFlag);
      setContLapOverride(snap.activeLap);
      setPositionsPending(false);
      return;
    }
    setContDriverStates(null);
    setContFlag(null);
    setContLapOverride(null);

    // Keep the last known picture until the right window has arrived.
    if (!telemetry.covers(t)) {
      setPositionsPending(true);
      return;
    }
    setPositionsPending(false);

    const out: Record<string, TelemetrySample> = {};
    const trails: Record<string, Array<{ x: number; y: number; throttle: number; brake: number }>> =
      {};
    for (const [drv, arr] of telemetry.samples.entries()) {
      if (arr.length === 0) continue;
      let lo = 0;
      let hi = arr.length - 1;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (arr[mid].session_time_sec <= t) lo = mid;
        else hi = mid - 1;
      }
      const a = arr[lo];
      const b = arr[Math.min(lo + 1, arr.length - 1)];
      const dt = b.session_time_sec - a.session_time_sec;
      const frac = dt > 1e-6 ? Math.min(1, Math.max(0, (t - a.session_time_sec) / dt)) : 0;

      out[drv] = {
        ...a,
        session_time_sec: t,
        norm_x: a.norm_x + (b.norm_x - a.norm_x) * frac,
        norm_y: a.norm_y + (b.norm_y - a.norm_y) * frac,
        speed: a.speed + (b.speed - a.speed) * frac,
        rpm: a.rpm + (b.rpm - a.rpm) * frac,
        throttle: a.throttle + (b.throttle - a.throttle) * frac,
      };

      const startIdx = Math.max(0, lo - 14);
      trails[drv] = arr.slice(startIdx, lo + 1).map((pt) => ({
        x: pt.norm_x,
        y: pt.norm_y,
        throttle: pt.throttle,
        brake: pt.brake,
      }));
    }
    setSamplesByDriver(out);
    setTrailsByDriver(trails);
  }, [telemetry]);

  const handleSeek = useCallback(
    async (target: number) => {
      // A game cannot be scrubbed into its own future.
      const t = useRaceStore.getState().activeGame ? Math.min(target, reachedRef.current) : target;
      timeRef.current = t;
      setDisplayTimeSec(t);
      sampleAtTime(t);
      const cont = contRef.current;
      if (cont && t > cont.handoff_time_sec) return;
      const ready = await telemetry.seek(t, chunkFor(useRaceStore.getState().playbackSpeed));
      // Playback may have moved on while the window was loading.
      if (ready) sampleAtTime(timeRef.current);
    },
    [telemetry, sampleAtTime]
  );

  useEffect(() => {
    if (!urlReady) return;
    let active = true;
    setRaceError(null);
    telemetry.reset(raceId);
    setSamplesByDriver({});
    setTrailsByDriver({});

    Promise.all([
      f1Api.getMeta(raceId),
      f1Api.getReplayWindow(raceId),
      f1Api.getDrivers(raceId),
      f1Api.getTrack(raceId),
      f1Api.getLaps(raceId),
      f1Api.getStints(raceId),
      f1Api.getPits(raceId).catch(() => ({ race_id: raceId, pits: [] })),
      f1Api.getWeather(raceId),
      f1Api.getRaceControl(raceId).catch(() => ({ race_id: raceId, events: [] })),
      f1Api.getCalibration(raceId).catch(() => null),
    ])
      .then(([m, win, drvResp, trk, lapResp, stintResp, pitResp, wResp, rcResp, calResp]) => {
        if (!active) return;
        setLoadedRace({
          raceId,
          meta: m,
          windowInfo: win,
          drivers: drvResp.drivers,
          track: trk,
          laps: lapResp.laps,
          stints: stintResp.stints,
          pits: pitResp.pits,
          raceControl: rcResp.events,
          weatherSamples: wResp.samples,
          calibration: calResp,
        });

        const field = drvResp.drivers;
        if (field.length > 0 && !field.some((d) => d.driver === useRaceStore.getState().selectedDriver)) {
          setSelectedDriver((field.find((d) => d.grid_position === 1) ?? field[0]).driver);
        }

        const lap = pendingLapRef.current;
        pendingLapRef.current = null;
        const lapStart = lap != null ? buildLapStarts(lapResp.laps)[lap] : undefined;
        void handleSeek(Math.max(win.race_start_sec, lapStart ?? win.race_start_sec));
      })
      .catch((err) => {
        if (active) setRaceError(err instanceof Error ? err.message : "Failed to load race");
      });

    return () => {
      active = false;
    };
  }, [urlReady, raceId, reloadKey, telemetry, handleSeek, setSelectedDriver]);

  // Leaving a simulated continuation puts the measured cars back on the map.
  useEffect(() => {
    const wasActive = contRef.current != null;
    contRef.current = activeContinuation;
    if (activeContinuation) return;
    setContDriverStates(null);
    setContFlag(null);
    setContLapOverride(null);
    if (wasActive && raceReady) void handleSeek(timeRef.current);
  }, [activeContinuation, raceReady, handleSeek]);

  const handleStartContinuation = useCallback(
    (cont: ContinuationResponse, request: ContinuationRequest | null) => {
      orderSeqRef.current += 1;
      pendingRequestRef.current = null;
      holdRef.current = null;
      setGameBusy(false);
      setGameError(null);
      contRef.current = cont;
      setActiveContinuation(cont, request ? { request } : null);
      if (request) {
        const { playbackSpeed: speed, radarOpen: radar } = useRaceStore.getState();
        beforeGameRef.current ??= { speed, radar };
        if (speed > 5) setPlaybackSpeed(5);
        setRadarOpen(false);
        if (request.game?.driver) setSelectedDriver(request.game.driver);
        setRaceCenterMode("replay");
        setActiveTab("tracker");
      }
      const startT = Math.max(0, cont.handoff_time_sec + 0.2);
      timeRef.current = startT;
      reachedRef.current = startT;
      setDisplayTimeSec(startT);
      sampleAtTime(startT);
      setIsPlaying(true);
    },
    [
      setActiveContinuation,
      setActiveTab,
      setIsPlaying,
      setPlaybackSpeed,
      setRaceCenterMode,
      setRadarOpen,
      setSelectedDriver,
      sampleAtTime,
    ]
  );

  // A page reload picks the game up where it was, paused.
  const resumeTriedRef = useRef(false);
  const [resuming, setResuming] = useState(false);
  useEffect(() => {
    if (!urlReady || !raceReady || resumeTriedRef.current) return;
    resumeTriedRef.current = true;
    const saved = readSavedGame(raceId);
    if (!saved) {
      forgetGame();
      return;
    }
    setResuming(true);
    f1Api
      .continueSimulation(raceId, saved.request)
      .then((cont) => {
        const now = useRaceStore.getState();
        if (now.raceId !== raceId || now.activeContinuation) return;
        handleStartContinuation(cont, saved.request);
        reachedRef.current = Math.max(cont.handoff_time_sec, saved.reachedSec);
        timeRef.current = Math.min(saved.timeSec, reachedRef.current);
        setDisplayTimeSec(timeRef.current);
        sampleAtTime(timeRef.current);
        setIsPlaying(false);
      })
      // Kept in storage: the next reload tries again
      .catch(() => null)
      .finally(() => setResuming(false));
  }, [urlReady, raceReady, raceId, handleStartContinuation, sampleAtTime, setIsPlaying]);

  useEffect(() => {
    if (!activeGame) return;
    const save = () => saveGame(activeGame.request, timeRef.current, reachedRef.current);
    save();
    window.addEventListener("pagehide", save);
    return () => window.removeEventListener("pagehide", save);
  }, [activeGame]);

  // However a game ends, put the screen back as it was before.
  const gameRunning = activeGame != null;
  const hadGameRef = useRef(false);
  useEffect(() => {
    if (gameRunning) {
      hadGameRef.current = true;
      return;
    }
    if (hadGameRef.current) forgetGame();
    hadGameRef.current = false;
    orderSeqRef.current += 1;
    pendingRequestRef.current = null;
    holdRef.current = null;
    setGameBusy(false);
    setGameError(null);
    if (beforeGameRef.current) {
      setPlaybackSpeed(beforeGameRef.current.speed);
      setRadarOpen(beforeGameRef.current.radar);
      beforeGameRef.current = null;
    }
  }, [gameRunning, setPlaybackSpeed, setRadarOpen]);

  const handleOrder = useCallback(
    async (order: GameOrder) => {
      const cont = contRef.current;
      const game = useRaceStore.getState().activeGame;
      if (!cont || !game) return;

      const now = Math.max(timeRef.current, cont.handoff_time_sec);
      const openLap = firstOpenLap(cont, now);
      const lap = Math.max(order.lap, openLap);
      if (lap > cont.total_laps) {
        setGameError(pick("Son turdayız; yeni emir verilemez.", "This is the last lap; no more orders."));
        return;
      }

      // Ordering after a rewind replays the race from here; addOrder forgets the later orders.
      const reachedBefore = reachedRef.current;
      const base = pendingRequestRef.current ?? game.request;
      const request: ContinuationRequest = {
        ...base,
        game: {
          ...base.game,
          orders: addOrder(base.game?.orders ?? [], { ...order, lap }),
          odds_from_lap: crossingsRef.current
            ? lastSettledLap(cont, crossingsRef.current, base.game?.driver ?? "", now)
            : cont.from_lap,
        },
      };
      const seq = ++orderSeqRef.current;
      pendingRequestRef.current = request;
      reachedRef.current = now;
      holdRef.current = orderDeadlineSec(cont, openLap);
      setGameBusy(true);
      setGameError(null);
      try {
        const next = await f1Api.continueSimulation(request.race_id, request);
        if (seq !== orderSeqRef.current) return;
        contRef.current = next;
        setActiveContinuation(next, { request });
        sampleAtTime(timeRef.current);
      } catch (err) {
        if (seq !== orderSeqRef.current) return;
        reachedRef.current = Math.max(reachedBefore, timeRef.current);
        setGameError(
          err instanceof Error ? err.message : pick("API yanıt vermedi", "The API did not answer")
        );
      }
      pendingRequestRef.current = null;
      holdRef.current = null;
      setGameBusy(false);
    },
    [pick, sampleAtTime, setActiveContinuation]
  );

  useEffect(() => {
    if (!isPlaying || !windowInfo || activeTab !== "tracker" || raceCenterMode !== "replay") return;
    let rafId = 0;
    let lastTs = performance.now();

    const tick = (now: number) => {
      const dtSec = Math.min(0.1, (now - lastTs) / 1000);
      lastTs = now;
      const cont = contRef.current;
      const inGame = cont != null && useRaceStore.getState().activeGame != null;
      const effectiveEnd = inGame
        ? gameEndSec(cont)
        : cont
        ? Math.max(windowInfo.race_end_sec, cont.simulated_finish_time_sec)
        : windowInfo.race_end_sec;
      let nextT = timeRef.current + dtSec * playbackSpeed;
      if (inGame) {
        // Wait at the lap line if the answer to an order has not come back yet.
        if (holdRef.current != null) nextT = Math.min(nextT, Math.max(timeRef.current, holdRef.current));
        nextT = Math.min(nextT, effectiveEnd);
        reachedRef.current = Math.max(reachedRef.current, nextT);
      } else if (nextT >= effectiveEnd) {
        nextT = windowInfo.race_start_sec;
      }
      timeRef.current = nextT;
      setDisplayTimeSec(nextT);
      sampleAtTime(nextT);

      if (!cont || nextT <= cont.handoff_time_sec) {
        telemetry.ensure(nextT, lookaheadFor(playbackSpeed), chunkFor(playbackSpeed));
      }
      if (inGame && nextT >= effectiveEnd) {
        setIsPlaying(false);
        return;
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [isPlaying, playbackSpeed, windowInfo, activeTab, raceCenterMode, telemetry, sampleAtTime, setIsPlaying]);

  const lapStarts = useMemo(() => buildLapStarts(laps), [laps]);
  const sectorBests = useMemo(() => buildSectorBests(laps), [laps]);

  // The race lap is the leader's lap, whoever is selected.
  const currentLap = useMemo(() => {
    if (contLapOverride != null) return contLapOverride;
    if (!windowInfo) return 1;
    const lap = raceLapAt(lapStarts, displayTimeSec);
    if (lap != null) return Math.min(windowInfo.total_laps, Math.max(1, lap));
    const elapsed = Math.max(0, displayTimeSec - windowInfo.race_start_sec);
    const dur = Math.max(1, windowInfo.race_end_sec - windowInfo.race_start_sec);
    return Math.min(
      windowInfo.total_laps,
      Math.max(1, Math.floor((elapsed / dur) * windowInfo.total_laps) + 1)
    );
  }, [contLapOverride, displayTimeSec, windowInfo, lapStarts]);

  // Changes once per lap at most, never per frame.
  useEffect(() => {
    if (!urlReady || !raceReady || pendingLapRef.current != null) return;
    writeUrlState({ race: raceId, tab: activeTab, driver: selectedDriver, lap: currentLap });
  }, [urlReady, raceReady, raceId, activeTab, selectedDriver, currentLap]);

  const handleSeekLap = useCallback(
    (lap: number) => {
      const t = Math.max(windowInfo?.race_start_sec ?? 0, lapStarts[lap] ?? windowInfo?.race_start_sec ?? 0);
      // Story laps belong to the real race, so leave a simulation that would cover them.
      const cont = contRef.current;
      if (cont && t > cont.handoff_time_sec) {
        if (
          useRaceStore.getState().activeGame &&
          !window.confirm(
            pick(
              "Gerçek yarışın bu turuna gitmek oyunu bitirir. Devam edilsin mi?",
              "Going to this lap of the real race ends your game. Continue?"
            )
          )
        ) {
          return;
        }
        contRef.current = null;
        setActiveContinuation(null);
      }
      setRaceCenterMode("replay");
      setActiveTab("tracker");
      void handleSeek(t);
    },
    [windowInfo, lapStarts, handleSeek, pick, setActiveContinuation, setActiveTab, setRaceCenterMode]
  );

  const lapCrossings = useMemo(() => buildLapCrossings(laps), [laps]);
  const positions = useMemo(
    () => runningOrder(drivers, laps, lapCrossings, displayTimeSec),
    [drivers, laps, lapCrossings, displayTimeSec]
  );

  // Places come from completed laps only. Game Mode shows nothing else about a car either.
  const crossings = useMemo(
    () => (activeContinuation ? buildCrossings(activeContinuation, laps) : null),
    [activeContinuation, laps]
  );
  crossingsRef.current = crossings;
  const knownStates = useMemo(
    () => (crossings && contDriverStates ? knownStatesAt(crossings, displayTimeSec) : null),
    [crossings, contDriverStates, displayTimeSec]
  );
  const shownStates = useMemo<Record<string, KnownState> | null>(() => {
    if (!knownStates || !contDriverStates) return contDriverStates;
    if (gameRunning) return knownStates;
    return Object.fromEntries(
      Object.values(contDriverStates).map((s) => [
        s.driver,
        { ...s, pos: knownStates[s.driver]?.pos ?? s.pos },
      ])
    );
  }, [knownStates, contDriverStates, gameRunning]);
  const shownPositions = useMemo(() => {
    if (!knownStates) return positions;
    const count = Object.keys(knownStates).length;
    const others = drivers.filter((d) => !knownStates[d.driver]);
    return Object.fromEntries([
      ...Object.values(knownStates).map((s) => [s.driver, s.pos] as const),
      ...others.map((d, i) => [d.driver, count + i + 1] as const),
    ]);
  }, [knownStates, positions, drivers]);
  const gameDriver = activeGame?.request.game?.driver ?? "";
  const settledLap =
    gameRunning && activeContinuation && crossings
      ? lastSettledLap(activeContinuation, crossings, gameDriver, displayTimeSec)
      : null;
  const gameEnd = useMemo(
    () => (gameRunning && activeContinuation ? gameEndSec(activeContinuation) : null),
    [gameRunning, activeContinuation]
  );
  const gameFinished = gameEnd != null && reachedRef.current >= gameEnd;
  const gameDriverOut = Boolean(gameRunning && knownStates?.[gameDriver]?.retired);
  const lastLapByDriver = useMemo(() => {
    const out: Record<string, number> = {};
    for (const l of laps) out[l.Driver] = Math.max(out[l.Driver] ?? 0, l.LapNumber);
    return out;
  }, [laps]);

  const mergedPits = useMemo<PitStopRecord[]>(() => {
    if (!activeContinuation) return pits;
    const base = pits.filter((p) => p.lap <= activeContinuation.from_lap);
    const simPits: PitStopRecord[] = activeContinuation.pit_events.map((p, idx) => ({
      driver: p.driver,
      team: p.team,
      lap: p.lap,
      stop_number: idx + 1,
      old_compound: p.old_compound,
      new_compound: p.new_compound,
      in_lap_sec: null,
      out_lap_sec: null,
      pit_loss_sec: p.pit_loss_sec,
      est_stationary_sec: null,
      session_time_sec: pitDoneSec(activeContinuation, p),
    }));
    return [...base, ...simPits];
  }, [pits, activeContinuation]);

  // Replay panels only show stops that have already happened at the current time.
  const visiblePits = useMemo(
    () =>
      mergedPits.filter((p) =>
        p.session_time_sec != null ? p.session_time_sec <= displayTimeSec : p.lap < currentLap
      ),
    [mergedPits, displayTimeSec, currentLap]
  );

  const mergedRaceControl = useMemo<RaceControlEvent[]>(() => {
    if (!activeContinuation) return raceControl;
    const base = raceControl.filter((ev) => (ev.lap ?? 0) <= activeContinuation.from_lap);
    const simEvents: RaceControlEvent[] = activeContinuation.flag_events.map((ev) => ({
      session_time_sec: ev.session_time_sec,
      lap: ev.lap,
      category: pick("SİM BAYRAK", "SIM FLAG"),
      message: isEn
        ? `${ev.cause_en} (Lap probability: ${fmtPct(ev.trigger_probability_pct, 2)})`
        : `${ev.cause_tr} (Tur olasılığı: ${fmtPct(ev.trigger_probability_pct, 2)})`,
      flag: ev.flag_type,
      scope: "Track",
      sector: null,
    }));
    return [...base, ...simEvents];
  }, [raceControl, activeContinuation, isEn, pick, fmtPct]);

  const activeFlagCause = useMemo(() => {
    if (!activeContinuation || !contFlag || contFlag === "GREEN") return null;
    const ev = activeContinuation.flag_events.find(
      (e) => currentLap >= e.lap && currentLap <= e.end_lap
    );
    return (isEn ? ev?.cause_en : ev?.cause_tr) ?? null;
  }, [activeContinuation, contFlag, currentLap, isEn]);

  const activeWeather = useMemo(() => {
    if (!weatherSamples.length) return null;
    let best = weatherSamples[0];
    let bestDist = Math.abs(best.session_time_sec - displayTimeSec);
    for (let i = 1; i < weatherSamples.length; i++) {
      const dist = Math.abs(weatherSamples[i].session_time_sec - displayTimeSec);
      if (dist < bestDist) {
        best = weatherSamples[i];
        bestDist = dist;
      }
    }
    return best;
  }, [weatherSamples, displayTimeSec]);

  const selectedDriverObj = drivers.find((d) => d.driver === selectedDriver);
  const selectedSample = samplesByDriver[selectedDriver] || null;
  const selectedState = shownStates?.[selectedDriver];
  const selectedLife = selectedState?.tyre_life_pct;
  const radioState = useMemo<ContinuationDriverLapState | null>(
    () =>
      selectedState && selectedLife != null ? { ...selectedState, tyre_life_pct: selectedLife } : null,
    [selectedState, selectedLife]
  );

  // Live Pit Rejoin Ghost Marker predictor (walk back pitLoss/baseLap fraction along track)
  const rejoinMarker = useMemo(() => {
    if (!track || track.points.length < 10 || !selectedSample) return null;
    const pts = track.points;
    const n = pts.length;
    let bestI = 0;
    let bestD = Infinity;
    for (let i = 0; i < n; i++) {
      const d = Math.hypot(pts[i].norm_x - selectedSample.norm_x, pts[i].norm_y - selectedSample.norm_y);
      if (d < bestD) {
        bestD = d;
        bestI = i;
      }
    }
    const pitLoss = calibration?.pit_loss?.green_flag_loss_sec ?? 21.0;
    const baseLap = calibration?.base_lap_time_sec ?? 82.0;
    const fracBack = Math.min(0.45, Math.max(0.12, pitLoss / Math.max(55, baseLap)));
    const rejoinI = (bestI - Math.round(fracBack * n) + n) % n;
    const rx = pts[rejoinI].norm_x;
    const ry = pts[rejoinI].norm_y;

    let nearestRival: string | null = null;
    let nearestDist = 0.085;
    for (const [drv, s] of Object.entries(samplesByDriver)) {
      if (drv === selectedDriver) continue;
      const d = Math.hypot(s.norm_x - rx, s.norm_y - ry);
      if (d < nearestDist) {
        nearestDist = d;
        nearestRival = drv;
      }
    }
    return {
      norm_x: rx,
      norm_y: ry,
      isCleanAir: nearestRival === null,
      nearestRival,
    };
  }, [track, selectedSample, samplesByDriver, selectedDriver, calibration]);

  // Quietly keep the odds current. Runs at most once per lap; a failure is retried on the next.
  useEffect(() => {
    const game = useRaceStore.getState().activeGame;
    const cont = contRef.current;
    const oddsLap = cont?.game?.odds?.from_lap;
    if (!game || !cont || oddsLap == null || !isPlaying || gameFinished) return;
    if (pendingRequestRef.current || oddsRefreshRef.current) return;
    if (settledLap == null || settledLap - oddsLap < ODDS_REFRESH_LAPS || gameDriverOut) return;
    if (timeRef.current >= (cont.standings[0]?.total_race_time_sec ?? Infinity)) return;

    const seq = orderSeqRef.current;
    const request: ContinuationRequest = {
      ...game.request,
      game: { ...game.request.game, odds_from_lap: settledLap },
    };
    oddsRefreshRef.current = true;
    f1Api
      .continueSimulation(request.race_id, request)
      .then((next) => {
        const current = contRef.current;
        // An order given meanwhile (or a new game) brings its own, newer odds.
        if (seq !== orderSeqRef.current || !current?.game || !next.game?.odds) return;
        // Same orders, same race: only the odds are new.
        const refreshed = { ...current, game: { ...current.game, odds: next.game.odds } };
        contRef.current = refreshed;
        setActiveContinuation(refreshed, { request });
      })
      .catch(() => null)
      .finally(() => {
        oddsRefreshRef.current = false;
      });
  }, [settledLap, isPlaying, gameFinished, gameDriverOut, setActiveContinuation]);

  const handleExitGame = useCallback(() => {
    setIsPlaying(false);
    setActiveContinuation(null);
  }, [setActiveContinuation, setIsPlaying]);

  // Only these views need an ingested race; the others must stay usable without one.
  const needsRace =
    (activeTab === "tracker" && raceCenterMode === "replay") ||
    activeTab === "story" ||
    activeTab === "battle" ||
    activeTab === "strategy" ||
    activeTab === "validation";
  const isRaceMissing = !bootError && raceError != null && raceError.includes("404");
  const visibleError = bootError ?? (needsRace ? raceError : null);

  return (
    <div className="h-dvh w-full flex flex-col overflow-hidden bg-[#0B0E14]">
      <TopBroadcastBar races={races} aiHealth={aiHealth} />
      <SubNavPlaybackBar
        windowInfo={windowInfo}
        displayTimeSec={displayTimeSec}
        currentLap={currentLap}
        gameReachedSec={gameRunning ? reachedRef.current : null}
        onSeek={handleSeek}
      />

      {visibleError ? (
        <main className="flex-1 flex items-center justify-center p-6">
          <div className="f1-glass-panel rounded-xl p-6 max-w-lg text-center space-y-3 border-red-500/40">
            <h2 className="text-lg font-bold text-[#E10600]">
              {isRaceMissing
                ? pick("Bu yarışın verisi yok", "This race has no data yet")
                : bootError
                  ? pick("API'ye ulaşılamıyor", "Cannot reach the API")
                  : pick("Yarış yüklenemedi", "Could not load the race")}
            </h2>
            <p className="text-sm text-slate-300">
              {isRaceMissing
                ? pick(
                    "Yarış verisi indirilmemiş. Sezonlar sekmesinden bir yarış indir ya da Apex klasöründe BASLAT.bat dosyasını çalıştır.",
                    "The race data has not been downloaded. Download a race from the Seasons tab, or run BASLAT.bat in the Apex folder."
                  )
                : bootError
                  ? pick(
                      "API penceresi kapalı olabilir. BASLAT.bat dosyasını yeniden çalıştır.",
                      "The API window may be closed. Run BASLAT.bat again."
                    )
                  : pick("Tekrar denemek sorunu çözebilir.", "Trying again may fix it.")}
            </p>
            <p className="text-[11px] text-slate-500 font-mono break-words">{visibleError}</p>
            <div className="flex justify-center gap-2">
              <button
                type="button"
                onClick={() => setReloadKey((k) => k + 1)}
                className="px-4 py-2 rounded bg-[#E10600] text-white text-xs font-bold"
              >
                {pick("Tekrar dene", "Try again")}
              </button>
              {isRaceMissing && (
                <button
                  type="button"
                  onClick={() => setActiveTab("seasons")}
                  className="px-4 py-2 rounded border border-slate-600 text-slate-200 text-xs font-bold"
                >
                  {pick("Sezonlara git", "Go to Seasons")}
                </button>
              )}
            </div>
          </div>
        </main>
      ) : (
        <main
          className={`flex-1 flex min-h-0 ${
            // On a phone the race center is one column under a map that stays in view
            activeTab === "tracker" && raceCenterMode === "replay"
              ? "flex-col overflow-y-auto lg:flex-row lg:overflow-hidden"
              : "overflow-hidden"
          }`}
        >
          {activeTab === "tracker" && raceCenterMode === "replay" && (
            <>
              {resuming && (
                <p role="status" className="fixed bottom-4 left-1/2 z-40 -translate-x-1/2 rounded-full bg-white px-4 py-2 text-xs font-bold text-[#0B0E14] shadow-lg">
                  {pick("Oyunun kaldığı yerden açılıyor…", "Picking up your game…")}
                </p>
              )}
              <LeaderboardStrip
                drivers={drivers}
                stints={stints}
                pits={visiblePits}
                samplesByDriver={samplesByDriver}
                currentLap={currentLap}
                positions={shownPositions}
                continuationStates={shownStates}
              />
              <RadialTelemetryGauge
                compact={gameRunning}
                driver={selectedDriverObj}
                sample={selectedSample}
                laps={laps}
                stints={stints}
                pits={visiblePits}
                currentLap={currentLap}
                currentTimeSec={displayTimeSec}
                sectorBests={sectorBests}
                handoffTimeSec={contDriverStates ? (activeContinuation?.handoff_time_sec ?? null) : null}
                simState={shownStates?.[selectedDriver] ?? null}
              />
              <div className="sticky top-0 z-20 order-1 flex h-[40dvh] min-h-[220px] w-full min-w-0 shrink-0 border-b border-white/10 bg-[#0B0E14] lg:relative lg:order-none lg:h-auto lg:w-auto lg:flex-1 lg:shrink lg:border-b-0 lg:bg-transparent">
                <TrackMapCanvas
                  track={track}
                  drivers={drivers}
                  positions={shownPositions}
                  samplesByDriver={samplesByDriver}
                  trailsByDriver={trailsByDriver}
                  pits={gameRunning ? visiblePits : mergedPits}
                  weather={activeWeather}
                  currentLap={currentLap}
                  totalLaps={meta?.total_laps ?? 70}
                  simulation={activeSimulation}
                  ghostEnabled={ghostEnabled}
                  continuationFlag={contFlag}
                  continuationFlagCause={activeFlagCause}
                  isSimContinuationActive={contDriverStates != null}
                  positionsPending={positionsPending || !raceReady}
                  rejoinMarker={rejoinMarker}
                />
                <div className="absolute bottom-12 left-1/2 -translate-x-1/2 z-10 hidden lg:block">
                  <PitWallRadioBar
                    selectedDriver={selectedDriver}
                    currentLap={currentLap}
                    totalLaps={meta?.total_laps ?? 70}
                    weather={activeWeather}
                    activeFlag={contFlag}
                    activeFlagCause={activeFlagCause}
                    driverState={radioState}
                    rejoinInfo={
                      rejoinMarker
                        ? { isCleanAir: rejoinMarker.isCleanAir, nearestRival: rejoinMarker.nearestRival }
                        : null
                    }
                  />
                </div>
              </div>
              {activeGame && activeContinuation && (
                <aside className="order-2 w-full shrink-0 border-white/10 bg-[#0F131C]/95 p-2 lg:order-none lg:w-[312px] lg:overflow-y-auto lg:border-l">
                  <GamePanel
                    continuation={activeContinuation}
                    request={activeGame.request}
                    currentLap={currentLap}
                    timeSec={displayTimeSec}
                    busy={gameBusy}
                    error={gameError}
                    onOrder={handleOrder}
                    onExit={handleExitGame}
                  />
                </aside>
              )}
              {radarOpen && !gameRunning && (
                <WeatherRadarPanel
                  raceId={raceId}
                  windowInfo={windowInfo}
                  track={track}
                  weather={activeWeather}
                  weatherSamples={weatherSamples}
                  pits={visiblePits}
                  raceControl={mergedRaceControl}
                  currentLap={currentLap}
                  currentTimeSec={displayTimeSec}
                />
              )}
            </>
          )}

          {activeTab === "tracker" && raceCenterMode === "live" && <LiveOpenF1View />}
          {activeTab === "story" && raceReady && (
            <RaceStoryView raceId={raceId} currentLap={currentLap} onSeekLap={handleSeekLap} />
          )}
          {activeTab === "seasons" && <SeasonsCatalogView />}
          {activeTab === "destructors" && <DestructorsLedgerView />}
          {activeTab === "battle" && <BattleModeView drivers={drivers} />}
          {activeTab === "strategy" && (
            <StrategyLabView
              meta={meta}
              drivers={drivers}
              stints={stints}
              presets={presets}
            />
          )}
          {activeTab === "validation" && <ModelValidationView />}
        </main>
      )}

      <AiEngineerDrawer aiHealth={aiHealth} />
      <SettingsModal />
      <ContinuationModal
        windowInfo={windowInfo}
        currentLap={currentLap}
        drivers={drivers}
        lastLapByDriver={lastLapByDriver}
        resultsVisible={!gameRunning || gameFinished}
        onStartPlayback={handleStartContinuation}
      />
    </div>
  );
}
