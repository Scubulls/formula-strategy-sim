/**
 * TypeScript API contracts strictly matching apps/api FastAPI responses.
 */

export interface TrackBounds {
  min_x: number;
  max_x: number;
  min_y: number;
  max_y: number;
  width: number;
  height: number;
  scale: number;
  offset_x: number;
  offset_y: number;
}

export interface SessionMeta {
  race_id: string;
  year: number;
  gp: string;
  session_type: string;
  event_name: string;
  circuit_name: string;
  total_laps: number;
  driver_count: number;
  telemetry_hz: number;
  rotation_deg: number;
  bounds: TrackBounds | null;
  session_duration_sec: number;
  has_telemetry: boolean;
  has_calibration: boolean;
  ingested_at_utc: string;
}

export interface ReplayWindow {
  race_id: string;
  race_start_sec: number;
  race_end_sec: number;
  telemetry_min_sec: number;
  telemetry_max_sec: number;
  session_duration_sec: number;
  telemetry_hz: number;
  total_laps: number;
  telemetry_covered_lap?: number;
  is_partial_telemetry?: boolean;
}

export interface PresetRace {
  race_id: string;
  year: number;
  gp: string;
  session: string;
  title: string;
  circuit: string;
  overtake_delta_sec: number;
  what_if_prompt: string;
  what_if_prompt_en: string;
}

export interface DriverInfo {
  driver: string;
  driver_number: string;
  full_name: string;
  team: string;
  team_color: string;
  grid_position: number | null;
  finish_position: number | null;
  status: string;
  has_telemetry?: boolean;
}

export interface TrackPoint {
  point_index: number;
  x: number;
  y: number;
  z: number;
  distance: number;
  norm_x: number;
  norm_y: number;
  sector_hint: 1 | 2 | 3;
  drs_active: boolean;
}

export interface CornerMarker {
  number: number;
  letter: string;
  x: number;
  y: number;
  norm_x: number;
  norm_y: number;
  distance: number;
  angle: number;
}

export interface PitLanePoint {
  norm_x: number;
  norm_y: number;
}

export interface PitLaneGeometry {
  entry: PitLanePoint;
  box: PitLanePoint;
  exit: PitLanePoint;
  track_entry: PitLanePoint;
  track_exit: PitLanePoint;
}

export interface TrackResponse {
  race_id: string;
  rotation_deg: number;
  bounds: TrackBounds | null;
  points: TrackPoint[];
  corners: CornerMarker[];
  pit_lane?: PitLaneGeometry | null;
}

export interface PitStopRecord {
  driver: string;
  team: string;
  lap: number;
  stop_number: number;
  old_compound: string;
  new_compound: string;
  in_lap_sec: number | null;
  out_lap_sec: number | null;
  pit_loss_sec: number | null;
  est_stationary_sec: number | null;
  session_time_sec: number | null;
}

export interface CompoundModel {
  compound: string;
  base_offset_sec: number;
  linear_deg_sec_per_lap: number;
  quadratic_cliff_sec: number;
  cliff_start_lap: number;
  sample_count: number;
  median_stint_length: number;
}

export interface PitLossEstimate {
  green_flag_loss_sec: number;
  vsc_loss_sec: number;
  sc_loss_sec: number;
  observed_green_stops: number;
  observed_vsc_stops: number;
  observed_sc_stops: number;
}

export interface DriverPaceResidual {
  driver: string;
  team: string;
  pace_offset_sec: number;
  clean_laps: number;
}

export interface CalibrationFitMetrics {
  lap_time_mae_sec: number;
  lap_time_rmse_sec: number;
  r2_score: number;
  clean_lap_count: number;
  total_lap_count: number;
  excluded_lap_count: number;
}

export interface RaceCalibration {
  race_id: string;
  year: number;
  gp: string;
  session_type: string;
  total_laps: number;
  base_lap_time_sec: number;
  anchor_compound: string;
  fuel_effect_sec_per_lap: number;
  track_evolution_sec_per_lap: number;
  overtake_delta_sec: number;
  compounds: CompoundModel[];
  pit_loss: PitLossEstimate;
  driver_residuals: DriverPaceResidual[];
  fit_metrics: CalibrationFitMetrics;
}

