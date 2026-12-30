"""FastF1 session extraction, normalization, resampling, calibration, and persistence."""

from __future__ import annotations

import io
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import fastf1
import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import calibrate_race
from f1_data_pipeline.config import PipelineSettings, make_race_id
from f1_data_pipeline.geometry import extract_track_reference
from f1_data_pipeline.schemas import SessionMeta, TrackBounds
from f1_data_pipeline.storage import RaceStore
from f1_data_pipeline.telemetry import resample_driver_telemetry


@contextmanager
def _no_f1_login_prompt() -> Iterator[None]:
    """Stop FastF1 from asking for an F1 account in the console.

    Without credentials it continues unauthenticated, but only after blocking on a prompt
    for every request. F1_USERNAME / F1_PASSWORD still work when both are set.
    """
    if os.environ.get("F1_USERNAME") and os.environ.get("F1_PASSWORD"):
        yield
        return
    original = sys.stdin
    sys.stdin = io.StringIO()
    try:
        yield
    finally:
        sys.stdin = original


def _td_to_sec(series: pd.Series) -> pd.Series:
    """Safely convert a FastF1 timedelta Series to float seconds."""
    if pd.api.types.is_timedelta64_dtype(series):
        return series.dt.total_seconds()
    return pd.to_numeric(series, errors="coerce")


def _extract_drivers(session: Any) -> pd.DataFrame:
    """Build normalized driver roster dataframe."""
    res = getattr(session, "results", None)
    if res is None or len(res) == 0:
        return pd.DataFrame(
            columns=[
                "driver",
                "driver_number",
                "full_name",
                "team",
                "team_color",
                "grid_position",
                "finish_position",
                "status",
            ]
        )

    rows: list[dict[str, Any]] = []
    for _, r in res.iterrows():
        color = str(r.get("TeamColor", "") or "").strip().lstrip("#")
        if len(color) != 6:
            color = "9CA3AF"
        grid = r.get("GridPosition")
        pos = r.get("Position")
        rows.append(
            {
                "driver": str(r.get("Abbreviation", "")).strip().upper(),
                "driver_number": str(r.get("DriverNumber", "")).strip(),
                "full_name": str(r.get("FullName", "") or "").strip(),
                "team": str(r.get("TeamName", "") or "").strip(),
                "team_color": f"#{color.upper()}",
                "grid_position": int(grid) if pd.notna(grid) else None,
                "finish_position": int(pos) if pd.notna(pos) else None,
                "status": str(r.get("Status", "") or "").strip(),
            }
        )
    return pd.DataFrame(rows)


def _extract_laps(session: Any) -> pd.DataFrame:
    """Build cleaned lap-level dataframe with explicit float-second durations."""
    laps = session.laps.copy()
    if laps.empty:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "Driver": laps["Driver"].astype(str).str.upper().str.strip(),
            "DriverNumber": laps.get("DriverNumber", "").astype(str),
            "Team": laps.get("Team", "").astype(str),
            "LapNumber": pd.to_numeric(laps["LapNumber"], errors="coerce").fillna(0).astype(np.int64),
            "Stint": pd.to_numeric(laps.get("Stint", 1), errors="coerce").fillna(1).astype(np.int64),
            "Compound": laps.get("Compound", "UNKNOWN").astype(str).str.upper().str.strip(),
            "TyreLife": pd.to_numeric(laps.get("TyreLife", np.nan), errors="coerce"),
            "LapTimeSeconds": _td_to_sec(laps["LapTime"]),
            "Sector1Seconds": _td_to_sec(laps["Sector1Time"])
            if "Sector1Time" in laps.columns
            else np.nan,
            "Sector2Seconds": _td_to_sec(laps["Sector2Time"])
            if "Sector2Time" in laps.columns
            else np.nan,
            "Sector3Seconds": _td_to_sec(laps["Sector3Time"])
            if "Sector3Time" in laps.columns
            else np.nan,
            "LapStartSeconds": _td_to_sec(laps["LapStartTime"])
            if "LapStartTime" in laps.columns
            else np.nan,
            "Position": pd.to_numeric(laps.get("Position", np.nan), errors="coerce"),
            "TrackStatus": laps.get("TrackStatus", "1").astype(str).str.strip(),
            "IsPitIn": laps["PitInTime"].notna() if "PitInTime" in laps.columns else False,
            "IsPitOut": laps["PitOutTime"].notna() if "PitOutTime" in laps.columns else False,
            "IsAccurate": laps["IsAccurate"].fillna(False).astype(bool)
            if "IsAccurate" in laps.columns
            else True,
            "FreshTyre": laps["FreshTyre"].fillna(True).astype(bool)
            if "FreshTyre" in laps.columns
            else True,
        }
    )
    return out.reset_index(drop=True)


