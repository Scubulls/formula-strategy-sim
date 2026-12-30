"""Smooth telemetry resampling onto a uniform SessionTime grid for 60 FPS playback."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline

from f1_data_pipeline.geometry import normalize_xy, rotate_xy
from f1_data_pipeline.schemas import TrackBounds

DRS_OPEN_CODES = (10, 12, 14)


def _time_to_seconds(series: pd.Series) -> np.ndarray:
    """Convert timedelta or numeric SessionTime series into float64 seconds."""
    if pd.api.types.is_timedelta64_dtype(series):
        return series.dt.total_seconds().to_numpy(dtype=np.float64)
    return pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64)


def _interpolate_continuous(
    src_t: np.ndarray, src_y: np.ndarray, target_t: np.ndarray
) -> np.ndarray:
    """Cubic spline interpolation with deduplication and linear fallback."""
    mask = np.isfinite(src_t) & np.isfinite(src_y)
    t = src_t[mask]
    y = src_y[mask]
    if len(t) == 0:
        return np.zeros_like(target_t, dtype=np.float64)

    order = np.argsort(t, kind="mergesort")
    t = t[order]
    y = y[order]

    # Deduplicate strictly increasing timestamps for CubicSpline
    _, unique_idx = np.unique(t, return_index=True)
    t = t[unique_idx]
    y = y[unique_idx]

    if len(t) < 4:
        return np.interp(target_t, t, y)

    spline = CubicSpline(t, y, bc_type="natural", extrapolate=True)
    interp_vals = spline(target_t)
    # Clamp outside the observed domain to avoid wild spline extrapolation
    min_t, max_t = t[0], t[-1]
    outside_low = target_t < min_t
    outside_high = target_t > max_t
    if np.any(outside_low):
        interp_vals[outside_low] = y[0]
    if np.any(outside_high):
        interp_vals[outside_high] = y[-1]
    return np.asarray(interp_vals, dtype=np.float64)


def _interpolate_step(
    src_t: np.ndarray, src_y: np.ndarray, target_t: np.ndarray
) -> np.ndarray:
    """Nearest previous-value (zero-order hold) interpolation for discrete signals."""
    mask = np.isfinite(src_t) & np.isfinite(src_y)
    t = src_t[mask]
    y = src_y[mask]
    if len(t) == 0:
        return np.zeros_like(target_t, dtype=np.float64)

    order = np.argsort(t, kind="mergesort")
    t = t[order]
    y = y[order]
    idx = np.searchsorted(t, target_t, side="right") - 1
    idx = np.clip(idx, 0, len(y) - 1)
    return np.asarray(y[idx], dtype=np.float64)


def resample_driver_telemetry(
    driver: str,
    car_df: pd.DataFrame,
    pos_df: pd.DataFrame,
    time_grid: np.ndarray,
    rotation_deg: float,
    bounds: TrackBounds,
) -> pd.DataFrame:
    """Align car_data and pos_data for one driver onto a uniform session_time_sec grid.

    Guarantees NaN-free outputs with physical clipping and identical track rotation.
    """
    target_t = np.asarray(time_grid, dtype=np.float64)
    if len(target_t) == 0:
        return pd.DataFrame(
            columns=[
                "session_time_sec",
                "driver",
                "x",
                "y",
                "z",
                "norm_x",
                "norm_y",
                "speed",
                "rpm",
                "gear",
                "throttle",
                "brake",
                "drs",
                "drs_active",
            ]
        )

    pos_t = _time_to_seconds(pos_df["SessionTime"]) if "SessionTime" in pos_df.columns else np.array([])
    car_t = _time_to_seconds(car_df["SessionTime"]) if "SessionTime" in car_df.columns else np.array([])

    # Filter grid to active driver telemetry window if present
    active_starts: list[float] = []
    active_ends: list[float] = []
    for arr in (pos_t, car_t):
        finite = arr[np.isfinite(arr)]
        if len(finite):
            active_starts.append(float(finite.min()))
            active_ends.append(float(finite.max()))

    if active_starts and active_ends:
        t_min = min(active_starts)
        t_max = max(active_ends)
        mask = (target_t >= t_min) & (target_t <= t_max)
        target_t = target_t[mask]

    if len(target_t) == 0:
        return pd.DataFrame(
            columns=[
                "session_time_sec",
                "driver",
                "x",
                "y",
                "z",
                "norm_x",
                "norm_y",
                "speed",
                "rpm",
                "gear",
                "throttle",
                "brake",
                "drs",
                "drs_active",
            ]
        )

    x_raw = _interpolate_continuous(
        pos_t,
        pd.to_numeric(pos_df["X"], errors="coerce").to_numpy(dtype=np.float64)
        if "X" in pos_df.columns
        else np.array([]),
        target_t,
    )
    y_raw = _interpolate_continuous(
        pos_t,
        pd.to_numeric(pos_df["Y"], errors="coerce").to_numpy(dtype=np.float64)
        if "Y" in pos_df.columns
        else np.array([]),
        target_t,
    )
    z_vals = _interpolate_continuous(
        pos_t,
        pd.to_numeric(pos_df["Z"], errors="coerce").to_numpy(dtype=np.float64)
        if "Z" in pos_df.columns
        else np.array([]),
        target_t,
    )

    x_rot, y_rot = rotate_xy(x_raw, y_raw, rotation_deg)
    norm_x, norm_y = normalize_xy(x_rot, y_rot, bounds)

    speed = np.clip(
        _interpolate_continuous(
            car_t,
            pd.to_numeric(car_df["Speed"], errors="coerce").to_numpy(dtype=np.float64)
            if "Speed" in car_df.columns
            else np.array([]),
            target_t,
        ),
        0.0,
        400.0,
    )
    rpm = np.clip(
        _interpolate_continuous(
            car_t,
            pd.to_numeric(car_df["RPM"], errors="coerce").to_numpy(dtype=np.float64)
            if "RPM" in car_df.columns
            else np.array([]),
            target_t,
        ),
        0.0,
        16000.0,
    )
    throttle = np.clip(
        _interpolate_continuous(
            car_t,
            pd.to_numeric(car_df["Throttle"], errors="coerce").to_numpy(dtype=np.float64)
            if "Throttle" in car_df.columns
            else np.array([]),
            target_t,
        ),
        0.0,
        100.0,
    )

    gear_raw = _interpolate_step(
        car_t,
        pd.to_numeric(car_df["nGear"], errors="coerce").to_numpy(dtype=np.float64)
        if "nGear" in car_df.columns
        else np.array([]),
        target_t,
    )
    gear = np.clip(np.rint(gear_raw), 0, 8).astype(np.int64)

    if "Brake" in car_df.columns:
        brake_src = car_df["Brake"].astype(float).to_numpy(dtype=np.float64)
    else:
        brake_src = np.array([])
    brake = (np.rint(_interpolate_step(car_t, brake_src, target_t)) > 0).astype(np.int64)

    drs_raw = _interpolate_step(
        car_t,
        pd.to_numeric(car_df["DRS"], errors="coerce").to_numpy(dtype=np.float64)
        if "DRS" in car_df.columns
        else np.array([]),
        target_t,
    )
    drs = np.rint(drs_raw).astype(np.int64)
    drs_active = np.isin(drs, DRS_OPEN_CODES)

    return pd.DataFrame(
        {
            "session_time_sec": target_t,
            "driver": driver,
            "x": x_rot,
            "y": y_rot,
            "z": z_vals,
            "norm_x": norm_x,
            "norm_y": norm_y,
            "speed": speed,
            "rpm": rpm,
            "gear": gear,
            "throttle": throttle,
            "brake": brake,
            "drs": drs,
            "drs_active": drs_active,
        }
    )
