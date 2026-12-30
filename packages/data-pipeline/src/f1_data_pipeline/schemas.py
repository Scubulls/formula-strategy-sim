"""Pydantic v2 schemas for metadata, geometry, and physics calibration artifacts."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TrackBounds(BaseModel):
    """Aspect-ratio-preserving bounding box for canonical rotated track coordinates."""

    min_x: float
    max_x: float
    min_y: float
    max_y: float
    width: float
    height: float
    scale: float
    offset_x: float = 0.0
    offset_y: float = 0.0


class SessionMeta(BaseModel):
    """Stored in session_meta.json for every ingested race/session."""

    race_id: str
    year: int
    gp: str
    session_type: str
    event_name: str
    circuit_name: str
    total_laps: int = 0
    driver_count: int = 0
    telemetry_hz: float = 2.0
    rotation_deg: float = 0.0
    bounds: TrackBounds | None = None
    session_duration_sec: float = 0.0
    has_telemetry: bool = False
    has_calibration: bool = False
    race_date: str | None = None  # UTC start date (YYYY-MM-DD)
    ingested_at_utc: str


class DriverInfo(BaseModel):
    """Driver roster metadata for leaderboard & visualization."""

    driver: str
    driver_number: str = ""
    full_name: str = ""
    team: str = ""
    team_color: str = "#9CA3AF"
    grid_position: int | None = None
    finish_position: int | None = None
    status: str = ""


class CornerMarker(BaseModel):
    """Rotated and normalized corner marker metadata."""

    number: int
    letter: str = ""
    x: float
    y: float
    norm_x: float
    norm_y: float
    distance: float = 0.0
    angle: float = 0.0


class CompoundModel(BaseModel):
    """Calibrated tyre compound pace offset and degradation curve."""

    compound: str
    base_offset_sec: float = Field(
        description="Base lap-time offset relative to anchor_compound (s)."
    )
    linear_deg_sec_per_lap: float = Field(
        ge=0.0, description="Linear tyre wear slope (s/lap)."
    )
    quadratic_cliff_sec: float = Field(
        ge=0.0, description="Quadratic late-stint cliff penalty (s/lap^2 above cliff_start_lap)."
    )
    cliff_start_lap: int = Field(
        ge=1, description="Tyre age (laps) where quadratic cliff penalty begins."
    )
    sample_count: int = Field(ge=0)
    median_stint_length: float = Field(ge=0.0)


class PitLossEstimate(BaseModel):
    """Estimated pit lane time loss under different FIA track status flags."""

    green_flag_loss_sec: float
    vsc_loss_sec: float
    sc_loss_sec: float
    observed_green_stops: int = 0
    observed_vsc_stops: int = 0
    observed_sc_stops: int = 0


class DriverPaceResidual(BaseModel):
    """Driver/car baseline pace offset relative to the field median (s/lap)."""

    driver: str
    team: str = ""
    pace_offset_sec: float
    clean_laps: int = Field(ge=0)


class CalibrationFitMetrics(BaseModel):
    """In-sample clean-lap reconstruction accuracy metrics."""

    lap_time_mae_sec: float
    lap_time_rmse_sec: float
    r2_score: float
    clean_lap_count: int = Field(ge=0)
    total_lap_count: int = Field(ge=0)
    excluded_lap_count: int = Field(ge=0)


class RaceCalibration(BaseModel):
    """Complete physics calibration bundle persisted in calibration.json."""

    race_id: str
    year: int
    gp: str
    session_type: str
    total_laps: int
    base_lap_time_sec: float
    anchor_compound: str
    fuel_effect_sec_per_lap: float
    track_evolution_sec_per_lap: float
    overtake_delta_sec: float
    compounds: list[CompoundModel]
    pit_loss: PitLossEstimate
    driver_residuals: list[DriverPaceResidual]
    fit_metrics: CalibrationFitMetrics