export interface TelemetrySample {
  session_time_sec: number;
  driver: string;
  x: number;
  y: number;
  z: number;
  norm_x: number;
  norm_y: number;
  speed: number;
  rpm: number;
  gear: number;
  throttle: number;
  brake: number;
  drs: number;
  drs_active: boolean;
  /** Worked out from lap times because no telemetry was downloaded for this moment */
  estimated?: boolean;
}

export interface TelemetryFrame {
  race_id: string;
  requested_time_sec: number;
  actual_time_sec: number | null;
  drivers: TelemetrySample[];
}

export interface LapRecord {
  Driver: string;
  Team: string;
  LapNumber: number;
  Stint: number;
  Compound: string;
  TyreLife: number | null;
  LapTimeSeconds: number | null;
  Sector1Seconds: number | null;
  Sector2Seconds: number | null;
  Sector3Seconds: number | null;
  LapStartSeconds: number | null;
  Position: number | null;
  TrackStatus: string;
  IsPitIn: boolean;
  IsPitOut: boolean;
  IsAccurate: boolean;
}

export interface StintRecord {
  Driver: string;
  Team: string;
  Stint: number;
  Compound: string;
  StartLap: number;
  EndLap: number;
  LapCount: number;
  StartTyreLife: number | null;
}

export interface WeatherSample {
  session_time_sec: number;
  air_temp: number | null;
  track_temp: number | null;
  humidity: number | null;
  pressure: number | null;
  rainfall: boolean;
  wind_direction: number | null;
  wind_speed: number | null;
}

export interface RaceControlEvent {
  session_time_sec: number | null;
  lap: number | null;
  category: string;
  message: string;
  flag: string;
  scope: string;
  sector: number | null;
}

export interface BattleSample {
  progress_pct: number;
  speed_a: number;
  speed_b: number;
  throttle_a: number;
  throttle_b: number;
  brake_a: number;
  brake_b: number;
  gear_a: number;
  gear_b: number;
  drs_a: boolean;
  drs_b: boolean;
  delta_t_sec: number;
  norm_x: number;
  norm_y: number;
}

export interface TrackDominanceSegment {
  segment: number;
  leader: "A" | "B";
  avg_speed_a: number;
  avg_speed_b: number;
  speed_delta: number;
  coords: Array<{ norm_x: number; norm_y: number }>;
}

export interface BattleCornerBreakdown {
  corner_number: number;
  progress_pct: number;
  min_speed_a: number;
  min_speed_b: number;
  speed_delta_kmh: number;
  brake_pct_a: number;
  brake_pct_b: number;
  throttle_pickup_pct_a: number;
  throttle_pickup_pct_b: number;
  time_delta_sec: number;
  winner: "A" | "B" | "TIE";
}

export interface BattleComparison {
  race_id: string;
  driver_a: {
    driver: string;
    lap_number: number;
    lap_time_sec: number;
    compound: string;
    top_speed: number;
  };
  driver_b: {
    driver: string;
    lap_number: number;
    lap_time_sec: number;
    compound: string;
    top_speed: number;
  };
  samples: BattleSample[];
  track_dominance: TrackDominanceSegment[];
  corner_breakdown?: BattleCornerBreakdown[];
}

export interface StrategyPlanStop {
  pit_lap: number;
  compound: string;
}

export interface StrategyOverride {
  driver: string;
  pit_lap: number;
  new_compound: string;
}

export interface DriverStrategyOverride {
  driver: string;
  start_compound?: string | null;
  stops: StrategyPlanStop[];
}

export interface CarEngineeringSetup {
  aero_trim: "low" | "balanced" | "high";
  push_mode: "conserve" | "balanced" | "attack";
  fuel_load_kg: number;
  pit_crew_delta_sec: number;
  track_temp_offset_c: number;
  inject_sc_lap: number | null;
  /** Retirement chance for every car; 1 = measured average, 0 = off. */
  dnf_risk?: number;
  /** Extra retirement chance on tyres past their expected life; 0 = ignore tyre age. */
  tyre_dnf_weight?: number;
}

export interface SimulationRequest {
  race_id: string;
  focus_driver?: string | null;
  overrides?: StrategyOverride[];
  strategy_plans?: DriverStrategyOverride[];
  engineering?: CarEngineeringSetup;
  reactive_rivals?: boolean;
  monte_carlo_runs?: number;
  random_seed?: number;
}

