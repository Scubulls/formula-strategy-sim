"""The API stays responsive, refuses bad input and notices re-downloaded races."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from f1_api import main as api
from f1_data_pipeline import DestructorsLedgerStore, GitHubDatasetStore, OpenF1Client

RACE = "/api/v1/races/r"
SIMULATIONS = [
    ("POST", f"{RACE}/simulate", {"race_id": "r", "focus_driver": "VER"}),
    ("POST", f"{RACE}/optimize?driver=VER", None),
    ("GET", f"{RACE}/backtest", None),
    ("POST", f"{RACE}/continue-simulation", {"race_id": "r", "focus_driver": "VER"}),
]


@pytest.fixture
def fake_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """An app whose engine only runs `action`, so that no race data is needed."""
    state = SimpleNamespace(action=lambda: None, app=api.create_app(tmp_path, tmp_path / "catalog"))
    monkeypatch.setattr(
        api.RaceStore, "get_calibration", lambda self, race_id: state.action()
    )
    monkeypatch.setattr(api.RaceStore, "load_laps_df", lambda self, race_id: pd.DataFrame())
    monkeypatch.setattr(api.RaceStore, "load_weather_df", lambda self, race_id: pd.DataFrame())
    monkeypatch.setattr(
        api.RaceStore, "get_replay_window", lambda self, race_id: {"telemetry_covered_lap": 1}
    )
    return state


@pytest.mark.parametrize(("method", "url", "body"), SIMULATIONS)
def test_simulations_do_not_block_other_requests(
    fake_engine: SimpleNamespace, method: str, url: str, body: dict[str, Any] | None
) -> None:
    release = threading.Event()
    entered = threading.Event()

    def slow() -> None:
        entered.set()
        release.wait(5.0)
        raise ValueError("done")

    fake_engine.action = slow

    async def run() -> tuple[int, int]:
        transport = httpx.ASGITransport(app=fake_engine.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            task = asyncio.create_task(client.request(method, url, json=body))
            await asyncio.to_thread(entered.wait, 5.0)
            health = await client.get("/health")
            still_running = not task.done() and not release.is_set()
            release.set()
            result = await task
            assert still_running
            return health.status_code, result.status_code

    started = time.monotonic()
    assert asyncio.run(run()) == (200, 400)
    assert time.monotonic() - started < 4.0


@pytest.mark.parametrize(("method", "url", "body"), SIMULATIONS)
@pytest.mark.parametrize(
    ("error", "code"),
    [(api.WetRaceError("r"), "wet_race"), (api.RetiredDriverError("VER", 5), "retired_driver")],
)
def test_known_engine_limits_get_their_own_error(
    fake_engine: SimpleNamespace,
    method: str,
    url: str,
    body: dict[str, Any] | None,
    error: ValueError,
    code: str,
) -> None:
    def refuse() -> None:
        raise error

    fake_engine.action = refuse
    response = TestClient(fake_engine.app).request(method, url, json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": code}


def test_backtest_is_recomputed_when_the_race_files_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "r"
    folder.mkdir()
    laps = folder / "laps.parquet"
    laps.write_bytes(b"1")
    runs: list[int] = []
    report = _blank(api.BacktestReport)

    def backtest(**_: Any) -> Any:
        runs.append(1)
        return report.model_copy(update={"race_id": f"run{len(runs)}"})

    for name in ("get_calibration", "load_laps_df", "load_stints_df", "load_drivers_df", "load_weather_df"):
        monkeypatch.setattr(api.RaceStore, name, lambda self, race_id: None)
    monkeypatch.setattr(api, "run_historical_backtest", backtest)
    client = TestClient(api.create_app(tmp_path, tmp_path / "catalog"))
    ids = [client.get(f"{RACE}/backtest").json()["race_id"] for _ in range(2)]
    laps.write_bytes(b"22")
    stat = laps.stat()
    os.utime(laps, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    ids.append(client.get(f"{RACE}/backtest").json()["race_id"])
    assert ids == ["run1", "run1", "run2"]


def _blank(model: type[BaseModel]) -> Any:
    """An instance with zero values in every required field."""
    blanks: dict[Any, Any] = {str: "", int: 0, float: 0.0, bool: False}
    values: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        kind = field.annotation
        if not field.is_required():
            continue
        if isinstance(kind, type) and issubclass(kind, BaseModel):
            values[name] = _blank(kind)
        else:
            values[name] = blanks.get(kind, [])
    return model.model_construct(**values)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
def test_non_finite_times_are_refused(tmp_path: Path, value: str) -> None:
    client = TestClient(api.create_app(tmp_path, tmp_path), raise_server_exceptions=False)
    for query in (f"slice?t_start={value}&t_end=5", f"slice?t_start=0&t_end={value}", f"frame?t={value}"):
        assert client.get(f"{RACE}/telemetry/{query}").status_code == 422, query


def test_bad_championship_and_ledger_input_is_refused(tmp_path: Path) -> None:
    client = TestClient(api.create_app(tmp_path / "p", tmp_path), raise_server_exceptions=False)
    url = "/api/v1/catalog/2024/championship-sim"
    assert client.post(url, json={"random_seed": -1}).status_code == 422
    assert client.post(url, json={"remaining_races": -1}).status_code == 422
    for body in ({"incidents": "x"}, {"incidents": ["x"]}, {"parts": [{"label_tr": "no key"}]}):
        assert client.put("/api/v1/destructors/2024", json=body).status_code == 422, body
    assert not (tmp_path / "destructors").exists()
    good = {
        "budget_cap_usd": 135_000_000,
        "parts": [{"key": "floor", "label_tr": "Taban", "unit_cost_usd": 100}],
        "incidents": [{"track": "Miami", "driver": "A", "team": "T", "parts": {"floor": 2}}],
    }
    saved = client.put("/api/v1/destructors/2024", json=good)
    assert saved.status_code == 200
    assert saved.json()["season_totals"]["total_cost_usd"] == 200
    assert saved.json()["parts"][0]["label_tr"] == "Taban"


def _season(tmp_path: Path, calendar: list[tuple[str, str]], raced: list[str]) -> Path:
    folder = tmp_path / "2031"
    folder.mkdir(parents=True)
    pd.DataFrame(
        [{"Round": i, "Race Date": f"0{i}/05/2031", "GP Name": gp, "Country": country}
         for i, (gp, country) in enumerate(calendar, 1)]
    ).to_parquet(folder / "calendar.parquet")
    rows = [
        {"Track": track, "Position": pos, "No": no, "Driver": name, "Team": team, "Laps": 50,
         "Time/Retired": "DNF" if pos == "NC" else "+1", "Points": points}
        for track in raced
        for pos, no, name, team, points in (("1", 1, "Ann", "Red", 25), ("NC", 2, "Bob", "Blue", 0))
    ]
    pd.DataFrame(rows).to_parquet(folder / "race_results.parquet")
    return tmp_path


CALENDAR = [("Miami GP", "United States"), ("Imola GP", "Italy"), ("Abu Dhabi GP", "United Arab Emirates")]


def test_ledger_average_uses_the_race_count_it_shows(tmp_path: Path) -> None:
    catalog = _season(tmp_path, CALENDAR, ["Miami", "Abu Dhabi"])
    ledger = DestructorsLedgerStore(catalog, tmp_path / "ledger").get_ledger(2031)
    totals = ledger["season_totals"]
    assert ledger["race_columns"] == ["Miami", "Abu Dhabi"]
    assert totals["race_count"] == 2
    assert totals["avg_per_race_usd"] == round(totals["total_cost_usd"] / 2)
    assert ledger["team_standings"][0]["avg_per_race_usd"] == totals["avg_per_race_usd"]


def test_finished_season_has_no_races_left_to_simulate(tmp_path: Path) -> None:
    # Imola was cancelled, so only two of the three races have results
    done = GitHubDatasetStore(_season(tmp_path / "done", CALENDAR, ["Miami", "Abu Dhabi"]))
    result = done.simulate_championship(2031, remaining_races=5)
    assert result["remaining_races"] == 0
    assert result["wdc"][0]["expected_final_points"] == result["wdc"][0]["current_points"]
    assert result["wdc"][0]["title_prob_pct"] == 100.0

    running = GitHubDatasetStore(_season(tmp_path / "running", CALENDAR, ["Miami"]))
    assert running.simulate_championship(2031, remaining_races=5)["remaining_races"] == 2
    none_left = running.simulate_championship(2031, remaining_races=0)
    assert none_left["remaining_races"] == 0
    assert none_left["wdc"][0]["expected_final_points"] == 25


def test_openf1_backoff_does_not_hold_up_other_requests() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        hits.append(path)
        if path == "laps" and hits.count("laps") == 1:
            return httpx.Response(429, headers={"Retry-After": "0.6"})
        return httpx.Response(200, json=[{"path": path}])

    async def run() -> list[str]:
        client = OpenF1Client(min_interval_sec=0.0, transport=httpx.MockTransport(handler))
        finished: list[str] = []

        async def fetch(name: str, delay: float) -> None:
            await asyncio.sleep(delay)
            rows = await getattr(client, f"get_{name}")(1)
            finished.append(rows[0]["path"])

        await asyncio.gather(fetch("laps", 0.0), fetch("stints", 0.1))
        return finished

    assert asyncio.run(run()) == ["stints", "laps"]
    assert hits == ["laps", "stints", "laps"]
