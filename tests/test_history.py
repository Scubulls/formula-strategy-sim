"""Offline tests for learning from earlier races and forecasting without hindsight."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from f1_data_pipeline.calibration import calibrate_race
from f1_data_pipeline.github_datasets import GitHubDatasetStore, qualifying_pace
from f1_data_pipeline.history import (
    RaceSummary,
    TyreSummary,
    calibrate_as_of,
    prior_from_history,
    summarize_race,
)
from f1_sim_engine import build_race_baseline, simulate_race_continuation
from f1_sim_engine.continuation import first_lap_with_data

TEAMS = {"AAA": "Red", "BBB": "Red", "CCC": "Blue", "DDD": "Blue"}
PACE = {"AAA": -0.6, "BBB": -0.2, "CCC": 0.2, "DDD": 0.6}


def _laps(total: int = 50, stop: int = 25) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    rows = []
    for i, (drv, team) in enumerate(TEAMS.items()):
        clock = 0.3 * i
        for lap in range(1, total + 1):
            age = lap if lap <= stop else lap - stop
            time = 80 + (total - lap) * 0.055 + 0.06 * (age - 1) + PACE[drv]
            time += float(rng.normal(0, 0.1)) + 10.0 * (lap in (stop, stop + 1))
            rows.append(
                {
                    "Driver": drv,
                    "Team": team,
                    "LapNumber": lap,
                    "Stint": 1 + (lap > stop),
                    "Compound": "MEDIUM" if lap <= stop else "HARD",
                    "TyreLife": float(age),
                    "LapTimeSeconds": time,
                    "LapStartSeconds": clock,
                    "Position": float(i + 1),
                    "TrackStatus": "1",
                    "IsPitIn": lap == stop,
                    "IsPitOut": lap == stop + 1,
                    "IsAccurate": lap not in (stop, stop + 1),
                }
            )
            clock += time
    return pd.DataFrame(rows)


def _past(date: str, pace: float, **changes: object) -> RaceSummary:
    values: dict = {
        "race_id": date,
        "date": date,
        "year": int(date[:4]),
        "circuit": "Elsewhere",
        "pace_pct": {"AAA": pace, "CCC": -pace},
        "pace_laps": {"AAA": 50, "CCC": 50},
        "teams": TEAMS,
        "tyres": {
            "MEDIUM": TyreSummary(offset_sec=0.0, wear_sec=0.05, life_laps=24, laps=400),
            "HARD": TyreSummary(offset_sec=0.2, wear_sec=0.03, life_laps=32, laps=400),
        },
        "green_pit_loss_sec": 21.0,
        "green_stops": 20,
    }
    return RaceSummary(**(values | changes))


def _prior(history: list[RaceSummary], circuit: str = "Here"):
    return prior_from_history(history, "2025-06-01", circuit, 80.0, TEAMS)


def test_only_earlier_races_count() -> None:
    before = _past("2025-05-01", -0.5)
    same_day, later = _past("2025-06-01", 5.0), _past("2025-07-01", 5.0)
    assert _prior([before, same_day, later]) == _prior([before])
    assert _prior([same_day, later]).pace == {}


def test_recent_form_counts_more_and_a_new_driver_gets_the_car() -> None:
    old = [_past(f"2025-03-0{d}", 0.5) for d in range(1, 9)]
    new = [_past(f"2025-05-0{d}", -0.5) for d in range(1, 9)]
    prior = _prior([*old, *new])
    assert prior.pace["AAA"][0] < -0.2
    # BBB never raced but shares the car with AAA; it counts for less
    assert prior.pace["BBB"][0] < -0.2
    assert prior.pace["BBB"][1] < prior.pace["AAA"][1]


def test_pit_loss_is_learned_at_the_same_circuit() -> None:
    history = [
        *[_past(f"2025-04-0{d}", -0.5) for d in range(1, 6)],
        _past("2024-06-01", -0.5, circuit="Here", green_pit_loss_sec=28.0),
    ]
    assert _prior(history).green_pit_loss_sec > 27.0
    assert _prior(history, "Unknown").green_pit_loss_sec < 23.0


def test_calibration_ignores_laps_that_were_not_run_yet() -> None:
    laps = _laps()
    finished = calibrate_race(laps, "r", 2025, "Italy", "R")
    prior = _prior([_past("2025-05-01", -0.5)])
    changed = laps.copy()
    later = changed["LapNumber"] > 15
    changed.loc[later, "LapTimeSeconds"] += 5.0 * (changed.loc[later, "Driver"] == "AAA")
    cal = calibrate_as_of(laps, 15, finished, prior)
    assert cal == calibrate_as_of(changed, 15, finished, prior)
    assert cal.total_laps == 50
    assert {c.compound for c in cal.compounds} == {"SOFT", "MEDIUM", "HARD"}
    # Nobody has finished a stint: tyre life comes from earlier races, not from 15 running laps
    medium = next(c for c in cal.compounds if c.compound == "MEDIUM")
    assert medium.cliff_start_lap >= 15


@pytest.mark.parametrize("lap", [1, 2])
def test_forecast_works_from_the_first_lap(lap: int) -> None:
    laps = _laps()
    finished = calibrate_race(laps, "r", 2025, "Italy", "R")
    cal = calibrate_as_of(laps, lap, finished, _prior([_past("2025-05-01", -0.5)]))
    pace = {r.driver: r.pace_offset_sec for r in cal.driver_residuals}
    assert pace["AAA"] < pace["CCC"]
    baseline = build_race_baseline(calibration=cal, laps_df=laps)
    result = simulate_race_continuation(
        baseline=baseline, laps_df=laps, from_lap=lap, monte_carlo_runs=50
    )
    assert len(result.standings) == 4


def test_simulation_starts_after_a_hole_in_the_lap_data() -> None:
    laps = _laps()
    broken = laps[(laps["LapNumber"] == 1) | (laps["LapNumber"] >= 20)]
    # On lap 20 only part of the field is back
    broken = broken[~((broken["LapNumber"] == 20) & broken["Driver"].isin(["AAA", "BBB"]))]
    assert first_lap_with_data(broken, 5) == 21
    assert first_lap_with_data(laps, 5) == 5
    # The last known lap of an unfinished race is a valid start
    assert first_lap_with_data(laps[laps["LapNumber"] <= 30], 30) == 30
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "r", 2025, "Italy", "R"), laps_df=laps
    )
    result = simulate_race_continuation(
        baseline=baseline, laps_df=broken, from_lap=5, monte_carlo_runs=50
    )
    assert result.from_lap == 21
    assert all(s.pit_stops for s in result.standings if s.retired_lap is None)


def test_summary_keeps_what_later_races_need() -> None:
    summary = summarize_race(calibrate_race(_laps(), "r", 2025, "Italy", "R"), "2025-05-01", "Here")
    assert summary.pace_pct["AAA"] < summary.pace_pct["DDD"]
    assert summary.tyres["MEDIUM"].offset_sec == 0.0
    assert summary.teams == TEAMS


def _row(number: int, q1: str, q2: str = "", q3: str = "") -> dict:
    return {"number": str(number), "q1": q1, "q2": q2, "q3": q3}


def test_qualifying_pace_allows_for_a_faster_track_in_later_sessions() -> None:
    rows = [
        # The track gains a second per session; 1 and 2 keep their gap in every session
        _row(1, "1:20.000", "1:19.000", "1:18.000"),
        _row(2, "1:20.400", "1:19.400", "1:18.400"),
        _row(3, "1:20.800", "1:19.800"),
        _row(4, "1:21.200"),
        _row(5, "1:21.600"),
        _row(6, "1:30.000"),
        _row(7, "DNS"),
    ]
    pace = qualifying_pace(rows)
    assert pace[1] < pace[2] < pace[3] < pace[4] < pace[5]
    assert pace[2] - pace[1] == pytest.approx(0.5, abs=0.05)
    assert 6 not in pace  # spoiled lap
    assert 7 not in pace
    assert qualifying_pace(rows[:3]) == {}


def test_qualifying_is_found_by_date_despite_calendar_flaws(tmp_path) -> None:
    season = tmp_path / "2025"
    season.mkdir()
    pd.DataFrame(
        {
            "Round": [1, 2, 3, 4],
            # A cancelled race, a mistyped year, and a race dated a day early (local time)
            "Race Date": ["04/05/2025", None, "29/06/2029", "22/11/2025"],
            "GP Name": ["Miami GP", "Imola GP", "Austrian GP", "Las Vegas GP"],
            "Country": ["United States", "Italy", "Austria", "United States"],
        }
    ).to_parquet(season / "calendar.parquet")
    pd.DataFrame(
        [
            {"Track": track, "Position": n, "No": n, "Driver": "X", "Team": "Y"}
            | {"Q1": f"1:{20 + fast + n / 10:.3f}", "Q2": None, "Q3": None, "Laps": 9}
            for fast, track in enumerate(("Miami", "Austria", "Las Vegas"))
            for n in (range(1, 7) if track != "Austria" else range(6, 0, -1))
        ]
    ).to_parquet(season / "qualifying_results.parquet")
    store = GitHubDatasetStore(tmp_path)
    for date, gp in (("2025-05-04", "Miami"), ("2025-06-29", "Austria"), ("2025-11-23", "Las Vegas")):
        by_date = store.get_qualifying_pace(2025, date, "United States")
        assert by_date and by_date == store.get_qualifying_pace(2025, None, gp)
    assert store.get_qualifying_pace(2025, "2025-05-18", "Italy") == {}
    assert store.get_qualifying_pace(2024, "2024-05-05", "Miami") == {}


def test_qualifying_corrects_the_history_and_works_without_it() -> None:
    history = [_past("2025-05-01", -0.5)]
    lap = {"AAA": 0.8, "BBB": 0.2, "CCC": -0.8, "DDD": -0.2}
    with_lap = prior_from_history(history, "2025-06-01", "Here", 80.0, TEAMS, lap)
    assert with_lap.pace["AAA"][0] > _prior(history).pace["AAA"][0]
    assert with_lap.pace["AAA"][1] > _prior(history).pace["AAA"][1]
    alone = prior_from_history([], "2025-06-01", "Here", 80.0, TEAMS, lap)
    assert alone.pace["CCC"][0] < alone.pace["DDD"][0] < alone.pace["AAA"][0]