export interface SimulatedDriverResult {
  driver: string;
  team: string;
  actual_finish_position: number | null;
  simulated_finish_position: number;
  total_race_time_sec: number;
  /** Simulated minus real time; includes the model's own error. */
  delta_vs_actual_sec: number | null;
  baseline_finish_position: number | null;
  /** Effect of the user's changes: against the same simulation without them. */
  delta_vs_baseline_sec: number | null;
  traffic_loss_sec: number;
  pit_stops: StrategyPlanStop[];
}

export interface RaceTracePoint {
  lap: number;
  actual_gap_sec: number | null;
  simulated_gap_sec: number;
  actual_pos: number | null;
  simulated_pos: number;
  compound: string;
  pit_this_lap: boolean;
}

export interface GhostPositionSample {
  lap: number;
  driver: string;
  actual_cum_sec: number | null;
  simulated_cum_sec: number;
  delta_sec: number;
}

export interface MonteCarloSummary {
  race_id: string;
  focus_driver: string;
  runs: number;
  runtime_ms: number;
  expected_finish_position: number;
  win_probability: number;
  podium_probability: number;
  points_probability: number;
  dnf_probability: number;
  position_probabilities: Record<string, number>;
}

export interface SimulationResponse {
  race_id: string;
  focus_driver: string;
  total_laps: number;
  reactive_rivals: boolean;
  deterministic_results: SimulatedDriverResult[];
  race_trace: RaceTracePoint[];
  ghost_samples: GhostPositionSample[];
  monte_carlo: MonteCarloSummary | null;
  rival_reactions: string[];
  runtime_ms: number;
  summary_notes: string[];
  summary_notes_en: string[];
  explanation?: SimulationExplanation | null;
  unchanged?: UnchangedPlanOdds | null;
  warnings?: SimulationWarning[];
}

/** Where the time difference to the unchanged plan came from; negative = faster. */
export interface SimulationExplanation {
  tyre_delta_sec: number;
  pit_delta_sec: number;
  traffic_delta_sec: number;
  other_delta_sec: number;
  total_delta_sec: number;
  main_cause: "tyre" | "pit" | "traffic" | "other";
}

/** The same Monte Carlo run without the user's changes. */
export interface UnchangedPlanOdds {
  finish_pos: number;
  /** Empty when the scenario ran without a Monte Carlo. */
  expected_pos: number | null;
  win_prob: number | null;
  podium_prob: number | null;
  points_prob: number | null;
}

export interface SimulationWarning {
  code:
    | "one_compound"
    | "lap1_stop_ignored"
    | "stop_replaced"
    | "compound_not_used_in_race"
    | "driver_retired";
  lap?: number | null;
  compound?: string | null;
}

export interface StrategyCandidateResult {
  rank: number;
  label: string;
  stops: StrategyPlanStop[];
  expected_finish_position: number;
  win_probability: number;
  podium_probability: number;
  delta_vs_actual_sec: number | null;
  delta_vs_baseline_sec: number | null;
  equivalent_to_best?: boolean;
}

export interface BacktestDriverComparison {
  driver: string;
  team: string;
  actual_pos: number;
  predicted_pos: number;
  position_error: number;
  actual_total_sec: number | null;
  predicted_total_sec: number;
}

export interface PhysicsVsMLMetrics {
  physics_lap_mae_sec: number;
  physics_r2_score: number;
  ml_cv_mae_sec: number | null;
  ml_cv_r2_score: number | null;
  ml_model_type: string;
  ml_improvement_sec: number | null;
}

export interface BacktestReport {
  race_id: string;
  driver_count: number;
  total_laps: number;
  position_mae: number;
  top10_overlap: number;
  winner_match: boolean;
  lap_time_mae_sec: number;
  physics_vs_ml: PhysicsVsMLMetrics;
  drivers: BacktestDriverComparison[];
}

export interface OllamaHealth {
  available: boolean;
  provider?: "ollama" | "openai_compatible" | "offline" | string;
  base_url: string;
  model: string;
  model_installed: boolean;
  installed_models: string[];
  /** Questions leave this computer and may cost money */
  cloud?: boolean;
  error: string | null;
  /** Set when `error` is the app's own Turkish sentence */
  error_en?: string | null;
}

