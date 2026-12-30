"""Offline tests for the OpenF1 race ingester."""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from f1_api.main import create_app
from f1_data_pipeline import (
    IngestProgress,
    OpenF1RestrictedError,
    PipelineSettings,
    openf1_ingester,
)

T0 = datetime(2026, 3, 8, 4, 0, tzinfo=UTC)
LAP_SEC = 80.0
LAPS = 8


class FlakyOpenF1:
    """Two drivers on a circular track; the first car data request for driver 16 fails."""

    def __init__(self) -> None:
        self.failures_left = 1

    async def get_sessions(self, **_: Any) -> list[dict[str, Any]]:
        return [{"year": 2026, "country_name": "Testland", "session_type": "Race"}]

    async def get_drivers(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {"driver_number": 4, "name_acronym": "NOR", "team_name": "McLaren"},
            {"driver_number": 16, "name_acronym": "LEC", "team_name": "Ferrari"},
        ]

    async def get_laps(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {
                "driver_number": num,
                "lap_number": lap,
                "lap_duration": LAP_SEC,
                "date_start": (T0 + timedelta(seconds=LAP_SEC * (lap - 1))).isoformat(),
            }
            for num in (4, 16)
            for lap in range(1, LAPS + 1)
        ]

    async def get_stints(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {"driver_number": n, "stint_number": 1, "lap_start": 1, "lap_end": LAPS, "compound": "MEDIUM"}
            for n in (4, 16)
        ]

    async def _empty(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return []

    get_pit = get_weather = get_race_control = _empty

    async def get_position(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        """LEC starts first; NOR takes the lead during lap 3."""
        before, lap3 = T0 - timedelta(hours=1), T0 + timedelta(seconds=LAP_SEC * 2 + 40)
        return [
            {"driver_number": 16, "position": 1, "date": before.isoformat()},
            {"driver_number": 4, "position": 2, "date": before.isoformat()},
            {"driver_number": 4, "position": 1, "date": lap3.isoformat()},
            {"driver_number": 16, "position": 2, "date": lap3.isoformat()},
        ]

    async def get_location(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {
                "date": (T0 + timedelta(seconds=s)).isoformat(),
                "x": 1000 * math.cos(2 * math.pi * s / LAP_SEC),
                "y": 1000 * math.sin(2 * math.pi * s / LAP_SEC),
                "z": 0,
            }
            for s in range(161)
        ]

    async def get_car_data(self, *_: Any, driver_number: int, **__: Any) -> list[dict[str, Any]]:
        if driver_number == 16 and self.failures_left:
            self.failures_left -= 1
            raise RuntimeError("HTTP 429")
        return [
            {"date": (T0 + timedelta(seconds=s)).isoformat(), "speed": 200, "rpm": 9000,
             "throttle": 80, "brake": 0, "n_gear": 5, "drs": 0}
            for s in range(161)
        ]


def test_failed_driver_telemetry_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(openf1_ingester, "TELEMETRY_RETRY_WAIT_SEC", 0.0)
    out_dir = asyncio.run(
        openf1_ingester.ingest_openf1_session(
            1, settings=PipelineSettings(data_dir=tmp_path), client=FlakyOpenF1()
        )
    )
    telemetry = pd.read_parquet(out_dir / "telemetry.parquet")
    assert set(telemetry["driver"]) == {"NOR", "LEC"}
    assert "LEC (pass 1/3)" in caplog.text


def test_progress_only_moves_forward_and_ends_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(openf1_ingester, "TELEMETRY_RETRY_WAIT_SEC", 0.0)
    steps: list[IngestProgress] = []
    asyncio.run(
        openf1_ingester.ingest_openf1_session(
            1,
            settings=PipelineSettings(data_dir=tmp_path),
            client=FlakyOpenF1(),
            on_progress=steps.append,
        )
    )
    done = [s.done for s in steps]
    assert done == sorted(done)
    assert [s.stage for s in steps if s.stage != "tables"] == ["telemetry"] * 3 + ["saving"]
    # The failed car counts once, when its second attempt succeeds
    assert (steps[-1].done, steps[-1].total) == (14, 14)
    assert (steps[-1].cars_done, steps[-1].cars_total) == (2, 2)


def test_import_stops_when_openf1_closes_during_it(tmp_path: Path) -> None:
    class ClosesDuringTelemetry(FlakyOpenF1):
        async def get_car_data(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
            request = httpx.Request("GET", "https://api.openf1.org/v1/car_data")
            raise OpenF1RestrictedError(
                "closed", request=request, response=httpx.Response(401, request=request)
            )

    with pytest.raises(OpenF1RestrictedError):
        asyncio.run(
            openf1_ingester.ingest_openf1_session(
                1, settings=PipelineSettings(data_dir=tmp_path), client=ClosesDuringTelemetry()
            )
        )
    assert not list(tmp_path.iterdir())  # no race without cars is left behind


def test_grid_and_lap_positions_follow_the_race(tmp_path: Path) -> None:
    client = FlakyOpenF1()
    client.failures_left = 0
    out_dir = asyncio.run(
        openf1_ingester.ingest_openf1_session(
            1, settings=PipelineSettings(data_dir=tmp_path), client=client
        )
    )
    drivers = pd.read_parquet(out_dir / "drivers.parquet").set_index("driver")
    assert drivers["grid_position"].to_dict() == {"NOR": 2, "LEC": 1}
    assert drivers["finish_position"].to_dict() == {"NOR": 1, "LEC": 2}
    laps = pd.read_parquet(out_dir / "laps.parquet")
    lec = laps[laps["Driver"] == "LEC"].sort_values("LapNumber")["Position"].tolist()
    assert lec == [1, 1, 2, 2, 2, 2, 2, 2]


class TwoRaceCountry(FlakyOpenF1):
    """A country with two Grands Prix, one of them with a sprint."""

    SESSIONS = {
        1: ("Race", "Miami", "2026-05-03T20:00:00+00:00"),
        2: ("Sprint", "Miami", "2026-05-02T16:00:00+00:00"),
        3: ("Race", "Austin", "2026-10-25T20:00:00+00:00"),
    }

    def __init__(self) -> None:
        self.failures_left = 0

    async def get_sessions(self, session_key: int | None = None, **_: Any) -> list[dict[str, Any]]:
        return [
            {"session_key": key, "year": 2026, "country_name": "United States",
             "session_type": "Race", "session_name": name, "circuit_short_name": circuit,
             "date_start": start}
            for key, (name, circuit, start) in self.SESSIONS.items()
            if session_key in (None, key)
        ]


def test_races_in_the_same_country_get_their_own_id(tmp_path: Path) -> None:
    data_dir = tmp_path / "processed"
    settings = PipelineSettings(data_dir=data_dir)
    for key in (1, 2):
        asyncio.run(
            openf1_ingester.ingest_openf1_session(key, settings=settings, client=TwoRaceCountry())
        )
    assert sorted(p.name for p in data_dir.iterdir()) == [
        "2026_united_states_miami_R",
        "2026_united_states_miami_sprint_R",
    ]

    catalog_dir = tmp_path / "catalog"
    (catalog_dir / "2026").mkdir(parents=True)
    calendar = [
        {"race_date": "03/05/2026", "gp_name": "Miami GP", "country": "United States", "city": "Miami"},
        {"race_date": "25/10/2026", "gp_name": "US GP", "country": "United States", "city": "Austin"},
    ]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("f1_api.main.GitHubDatasetStore.get_calendar", lambda self, year: calendar)
        app = create_app(data_dir=data_dir, catalog_dir=catalog_dir, openf1_client=TwoRaceCountry())
        races = TestClient(app).get("/api/v1/catalog/2026/calendar").json()["races"]
    assert [(r["race_id"], r["ingested"], r["openf1_session_key"]) for r in races] == [
        ("2026_united_states_miami_R", True, 1),
        ("2026_united_states_austin_R", False, 3),
    ]


def _race_control(*messages: tuple[float, str]) -> list[dict[str, Any]]:
    return [
        {"date": (T0 + timedelta(seconds=sec)).isoformat(), "message": msg} for sec, msg in messages
    ]


class RetiredDuringVsc(FlakyOpenF1):
    """LEC pits onto hards; the feed's stint data ends one lap before the car's last lap."""

    def __init__(self, vsc_name: str) -> None:
        self.failures_left = 0
        self.vsc_name = vsc_name

    async def get_stints(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {"driver_number": 4, "stint_number": 1, "lap_start": 1, "lap_end": LAPS, "compound": "MEDIUM"},
            {"driver_number": 16, "stint_number": 1, "lap_start": 1, "lap_end": 4, "compound": "SOFT"},
            {"driver_number": 16, "stint_number": 2, "lap_start": 5, "lap_end": 7, "compound": "HARD"},
        ]

    async def get_race_control(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        # Starts and ends in the middle of lap 3
        return _race_control(
            (LAP_SEC * 2 + 20, f"{self.vsc_name} DEPLOYED"),
            (LAP_SEC * 2 + 60, f"{self.vsc_name} ENDING"),
        )


@pytest.mark.parametrize("vsc_name", ["VSC", "VIRTUAL SAFETY CAR"])
def test_vsc_laps_and_last_lap_tyres(tmp_path: Path, vsc_name: str) -> None:
    out_dir = asyncio.run(
        openf1_ingester.ingest_openf1_session(
            1,
            settings=PipelineSettings(data_dir=tmp_path),
            client=RetiredDuringVsc(vsc_name),
        )
    )
    laps = pd.read_parquet(out_dir / "laps.parquet")
    lec = laps[laps["Driver"] == "LEC"].set_index("LapNumber")
    assert lec["TrackStatus"].tolist() == ["1", "1", "6", "1", "1", "1", "1", "1"]
    assert (lec.loc[8, "Compound"], lec.loc[8, "Stint"], lec.loc[8, "TyreLife"]) == ("HARD", 2, 4.0)


def test_neutralisation_windows_ignore_other_messages_and_close_at_the_end() -> None:
    sc, vsc = openf1_ingester._neutralisation_windows(
        _race_control(
            (100, "SAFETY CAR DEPLOYED"),
            (300, "SAFETY CAR IN THIS LAP"),
            (400, "FIA STEWARDS: CAR 4 (NOR) VSC INFRINGEMENT NOTED"),
            (500, "SAFETY CAR DEPLOYED"),
            (600, "CHEQUERED FLAG"),
        )
    )
    at = [tuple((x - T0).total_seconds() for x in w) for w in sc]
    assert at == [(100, 300), (500, 600)]
    assert vsc == []


class BadPitFeed(FlakyOpenF1):
    """LEC changes tyres after lap 4 and stops for good on lap 7; stints and pits are off."""

    def __init__(self) -> None:
        self.failures_left = 0

    async def get_laps(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        laps = [r for r in await super().get_laps() if r["driver_number"] == 4 or r["lap_number"] < 7]
        return [
            r | {"is_pit_out_lap": r["driver_number"] == 16 and r["lap_number"] == 5} for r in laps
        ]

    async def get_stints(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [
            {"driver_number": 4, "stint_number": 1, "lap_start": 1, "lap_end": 8, "compound": "MEDIUM"},
            {"driver_number": 16, "stint_number": 1, "lap_start": 1, "lap_end": 3, "compound": "SOFT"},
            {"driver_number": 16, "stint_number": 2, "lap_start": 4, "lap_end": 6, "compound": "HARD"},
        ]

    async def get_pit(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
        return [{"driver_number": 4, "lap_number": 6}]


def test_pit_laps_and_retirement_are_saved_right(tmp_path: Path) -> None:
    out_dir = asyncio.run(
        openf1_ingester.ingest_openf1_session(
            1, settings=PipelineSettings(data_dir=tmp_path), client=BadPitFeed()
        )
    )
    laps = pd.read_parquet(out_dir / "laps.parquet")
    pitted = laps.loc[laps["IsPitIn"], ["Driver", "LapNumber"]].to_numpy().tolist()
    assert pitted == [["LEC", 4]]
    lec = laps[laps["Driver"] == "LEC"].sort_values("LapNumber")
    assert lec["Compound"].tolist() == ["SOFT"] * 4 + ["HARD"] * 2
    stints = pd.read_parquet(out_dir / "stints.parquet")
    lec_stints = stints.loc[stints["Driver"] == "LEC", ["StartLap", "EndLap"]]
    assert lec_stints.to_numpy().tolist() == [[1, 4], [5, 6]]
    drivers = pd.read_parquet(out_dir / "drivers.parquet").set_index("driver")
    assert drivers["status"].to_dict() == {"NOR": "Finished", "LEC": "Retired"}
