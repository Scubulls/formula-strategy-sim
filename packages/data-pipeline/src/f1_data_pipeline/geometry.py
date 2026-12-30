"""Track rotation, aspect-preserving normalization, and reference centerline extraction."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from f1_data_pipeline.schemas import TrackBounds


def rotate_xy(
    x: np.ndarray | float, y: np.ndarray | float, angle_deg: float
) -> tuple[np.ndarray, np.ndarray]:
    """Rotate (x, y) coordinates counter-clockwise by angle_deg degrees."""
    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    rad = np.deg2rad(angle_deg)
    cos_a = np.cos(rad)
    sin_a = np.sin(rad)
    rx = x_arr * cos_a - y_arr * sin_a
    ry = x_arr * sin_a + y_arr * cos_a
    return rx, ry


def compute_track_bounds(
    x: np.ndarray, y: np.ndarray, padding: float = 0.05
) -> TrackBounds:
    """Compute bounding box and aspect-preserving scale mapping track into [0, 1]^2."""
    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    finite = np.isfinite(x_arr) & np.isfinite(y_arr)
    if not np.any(finite):
        raise ValueError("Cannot compute track bounds from empty or non-finite coordinates.")

    min_x = float(np.min(x_arr[finite]))
    max_x = float(np.max(x_arr[finite]))
    min_y = float(np.min(y_arr[finite]))
    max_y = float(np.max(y_arr[finite]))

    width = max(max_x - min_x, 1e-6)
    height = max(max_y - min_y, 1e-6)
    span = max(width, height)
    usable = max(1.0 - 2.0 * padding, 0.1)
    scale = usable / span

    offset_x = padding + (usable - width * scale) * 0.5
    offset_y = padding + (usable - height * scale) * 0.5

    return TrackBounds(
        min_x=min_x,
        max_x=max_x,
        min_y=min_y,
        max_y=max_y,
        width=width,
        height=height,
        scale=scale,
        offset_x=offset_x,
        offset_y=offset_y,
    )


def normalize_xy(
    x: np.ndarray | float, y: np.ndarray | float, bounds: TrackBounds
) -> tuple[np.ndarray, np.ndarray]:
    """Map rotated (x, y) coordinates into aspect-preserving [0, 1] viewport space."""
    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    norm_x = (x_arr - bounds.min_x) * bounds.scale + bounds.offset_x
    norm_y = (y_arr - bounds.min_y) * bounds.scale + bounds.offset_y
    return norm_x, norm_y


def normalize_track_bounds(
    x: np.ndarray, y: np.ndarray, padding: float = 0.05
) -> tuple[np.ndarray, np.ndarray, TrackBounds]:
    """Compute bounds and return normalized (norm_x, norm_y, bounds)."""
    bounds = compute_track_bounds(x, y, padding=padding)
    norm_x, norm_y = normalize_xy(x, y, bounds)
    return norm_x, norm_y, bounds


def extract_track_reference(
    telemetry_df: pd.DataFrame,
    circuit_info: Any | None = None,
    padding: float = 0.05,
) -> tuple[pd.DataFrame, pd.DataFrame, TrackBounds, float]:
    """Extract canonical rotated track centerline and corner markers from fastest-lap telemetry.

    Returns:
        (track_geometry_df, corners_df, bounds, rotation_deg)
    """
    rotation_deg = float(getattr(circuit_info, "rotation", 0.0) or 0.0)

    df = telemetry_df.copy()
    if "X" not in df.columns or "Y" not in df.columns:
        raise ValueError("Reference telemetry dataframe must contain X and Y columns.")

    x_raw = pd.to_numeric(df["X"], errors="coerce").to_numpy(dtype=np.float64)
    y_raw = pd.to_numeric(df["Y"], errors="coerce").to_numpy(dtype=np.float64)
    valid_mask = np.isfinite(x_raw) & np.isfinite(y_raw)
    df = df.loc[valid_mask].reset_index(drop=True)
    x_rot, y_rot = rotate_xy(
        df["X"].to_numpy(dtype=np.float64),
        df["Y"].to_numpy(dtype=np.float64),
        rotation_deg,
    )

    if "Z" in df.columns:
        z_vals = pd.to_numeric(df["Z"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    else:
        z_vals = np.zeros_like(x_rot)

    if "Distance" in df.columns:
        dist_vals = (
            pd.to_numeric(df["Distance"], errors="coerce")
            .interpolate()
            .bfill()
            .ffill()
            .fillna(0.0)
            .to_numpy(dtype=np.float64)
        )
    else:
        step = np.hypot(np.diff(x_rot, prepend=x_rot[0]), np.diff(y_rot, prepend=y_rot[0]))
        dist_vals = np.cumsum(step)

    norm_x, norm_y, bounds = normalize_track_bounds(x_rot, y_rot, padding=padding)

    max_dist = float(np.max(dist_vals)) if len(dist_vals) else 1.0
    rel = dist_vals / max(max_dist, 1e-6)
    sector_hint = np.where(rel < (1.0 / 3.0), 1, np.where(rel < (2.0 / 3.0), 2, 3))

    if "DRS" in df.columns:
        drs_num = pd.to_numeric(df["DRS"], errors="coerce").fillna(0).to_numpy(dtype=np.int64)
        drs_active = np.isin(drs_num, [10, 12, 14])
    else:
        drs_active = np.zeros(len(x_rot), dtype=bool)

    track_df = pd.DataFrame(
        {
            "point_index": np.arange(len(x_rot), dtype=np.int64),
            "x": x_rot,
            "y": y_rot,
            "z": z_vals,
            "distance": dist_vals,
            "norm_x": norm_x,
            "norm_y": norm_y,
            "sector_hint": sector_hint.astype(np.int64),
            "drs_active": drs_active,
        }
    )

    corner_rows: list[dict[str, Any]] = []
    corners_src = getattr(circuit_info, "corners", None)
    if corners_src is not None and len(corners_src) > 0:
        cx_rot, cy_rot = rotate_xy(
            corners_src["X"].to_numpy(dtype=np.float64),
            corners_src["Y"].to_numpy(dtype=np.float64),
            rotation_deg,
        )
        cnorm_x, cnorm_y = normalize_xy(cx_rot, cy_rot, bounds)
        for idx, (_, row) in enumerate(corners_src.iterrows()):
            corner_rows.append(
                {
                    "number": int(row.get("Number", idx + 1)),
                    "letter": str(row.get("Letter", "") or ""),
                    "x": float(cx_rot[idx]),
                    "y": float(cy_rot[idx]),
                    "norm_x": float(cnorm_x[idx]),
                    "norm_y": float(cnorm_y[idx]),
                    "distance": float(row.get("Distance", 0.0) or 0.0),
                    "angle": float(row.get("Angle", 0.0) or 0.0),
                }
            )

    corners_df = pd.DataFrame(
        corner_rows,
        columns=["number", "letter", "x", "y", "norm_x", "norm_y", "distance", "angle"],
    )
    return track_df, corners_df, bounds, rotation_deg
