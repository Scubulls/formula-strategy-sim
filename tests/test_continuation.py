"""Tests for the realistic partial-race continuation simulator & probabilistic flag engine."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from f1_api.main import create_app
from f1_data_pipeline import RaceStore
from f1_sim_engine import CarEngineeringSetup, build_race_baseline, simulate_race_continuation
from f1_sim_engine.interfaces import StrategyPlanStop


def _load_real_race(race_id: str):
    store = RaceStore(Path("data/processed"))
    cal = store.get_calibration(race_id)
    laps_df = store.load_laps_df(race_id)
    stints_df = store.load_stints_df(race_id)
    drivers_df = store.load_drivers_df(race_id)
    weather_df = store.load_weather_df(race_id)
    win = store.get_replay_window(race_id)
    baseline = build_race_baseline(
        calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
    )
    return baseline, laps_df, weather_df, win


def test_replay_window_reports_partial_telemetry() -> None:
    store = RaceStore(Path("data/processed"))
    aus = store.get_replay_window("2026_australia_R")
    assert aus["is_partial_telemetry"] is True
    assert 1 <= aus["telemetry_covered_lap"] < aus["total_laps"]

    hun = store.get_replay_window("2022_hungary_R")
    assert hun["is_partial_telemetry"] is False
    assert hun["telemetry_covered_lap"] == hun["total_laps"]


def test_green_only_mode_produces_zero_flags() -> None:
    baseline, laps_df, weather_df, win = _load_real_race("2026_australia_R")
    res = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps_df,
        from_lap=int(win["telemetry_covered_lap"]),
        flag_mode="green_only",
        weather_mode="dry",
        weather_df=weather_df,
        telemetry_max_sec=float(win["telemetry_max_sec"]),
        monte_carlo_runs=200,
        random_seed=7,
    )
    assert res.flag_events == []
    assert res.hazard_audit.mc_clean_green_pct == 100.0
    assert res.hazard_audit.mc_sc_pct == 0.0
    assert res.hazard_audit.mc_vsc_pct == 0.0
    assert res.hazard_audit.mc_red_flag_pct == 0.0


def test_low_risk_dry_circuit_finishes_mostly_green() -> None:
    baseline, laps_df, weather_df, win = _load_real_race("2026_united_arab_emirates_R")
    res = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps_df,
        from_lap=int(win["telemetry_covered_lap"]),
        flag_mode="realistic",
        weather_mode="dry",
        weather_df=weather_df,
        telemetry_max_sec=float(win["telemetry_max_sec"]),
        monte_carlo_runs=400,
        random_seed=42,
    )
    assert res.hazard_audit.circuit_risk_tier == "Düşük"
    assert res.hazard_audit.mc_clean_green_pct > 50.0


def test_wet_mode_raises_hazard_and_triggers_inter_crossovers() -> None:
    baseline, laps_df, weather_df, win = _load_real_race("2026_australia_R")
    res = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps_df,
        from_lap=int(win["telemetry_covered_lap"]),
        flag_mode="realistic",
        weather_mode="wet",
        weather_df=weather_df,
        telemetry_max_sec=float(win["telemetry_max_sec"]),
        monte_carlo_runs=250,
        random_seed=19,
    )
    assert res.hazard_audit.weather_multiplier > 1.3
    wet_compounds = {p.new_compound for p in res.pit_events}
    assert "INTERMEDIATE" in wet_compounds or "WET" in wet_compounds


def test_dry_continuation_continuity_and_fia_two_compound_rule() -> None:
    baseline, laps_df, weather_df, win = _load_real_race("2026_australia_R")
    from_lap = int(win["telemetry_covered_lap"])
    res = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps_df,
        from_lap=from_lap,
        flag_mode="green_only",
        weather_mode="dry",
        weather_df=weather_df,
        telemetry_max_sec=float(win["telemetry_max_sec"]),
        monte_carlo_runs=150,
        random_seed=42,
    )
    assert res.handoff_time_sec > 0
    assert res.lap_frames[0].lap == from_lap + 1
    assert res.lap_frames[-1].lap == baseline.total_laps
    assert len(res.lap_frames) == baseline.total_laps - from_lap

    # Monotonic cumulative times for race leader across continuation laps
    prev_cum = res.handoff_time_sec
    for frame in res.lap_frames:
        lead = next(d for d in frame.drivers if not d.retired)
        assert lead.cum_time_sec > prev_cum
        prev_cum = lead.cum_time_sec

    # Every active finishing driver completes at least 1 dry pit stop to fulfill FIA rule
    active_standings = [s for s in res.standings if s.final_tyre_life_pct > 0]
    assert active_standings
    assert all(len(s.pit_stops) >= 1 for s in active_standings[:10])


def test_api_continue_simulation_endpoint() -> None:
    app = create_app(data_dir=Path("data/processed"), catalog_dir=Path("data/catalog"))
    client = TestClient(app)
    r = client.post(
        "/api/v1/races/2026_australia_R/continue-simulation",
        json={
            "race_id": "2026_australia_R",
            "flag_mode": "realistic",
            "weather_mode": "actual",
            "monte_carlo_runs": 200,
            "random_seed": 42,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["race_id"] == "2026_australia_R"
    assert body["lap_frames"]
    assert body["hazard_audit"]["mc_clean_green_pct"] >= 0.0
    assert len(body["standings"]) >= 10


def test_odds_match_repeated_single_races() -> None:
    """The fast odds must follow the same rules as the race that is shown."""
    baseline, laps_df, _, _ = _load_real_race("2022_hungary_R")
    args = {
        "baseline": baseline,
        "laps_df": laps_df,
        "from_lap": 35,
        "flag_mode": "realistic",
        "weather_mode": "dry",
    }
    odds = simulate_race_continuation(**args, monte_carlo_runs=2000).standings
    n = 120
    top10 = dict.fromkeys(baseline.drivers, 0)
    for seed in range(n):
        for row in simulate_race_continuation(
            **args, monte_carlo_runs=1, random_seed=seed
        ).standings:
            top10[row.driver] += row.simulated_finish_pos <= 10
    gaps = [abs(row.points_prob - top10[row.driver] / n) for row in odds]
    assert sum(gaps) / len(gaps) < 0.08


def test_odds_use_the_drivers_planned_stops() -> None:
    baseline, laps_df, _, _ = _load_real_race("2022_hungary_R")
    leader = baseline.drivers[0]

    def points_prob(stop_laps: tuple[int, ...]) -> float:
        res = simulate_race_continuation(
            baseline=baseline,
            laps_df=laps_df,
            from_lap=50,
            focus_driver=leader,
            focus_stops=[StrategyPlanStop(pit_lap=n, compound="MEDIUM") for n in stop_laps],
            flag_mode="green_only",
            weather_mode="dry",
            monte_carlo_runs=300,
        )
        return next(r.points_prob for r in res.standings if r.driver == leader)

    assert points_prob(tuple(range(52, 68, 2))) < 0.2
    assert points_prob((69,)) > 0.9


def test_retirements_only_happen_in_realistic_mode() -> None:
    baseline, laps_df, _, _ = _load_real_race("2022_hungary_R")

    def run(flag_mode: str):
        return simulate_race_continuation(
            baseline=baseline,
            laps_df=laps_df,
            from_lap=20,
            flag_mode=flag_mode,
            weather_mode="dry",
            engineering=CarEngineeringSetup(dnf_risk=5.0),
            monte_carlo_runs=100,
        )

    out = [r for r in run("realistic").standings if r.retired_lap is not None]
    assert out
    classified = len(baseline.drivers) - len(out)
    assert all(r.simulated_finish_pos > classified for r in out)
    assert [r.retired_lap for r in out] == sorted((r.retired_lap for r in out), reverse=True)
    assert all(r.retired_lap is None for r in run("green_only").standings)
