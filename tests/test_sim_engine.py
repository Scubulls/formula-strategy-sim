"""Offline unit & benchmark tests for sim-engine, dirty-air, Monte Carlo, optimizer, and backtest."""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import calibrate_race
from f1_sim_engine import (
    CarEngineeringSetup,
    CounterfactualRaceSimulator,
    StrategyOverride,
    build_race_baseline,
    optimize_driver_strategy,
    run_historical_backtest,
    run_monte_carlo,
)
from f1_sim_engine.retirement import retirement_probability


def _synthetic_race_bundle(seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    total_laps = 50
    drivers = [
        ("VER", "Red Bull", -0.5, [("MEDIUM", 1, 20), ("SOFT", 21, 50)]),
        ("LEC", "Ferrari", -0.6, [("MEDIUM", 1, 22), ("HARD", 23, 50)]),  # bad Hard tyre!
        ("HAM", "Mercedes", -0.1, [("MEDIUM", 1, 24), ("SOFT", 25, 50)]),
        ("ALO", "Alpine", 0.3, [("SOFT", 1, 15), ("MEDIUM", 16, 35), ("SOFT", 36, 50)]),
    ]
    comp_off = {"SOFT": -0.5, "MEDIUM": 0.0, "HARD": 1.3}
    comp_deg = {"SOFT": 0.06, "MEDIUM": 0.03, "HARD": 0.02}

    lap_rows: list[dict[str, object]] = []
    stint_rows: list[dict[str, object]] = []
    drv_rows: list[dict[str, object]] = []

    totals: dict[str, float] = {}
    for drv, team, pace, stints in drivers:
        total_t = 0.0
        for s_idx, (comp, s_lap, e_lap) in enumerate(stints, start=1):
            stint_rows.append(
                {
                    "Driver": drv,
                    "Team": team,
                    "Stint": s_idx,
                    "Compound": comp,
                    "StartLap": s_lap,
                    "EndLap": e_lap,
                    "LapCount": e_lap - s_lap + 1,
                    "StartTyreLife": 1.0,
                }
            )
            for lap in range(s_lap, e_lap + 1):
                age = lap - s_lap + 1
                pit_in = lap == e_lap and lap < total_laps
                pit_out = lap == s_lap and s_idx > 1
                lt = (
                    80.0
                    + (total_laps - lap) * 0.055
                    + pace
                    + comp_off[comp]
                    + comp_deg[comp] * (age - 1)
                    + float(rng.normal(0.0, 0.04))
                )
                if pit_in:
                    lt += 10.5
                if pit_out:
                    lt += 11.0
                total_t += lt
                lap_rows.append(
                    {
                        "Driver": drv,
                        "Team": team,
                        "LapNumber": lap,
                        "Stint": s_idx,
                        "Compound": comp,
                        "TyreLife": float(age),
                        "LapTimeSeconds": lt,
                        "TrackStatus": "1",
                        "IsPitIn": pit_in,
                        "IsPitOut": pit_out,
                        "IsAccurate": not (pit_in or pit_out),
                    }
                )
        totals[drv] = total_t

    ranked = sorted(totals.items(), key=lambda x: x[1])
    for pos, (drv, _) in enumerate(ranked, start=1):
        team = next(d[1] for d in drivers if d[0] == drv)
        drv_rows.append(
            {
                "driver": drv,
                "driver_number": str(pos),
                "full_name": drv,
                "team": team,
                "team_color": "#3671C6",
                "grid_position": pos,
                "finish_position": pos,
                "status": "Finished",
            }
        )

    return pd.DataFrame(lap_rows), pd.DataFrame(stint_rows), pd.DataFrame(drv_rows)


def test_what_if_override_and_monte_carlo_speed() -> None:
    laps_df, stints_df, drivers_df = _synthetic_race_bundle()
    cal = calibrate_race(laps_df, "synth_R", 2022, "Hungary", "R")
    baseline = build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    sim = CounterfactualRaceSimulator(baseline)

    # Zero-override baseline
    base_resp = sim.simulate_deterministic(focus_driver="LEC")
    lec_base = next(r for r in base_resp.deterministic_results if r.driver == "LEC")

    # Switch LEC from terrible +1.3s HARD to SOFT at lap 22
    ov_resp = sim.simulate_deterministic(
        focus_driver="LEC",
        overrides=[StrategyOverride(driver="LEC", pit_lap=22, new_compound="SOFT")],
        include_monte_carlo=True,
        monte_carlo_runs=1000,
    )
    lec_ov = next(r for r in ov_resp.deterministic_results if r.driver == "LEC")

    assert lec_ov.total_race_time_sec < lec_base.total_race_time_sec - 10.0
    assert ov_resp.monte_carlo is not None
    mc = ov_resp.monte_carlo
    assert mc.runs == 1000
    assert mc.runtime_ms < 1000.0
    assert abs(sum(mc.position_probabilities.values()) - 1.0) < 0.02

    # Direct benchmark test on standalone vectorized runner
    mc_fast = run_monte_carlo(
        baseline=baseline,
        focus_driver="LEC",
        start_compounds=baseline.start_compounds,
        pit_schedules=baseline.pit_schedules,
        runs=1000,
    )
    assert mc_fast.runtime_ms < 1000.0


def test_dirty_air_blocking_and_reactive_rivals() -> None:
    laps_df, stints_df, drivers_df = _synthetic_race_bundle()
    cal = calibrate_race(laps_df, "synth_R", 2022, "Monaco", "R", overtake_delta_sec=2.5)
    baseline = build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    sim = CounterfactualRaceSimulator(baseline)
    resp = sim.simulate_deterministic(
        focus_driver="LEC",
        overrides=[StrategyOverride(driver="LEC", pit_lap=18, new_compound="SOFT")],
        reactive_rivals=True,
    )
    # High Monaco overtake delta triggers traffic loss on faster cars caught behind
    assert any(r.traffic_loss_sec > 0.0 for r in resp.deterministic_results)
    assert len(resp.race_trace) == 50


def test_backtest_and_optimizer() -> None:
    laps_df, stints_df, drivers_df = _synthetic_race_bundle()
    cal = calibrate_race(laps_df, "synth_R", 2022, "Hungary", "R")
    report = run_historical_backtest(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    assert report.position_mae <= 1.0
    assert report.winner_match is True
    assert report.physics_vs_ml.ml_cv_mae_sec is not None

    baseline = build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    cands = optimize_driver_strategy(
        baseline=baseline, driver="LEC", runs_per_candidate=150, top_k=3
    )
    assert len(cands) == 3
    assert cands[0].rank == 1


def test_car_engineering_setup_impacts_race_time() -> None:
    laps_df, stints_df, drivers_df = _synthetic_race_bundle()
    cal = calibrate_race(laps_df, "synth_R", 2022, "Hungary", "R")
    baseline = build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    sim = CounterfactualRaceSimulator(baseline)

    base = sim.simulate_deterministic(
        focus_driver="VER",
        engineering=CarEngineeringSetup(fuel_load_kg=105.0, pit_crew_delta_sec=0.0),
    )
    heavy_slow_pit = sim.simulate_deterministic(
        focus_driver="VER",
        engineering=CarEngineeringSetup(
            push_mode="conserve", fuel_load_kg=112.0, pit_crew_delta_sec=3.0
        ),
    )
    attack_light = sim.simulate_deterministic(
        focus_driver="VER",
        engineering=CarEngineeringSetup(
            push_mode="attack", fuel_load_kg=95.0, pit_crew_delta_sec=-1.0
        ),
    )
    ver_base = next(r for r in base.deterministic_results if r.driver == "VER").total_race_time_sec
    ver_slow = next(r for r in heavy_slow_pit.deterministic_results if r.driver == "VER").total_race_time_sec
    ver_fast = next(r for r in attack_light.deterministic_results if r.driver == "VER").total_race_time_sec
    assert ver_fast < ver_base < ver_slow

    sc_run = sim.simulate_deterministic(
        focus_driver="VER",
        engineering=CarEngineeringSetup(inject_sc_lap=20),
    )
    assert any("Güvenlik Aracı" in n for n in sc_run.summary_notes)


def _synthetic_baseline():
    laps_df, stints_df, drivers_df = _synthetic_race_bundle()
    cal = calibrate_race(laps_df, "synth_R", 2022, "Hungary", "R")
    return build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )


def test_strategy_effect_excludes_the_models_own_error() -> None:
    baseline = _synthetic_baseline()
    # A model that is 1 s per lap too slow must not make every strategy look 50 s slower
    baseline.calibration.base_lap_time_sec += 1.0
    sim = CounterfactualRaceSimulator(baseline)

    same = sim.simulate_deterministic(focus_driver="LEC")
    lec = next(r for r in same.deterministic_results if r.driver == "LEC")
    assert lec.delta_vs_actual_sec > 40.0
    assert lec.delta_vs_baseline_sec == 0.0
    assert lec.baseline_finish_position == lec.simulated_finish_position
    assert all(abs(p.simulated_gap_sec - p.actual_gap_sec) < 0.01 for p in same.race_trace)

    changed = sim.simulate_deterministic(
        focus_driver="LEC",
        overrides=[StrategyOverride(driver="LEC", pit_lap=22, new_compound="SOFT")],
    )
    lec2 = next(r for r in changed.deterministic_results if r.driver == "LEC")
    effect = lec2.total_race_time_sec - lec.total_race_time_sec
    assert abs(lec2.delta_vs_baseline_sec - effect) < 0.01
    assert effect < 0
    assert abs(changed.ghost_samples[-1].delta_sec - effect) < 0.01


def test_retirement_risk_grows_with_worn_tyres_and_can_be_switched_off() -> None:
    fresh, at_life, worn = (float(retirement_probability(age, 20)) for age in (5, 20, 40))
    assert fresh == at_life < worn
    assert float(retirement_probability(40, 20, tyre_weight=0.0)) == fresh

    baseline = _synthetic_baseline()

    def dnf(**setup: float) -> float:
        return run_monte_carlo(
            baseline=baseline,
            focus_driver="VER",
            start_compounds=baseline.start_compounds,
            pit_schedules={**baseline.pit_schedules, "VER": {}},  # one very long stint
            engineering=CarEngineeringSetup(**setup),
            runs=4000,
        ).dnf_probability

    assert dnf(dnf_risk=0.0) == 0.0
    assert 0.0 < dnf(tyre_dnf_weight=0.0) < dnf(tyre_dnf_weight=5.0)


def test_real_retirements_happen_in_the_monte_carlo_too() -> None:
    baseline = _synthetic_baseline()
    baseline.actual_laps_completed["VER"] = 10
    args = {
        "baseline": baseline,
        "focus_driver": "VER",
        "start_compounds": baseline.start_compounds,
        "pit_schedules": baseline.pit_schedules,
        "runs": 200,
    }
    assert run_monte_carlo(**args).dnf_probability == 1.0
    # A crash is not a matter of strategy: another plan does not bring the car back
    args["pit_schedules"] = {**baseline.pit_schedules, "VER": {25: "HARD"}}
    assert run_monte_carlo(**args).dnf_probability == 1.0
