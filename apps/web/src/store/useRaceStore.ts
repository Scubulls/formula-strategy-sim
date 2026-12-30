"use client";

import { create } from "zustand";
import type { OpenF1Problem } from "@/lib/openf1Error";
import type {
  ContinuationRequest,
  ContinuationResponse,
  IngestProgress,
  SimulationResponse,
} from "@/types/api";

export type AppTab = "tracker" | "story" | "battle" | "strategy" | "seasons" | "destructors" | "validation";
export type RaceCenterMode = "replay" | "live";
export type LabelMode = "smart" | "all" | "minimal";
export type AppLocale = "tr" | "en";

/** A running Game Mode race. `request` rebuilds it: same start, seed and settings plus all orders. */
export interface GameSession {
  request: ContinuationRequest;
}

export type ImportState =
  | {
      phase: "running";
      label: string;
      sessionKey: number;
      progress: IngestProgress | null;
      elapsedSec: number;
    }
  | { phase: "ready"; label: string; raceId: string }
  | { phase: "failed"; label: string; problem: OpenF1Problem };

interface RaceUIState {
  raceId: string;
  locale: AppLocale;
  activeTab: AppTab;
  raceCenterMode: RaceCenterMode;
  selectedDriver: string;
  battleRival: string;
  isPlaying: boolean;
  playbackSpeed: number;
  currentTimeSec: number;
  ghostEnabled: boolean;
  radarOpen: boolean;
  labelMode: LabelMode;
  aiDrawerOpen: boolean;
  settingsOpen: boolean;
  continuationModalOpen: boolean;
  activeSimulation: SimulationResponse | null;
  activeContinuation: ContinuationResponse | null;
  activeGame: GameSession | null;
  importState: ImportState | null;
  racesVersion: number;
  aiHealthVersion: number;

  setRaceId: (raceId: string) => void;
  setLocale: (locale: AppLocale) => void;
  setActiveTab: (tab: AppTab) => void;
  setRaceCenterMode: (mode: RaceCenterMode) => void;
  setSelectedDriver: (driver: string) => void;
  setBattleRival: (driver: string) => void;
  setIsPlaying: (playing: boolean) => void;
  togglePlaying: () => void;
  setPlaybackSpeed: (speed: number) => void;
  setCurrentTimeSec: (t: number) => void;
  setGhostEnabled: (enabled: boolean) => void;
  setRadarOpen: (open: boolean) => void;
  setLabelMode: (mode: LabelMode) => void;
  setAiDrawerOpen: (open: boolean) => void;
  setSettingsOpen: (open: boolean) => void;
  setContinuationModalOpen: (open: boolean) => void;
  setActiveSimulation: (sim: SimulationResponse | null) => void;
  /** `game` is the session this continuation belongs to; leaving it out means no game. */
  setActiveContinuation: (cont: ContinuationResponse | null, game?: GameSession | null) => void;
  setImportState: (state: ImportState | null) => void;
  bumpRacesVersion: () => void;
  bumpAiHealthVersion: () => void;
}

export const useRaceStore = create<RaceUIState>((set) => ({
  raceId: "2022_hungary_R",
  locale: "tr",
  activeTab: "tracker",
  raceCenterMode: "replay",
  selectedDriver: "LEC",
  battleRival: "VER",
  isPlaying: false,
  playbackSpeed: 5,
  currentTimeSec: 0,
  ghostEnabled: true,
  radarOpen: true,
  labelMode: "smart",
  aiDrawerOpen: false,
  settingsOpen: false,
  continuationModalOpen: false,
  activeSimulation: null,
  activeContinuation: null,
  activeGame: null,
  importState: null,
  racesVersion: 0,
  aiHealthVersion: 0,

  setRaceId: (raceId) =>
    set({
      raceId,
      activeSimulation: null,
      activeContinuation: null,
      activeGame: null,
      continuationModalOpen: false,
      isPlaying: false,
      currentTimeSec: 0,
    }),
  setLocale: (locale) => {
    try {
      localStorage.setItem("apexpulse_locale", locale);
    } catch {
      // ignore storage errors
    }
    set({ locale });
  },
  setActiveTab: (activeTab) => set({ activeTab }),
  setRaceCenterMode: (raceCenterMode) => set({ raceCenterMode }),
  setSelectedDriver: (selectedDriver) => set({ selectedDriver }),
  setBattleRival: (battleRival) => set({ battleRival }),
  setIsPlaying: (isPlaying) => set({ isPlaying }),
  togglePlaying: () => set((s) => ({ isPlaying: !s.isPlaying })),
  setPlaybackSpeed: (playbackSpeed) => set({ playbackSpeed }),
  setCurrentTimeSec: (currentTimeSec) => set({ currentTimeSec }),
  setGhostEnabled: (ghostEnabled) => set({ ghostEnabled }),
  setRadarOpen: (radarOpen) => set({ radarOpen }),
  setLabelMode: (labelMode) => set({ labelMode }),
  setAiDrawerOpen: (aiDrawerOpen) => set({ aiDrawerOpen }),
  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),
  setContinuationModalOpen: (continuationModalOpen) => set({ continuationModalOpen }),
  setActiveSimulation: (activeSimulation) => set({ activeSimulation }),
  // Set together: a game and the continuation it produced must never be out of step.
  setActiveContinuation: (activeContinuation, activeGame = null) =>
    set({ activeContinuation, activeGame: activeContinuation ? activeGame : null }),
  setImportState: (importState) => set({ importState }),
  bumpRacesVersion: () => set((s) => ({ racesVersion: s.racesVersion + 1 })),
  bumpAiHealthVersion: () => set((s) => ({ aiHealthVersion: s.aiHealthVersion + 1 })),
}));