export interface AISettingsPayload {
  provider: "ollama" | "openai_compatible" | "offline";
  base_url: string;
  model: string;
  api_key?: string;
}

export interface AISettingsResponse {
  provider: "ollama" | "openai_compatible" | "offline";
  base_url: string;
  model: string;
  has_api_key: boolean;
  health: OllamaHealth;
}

export interface ChatMetric {
  label: string;
  value: string;
  tone: "good" | "warn" | "neutral" | string;
}

export interface ToolCallAudit {
  name: string;
  arguments: Record<string, unknown>;
  summary: string;
}

/** All the AI may know during a game: laps already driven, nothing of the hidden result. */
export interface GameChatContext {
  driver: string;
  lap: number;
  total_laps: number;
  cars: Array<{
    position: number;
    driver: string;
    compound: string;
    tyre_age: number;
    tyre_life_pct: number | null;
    retired: boolean;
  }>;
  orders: string[];
}

export interface ChatResponse {
  reply: string;
  mode: "ollama" | "openai_compatible" | "deterministic_offline" | string;
  model: string;
  metrics?: ChatMetric[];
  tool_calls: ToolCallAudit[];
  attached_simulation: SimulationResponse | null;
  /** Why the model gave no answer, already in the user's language */
  model_problem?: string | null;
}

export interface CatalogSeasonsResponse {
  source: string;
  supported_seasons: number[];
  synced_seasons: number[];
}

export interface CatalogCalendarRace {
  year: number;
  round: number;
  race_date: string;
  gp_name: string;
  country: string;
  city: string;
  circuit_name: string;
  laps: number | null;
  circuit_length_km: number | null;
  race_distance_km: number | null;
  lap_record: string;
  record_owner: string;
  record_year: string;
  winner: string | null;
  winner_team: string | null;
  race_id: string;
  ingested: boolean;
  openf1_session_key: number | null;
}

export interface CatalogDriverStanding {
  position: number;
  driver: string;
  abbreviation: string;
  number: string;
  country: string;
  team: string;
  points: number;
  wins: number;
  podiums: number;
  poles: number;
  races: number;
}

export interface CatalogConstructorStanding {
  position: number;
  team: string;
  full_name: string;
  base: string;
  team_chief: string;
  chassis: string;
  power_unit: string;
  points: number;
  wins: number;
  podiums: number;
}

export interface CatalogStandingsResponse {
  year: number;
  source: string;
  drivers: CatalogDriverStanding[];
  constructors: CatalogConstructorStanding[];
}

export interface OpenF1SessionSummary {
  session_key: number;
  year: number;
  country_name: string;
  location: string;
  circuit_short_name: string;
  session_name: string;
  session_type: string;
  date_start: string;
  date_end: string;
}

export interface LiveTimingRow {
  position: number;
  driver_number: number;
  driver: string;
  full_name: string;
  team: string;
  team_color: string;
  headshot_url: string | null;
  gap_to_leader: number | string | null;
  interval: number | string | null;
  compound: string;
  tyre_age: number;
  lap_number: number;
  last_lap_sec: number | null;
  sector_1: number | null;
  sector_2: number | null;
  sector_3: number | null;
  segments_sector_1: number[];
  segments_sector_2: number[];
  segments_sector_3: number[];
  speed_trap_kmh: number | null;
}

export interface LiveTeamRadioClip {
  date: string | null;
  driver_number: number;
  driver: string;
  team_color: string;
  recording_url: string;
}

export interface LiveRaceControlItem {
  date: string | null;
  lap: number | null;
  category: string | null;
  flag: string | null;
  message: string | null;
  scope: string | null;
}

export interface LiveSnapshot {
  session: OpenF1SessionSummary;
  is_live_now: boolean;
  mode_label: string;
  fetched_at_utc: string;
  timing_tower: LiveTimingRow[];
  weather: {
    air_temperature?: number;
    track_temperature?: number;
    humidity?: number;
    wind_speed?: number;
    wind_direction?: number;
    rainfall?: number;
  } | null;
  race_control: LiveRaceControlItem[];
  team_radio: LiveTeamRadioClip[];
}

export interface IngestProgress {
  stage: "tables" | "telemetry" | "saving";
  /** Downloads finished and expected. */
  done: number;
  total: number;
  cars_done: number;
  cars_total: number;
}

