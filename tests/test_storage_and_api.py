"""Offline integration tests for DuckDB RaceStore and FastAPI gateway endpoints."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from f1_ai_engineer import OllamaSettings
from f1_api import create_app
from f1_data_pipeline import (
    CalibrationFitMetrics,
    CompoundModel,
    DriverPaceResidual,
    OpenF1Client,
    PitLossEstimate,
    RaceCalibration,
    RaceStore,
    SessionMeta,
    TrackBounds,
)


def _seed_race(tmp_path: Path, race_id: str = "2022_hungary_R") -> RaceStore:
    store = RaceStore(tmp_path)
    bounds = TrackBounds(
        min_x=0.0,
        max_x=100.0,
        min_y=0.0,
        max_y=100.0,
        width=100.0,
        height=100.0,
        scale=0.009,
        offset_x=0.05,
        offset_y=0.05,
    )
    meta = SessionMeta(
        race_id=race_id,
        year=2022,
        gp="Hungary",
        session_type="R",
        event_name="Hungarian Grand Prix",
        circuit_name="Hungaroring",
        total_laps=70,
        driver_count=2,
        telemetry_hz=2.0,
        rotation_deg=15.0,
        bounds=bounds,
        session_duration_sec=10.0,
        has_telemetry=True,
        has_calibration=True,
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )
    drivers = pd.DataFrame(
        [
            {
                "driver": "VER",
                "driver_number": "1",
                "full_name": "Max Verstappen",
                "team": "Red Bull Racing",
                "team_color": "#3671C6",
                "grid_position": 10,
                "finish_position": 1,
                "status": "Finished",
            },
            {
                "driver": "ALO",
                "driver_number": "14",
                "full_name": "Fernando Alonso",
                "team": "Alpine",
                "team_color": "#2293D1",
                "grid_position": 6,
                "finish_position": 8,
                "status": "Finished",
            },
        ]
    )
    laps = pd.DataFrame(
        [
            {
                "Driver": "VER",
                "Team": "Red Bull Racing",
                "LapNumber": 2,
                "Stint": 1,
                "Compound": "SOFT",
                "TyreLife": 2.0,
                "LapTimeSeconds": 81.2,
                "Sector1Seconds": 28.0,
                "Sector2Seconds": 29.0,
                "Sector3Seconds": 24.2,
                "Position": 8.0,
                "TrackStatus": "1",
                "IsPitIn": False,
                "IsPitOut": False,
                "IsAccurate": True,
            },
            {
                "Driver": "ALO",
                "Team": "Alpine",
                "LapNumber": 2,
                "Stint": 1,
                "Compound": "MEDIUM",
                "TyreLife": 2.0,
                "LapTimeSeconds": 82.0,
                "Sector1Seconds": 28.4,
                "Sector2Seconds": 29.3,
                "Sector3Seconds": 24.3,
                "Position": 6.0,
                "TrackStatus": "1",
                "IsPitIn": False,
                "IsPitOut": False,
                "IsAccurate": True,
            },
        ]
    )
    stints = pd.DataFrame(
        [
            {
                "Driver": "VER",
                "Team": "Red Bull Racing",
                "Stint": 1,
                "Compound": "SOFT",
                "StartLap": 1,
                "EndLap": 16,
                "LapCount": 16,
                "StartTyreLife": 1.0,
            },
            {
                "Driver": "ALO",
                "Team": "Alpine",
                "Stint": 1,
                "Compound": "MEDIUM",
                "StartLap": 1,
                "EndLap": 21,
                "LapCount": 21,
                "StartTyreLife": 1.0,
            },
        ]
    )
    track = pd.DataFrame(
        {
            "point_index": [0, 1, 2],
            "x": [0.0, 50.0, 100.0],
            "y": [0.0, 20.0, 0.0],
            "z": [0.0, 1.0, 0.0],
            "distance": [0.0, 1000.0, 2000.0],
            "norm_x": [0.05, 0.5, 0.95],
            "norm_y": [0.05, 0.23, 0.05],
            "sector_hint": [1, 2, 3],
            "drs_active": [True, False, True],
        }
    )
    corners = pd.DataFrame(
        {
            "number": [1],
            "letter": [""],
            "x": [50.0],
            "y": [20.0],
            "norm_x": [0.5],
            "norm_y": [0.23],
            "distance": [1000.0],
            "angle": [45.0],
        }
    )
    weather = pd.DataFrame(
        {
            "session_time_sec": [0.0],
            "air_temp": [22.0],
            "track_temp": [31.5],
            "humidity": [55.0],
            "pressure": [1012.0],
            "rainfall": [False],
            "wind_direction": [180.0],
            "wind_speed": [2.4],
        }
    )
    rc = pd.DataFrame(
        {
            "session_time_sec": [0.0],
            "lap": [1.0],
            "category": ["Flag"],
            "message": ["GREEN LIGHT"],
            "flag": ["GREEN"],
            "scope": ["Track"],
            "sector": [np.nan],
        }
    )
    telemetry = pd.DataFrame(
        {
            "session_time_sec": [0.0, 0.5, 1.0, 0.0, 0.5, 1.0],
            "driver": ["VER", "VER", "VER", "ALO", "ALO", "ALO"],
            "x": [0.0, 10.0, 20.0, 5.0, 15.0, 25.0],
            "y": [0.0, 2.0, 4.0, 0.0, 2.0, 4.0],
            "z": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "norm_x": [0.05, 0.14, 0.23, 0.09, 0.18, 0.27],
            "norm_y": [0.05, 0.07, 0.09, 0.05, 0.07, 0.09],
            "speed": [250.0, 260.0, 270.0, 240.0, 248.0, 255.0],
            "rpm": [11000.0, 11200.0, 11400.0, 10800.0, 11000.0, 11100.0],
            "gear": [6, 7, 7, 6, 6, 7],
            "throttle": [100.0, 100.0, 100.0, 95.0, 100.0, 100.0],
            "brake": [0, 0, 0, 0, 0, 0],
            "drs": [12, 12, 0, 0, 12, 12],
            "drs_active": [True, True, False, False, True, True],
        }
    )
    calibration = RaceCalibration(
        race_id=race_id,
        year=2022,
        gp="Hungary",
        session_type="R",
        total_laps=70,
        base_lap_time_sec=80.5,
        anchor_compound="MEDIUM",
        fuel_effect_sec_per_lap=0.055,
        track_evolution_sec_per_lap=-0.012,
        overtake_delta_sec=1.2,
        compounds=[
            CompoundModel(
                compound="MEDIUM",
                base_offset_sec=0.0,
                linear_deg_sec_per_lap=0.04,
                quadratic_cliff_sec=0.0,
                cliff_start_lap=20,
                sample_count=100,
                median_stint_length=25.0,
            )
        ],
        pit_loss=PitLossEstimate(
            green_flag_loss_sec=21.5,
            vsc_loss_sec=13.5,
            sc_loss_sec=10.5,
            observed_green_stops=10,
        ),
        driver_residuals=[
            DriverPaceResidual(driver="VER", team="Red Bull Racing", pace_offset_sec=-0.3, clean_laps=50),
            DriverPaceResidual(driver="ALO", team="Alpine", pace_offset_sec=0.3, clean_laps=50),
        ],
        fit_metrics=CalibrationFitMetrics(
            lap_time_mae_sec=0.25,
            lap_time_rmse_sec=0.32,
            r2_score=0.91,
            clean_lap_count=100,
            total_lap_count=120,
            excluded_lap_count=20,
        ),
    )

    store.save_race(
        race_id=race_id,
        meta=meta,
        drivers=drivers,
        laps=laps,
        stints=stints,
        track_geometry=track,
        corners=corners,
        weather=weather,
        race_control=rc,
        telemetry=telemetry,
        calibration=calibration,
    )
    return store


def test_api_endpoints_and_offline_ai_status(tmp_path: Path) -> None:
    _seed_race(tmp_path)
    app = create_app(
        data_dir=tmp_path,
        # Point to an unused local port so health check deterministically tests offline path
        ollama_settings=OllamaSettings(ollama_base_url="http://127.0.0.1:19999"),
    )
    client = TestClient(app)

    assert client.get("/health").status_code == 200

    presets = client.get("/api/v1/presets").json()["presets"]
    assert any(p["race_id"] == "2022_hungary_R" for p in presets)

    races = client.get("/api/v1/races").json()["races"]
    assert len(races) == 1
    assert races[0]["race_id"] == "2022_hungary_R"

    meta = client.get("/api/v1/races/2022_hungary_R/meta")
    assert meta.status_code == 200
    assert meta.json()["total_laps"] == 70

    track = client.get("/api/v1/races/2022_hungary_R/track").json()
    assert len(track["points"]) == 3
    assert len(track["corners"]) == 1

    cal = client.get("/api/v1/races/2022_hungary_R/calibration").json()
    assert cal["fit_metrics"]["lap_time_mae_sec"] == 0.25

    laps = client.get("/api/v1/races/2022_hungary_R/laps?driver=ALO").json()["laps"]
    assert len(laps) == 1
    assert laps[0]["Driver"] == "ALO"

    stints = client.get("/api/v1/races/2022_hungary_R/stints").json()["stints"]
    assert len(stints) == 2

    frame = client.get("/api/v1/races/2022_hungary_R/telemetry/frame?t=0.48").json()
    assert frame["actual_time_sec"] == 0.5
    assert len(frame["drivers"]) == 2

    slc = client.get("/api/v1/races/2022_hungary_R/telemetry/slice?t_start=0&t_end=0.5&driver=VER").json()
    assert slc["count"] == 2

    # Missing race returns clean 404
    assert client.get("/api/v1/races/does_not_exist/meta").status_code == 404

    # AI status gracefully reports offline without raising
    ai_status = client.get("/api/v1/ai/status")
    assert ai_status.status_code == 200
    assert ai_status.json()["available"] is False


def test_battle_picks_covered_lap_when_fastest_lap_outside_window(tmp_path: Path) -> None:
    store = RaceStore(tmp_path)
    race_id = "2026_partial_R"
    meta = SessionMeta(
        race_id=race_id,
        year=2026,
        gp="Australia",
        session_type="R",
        event_name="Australian GP",
        circuit_name="Melbourne",
        total_laps=58,
        driver_count=2,
        bounds=TrackBounds(min_x=0, max_x=1, min_y=0, max_y=1, width=1, height=1, scale=1),
        has_telemetry=True,
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )
    drivers = pd.DataFrame(
        [
            {"driver": "LEC", "driver_number": "16", "full_name": "Charles Leclerc", "team": "Ferrari", "team_color": "#E80020", "grid_position": 1, "finish_position": 1, "status": "Finished"},
            {"driver": "VER", "driver_number": "1", "full_name": "Max Verstappen", "team": "Red Bull", "team_color": "#3671C6", "grid_position": 2, "finish_position": 2, "status": "Finished"},
        ]
    )
    # Lap 2 is covered (t=85..165), Lap 38 is faster but OUTSIDE telemetry window (0..200s)
    laps = pd.DataFrame(
        [
            {"Driver": "LEC", "Team": "Ferrari", "LapNumber": 2, "Stint": 1, "Compound": "MEDIUM", "TyreLife": 2.0, "LapTimeSeconds": 80.0, "LapStartSeconds": 85.0, "IsPitIn": False, "IsPitOut": False},
            {"Driver": "LEC", "Team": "Ferrari", "LapNumber": 38, "Stint": 2, "Compound": "SOFT", "TyreLife": 3.0, "LapTimeSeconds": 76.0, "LapStartSeconds": 3000.0, "IsPitIn": False, "IsPitOut": False},
            {"Driver": "VER", "Team": "Red Bull", "LapNumber": 2, "Stint": 1, "Compound": "MEDIUM", "TyreLife": 2.0, "LapTimeSeconds": 80.5, "LapStartSeconds": 85.0, "IsPitIn": False, "IsPitOut": False},
            {"Driver": "VER", "Team": "Red Bull", "LapNumber": 40, "Stint": 2, "Compound": "SOFT", "TyreLife": 2.0, "LapTimeSeconds": 75.8, "LapStartSeconds": 3100.0, "IsPitIn": False, "IsPitOut": False},
        ]
    )
    ts = np.linspace(80.0, 175.0, 20)
    tel_rows = []
    for drv, base_spd in [("LEC", 260.0), ("VER", 255.0)]:
        for i, t in enumerate(ts):
            tel_rows.append(
                {
                    "session_time_sec": float(t),
                    "driver": drv,
                    "x": float(i * 10),
                    "y": float((i % 5) * 5),
                    "z": 0.0,
                    "norm_x": float(i / 20.0),
                    "norm_y": float((i % 5) / 5.0),
                    "speed": base_spd + i,
                    "rpm": 11000.0,
                    "gear": 6,
                    "throttle": 95.0,
                    "brake": 0,
                    "drs": 0,
                    "drs_active": False,
                }
            )
    empty = pd.DataFrame()
    store.save_race(race_id, meta, drivers, laps, empty, empty, empty, empty, empty, telemetry=pd.DataFrame(tel_rows))

    battle = store.get_battle_comparison(race_id, "LEC", "VER")
    assert battle["driver_a"]["lap_number"] == 2
    assert battle["driver_b"]["lap_number"] == 2
    assert len(battle["samples"]) == 200
    assert all(d["has_telemetry"] is True for d in store.get_drivers(race_id))


def test_calendar_survives_slow_openf1(tmp_path: Path, monkeypatch) -> None:
    calls = 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.6)
        return httpx.Response(
            200, json=[{"country_name": "Australia", "session_key": 11234}]
        )

    monkeypatch.setattr("f1_api.main.OPENF1_CALENDAR_WAIT_SEC", 0.1)
    monkeypatch.setattr(
        "f1_api.main.GitHubDatasetStore.get_calendar",
        lambda self, year: [{"gp_name": "Australian Grand Prix", "country": "Australia"}],
    )
    app = create_app(
        data_dir=tmp_path,
        catalog_dir=tmp_path,
        openf1_client=OpenF1Client(transport=httpx.MockTransport(slow)),
    )
    with TestClient(app) as client:
        first = client.get("/api/v1/catalog/2026/calendar").json()["races"][0]
        assert first["openf1_session_key"] is None
        time.sleep(1.0)
        second = client.get("/api/v1/catalog/2026/calendar").json()["races"][0]
        assert second["openf1_session_key"] == 11234
    assert calls == 1
