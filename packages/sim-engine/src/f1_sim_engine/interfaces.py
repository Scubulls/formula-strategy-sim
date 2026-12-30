"""Typed contracts for counterfactual What-If race strategy simulations & backtesting."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StrategyOverride(BaseModel):
    """Single pit-stop override injected into a historical race replay."""

    driver: str = Field(min_length=2, max_length=3)
    pit_lap: int = Field(ge=1)
    new_compound: str = Field(pattern="^(SOFT|MEDIUM|HARD|INTERMEDIATE|WET)$")
    pit_stop_duration_sec: float | None = Field(default=None, ge=1.5, le=20.0)


class StrategyPlanStop(BaseModel):
    """A single stop inside a full stint-plan replacement."""

    pit_lap: int = Field(ge=1)
    compound: str = Field(pattern="^(SOFT|MEDIUM|HARD|INTERMEDIATE|WET)$")


class DriverStrategyOverride(BaseModel):
    """Full replacement pit schedule for a driver (from drag-and-drop Strategy Timeline)."""

    driver: str = Field(min_length=2, max_length=3)
    start_compound: str | None = Field(
        default=None, pattern="^(SOFT|MEDIUM|HARD|INTERMEDIATE|WET)$"
    )
    stops: list[StrategyPlanStop] = Field(default_factory=list)


class CarEngineeringSetup(BaseModel):
    """Interactive car setup and race condition overrides for Strategy Lab."""

    aero_trim: str = Field(default="balanced", pattern="^(low|balanced|high)$")
    push_mode: str = Field(default="balanced", pattern="^(conserve|balanced|attack)$")
    fuel_load_kg: float = Field(default=105.0, ge=85.0, le=115.0)
    pit_crew_delta_sec: float = Field(default=0.0, ge=-2.0, le=5.0)
    track_temp_offset_c: float = Field(default=0.0, ge=-15.0, le=20.0)
    inject_sc_lap: int | None = Field(default=None, ge=2, le=80)
    # Retirement (DNF) chance for every car; 0 switches it off
    dnf_risk: float = Field(default=1.0, ge=0.0, le=5.0)
    # How strongly tyres past their expected life raise that chance; 0 ignores tyre age
    tyre_dnf_weight: float = Field(default=1.0, ge=0.0, le=5.0)


class SimulationRequest(BaseModel):
    """Request contract for deterministic or Monte Carlo strategy simulation."""

    race_id: str
    focus_driver: str | None = None
    overrides: list[StrategyOverride] = Field(default_factory=list)
    strategy_plans: list[DriverStrategyOverride] = Field(default_factory=list)
    engineering: CarEngineeringSetup = Field(default_factory=CarEngineeringSetup)
    reactive_rivals: bool = False
    monte_carlo_runs: int = Field(default=1000, ge=1, le=20000)
    random_seed: int = 42


class SimulatedDriverResult(BaseModel):
    """Deterministic simulation result for one driver."""

    driver: str
    team: str = ""
    actual_finish_position: int | None = None
    simulated_finish_position: int
    total_race_time_sec: float
    # Simulated minus real race time: includes the model's own error, so not a strategy effect
    delta_vs_actual_sec: float | None = None
    # Same simulation without the user's changes: this is the effect of the strategy
    baseline_finish_position: int | None = None
    delta_vs_baseline_sec: float | None = None
    traffic_loss_sec: float = 0.0
    pit_stops: list[StrategyPlanStop] = Field(default_factory=list)
    lap_times_sec: list[float] = Field(default_factory=list)
    cum_times_sec: list[float] = Field(default_factory=list, exclude=True)


class RaceTracePoint(BaseModel):
    """Single lap point on the F1 strategy Race Trace (gap to fixed reference pace)."""

    lap: int
    actual_gap_sec: float | None = None
    simulated_gap_sec: float
    actual_pos: int | None = None
    simulated_pos: int
    compound: str
    pit_this_lap: bool = False


class GhostPositionSample(BaseModel):
    """Lap-level cumulative race-time comparison powering track Ghost Replay."""

    lap: int
    driver: str
    actual_cum_sec: float | None = None
    simulated_cum_sec: float
    delta_sec: float


class MonteCarloSummary(BaseModel):
    """Aggregated probability distribution across N Monte Carlo simulations."""

    race_id: str
    focus_driver: str
    runs: int
    runtime_ms: float = 0.0
    expected_finish_position: float
    win_probability: float = Field(ge=0.0, le=1.0)
    podium_probability: float = Field(ge=0.0, le=1.0)
    points_probability: float = Field(default=0.0, ge=0.0, le=1.0)
    dnf_probability: float = Field(default=0.0, ge=0.0, le=1.0)
    position_probabilities: dict[int, float] = Field(default_factory=dict)


class StrategyExplanation(BaseModel):
    """Where the time against the unchanged race comes from. Negative is faster; parts add up."""

    tyre_delta_sec: float
    pit_delta_sec: float
    traffic_delta_sec: float
    other_delta_sec: float
    total_delta_sec: float
    main_cause: str = Field(pattern="^(tyre|pit|traffic|other)$")


class UnchangedOutcome(BaseModel):
    """The focus driver with the real strategies, under the same race-wide settings and seed."""

    finish_pos: int
    # From the Monte Carlo (chances 0-1); empty when the scenario ran without one
    expected_pos: float | None = None
    win_prob: float | None = None
    podium_prob: float | None = None
    points_prob: float | None = None


class SimulationWarning(BaseModel):
    """Something about the request that the answer does not honour or that the rules forbid."""

    code: str = Field(
        pattern="^(one_compound|lap1_stop_ignored|stop_replaced|compound_not_used_in_race|driver_retired)$"
    )
    lap: int | None = None
    compound: str | None = None


class SimulationResponse(BaseModel):
    """Complete response bundle returned by POST /api/v1/races/{race_id}/simulate."""

    race_id: str
    focus_driver: str
    total_laps: int
    reactive_rivals: bool
    deterministic_results: list[SimulatedDriverResult]
    race_trace: list[RaceTracePoint]
    ghost_samples: list[GhostPositionSample]
    monte_carlo: MonteCarloSummary | None = None
    rival_reactions: list[str] = Field(default_factory=list)
    runtime_ms: float = 0.0
    summary_notes: list[str] = Field(default_factory=list)
    summary_notes_en: list[str] = Field(default_factory=list)
    explanation: StrategyExplanation | None = None
    unchanged: UnchangedOutcome | None = None
    warnings: list[SimulationWarning] = Field(default_factory=list)


class StrategyCandidateResult(BaseModel):
    """Ranked strategy recommendation returned by optimize_driver_strategy."""

    rank: int
    label: str
    stops: list[StrategyPlanStop]
    expected_finish_position: float
    win_probability: float
    podium_probability: float
    delta_vs_actual_sec: float | None = None
    delta_vs_baseline_sec: float | None = None
    # The simulations cannot tell this plan from the best one (95% confidence)
    equivalent_to_best: bool = False


class BacktestDriverComparison(BaseModel):
    """Per-driver accuracy comparison for historical zero-override backtesting."""

    driver: str
    team: str = ""
    actual_pos: int
    predicted_pos: int
    position_error: int
    actual_total_sec: float | None = None
    predicted_total_sec: float


class PhysicsVsMLMetrics(BaseModel):
    """Side-by-side accuracy comparison between parametric physics and ML tyre model."""

    physics_lap_mae_sec: float
    physics_r2_score: float
    ml_cv_mae_sec: float | None = None
    ml_cv_r2_score: float | None = None
    ml_model_type: str = "HistGradientBoostingRegressor"
    ml_improvement_sec: float | None = None


class BacktestReport(BaseModel):
    """Validation report proving simulator accuracy on historical F1 races."""

    race_id: str
    driver_count: int
    total_laps: int
    position_mae: float
    top10_overlap: float
    winner_match: bool
    lap_time_mae_sec: float
    physics_vs_ml: PhysicsVsMLMetrics
    drivers: list[BacktestDriverComparison]


class GameOrder(BaseModel):
    """What the user told the driver on one lap. Pace, fuel and battery hold until the next one."""

    lap: int = Field(ge=1)
    pace: str | None = Field(default=None, pattern="^(push|normal|save)$")
    fuel: str | None = Field(default=None, pattern="^(rich|normal|lean)$")
    battery: str | None = Field(default=None, pattern="^(deploy|normal|harvest)$")
    # Stop at the end of this lap for these tyres
    pit_compound: str | None = Field(
        default=None, pattern="^(SOFT|MEDIUM|HARD|INTERMEDIATE|WET)$"
    )


class GameRequest(BaseModel):
    """Game mode: the user runs one driver's race. Send all orders so far with every call."""

    driver: str = Field(min_length=2, max_length=3)
    # The engine only stops the driver when the tyres are finished or the rules demand it
    manual_pit: bool = False
    orders: list[GameOrder] = Field(default_factory=list, max_length=200)
    odds_from_lap: int | None = Field(default=None, ge=1)


