"""Offline unit tests for track rotation, normalization, and spline telemetry resampling."""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1_data_pipeline.geometry import (
    extract_track_reference,
    normalize_track_bounds,
    rotate_xy,
)
from f1_data_pipeline.telemetry import resample_driver_telemetry


def test_rotate_xy_preserves_distances() -> None:
    x = np.array([0.0, 100.0, 100.0, 0.0])
    y = np.array([0.0, 0.0, 50.0, 50.0])
    rx, ry = rotate_xy(x, y, 37.5)

    orig_dist = np.hypot(np.diff(x), np.diff(y))
    rot_dist = np.hypot(np.diff(rx), np.diff(ry))
    assert np.allclose(orig_dist, rot_dist, atol=1e-9)


def test_normalize_track_bounds_preserves_aspect_ratio() -> None:
    x = np.array([0.0, 200.0, 200.0, 0.0])
    y = np.array([0.0, 0.0, 100.0, 100.0])
    nx, ny, bounds = normalize_track_bounds(x, y, padding=0.05)

    assert nx.min() >= 0.0 and nx.max() <= 1.0
    assert ny.min() >= 0.0 and ny.max() <= 1.0
    span_x = nx.max() - nx.min()
    span_y = ny.max() - ny.min()
    assert abs((span_x / span_y) - 2.0) < 1e-6
    assert bounds.width == 200.0
    assert bounds.height == 100.0


def test_extract_track_reference_and_resample_telemetry() -> None:
    theta = np.linspace(0, 2 * np.pi, 50, endpoint=False)
    ref_tel = pd.DataFrame(
        {
            "X": 500.0 * np.cos(theta),
            "Y": 300.0 * np.sin(theta),
            "Z": 100.0 + 10.0 * np.sin(theta),
            "Distance": np.linspace(0.0, 4381.0, 50),
            "DRS": np.where(theta < 0.8, 12, 0),
        }
    )

    class _FakeCircuitInfo:
        rotation = 25.0
        corners = pd.DataFrame(
            {
                "Number": [1, 2],
                "Letter": ["", ""],
                "X": [500.0, 0.0],
                "Y": [0.0, 300.0],
                "Distance": [400.0, 1200.0],
                "Angle": [10.0, 90.0],
            }
        )

    track_df, corners_df, bounds, rotation_deg = extract_track_reference(
        ref_tel, circuit_info=_FakeCircuitInfo()
    )
    assert rotation_deg == 25.0
    assert len(track_df) == 50
    assert len(corners_df) == 2
    assert track_df["drs_active"].any()
    assert track_df["norm_x"].between(0.0, 1.0).all()
    assert track_df["norm_y"].between(0.0, 1.0).all()

    src_t = pd.to_timedelta(np.linspace(0.0, 20.0, 41), unit="s")
    car_df = pd.DataFrame(
        {
            "SessionTime": src_t,
            "Speed": 200.0 + 50.0 * np.sin(np.linspace(0, 4, 41)),
            "RPM": 11000.0 + 500.0 * np.cos(np.linspace(0, 4, 41)),
            "nGear": np.full(41, 5),
            "Throttle": np.clip(90.0 + 25.0 * np.sin(np.linspace(0, 4, 41)), 0.0, 100.0),
            "Brake": np.zeros(41, dtype=bool),
            "DRS": np.where(np.arange(41) > 25, 12, 0),
        }
    )
    pos_df = pd.DataFrame(
        {
            "SessionTime": src_t,
            "X": 500.0 * np.cos(np.linspace(0, 1.5, 41)),
            "Y": 300.0 * np.sin(np.linspace(0, 1.5, 41)),
            "Z": 100.0 + 5.0 * np.sin(np.linspace(0, 1.5, 41)),
        }
    )

    grid = np.arange(0.0, 20.5, 0.5)
    resampled = resample_driver_telemetry("ALO", car_df, pos_df, grid, rotation_deg, bounds)

    assert len(resampled) == len(grid)
    assert not resampled.isna().any().any()
    assert resampled["speed"].between(0.0, 400.0).all()
    assert resampled["throttle"].between(0.0, 100.0).all()
    assert set(resampled["brake"].unique()).issubset({0, 1})
    assert resampled["drs_active"].any()
