"""Offline tests for replaying the parts of a race without downloaded telemetry."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from f1_data_pipeline.schemas import SessionMeta, TrackBounds
from f1_data_pipeline.storage import RaceStore

RACE = "2025_synth_R"
LAP, LAPS = 80.0, 12
RADIUS = 8000.0  # tenths of a metre


def _circle(share: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return RADIUS * np.cos(2 * np.pi * share), RADIUS * np.sin(2 * np.pi * share)


def _store(tmp_path: Path, telemetry_until: float) -> RaceStore:
    """AAA runs the distance, BBB stops on lap 6 and pits on lap 4, at a constant pace."""
    laps = []
    for drv, count in (("AAA", LAPS), ("BBB", 5)):
        start = 0.0
        for n in range(1, count + 1):
            stop = 20.0 if (drv, n) == ("BBB", 4) else 0.0
            laps.append(
                {
                    "Driver": drv,
                    "LapNumber": n,
                    "LapStartSeconds": start,
                    "LapTimeSeconds": LAP + stop,
                    "Sector1Seconds": 30.0 + stop,
                    "Sector2Seconds": 25.0,
                    "Sector3Seconds": 25.0,
                    "IsPitIn": (drv, n) == ("BBB", 3),
                    "IsPitOut": (drv, n) == ("BBB", 4),
                }
            )
            start += LAP + stop
    share = np.linspace(0, 1.0 + 1.0 / LAP, 200)
    x, y = _circle(share)
    track = pd.DataFrame(
        {
            "point_index": np.arange(200),
            "x": x,
            "y": y,
            "z": 0.0,
            "norm_x": 0.5 + x / 20000,
            "norm_y": 0.5 + y / 20000,
        }
    )
    t = np.arange(0.5, telemetry_until, 0.5)
    tx, ty = _circle(t / LAP)
    telemetry = pd.DataFrame(
        {
            "session_time_sec": t,
            "driver": "AAA",
            "x": tx,
            "y": ty,
            "z": 0.0,
            "norm_x": 0.5 + tx / 20000,
            "norm_y": 0.5 + ty / 20000,
            "speed": 226.0,
        }
    )
    meta = SessionMeta(
        race_id=RACE,
        year=2025,
        gp="Synth",
        session_type="R",
        event_name="Synth GP",
        circuit_name="Circle",
        total_laps=LAPS,
        driver_count=2,
        telemetry_hz=2.0,
        bounds=TrackBounds(min_x=0, max_x=1, min_y=0, max_y=1, width=1, height=1, scale=1),
        has_telemetry=telemetry_until > 0,
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )
    drivers = pd.DataFrame({"driver": ["AAA", "BBB"], "grid_position": [1, 2]})
    empty = pd.DataFrame()
    store = RaceStore(tmp_path)
    store.save_race(
        RACE,
        meta,
        drivers,
        pd.DataFrame(laps),
        empty,
        track,
        pd.DataFrame({"number": [1], "letter": [""]}),
        empty,
        empty,
        telemetry=telemetry if telemetry_until > 0 else None,
    )
    return store


def _at(store: RaceStore, driver: str, t: float) -> dict:
    return store.get_telemetry_slice(RACE, t, t, driver)[0]


def test_replay_runs_to_the_flag_when_telemetry_stops_early(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=170.0)
    win = store.get_replay_window(RACE)
    assert win["race_start_sec"] == 0.0
    assert win["race_end_sec"] == LAP * LAPS + 15
    assert win["is_partial_telemetry"] is True

    measured = _at(store, "AAA", 100.0)
    assert not measured.get("estimated")
    for t in (180.0, 500.0, 930.0):
        car = _at(store, "AAA", t)
        x, y = _circle(np.array([t / LAP]))
        assert car["estimated"] is True
        assert np.hypot(car["x"] - x[0], car["y"] - y[0]) / 10 < 15.0
        assert car["speed"] == pytest.approx(226.0, rel=0.03)


def test_cars_stand_still_until_telemetry_starts(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=170.0)
    assert store.get_telemetry_slice(RACE, 0.0, 0.4, "AAA") == []


def test_each_moment_has_one_row_per_driver(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=170.0)
    rows = pd.DataFrame(store.get_telemetry_slice(RACE, 160.0, 180.0))
    assert not rows.duplicated(["driver", "session_time_sec"]).any()
    assert rows.groupby("driver").size().to_dict() == {"AAA": 41, "BBB": 41}


def test_whole_race_plays_without_any_telemetry(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=0.0)
    win = store.get_replay_window(RACE)
    assert (win["race_start_sec"], win["race_end_sec"]) == (0.0, LAP * LAPS + 15)
    assert win["telemetry_covered_lap"] == 1
    assert {r["driver"] for r in store.get_telemetry_frame(RACE, 200.0)["drivers"]} == {
        "AAA",
        "BBB",
    }


def test_stopping_car_waits_in_the_pits_and_a_retired_car_leaves(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=0.0)
    assert _at(store, "BBB", 241.0)["speed"] <= 80.0
    assert _at(store, "BBB", 300.0)["speed"] > 150.0
    assert store.get_telemetry_slice(RACE, 600.0, 610.0, "BBB") == []


def test_race_saved_without_track_shape_keeps_its_telemetry(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=170.0)
    pd.DataFrame().to_parquet(tmp_path / RACE / "track_geometry.parquet")
    assert store.get_replay_window(RACE)["race_end_sec"] < 170.0
    assert len(store.get_telemetry_slice(RACE, 160.0, 180.0)) == 20


def test_missing_race_files_still_raise(tmp_path: Path) -> None:
    store = _store(tmp_path, telemetry_until=0.0)
    (tmp_path / RACE / "track_geometry.parquet").unlink()
    with pytest.raises(FileNotFoundError):
        store.get_telemetry_slice(RACE, 0.0, 10.0)
