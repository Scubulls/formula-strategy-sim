"""Unit and API tests for the real Open-Meteo 5x5 historical weather radar service."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from f1_api.main import create_app
from f1_data_pipeline import RaceStore
from f1_data_pipeline.weather_radar import (
    GRID_SIZE,
    get_race_weather_radar,
    resolve_circuit_info,
    resolve_race_date,
    wmo_description_tr,
)


def _mock_open_meteo_payload(cloud_base: float = 80.0, rain_base: float = 0.4) -> list[dict]:
    cells: list[dict] = []
    for idx in range(GRID_SIZE * GRID_SIZE):
        r, c = divmod(idx, GRID_SIZE)
        cells.append(
            {
                "hourly": {
                    "time": [f"2022-07-31T{h:02d}:00" for h in range(24)],
                    "temperature_2m": [20.0 - h * 0.1 for h in range(24)],
                    "relative_humidity_2m": [82.0 for _ in range(24)],
                    "dew_point_2m": [16.5 for _ in range(24)],
                    "precipitation": [round(rain_base + r * 0.1 + c * 0.05, 2) for _ in range(24)],
                    "rain": [round(rain_base + r * 0.1 + c * 0.05, 2) for _ in range(24)],
                    "weather_code": [51 if h >= 13 else 3 for h in range(24)],
                    "surface_pressure": [986.2 for _ in range(24)],
                    "cloud_cover": [min(100.0, cloud_base + r * 2.0 + c) for _ in range(24)],
                    "wind_speed_10m": [24.0 for _ in range(24)],
                    "wind_direction_10m": [315.0 for _ in range(24)],
                    "wind_gusts_10m": [42.0 for _ in range(24)],
                }
            }
        )
    return cells


def test_resolve_circuit_info_known_circuits() -> None:
    hun = resolve_circuit_info(gp="Hungary", circuit_name="Budapest")
    assert hun.key == "hungaroring"
    assert 47.5 < hun.lat < 47.7

    sil = resolve_circuit_info(gp="United Kingdom", circuit_name="Silverstone")
    assert sil.key == "silverstone"
    assert 52.0 < sil.lat < 52.2

    bra = resolve_circuit_info(gp="Brazil", circuit_name="Interlagos")
    assert bra.key == "interlagos"
    assert -23.8 < bra.lat < -23.6

    aus = resolve_circuit_info(gp="Australia", circuit_name="Melbourne")
    assert aus.key == "albert_park"

    chn = resolve_circuit_info(gp="China", circuit_name="Shanghai")
    assert chn.key == "shanghai"

    uae = resolve_circuit_info(gp="United Arab Emirates", circuit_name="Yas Marina")
    assert uae.key == "yas_marina"


def test_resolve_race_date_from_catalog() -> None:
    store = RaceStore(Path("data/processed"))
    cat_dir = Path("data/catalog")
    expected = {
        "2022_hungary_R": "2022-07-31",
        "2024_brazil_R": "2024-11-03",
        "2024_united_kingdom_R": "2024-07-07",
        "2026_australia_R": "2026-03-08",
        "2026_china_R": "2026-03-15",
        "2026_united_arab_emirates_R": "2026-12-06",
    }
    for rid, date_iso in expected.items():
        if not store.race_dir(rid).is_dir():
            continue
        meta = store.get_meta(rid)
        assert resolve_race_date(meta, catalog_dir=cat_dir) == date_iso


def test_wmo_description_tr() -> None:
    assert wmo_description_tr(0) == ("Açık", "clear")
    assert wmo_description_tr(51) == ("Hafif Çiseleme", "drizzle")
    assert wmo_description_tr(63) == ("Orta Yağmur", "rain")
    assert wmo_description_tr(95) == ("Gök Gürültülü Fırtına", "storm")
    assert wmo_description_tr(None)[1] == "cloudy"


def test_get_race_weather_radar_parsing_and_caching(tmp_path: Path) -> None:
    race_dir = tmp_path / "2022_hungary_R"
    race_dir.mkdir(parents=True)
    meta = {
        "race_id": "2022_hungary_R",
        "year": 2022,
        "gp": "Hungary",
        "session_type": "R",
        "event_name": "Hungarian Grand Prix",
        "circuit_name": "Budapest",
        "total_laps": 70,
        "driver_count": 20,
        "telemetry_hz": 2.0,
        "rotation_deg": 40.0,
        "bounds": None,
        "session_duration_sec": 6000.0,
        "has_telemetry": True,
        "has_calibration": True,
        "ingested_at_utc": "2026-01-01T00:00:00+00:00",
    }
    (race_dir / "session_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    store = RaceStore(tmp_path)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = _mock_open_meteo_payload(cloud_base=75.0, rain_base=0.2)

    with patch("f1_data_pipeline.weather_radar.httpx.get", return_value=mock_resp) as mock_get:
        res = get_race_weather_radar(store, "2022_hungary_R", catalog_dir=Path("data/catalog"))
        assert mock_get.call_count == 1
        assert res["is_live_archive"] is True
        assert res["race_date"] == "2022-07-31"
        assert res["grid_size"] == 5
        assert len(res["frames"]) == 6
        assert len(res["frames"][0]["grid_cloud_pct"]) == 5
        assert len(res["frames"][0]["grid_cloud_pct"][0]) == 5
        assert len(res["frames"][0]["grid_rain_mm"]) == 5
        assert (race_dir / "weather_radar.json").is_file()

        # Second call hits disk cache without calling HTTP
        res_cached = get_race_weather_radar(store, "2022_hungary_R", catalog_dir=Path("data/catalog"))
        assert mock_get.call_count == 1
        assert res_cached["race_date"] == "2022-07-31"


def test_get_race_weather_radar_offline_fallback(tmp_path: Path) -> None:
    race_dir = tmp_path / "2022_hungary_R"
    race_dir.mkdir(parents=True)
    meta = {
        "race_id": "2022_hungary_R",
        "year": 2022,
        "gp": "Hungary",
        "session_type": "R",
        "event_name": "Hungarian Grand Prix",
        "circuit_name": "Budapest",
        "total_laps": 70,
        "driver_count": 20,
        "telemetry_hz": 2.0,
        "rotation_deg": 40.0,
        "bounds": None,
        "session_duration_sec": 6000.0,
        "has_telemetry": True,
        "has_calibration": True,
        "ingested_at_utc": "2026-01-01T00:00:00+00:00",
    }
    (race_dir / "session_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    store = RaceStore(tmp_path)

    with patch("f1_data_pipeline.weather_radar.httpx.get", side_effect=RuntimeError("offline")):
        res = get_race_weather_radar(store, "2022_hungary_R", catalog_dir=Path("data/catalog"))
        assert res["is_live_archive"] is False
        assert not (race_dir / "weather_radar.json").is_file()
        assert len(res["frames"]) >= 1


def test_api_weather_radar_endpoint(tmp_path: Path) -> None:
    race_dir = tmp_path / "2022_hungary_R"
    race_dir.mkdir(parents=True)
    meta = {
        "race_id": "2022_hungary_R",
        "year": 2022,
        "gp": "Hungary",
        "session_type": "R",
        "event_name": "Hungarian Grand Prix",
        "circuit_name": "Budapest",
        "total_laps": 70,
        "driver_count": 20,
        "telemetry_hz": 2.0,
        "rotation_deg": 40.0,
        "bounds": None,
        "session_duration_sec": 6000.0,
        "has_telemetry": True,
        "has_calibration": True,
        "ingested_at_utc": "2026-01-01T00:00:00+00:00",
    }
    (race_dir / "session_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = _mock_open_meteo_payload(cloud_base=90.0, rain_base=0.5)

    app = create_app(data_dir=tmp_path, catalog_dir=Path("data/catalog"))
    client = TestClient(app)

    with patch("f1_data_pipeline.weather_radar.httpx.get", return_value=mock_resp):
        r = client.get("/api/v1/races/2022_hungary_R/weather-radar")
        assert r.status_code == 200
        body = r.json()
        assert body["race_id"] == "2022_hungary_R"
        assert body["race_date"] == "2022-07-31"
        assert body["is_live_archive"] is True
        assert body["frames"][1]["condition_tr"] == "Hafif Çiseleme"