def _extract_stints(laps_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate clean stint summary table per driver and stint."""
    if laps_df.empty:
        return pd.DataFrame(
            columns=["Driver", "Team", "Stint", "Compound", "StartLap", "EndLap", "LapCount", "StartTyreLife"]
        )

    grouped = (
        laps_df.groupby(["Driver", "Stint"], sort=True)
        .agg(
            Team=("Team", "first"),
            Compound=("Compound", lambda s: s.mode().iloc[0] if not s.mode().empty else "UNKNOWN"),
            StartLap=("LapNumber", "min"),
            EndLap=("LapNumber", "max"),
            LapCount=("LapNumber", "count"),
            StartTyreLife=("TyreLife", "min"),
        )
        .reset_index()
    )
    return grouped[
        ["Driver", "Team", "Stint", "Compound", "StartLap", "EndLap", "LapCount", "StartTyreLife"]
    ]


def _extract_weather(session: Any) -> pd.DataFrame:
    """Extract weather samples with float session_time_sec."""
    wd = getattr(session, "weather_data", None)
    if wd is None or len(wd) == 0:
        return pd.DataFrame(
            columns=[
                "session_time_sec",
                "air_temp",
                "track_temp",
                "humidity",
                "pressure",
                "rainfall",
                "wind_direction",
                "wind_speed",
            ]
        )

    return pd.DataFrame(
        {
            "session_time_sec": _td_to_sec(wd["Time"]) if "Time" in wd.columns else 0.0,
            "air_temp": pd.to_numeric(wd.get("AirTemp", np.nan), errors="coerce"),
            "track_temp": pd.to_numeric(wd.get("TrackTemp", np.nan), errors="coerce"),
            "humidity": pd.to_numeric(wd.get("Humidity", np.nan), errors="coerce"),
            "pressure": pd.to_numeric(wd.get("Pressure", np.nan), errors="coerce"),
            "rainfall": wd.get("Rainfall", False).astype(bool),
            "wind_direction": pd.to_numeric(wd.get("WindDirection", np.nan), errors="coerce"),
            "wind_speed": pd.to_numeric(wd.get("WindSpeed", np.nan), errors="coerce"),
        }
    )


def _extract_race_control(session: Any) -> pd.DataFrame:
    """Extract race control messages (flags, penalties, SC/VSC)."""
    rc = getattr(session, "race_control_messages", None)
    if rc is None or len(rc) == 0:
        return pd.DataFrame(
            columns=["session_time_sec", "lap", "category", "message", "flag", "scope", "sector"]
        )

    time_sec: Any = np.nan
    if "Time" in rc.columns:
        if pd.api.types.is_datetime64_any_dtype(rc["Time"]):
            # FastF1 reports UTC wall-clock times here; t0_date is session time zero.
            try:
                time_sec = (rc["Time"] - pd.Timestamp(session.t0_date)).dt.total_seconds()
            except Exception:  # t0_date is unavailable when telemetry was not loaded
                time_sec = np.nan
        elif pd.api.types.is_timedelta64_dtype(rc["Time"]):
            time_sec = _td_to_sec(rc["Time"])
    return pd.DataFrame(
        {
            "session_time_sec": time_sec,
            "lap": pd.to_numeric(rc.get("Lap", np.nan), errors="coerce"),
            "category": rc.get("Category", "").astype(str),
            "message": rc.get("Message", "").astype(str),
            "flag": rc.get("Flag", "").astype(str),
            "scope": rc.get("Scope", "").astype(str),
            "sector": pd.to_numeric(rc.get("Sector", np.nan), errors="coerce"),
        }
    )


def _build_session_time_grid(session: Any, hz: float) -> tuple[np.ndarray, float]:
    """Build uniform SessionTime grid spanning the full session telemetry window."""
    starts: list[float] = []
    ends: list[float] = []
    pos_data = getattr(session, "pos_data", {}) or {}
    for df in pos_data.values():
        if df is None or len(df) == 0 or "SessionTime" not in df.columns:
            continue
        t = _td_to_sec(df["SessionTime"]).dropna()
        if not t.empty:
            starts.append(float(t.min()))
            ends.append(float(t.max()))

    if not starts or not ends:
        return np.array([], dtype=np.float64), 0.0

    # Prefer lap-1 start if available so replay opens close to lights out
    t_start = min(starts)
    t_end = max(ends)
    if t_end <= t_start:
        return np.array([], dtype=np.float64), 0.0

    dt = 1.0 / max(hz, 0.2)
    grid = np.arange(t_start, t_end + dt * 0.5, dt, dtype=np.float64)
    return grid, float(t_end - t_start)


def ingest_session(
    year: int,
    gp: str,
    session_type: str = "R",
    settings: PipelineSettings | None = None,
    include_telemetry: bool = True,
) -> Path:
    """Download a FastF1 session, normalize geometry/telemetry, calibrate, and store to Parquet."""
    cfg = settings or PipelineSettings()
    cfg.fastf1_cache_dir.mkdir(parents=True, exist_ok=True)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)

    fastf1.Cache.enable_cache(str(cfg.fastf1_cache_dir))

    session = fastf1.get_session(year, gp, session_type)
    with _no_f1_login_prompt():
        session.load(laps=True, telemetry=include_telemetry, weather=True, messages=True)

    race_id = make_race_id(year, gp, session_type)
    drivers_df = _extract_drivers(session)
    laps_df = _extract_laps(session)
    stints_df = _extract_stints(laps_df)
    weather_df = _extract_weather(session)
    rc_df = _extract_race_control(session)

    track_df = pd.DataFrame()
    corners_df = pd.DataFrame()
    bounds: TrackBounds | None = None
    rotation_deg = 0.0
    telemetry_df = pd.DataFrame()
    duration_sec = 0.0

    if include_telemetry:
        fastest = session.laps.pick_fastest()
        if fastest is not None:
            ref_tel = fastest.get_telemetry()
            circuit_info = None
            try:
                circuit_info = session.get_circuit_info()
            except Exception:
                circuit_info = None
            track_df, corners_df, bounds, rotation_deg = extract_track_reference(
                ref_tel, circuit_info=circuit_info
            )

        if bounds is not None:
            time_grid, duration_sec = _build_session_time_grid(session, cfg.telemetry_hz)
            if len(time_grid) > 0:
                num_to_abbr = dict(
                    zip(drivers_df["driver_number"], drivers_df["driver"], strict=False)
                )
                car_data_map = getattr(session, "car_data", {}) or {}
                pos_data_map = getattr(session, "pos_data", {}) or {}
                frames: list[pd.DataFrame] = []
                for drv_num, drv_abbr in num_to_abbr.items():
                    car_df = car_data_map.get(drv_num)
                    pos_df = pos_data_map.get(drv_num)
                    if car_df is None and pos_df is None:
                        continue
                    frame = resample_driver_telemetry(
                        driver=drv_abbr,
                        car_df=car_df if car_df is not None else pd.DataFrame(),
                        pos_df=pos_df if pos_df is not None else pd.DataFrame(),
                        time_grid=time_grid,
                        rotation_deg=rotation_deg,
                        bounds=bounds,
                    )
                    if not frame.empty:
                        frames.append(frame)

                if frames:
                    telemetry_df = pd.concat(frames, ignore_index=True)

    calibration = None
    if session_type.strip().upper() == "R" and not laps_df.empty:
        calibration = calibrate_race(
            laps_df=laps_df,
            race_id=race_id,
            year=year,
            gp=gp,
            session_type=session_type.strip().upper(),
            fuel_effect_sec_per_lap=cfg.fuel_effect_sec_per_lap,
        )

    event = getattr(session, "event", {})
    event_name = str(event.get("EventName", f"{year} {gp} Grand Prix"))
    circuit_name = str(event.get("Location", gp))
    session_date = pd.to_datetime(getattr(session, "date", None))
    total_laps = int(laps_df["LapNumber"].max()) if not laps_df.empty else 0

    meta = SessionMeta(
        race_id=race_id,
        year=year,
        gp=gp,
        session_type=session_type.strip().upper(),
        event_name=event_name,
        circuit_name=circuit_name,
        total_laps=total_laps,
        driver_count=int(len(drivers_df)),
        telemetry_hz=cfg.telemetry_hz,
        rotation_deg=rotation_deg,
        bounds=bounds,
        session_duration_sec=round(duration_sec, 2),
        has_telemetry=not telemetry_df.empty,
        has_calibration=calibration is not None,
        race_date=session_date.date().isoformat() if pd.notna(session_date) else None,
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )

    store = RaceStore(cfg.data_dir)
    return store.save_race(
        race_id=race_id,
        meta=meta,
        drivers=drivers_df,
        laps=laps_df,
        stints=stints_df,
        track_geometry=track_df,
        corners=corners_df,
        weather=weather_df,
        race_control=rc_df,
        telemetry=telemetry_df if not telemetry_df.empty else None,
        calibration=calibration,
    )
