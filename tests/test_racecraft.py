"""Offline tests for passing, pit planning, rain and the tyre prior."""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import TYPICAL_TYRES, calibrate_race
from f1_data_pipeline.schemas import CompoundModel
from f1_sim_engine.continuation import _lap_rain_series
from f1_sim_engine.pit_plan import DRY, RULE_WAIVED, PitPlan
from f1_sim_engine.racecraft import bunch_field, pass_probability, resolve_traffic


def _tyre(compound: str, offset: float, wear: float, life: int = 20) -> CompoundModel:
    return CompoundModel(
        compound=compound,
        base_offset_sec=offset,
        linear_deg_sec_per_lap=wear,
        quadratic_cliff_sec=0.0,
        cliff_start_lap=life,
        sample_count=300,
        median_stint_length=25,
    )


TYRES = [_tyre("SOFT", -0.3, 0.12), _tyre("MEDIUM", 0.0, 0.07), _tyre("HARD", 0.3, 0.04)]
SOFT, MEDIUM, HARD = range(3)


def test_passing_needs_pace_a_small_gap_and_a_suitable_track() -> None:
    base = float(pass_probability(0.8, 0.5, 0.95))
    assert float(pass_probability(0.2, 0.5, 0.95)) < base < float(pass_probability(1.5, 0.5, 0.95))
    assert float(pass_probability(0.8, 1.1, 0.95)) < base
    assert float(pass_probability(0.8, 0.5, 2.5)) < 0.1 < base


def _one_lap(passes: bool, exempt_leader: bool = False) -> list[float]:
    """Second car starts 0.5 s behind and is 2 s faster."""
    lap = np.array([[90.0, 88.0]])
    start = np.array([[0.0, 0.5]])
    return resolve_traffic(
        start,
        start + lap,
        lap,
        np.array([[exempt_leader, False]]),
        0.95,
        lambda i, chance: np.array([passes and chance[0] > 0]),
    )[0].tolist()


def test_a_faster_car_follows_until_it_passes() -> None:
    lead, chaser = _one_lap(passes=False)
    assert chaser == lead + 0.5
    lead, chaser = _one_lap(passes=True)
    assert chaser < lead
    assert _one_lap(passes=False, exempt_leader=True)[1] == 88.5


def test_bunching_closes_gaps_but_leaves_pitting_cars_alone() -> None:
    out = bunch_field(np.array([[100.0, 140.0, 180.0]]), np.array([[False, False, True]]), 0.85)
    assert out[0, 0] == 100.0
    assert 100.0 < out[0, 1] < 115.0
    assert out[0, 2] == 180.0


def test_pit_plan_stops_once_and_prefers_the_safety_car() -> None:
    laps, loss = 57, 22.0
    plan = PitPlan(TYRES, list(DRY), laps, loss)
    used = 1 << MEDIUM
    stops = [lap for lap in range(1, laps) if plan.gain[lap, MEDIUM, lap, used] > loss]
    assert 12 <= stops[0] <= 30
    assert plan.choice[stops[0], used] == HARD

    # After that stop the hards go to the end, and nobody stops in the last laps
    after = used | 1 << HARD
    assert all(
        plan.gain[lap, HARD, lap - stops[0], after] <= loss for lap in range(stops[0] + 1, laps + 1)
    )
    # A cheap stop pays off earlier than a green one
    early = stops[0] - 4
    assert 10.0 < plan.gain[early, MEDIUM, early, used] <= loss


def test_pit_plan_enforces_two_compounds_unless_the_race_was_wet() -> None:
    plan = PitPlan(TYRES, list(DRY), 50, 22.0)
    assert plan.gain[48, MEDIUM, 5, 1 << MEDIUM] > 500
    assert plan.gain[48, MEDIUM, 5, RULE_WAIVED] < 5


def test_drizzle_with_everyone_on_slicks_is_not_a_wet_track() -> None:
    weather = pd.DataFrame({"rainfall": [True] * 10})
    laps = pd.DataFrame(
        {"LapNumber": [n for n in range(1, 11) for _ in range(4)], "Compound": ["MEDIUM"] * 40}
    )
    assert max(_lap_rain_series(10, "actual", weather, laps_df=laps).values()) < 0.25
    laps.loc[laps["LapNumber"] >= 6, "Compound"] = "INTERMEDIATE"
    rain = _lap_rain_series(10, "actual", weather, laps_df=laps)
    assert rain[5] < 0.25
    assert rain[6] >= 0.65
    assert min(_lap_rain_series(10, "wet", weather, laps_df=laps).values()) >= 0.65


def test_a_compound_with_one_lap_keeps_typical_values() -> None:
    rng = np.random.default_rng(1)
    rows = [
        {
            "Driver": drv,
            "Team": drv,
            "LapNumber": lap,
            "Stint": 1 + (lap > 25),
            "Compound": "MEDIUM" if lap <= 25 else "HARD",
            "TyreLife": float(lap if lap <= 25 else lap - 25),
            "LapTimeSeconds": 80.0
            + (50 - lap) * 0.055
            + 0.12 * ((lap if lap <= 25 else lap - 25) - 1)
            + float(rng.normal(0, 0.05)),
            "TrackStatus": "1",
            "IsPitIn": False,
            "IsPitOut": False,
            "IsAccurate": True,
        }
        for drv in ("AAA", "BBB", "CCC", "DDD")
        for lap in range(1, 51)
    ]
    rows[-1] |= {"Compound": "SOFT", "TyreLife": 2.0, "LapTimeSeconds": 78.0}
    cal = calibrate_race(pd.DataFrame(rows), "synth_R", 2024, "Italy", "R")
    tyres = {c.compound: c for c in cal.compounds}
    offset, wear = TYPICAL_TYRES["SOFT"]
    assert abs(tyres["SOFT"].base_offset_sec - offset) < 0.15
    assert abs(tyres["SOFT"].linear_deg_sec_per_lap - wear) < 0.02
    # Plenty of laps: the race's own wear wins over the typical value
    assert abs(tyres["MEDIUM"].linear_deg_sec_per_lap - 0.12) < 0.02
