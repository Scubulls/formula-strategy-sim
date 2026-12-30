"""Offline tests for GitHub multi-season dataset hub and rate-limit-safe OpenF1 client."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import httpx
import pandas as pd
from fastapi.testclient import TestClient

from f1_api.main import _match_openf1_session, create_app
from f1_data_pipeline import GitHubDatasetStore, OpenF1Client
from f1_data_pipeline.github_datasets import SEASON_FILES


def _seed_fake_catalog(catalog_dir: Path, year: int = 2026) -> None:
    sdir = catalog_dir / str(year)
    sdir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "Round": 1,
                "Race Date": "08/03/2026",
                "GP Name": "Australian Grand Prix",
                "Country": "Australia",
                "City": "Melbourne",
                "Circuit Name": "Albert Park Circuit",
                "Number of Laps": 58,
                "Circuit Length(km)": 5.278,
                "Race Distance(km)": 306.124,
                "Lap Record": "1:19.813",
                "Record Owner": "Charles Leclerc",
                "Record Year": 2024,
            }
        ]
    ).to_parquet(sdir / "calendar.parquet", index=False)
    pd.DataFrame(
        [
            {
                "Track": "Australia",
                "Position": "1",
                "No": 63,
                "Driver": "George Russell",
                "Team": "Mercedes",
                "Starting Grid": 1,
                "Points": 25,
                "Fastest Lap Time": "1:22.670",
            },
            {
                "Track": "Australia",
                "Position": "2",
                "No": 16,
                "Driver": "Charles Leclerc",
                "Team": "Ferrari",
                "Starting Grid": 2,
                "Points": 18,
                "Fastest Lap Time": "1:22.800",
            },
        ]
    ).to_parquet(sdir / "race_results.parquet", index=False)
    pd.DataFrame(
        [
            {"Driver": "George Russell", "Abbreviation": "RUS", "Race Number": 63, "Country": "UK"},
            {"Driver": "Charles Leclerc", "Abbreviation": "LEC", "Race Number": 16, "Country": "Monaco"},
        ]
    ).to_parquet(sdir / "drivers.parquet", index=False)
    pd.DataFrame(
        [
            {
                "Team": "Mercedes",
                "Full Team Name": "Mercedes-AMG Petronas F1 Team",
                "Base": "Brackley, UK",
                "Team Chief": "Toto Wolff",
                "Chassis": "W17",
                "Power Unit": "Mercedes",
            },
            {
                "Team": "Ferrari",
                "Full Team Name": "Scuderia Ferrari HP",
                "Base": "Maranello, Italy",
                "Team Chief": "Frédéric Vasseur",
                "Chassis": "SF-26",
                "Power Unit": "Ferrari",
            },
        ]
    ).to_parquet(sdir / "teams.parquet", index=False)


def test_github_filename_casing_mapping() -> None:
    assert "season_calendar.csv" in SEASON_FILES[2024]["calendar"]
    assert "Season_Calendar.csv" in SEASON_FILES[2026]["calendar"]


def test_github_dataset_store_standings_and_calendar(tmp_path: Path) -> None:
    _seed_fake_catalog(tmp_path, 2026)
    store = GitHubDatasetStore(tmp_path)
    assert store.list_available_seasons() == [2026]

    cal = store.get_calendar(2026)
    assert len(cal) == 1
    assert cal[0]["winner"] == "George Russell"
    assert cal[0]["circuit_name"] == "Albert Park Circuit"

    standings = store.get_standings(2026)
    assert standings["drivers"][0]["driver"] == "George Russell"
    assert standings["drivers"][0]["points"] == 25.0
    assert standings["drivers"][0]["poles"] == 1
    assert standings["constructors"][0]["chassis"] == "W17"


def test_openf1_client_retries_429_and_caches() -> None:
    calls: dict[str, int] = {"drivers": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/drivers"):
            calls["drivers"] += 1
            if calls["drivers"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            return httpx.Response(
                200,
                json=[{"driver_number": 1, "name_acronym": "NOR", "team_colour": "F47600"}],
            )
        return httpx.Response(200, json=[])

    client = OpenF1Client(
        min_interval_sec=0.0,
        max_retries=3,
        transport=httpx.MockTransport(handler),
    )

    async def _run() -> None:
        first = await client.get_drivers(9999)
        second = await client.get_drivers(9999)
        assert first[0]["name_acronym"] == "NOR"
        assert second == first
        # 1st call hit 429, 2nd succeeded, 3rd served from TTL cache -> exactly 2 HTTP hits
        assert calls["drivers"] == 2

    asyncio.run(_run())


def test_catalog_and_live_snapshot_api(tmp_path: Path) -> None:
    cat_dir = tmp_path / "catalog"
    data_dir = tmp_path / "processed"
    _seed_fake_catalog(cat_dir, 2026)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/sessions"):
            return httpx.Response(
                200,
                json=[
                    {
                        "session_key": 11436,
                        "year": 2026,
                        "country_name": "United Arab Emirates",
                        "location": "Yas Marina",
                        "circuit_short_name": "Yas Marina Circuit",
                        "session_name": "Race",
                        "session_type": "Race",
                        "date_start": "2026-12-06T13:00:00+00:00",
                        "date_end": "2026-12-06T15:00:00+00:00",
                    }
                ],
            )
        if path.endswith("/drivers"):
            return httpx.Response(
                200,
                json=[
                    {
                        "driver_number": 1,
                        "name_acronym": "NOR",
                        "full_name": "Lando NORRIS",
                        "team_name": "McLaren",
                        "team_colour": "F47600",
                        "headshot_url": "https://example.com/nor.png",
                    }
                ],
            )
        if path.endswith("/position"):
            return httpx.Response(200, json=[{"driver_number": 1, "position": 1}])
        if path.endswith("/laps"):
            return httpx.Response(
                200,
                json=[
                    {
                        "driver_number": 1,
                        "lap_number": 10,
                        "lap_duration": 86.5,
                        "duration_sector_1": 18.2,
                        "duration_sector_2": 36.1,
                        "duration_sector_3": 32.2,
                        "segments_sector_1": [2051, 2049],
                        "segments_sector_2": [2048],
                        "segments_sector_3": [2049],
                        "st_speed": 318,
                    }
                ],
            )
        if path.endswith("/stints"):
            return httpx.Response(
                200,
                json=[{"driver_number": 1, "stint_number": 1, "compound": "MEDIUM", "lap_start": 1}],
            )
        if path.endswith("/weather"):
            return httpx.Response(
                200,
                json=[{"air_temperature": 25.0, "track_temperature": 31.0, "wind_speed": 2.1}],
            )
        if path.endswith("/team_radio"):
            return httpx.Response(
                200,
                json=[{"driver_number": 1, "recording_url": "https://example.com/radio.mp3"}],
            )
        return httpx.Response(200, json=[])

    mock_of1 = OpenF1Client(
        min_interval_sec=0.0, transport=httpx.MockTransport(handler)
    )
    app = create_app(data_dir=data_dir, catalog_dir=cat_dir, openf1_client=mock_of1)
    client = TestClient(app)

    seasons = client.get("/api/v1/catalog/seasons")
    assert seasons.status_code == 200
    assert 2026 in seasons.json()["synced_seasons"]

    cal = client.get("/api/v1/catalog/2026/calendar")
    assert cal.status_code == 200
    assert cal.json()["races"][0]["circuit_name"] == "Albert Park Circuit"

    stand = client.get("/api/v1/catalog/2026/standings")
    assert stand.status_code == 200
    assert stand.json()["drivers"][0]["driver"] == "George Russell"

    snap = client.get("/api/v1/live/snapshot?session_key=latest")
    assert snap.status_code == 200
    body = snap.json()
    assert body["timing_tower"][0]["driver"] == "NOR"
    assert body["timing_tower"][0]["segments_sector_1"] == [2051, 2049]
    assert body["team_radio"][0]["recording_url"].endswith("radio.mp3")


def test_calendar_matches_openf1_sessions_by_date() -> None:
    by_date = {date(2026, 5, 3): 1, date(2026, 11, 22): 2, date(2026, 7, 5): 3}
    by_country = {"united states": {1, 2}, "united kingdom": {3}, "japan": {4}}

    def match(day: str, country: str) -> int | None:
        return _match_openf1_session(day, country, by_date, by_country)

    assert match("03/05/2026", "united states") == 1
    assert match("21/11/2026", "united states") == 2  # night race: next day in UTC
    assert match("05/07/2026", "great britain") == 3
    assert match("25/10/2026", "united states") is None  # never guess between two races
    assert match("", "japan") == 4