class GameWarning(BaseModel):
    """tyre_critical, compound_rule_due, wrong_tyres: act now. forced_stop_tyre and
    forced_stop_compound: the engine had to stop the car. compound_rule_broken: the finish breaks
    the two-compound rule. pit_order_ignored: too early or too late to stop. fuel_empty, fuel_full,
    battery_empty, battery_full: the order cannot be followed any more, the car runs normally."""

    code: str
    lap: int


class GameLap(BaseModel):
    lap: int
    pace: str
    tyre_life_pct: float
    compound: str
    position: int
    # Used on this lap, and left after it. Fuel is counted in laps beyond the finish.
    fuel: str = "normal"
    battery: str = "normal"
    fuel_laps: float = 0.0
    battery_pct: float = 0.0


class GameOdds(BaseModel):
    """Chances (0-1) seen from the end of `from_lap`, without knowing what happens next."""

    from_lap: int
    expected_pos: float
    win_prob: float
    podium_prob: float
    points_prob: float
    runs: int


class GameResult(BaseModel):
    driver: str
    odds: GameOdds
    laps: list[GameLap]
    warnings: list[GameWarning]


class ContinuationRequest(BaseModel):
    """Request contract for continuing a partial race (or any lap) to the checkered flag."""

    race_id: str
    from_lap: int | None = Field(default=None, ge=1)
    focus_driver: str | None = None
    flag_mode: str = Field(default="realistic", pattern="^(realistic|green_only|historical)$")
    weather_mode: str = Field(default="actual", pattern="^(actual|dry|wet)$")
    focus_stops: list[StrategyPlanStop] = Field(default_factory=list)
    engineering: CarEngineeringSetup = Field(default_factory=CarEngineeringSetup)
    monte_carlo_runs: int = Field(default=500, ge=50, le=5000)
    random_seed: int = 42
    # Off when missing. The game driver takes the place of `focus_driver` and `focus_stops`.
    game: GameRequest | None = None