export interface IngestJobStatus {
  job_id: string;
  session_key: number;
  status: "running" | "completed" | "failed";
  race_id: string | null;
  error: string | null;
  error_code: string | null;
  progress: IngestProgress | null;
  elapsed_sec: number;
}

export interface WeatherRadarCenter {
  temp_c: number | null;
  humidity_pct: number | null;
  dew_point_c: number | null;
  pressure_hpa: number | null;
  cloud_cover_pct: number | null;
  precipitation_mm: number | null;
  rain_mm: number | null;
  wind_speed_kmh: number | null;
  wind_gusts_kmh: number | null;
  wind_direction_deg: number | null;
}

export interface WeatherRadarFrame {
  hour_utc: number;
  time_utc: string;
  time_local: string;
  weather_code: number | null;
  condition_tr: string;
  condition_en: string;
  category: "clear" | "cloudy" | "fog" | "drizzle" | "rain" | "storm" | string;
  center: WeatherRadarCenter;
  grid_cloud_pct: number[][];
  grid_rain_mm: number[][];
}

export interface TracksideWeatherSummary {
  sample_count: number;
  air_temp_min: number | null;
  air_temp_max: number | null;
  track_temp_min: number | null;
  track_temp_max: number | null;
  humidity_avg: number | null;
  pressure_avg: number | null;
  wind_speed_max_ms: number | null;
  rain_samples: number;
  rain_pct: number;
}

export interface WeatherRadarResponse {
  race_id: string;
  circuit_name: string;
  circuit_name_en: string;
  lat: number;
  lon: number;
  race_date: string;
  tz_label: string;
  tz_offset_hours: number;
  race_start_utc_hour: number;
  grid_size: number;
  radius_km: number;
  source: string;
  source_en: string;
  is_live_archive: boolean;
  frames: WeatherRadarFrame[];
  trackside_summary: TracksideWeatherSummary | null;
  trackside_timeline: WeatherSample[];
}

export type ContinuationFlagMode = "realistic" | "green_only" | "historical";
export type ContinuationWeatherMode = "actual" | "dry" | "wet";
export type ContinuationFlagType = "GREEN" | "YELLOW" | "VSC" | "SC" | "RED";

export interface ContinuationRequest {
  race_id: string;
  from_lap?: number | null;
  focus_driver?: string | null;
  flag_mode?: ContinuationFlagMode;
  weather_mode?: ContinuationWeatherMode;
  focus_stops?: StrategyPlanStop[];
  engineering?: CarEngineeringSetup;
  monte_carlo_runs?: number;
  random_seed?: number;
  /** Game mode; leave out for an ordinary continuation. */
  game?: GameRequest | null;
}

export type GamePace = "push" | "normal" | "save";
export type GameFuel = "rich" | "normal" | "lean";
export type GameBattery = "deploy" | "normal" | "harvest";

/** What the player told the driver, in force from `lap` on. */
export interface GameOrder {
  lap: number;
  /** Null leaves the pace as it is. */
  pace: GamePace | null;
  fuel?: GameFuel | null;
  battery?: GameBattery | null;
  /** Null is no stop; otherwise the tyre to fit at the end of `lap`. */
  pit_compound: string | null;
}

export interface GameRequest {
  driver?: string;
  manual_pit?: boolean;
  orders?: GameOrder[];
  odds_from_lap?: number | null;
}

/** Chances are 0-1. */
export interface GameOdds {
  from_lap?: number;
  expected_pos?: number | null;
  win_prob?: number | null;
  podium_prob?: number | null;
  points_prob?: number | null;
  runs?: number;
}

export interface GameLap {
  lap: number;
  pace?: GamePace | null;
  tyre_life_pct?: number | null;
  compound?: string | null;
  position?: number | null;
  /** Used on this lap; "normal" when the order could not be followed. */
  fuel?: GameFuel;
  battery?: GameBattery;
  /** Left after this lap: laps of fuel beyond the finish, and charge. */
  fuel_laps?: number;
  battery_pct?: number;
}

export interface GameWarning {
  code:
    | "tyre_critical"
    | "compound_rule_due"
    | "wrong_tyres"
    | "forced_stop_tyre"
    | "forced_stop_compound"
    | "compound_rule_broken"
    | "pit_order_ignored"
    | "fuel_empty"
    | "fuel_full"
    | "battery_empty"
    | "battery_full"
    | (string & {});
  lap?: number | null;
}

