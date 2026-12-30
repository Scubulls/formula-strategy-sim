import type {
  AISettingsPayload,
  AISettingsResponse,
  BacktestReport,
  BattleComparison,
  CatalogCalendarRace,
  CatalogSeasonsResponse,
  CatalogStandingsResponse,
  ChampionshipSimResponse,
  ChatResponse,
  GameChatContext,
  ContinuationRequest,
  ContinuationResponse,
  DestructorsLedger,
  DriverInfo,
  IngestJobStatus,
  LapRecord,
  LiveSnapshot,
  OllamaHealth,
  OpenF1SessionSummary,
  PitStopRecord,
  PresetRace,
  QualifyingResponse,
  RaceCalibration,
  RaceControlEvent,
  RaceStory,
  ReplayWindow,
  SeasonAnalyticsResponse,
  SessionMeta,
  SimulationRequest,
  SimulationResponse,
  StintRecord,
  StrategyCandidateResult,
  SuggestionsResponse,
  TelemetrySample,
  TrackResponse,
  WeatherRadarResponse,
  WeatherSample,
} from "@/types/api";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

/** Failed API call; `detail` is the parsed FastAPI detail when there is one. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
    body: string
  ) {
    super(`API ${status}: ${body}`);
    this.name = "ApiError";
  }
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!resp.ok) {
    const body = await resp.text().catch(() => resp.statusText);
    let detail: unknown = body;
    try {
      detail = (JSON.parse(body) as { detail?: unknown }).detail ?? body;
    } catch {
      // not JSON: keep the raw text
    }
    throw new ApiError(resp.status, detail, body);
  }
  return (await resp.json()) as T;
}

export const f1Api = {
  getRaces: () => fetchJson<{ races: SessionMeta[] }>("/api/v1/races"),
  getPresets: () => fetchJson<{ presets: PresetRace[] }>("/api/v1/presets"),
  getMeta: (raceId: string) =>
    fetchJson<SessionMeta>(`/api/v1/races/${raceId}/meta`),
  getReplayWindow: (raceId: string) =>
    fetchJson<ReplayWindow>(`/api/v1/races/${raceId}/replay-window`),
  getDrivers: (raceId: string) =>
    fetchJson<{ race_id: string; drivers: DriverInfo[] }>(
      `/api/v1/races/${raceId}/drivers`
    ),
  getTrack: (raceId: string) =>
    fetchJson<TrackResponse>(`/api/v1/races/${raceId}/track`),
  getCalibration: (raceId: string) =>
    fetchJson<RaceCalibration>(`/api/v1/races/${raceId}/calibration`),
  getLaps: (raceId: string, driver?: string) =>
    fetchJson<{ race_id: string; laps: LapRecord[] }>(
      `/api/v1/races/${raceId}/laps${driver ? `?driver=${encodeURIComponent(driver)}` : ""}`
    ),
  getStints: (raceId: string) =>
    fetchJson<{ race_id: string; stints: StintRecord[] }>(
      `/api/v1/races/${raceId}/stints`
    ),
  getPits: (raceId: string) =>
    fetchJson<{ race_id: string; pits: PitStopRecord[] }>(
      `/api/v1/races/${raceId}/pits`
    ),
  getWeather: (raceId: string) =>
    fetchJson<{ race_id: string; samples: WeatherSample[] }>(
      `/api/v1/races/${raceId}/weather`
    ),
  getWeatherRadar: (raceId: string) =>
    fetchJson<WeatherRadarResponse>(`/api/v1/races/${raceId}/weather-radar`),
  getRaceControl: (raceId: string) =>
    fetchJson<{ race_id: string; events: RaceControlEvent[] }>(
      `/api/v1/races/${raceId}/race-control`
    ),
  getRaceStory: (raceId: string) =>
    fetchJson<RaceStory>(`/api/v1/races/${raceId}/story`),
  getTelemetrySlice: (
    raceId: string,
    tStart: number,
    tEnd: number,
    driver?: string
  ) =>
    fetchJson<{ count: number; samples: TelemetrySample[] }>(
      `/api/v1/races/${raceId}/telemetry/slice?t_start=${tStart.toFixed(2)}&t_end=${tEnd.toFixed(2)}${driver ? `&driver=${encodeURIComponent(driver)}` : ""}`
    ),
  getBattle: (
    raceId: string,
    driverA: string,
    driverB: string,
    lapA?: number,
    lapB?: number
  ) => {
    const qs = new URLSearchParams({ driver_a: driverA, driver_b: driverB });
    if (lapA) qs.set("lap_a", String(lapA));
    if (lapB) qs.set("lap_b", String(lapB));
    return fetchJson<BattleComparison>(
      `/api/v1/races/${raceId}/battle?${qs.toString()}`
    );
  },
  simulate: (raceId: string, payload: SimulationRequest) =>
    fetchJson<SimulationResponse>(`/api/v1/races/${raceId}/simulate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  continueSimulation: (
    raceId: string,
    payload: Omit<ContinuationRequest, "race_id">
  ) =>
    fetchJson<ContinuationResponse>(`/api/v1/races/${raceId}/continue-simulation`, {
      method: "POST",
      body: JSON.stringify({ ...payload, race_id: raceId }),
    }),
  optimize: (raceId: string, driver: string, runs = 400) =>
    fetchJson<StrategyCandidateResult[]>(
      `/api/v1/races/${raceId}/optimize?driver=${encodeURIComponent(driver)}&runs=${runs}`,
      { method: "POST" }
    ),
  getBacktest: (raceId: string) =>
    fetchJson<BacktestReport>(`/api/v1/races/${raceId}/backtest`),
  getAiStatus: () => fetchJson<OllamaHealth>("/api/v1/ai/status"),
  getAiSettings: () => fetchJson<AISettingsResponse>("/api/v1/settings/ai"),
  saveAiSettings: (payload: AISettingsPayload) =>
    fetchJson<AISettingsResponse>("/api/v1/settings/ai", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testAiSettings: (payload: AISettingsPayload) =>
    fetchJson<OllamaHealth>("/api/v1/settings/ai/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  chatAi: (payload: {
    race_id: string;
    message: string;
    history: Array<{ role: string; content: string }>;
    language: "tr" | "en";
    selected_driver?: string;
    game?: GameChatContext;
  }) =>
    fetchJson<ChatResponse>("/api/v1/ai/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getAiSuggestions: (payload: {
    race_id: string;
    language: "tr" | "en";
    selected_driver?: string;
    active_tab?: string;
    history?: Array<{ role: string; content: string }>;
    force_refresh?: boolean;
    game?: GameChatContext;
  }) =>
    fetchJson<SuggestionsResponse>("/api/v1/ai/suggestions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getCatalogSeasons: () => fetchJson<CatalogSeasonsResponse>("/api/v1/catalog/seasons"),
  getCatalogCalendar: (year: number) =>
    fetchJson<{
      year: number;
      source: string;
      races: CatalogCalendarRace[];
      openf1_error: string | null;
    }>(
      `/api/v1/catalog/${year}/calendar`
    ),
  getCatalogStandings: (year: number) =>
    fetchJson<CatalogStandingsResponse>(`/api/v1/catalog/${year}/standings`),
  getLiveSessions: (year?: number, sessionType = "Race") => {
    const qs = new URLSearchParams();
    if (year) qs.set("year", String(year));
    if (sessionType) qs.set("session_type", sessionType);
    return fetchJson<{ sessions: OpenF1SessionSummary[] }>(
      `/api/v1/live/sessions?${qs.toString()}`
    );
  },
  getLiveSnapshot: (sessionKey: string | number = "latest") =>
    fetchJson<LiveSnapshot>(`/api/v1/live/snapshot?session_key=${encodeURIComponent(String(sessionKey))}`),
  liveStreamUrl: (sessionKey: string | number = "latest", intervalSec = 8) =>
    `${API_BASE}/api/v1/live/stream?session_key=${encodeURIComponent(String(sessionKey))}&interval=${intervalSec}`,
  startOpenF1Ingest: (sessionKey: number, telemetryWindowMinutes = 8) =>
    fetchJson<IngestJobStatus>("/api/v1/races/ingest-openf1", {
      method: "POST",
      body: JSON.stringify({
        session_key: sessionKey,
        telemetry_window_minutes: telemetryWindowMinutes,
      }),
    }),
  getIngestStatus: (jobId: string) =>
    fetchJson<IngestJobStatus>(`/api/v1/races/ingest-status/${encodeURIComponent(jobId)}`),
  getDestructors: (year: number) =>
    fetchJson<DestructorsLedger>(`/api/v1/destructors/${year}`),
  saveDestructors: (year: number, payload: Pick<DestructorsLedger, "budget_cap_usd" | "parts" | "incidents">) =>
    fetchJson<DestructorsLedger>(`/api/v1/destructors/${year}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  resetDestructors: (year: number) =>
    fetchJson<DestructorsLedger>(`/api/v1/destructors/${year}/reset`, { method: "POST" }),
  destructorsExportUrl: (year: number, format: "xlsx" | "csv", lang: "tr" | "en") =>
    `${API_BASE}/api/v1/destructors/${year}/export?format=${format}&lang=${lang}`,
  getCatalogQualifying: (year: number, track?: string) => {
    const qs = track ? `?track=${encodeURIComponent(track)}` : "";
    return fetchJson<QualifyingResponse>(`/api/v1/catalog/${year}/qualifying${qs}`);
  },
  getCatalogAnalytics: (year: number) =>
    fetchJson<SeasonAnalyticsResponse>(`/api/v1/catalog/${year}/analytics`),
  simulateChampionship: (year: number, remainingRaces: number, runs = 2000) =>
    fetchJson<ChampionshipSimResponse>(`/api/v1/catalog/${year}/championship-sim`, {
      method: "POST",
      body: JSON.stringify({ remaining_races: remainingRaces, runs }),
    }),
  unslothDatasetExportUrl: (lang: "tr" | "en") =>
    `${API_BASE}/api/v1/ai/export-unsloth-dataset?lang=${lang}`,
};

export function formatLapTime(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return "--:--.---";
  const mins = Math.floor(seconds / 60);
  const rem = seconds - mins * 60;
  return `${mins}:${rem.toFixed(3).padStart(6, "0")}`;
}

export function formatSectorTime(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return "--.---";
  return seconds.toFixed(3);
}

export function compoundColor(compound: string | null | undefined): string {
  switch ((compound || "").toUpperCase()) {
    case "SOFT":
      return "#EF4444";
    case "MEDIUM":
      return "#EAB308";
    case "HARD":
      return "#F1F5F9";
    case "INTERMEDIATE":
      return "#22C55E";
    case "WET":
      return "#3B82F6";
    default:
      return "#94A3B8";
  }
}

export function compoundLetter(compound: string | null | undefined): string {
  switch ((compound || "").toUpperCase()) {
    case "SOFT":
      return "S";
    case "MEDIUM":
      return "M";
    case "HARD":
      return "H";
    case "INTERMEDIATE":
      return "I";
    case "WET":
      return "W";
    default:
      return "?";
  }
}