class ContinuationFlagEvent(BaseModel):
    """Neutralisation / caution flag event with physical cause and lap probability."""

    lap: int
    end_lap: int
    flag_type: str = Field(pattern="^(YELLOW|VSC|SC|RED)$")
    duration_laps: int
    cause_tr: str
    cause_en: str
    trigger_probability_pct: float
    session_time_sec: float


class ContinuationDriverLapState(BaseModel):
    """Per-driver state at the end of a simulated continuation lap."""

    driver: str
    pos: int
    lap_start_sec: float
    lap_time_sec: float
    cum_time_sec: float
    compound: str
    tyre_age: int
    tyre_life_pct: float
    in_pit: bool
    pit_loss_sec: float | None = None
    gap_to_leader_sec: float
    retired: bool = False


class ContinuationLapFrame(BaseModel):
    """All drivers' simulated states on a single continuation lap."""

    lap: int
    flag: str = Field(pattern="^(GREEN|YELLOW|VSC|SC|RED)$")
    rain_mm: float
    drivers: list[ContinuationDriverLapState]


class ContinuationPitEvent(BaseModel):
    """Simulated pit stop record with strategy reasoning."""

    driver: str
    team: str
    lap: int
    old_compound: str
    new_compound: str
    pit_loss_sec: float
    reason_tr: str
    reason_en: str
    session_time_sec: float


class ContinuationHazardAudit(BaseModel):
    """Transparent audit proving flags are calibrated probabilities, not forced randomness."""

    circuit_risk_tier: str
    circuit_risk_tier_en: str
    base_race_sc_prob_pct: float
    base_race_vsc_prob_pct: float
    weather_multiplier: float
    effective_remaining_sc_prob_pct: float
    mc_clean_green_pct: float
    mc_vsc_pct: float
    mc_sc_pct: float
    mc_red_flag_pct: float
    explanation_tr: str
    explanation_en: str


class ContinuationDriverSummary(BaseModel):
    """Final simulated standings and Monte Carlo probabilities per driver."""

    driver: str
    team: str
    start_pos_at_handoff: int
    simulated_finish_pos: int
    total_race_time_sec: float
    # Behind the winner's time over the same number of laps
    gap_to_winner_sec: float
    laps_completed: int = 0
    win_prob: float
    podium_prob: float
    points_prob: float
    dnf_prob: float = 0.0
    retired_lap: int | None = None
    pit_stops: list[StrategyPlanStop] = Field(default_factory=list)
    final_compound: str
    final_tyre_life_pct: float


class ContinuationResponse(BaseModel):
    """Full continuation simulation bundle ready for 60 FPS replay and audit."""

    race_id: str
    from_lap: int
    total_laps: int
    handoff_time_sec: float
    simulated_finish_time_sec: float
    flag_mode: str
    weather_mode: str
    random_seed: int
    runtime_ms: float
    hazard_audit: ContinuationHazardAudit
    flag_events: list[ContinuationFlagEvent]
    pit_events: list[ContinuationPitEvent]
    standings: list[ContinuationDriverSummary]
    lap_frames: list[ContinuationLapFrame]
    notes: list[str]
    notes_en: list[str]
    history_races: int = Field(
        default=0, description="Earlier races used for the expected pace, tyres and pit loss."
    )
    game: GameResult | None = None
    uses_qualifying: bool = Field(
        default=False, description="Whether this weekend's qualifying pace was used."
    )