export interface GameResult {
  driver?: string;
  odds?: GameOdds | null;
  laps?: GameLap[];
  warnings?: GameWarning[];
}

export interface ContinuationFlagEvent {
  lap: number;
  end_lap: number;
  flag_type: "YELLOW" | "VSC" | "SC" | "RED";
  duration_laps: number;
  cause_tr: string;
  cause_en: string;
  trigger_probability_pct: number;
  session_time_sec: number;
}

export interface ContinuationDriverLapState {
  driver: string;
  pos: number;
  lap_start_sec: number;
  lap_time_sec: number;
  cum_time_sec: number;
  compound: string;
  tyre_age: number;
  tyre_life_pct: number;
  in_pit: boolean;
  pit_loss_sec: number | null;
  gap_to_leader_sec: number;
  retired: boolean;
}

export interface ContinuationLapFrame {
  lap: number;
  flag: ContinuationFlagType;
  rain_mm: number;
  drivers: ContinuationDriverLapState[];
}

export interface ContinuationPitEvent {
  driver: string;
  team: string;
  lap: number;
  old_compound: string;
  new_compound: string;
  pit_loss_sec: number;
  reason_tr: string;
  reason_en: string;
  session_time_sec: number;
}

export interface ContinuationHazardAudit {
  circuit_risk_tier: string;
  circuit_risk_tier_en: string;
  base_race_sc_prob_pct: number;
  base_race_vsc_prob_pct: number;
  weather_multiplier: number;
  effective_remaining_sc_prob_pct: number;
  mc_clean_green_pct: number;
  mc_vsc_pct: number;
  mc_sc_pct: number;
  mc_red_flag_pct: number;
  explanation_tr: string;
  explanation_en: string;
}

export interface ContinuationDriverSummary {
  driver: string;
  team: string;
  start_pos_at_handoff: number;
  simulated_finish_pos: number;
  total_race_time_sec: number;
  gap_to_winner_sec: number;
  laps_completed?: number;
  win_prob: number;
  podium_prob: number;
  points_prob: number;
  dnf_prob: number;
  retired_lap: number | null;
  pit_stops: StrategyPlanStop[];
  final_compound: string;
  final_tyre_life_pct: number;
}

export interface ContinuationResponse {
  race_id: string;
  from_lap: number;
  total_laps: number;
  handoff_time_sec: number;
  simulated_finish_time_sec: number;
  flag_mode: ContinuationFlagMode;
  weather_mode: ContinuationWeatherMode;
  random_seed: number;
  runtime_ms: number;
  hazard_audit: ContinuationHazardAudit;
  flag_events: ContinuationFlagEvent[];
  pit_events: ContinuationPitEvent[];
  standings: ContinuationDriverSummary[];
  lap_frames: ContinuationLapFrame[];
  notes: string[];
  notes_en: string[];
  /** Earlier races the expected pace, tyres and pit loss rest on */
  history_races?: number;
  uses_qualifying?: boolean;
  /** Set only when the request had `game`. */
  game?: GameResult | null;
}

// --- World Destructors' Championship (Damage & Cost Excel Ledger) ---
export interface DestructorsPart {
  key: string;
  label_tr: string;
  label_en: string;
  unit_cost_usd: number;
}

export interface DestructorsIncident {
  id: string;
  round: number;
  track: string;
  driver: string;
  team: string;
  lap_retired: number;
  status: string;
  severity: "low" | "medium" | "high" | string;
  note: string;
  /** Missing on a row just added in the browser */
  note_en?: string;
  estimated?: boolean;
  parts: Record<string, number>;
  total_cost_usd: number;
}

export interface DestructorsTeamRow {
  rank: number;
  team: string;
  total_cost_usd: number;
  incidents_count: number;
  avg_per_race_usd: number;
  budget_cap_pct: number;
  parts_breakdown: Record<string, number>;
  race_costs: Record<string, number>;
}

export interface DestructorsDriverRow {
  rank: number;
  driver: string;
  team: string;
  total_cost_usd: number;
  incidents_count: number;
  avg_per_race_usd: number;
  race_costs: Record<string, number>;
}

export interface DestructorsLedger {
  year: number;
  budget_cap_usd: number;
  is_custom_edited: boolean;
  disclaimer_tr: string;
  disclaimer_en: string;
  parts: DestructorsPart[];
  incidents: DestructorsIncident[];
  race_columns: string[];
  team_standings: DestructorsTeamRow[];
  driver_standings: DestructorsDriverRow[];
  season_totals: {
    total_cost_usd: number;
    total_incidents: number;
    avg_per_race_usd: number;
    race_count: number;
    most_expensive_race: { track: string; cost_usd: number };
    most_expensive_part: { key: string; label_tr: string; label_en: string; cost_usd: number };
  };
}

// --- Qualifying, Season Analytics & Championship Simulator ---
export interface QualifyingResultRow {
  position: number;
  position_label: string;
  number: string;
  driver: string;
  team: string;
  q1: string;
  q2: string;
  q3: string;
  laps: number;
}

export interface QualifyingResponse {
  year: number;
  track: string;
  tracks: string[];
  results: QualifyingResultRow[];
}

export interface TeammateH2HRow {
  team: string;
  driver_a: string;
  driver_b: string;
  races_together: number;
  quali_a: number;
  quali_b: number;
  race_a: number;
  race_b: number;
  points_a: number;
  points_b: number;
  avg_finish_a: number | null;
  avg_finish_b: number | null;
}

export interface StartMasterRow {
  driver: string;
  team: string;
  races: number;
  total_positions_gained: number;
  avg_positions_gained: number;
}

export interface CircuitDnaProfile {
  round: number;
  gp_name: string;
  country: string;
  circuit_name: string;
  full_throttle: number;
  braking: number;
  tyre_wear: number;
  overtake_difficulty: number;
  sc_risk: number;
  top_speed_kmh: number;
}

export interface SeasonAnalyticsResponse {
  year: number;
  teammate_h2h: TeammateH2HRow[];
  start_masters: StartMasterRow[];
  circuits_dna: CircuitDnaProfile[];
}

export interface ChampionshipSimResponse {
  year: number;
  remaining_races: number;
  runs: number;
  wdc: Array<{
    driver: string;
    team: string;
    current_points: number;
    expected_final_points: number;
    title_prob_pct: number;
    top3_prob_pct: number;
  }>;
  wcc: Array<{
    team: string;
    current_points: number;
    expected_final_points: number;
    title_prob_pct: number;
  }>;
}

export interface SavedStrategyScenario {
  id: string;
  label: string;
  driver: string;
  stops_text: string;
  expected_pos: number;
  win_prob: number;
  podium_prob: number;
  delta_sec: number | null;
  saved_at: string;
}

export interface SuggestionsResponse {
  suggestions: string[];
  source: string;
  model: string;
}

export type StoryTrackStatus = "green" | "yellow" | "vsc" | "sc" | "red";

export interface StoryDriver {
  driver: string;
  team: string;
  grid: number | null;
  finish_position: number | null;
  laps_completed: number;
  retired: boolean;
}

export interface StoryCar {
  driver: string;
  position: number;
  gap_to_leader_sec: number | null;
  interval_sec: number | null;
  laps_down: number;
  compound: string | null;
  pitted: boolean;
}

export interface StoryLap {
  lap: number;
  track_status: StoryTrackStatus;
  cars: StoryCar[];
}

export interface StoryStop {
  driver: string;
  lap: number;
  from_compound: string | null;
  to_compound: string | null;
  track_status: StoryTrackStatus;
  position_before: number | null;
  position_after: number | null;
  position_5_laps_later: number | null;
  rejoin_behind: string | null;
  rejoin_gap_sec: number | null;
}

export type StoryEventKind =
  | "start"
  | "stop"
  | "lead_change"
  | "sc"
  | "vsc"
  | "red"
  | "retirement"
  | "penalty"
  | "fastest_lap"
  | "finish";

export interface StoryEvent {
  lap: number;
  kind: StoryEventKind;
  driver: string | null;
  other_driver: string | null;
  detail: string | null;
}

export interface RaceStory {
  race_id: string;
  total_laps: number;
  drivers: StoryDriver[];
  laps: StoryLap[];
  stops: StoryStop[];
  events: StoryEvent[];
}
