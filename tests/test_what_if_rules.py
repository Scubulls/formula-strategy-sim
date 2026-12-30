"""Rules every what-if answer must keep, checked on a small made-up race."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from f1_data_pipeline.calibration import calibrate_race, estimate_pit_losses
from f1_sim_engine import (
    CarEngineeringSetup,
    CounterfactualRaceSimulator,
    DriverStrategyOverride,
    GameOrder,
    GameRequest,
    RetiredDriverError,
    StrategyOverride,
    StrategyPlanStop,
    WetRaceError,
    build_race_baseline,
    continuation,
    optimize_driver_strategy,
    run_historical_backtest,
    simulate_race_continuation,
)
from f1_sim_engine import game as game_module
from f1_sim_engine.continuation import _extract_handoff_state

LAPS = 40
# driver: pace, first compound, stop lap, second compound, laps covered
FIELD = {
    "AAA": (0.0, "MEDIUM", 18, "HARD", LAPS),
    "BBB": (0.2, "MEDIUM", 20, "HARD", LAPS),
    "CCC": (0.4, "HARD", 24, "MEDIUM", LAPS),
    "LAP": (2.6, "MEDIUM", 19, "HARD", LAPS - 1),  # lapped at the flag
    "OUT": (0.3, "MEDIUM", 17, "HARD", 22),  # retired
    "LTE": (0.5, "MEDIUM", 21, "HARD", LAPS - 3),  # stopped close to the end, still classified
}


def _laps(sc_laps: tuple[int, ...] = (), wet_laps: range = range(0)) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    rows = []
    for drv, (pace, first, stop, second, covered) in FIELD.items():
        clock = 0.0
        for lap in range(1, covered + 1):
            compound, age = (first, lap) if lap <= stop else (second, lap - stop)
            time = 80.0 + pace + (LAPS - lap) * 0.055 + 0.05 * (age - 1) + rng.normal(0, 0.03)
            time += 11.0 * (lap in (stop, stop + 1)) + 30.0 * (lap in sc_laps)
            rows.append(
                {
                    "Driver": drv,
                    "Team": drv,
                    "LapNumber": lap,
                    "Stint": 1 + (lap > stop),
                    "Compound": "INTERMEDIATE" if lap in wet_laps else compound,
                    "TyreLife": float(age),
                    "LapTimeSeconds": time,
                    "LapStartSeconds": 1000.0 + clock,
                    "TrackStatus": "4" if lap in sc_laps else "1",
                    "IsPitIn": lap == stop,
                    "IsPitOut": lap == stop + 1,
                }
            )
            clock += time
    return pd.DataFrame(rows)


def _baseline(**kwargs):
    laps = _laps(**kwargs)
    return build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )


def _plan(driver: str, start: str, *stops: tuple[int, str]) -> list[DriverStrategyOverride]:
    return [
        DriverStrategyOverride(
            driver=driver,
            start_compound=start,
            stops=[StrategyPlanStop(pit_lap=lap, compound=c) for lap, c in stops],
        )
    ]


def _real_plan(baseline, driver: str) -> list[DriverStrategyOverride]:
    return _plan(driver, baseline.start_compounds[driver], *baseline.pit_schedules[driver].items())


def _focus(response):
    return next(r for r in response.deterministic_results if r.driver == response.focus_driver)


@pytest.mark.parametrize("driver", list(FIELD))
def test_the_real_plan_changes_nothing(driver: str) -> None:
    baseline = _baseline()
    response = CounterfactualRaceSimulator(baseline).simulate_deterministic(
        focus_driver=driver,
        strategy_plans=_real_plan(baseline, driver),
        reactive_rivals=True,
        include_monte_carlo=True,
        monte_carlo_runs=200,
    )
    result = _focus(response)
    assert result.simulated_finish_position == result.baseline_finish_position
    assert result.delta_vs_baseline_sec == 0.0
    assert response.explanation is None
    assert response.unchanged.finish_pos == result.simulated_finish_position
    assert response.unchanged.expected_pos == response.monte_carlo.expected_finish_position
    assert response.unchanged.win_prob == response.monte_carlo.win_probability


def test_a_retired_car_stays_out_and_the_user_is_told() -> None:
    baseline = _baseline()
    assert {d: baseline.retired_after(d) for d in FIELD} == {
        "AAA": None,
        "BBB": None,
        "CCC": None,
        "LAP": None,
        "OUT": 22,
        "LTE": LAPS - 3,
    }
    response = CounterfactualRaceSimulator(baseline).simulate_deterministic(
        strategy_plans=_plan("OUT", "MEDIUM", (10, "HARD"))
    )
    assert response.focus_driver == "OUT"
    assert len(_focus(response).lap_times_sec) == 22
    assert [(w.code, w.lap) for w in response.warnings] == [("driver_retired", 22)]
    with pytest.raises(RetiredDriverError):
        optimize_driver_strategy(baseline=baseline, driver="OUT", runs_per_candidate=20)


def test_a_race_wide_safety_car_is_not_an_effect_of_the_strategy() -> None:
    baseline = _baseline()
    sim = CounterfactualRaceSimulator(baseline)
    setup = CarEngineeringSetup(inject_sc_lap=10, track_temp_offset_c=5.0)
    same = sim.simulate_deterministic(
        focus_driver="BBB", strategy_plans=_real_plan(baseline, "BBB"), engineering=setup
    )
    assert _focus(same).delta_vs_baseline_sec == 0.0
    plain = sim.simulate_deterministic(focus_driver="BBB")
    assert _focus(same).total_race_time_sec > _focus(plain).total_race_time_sec + 20.0


def test_the_explanation_adds_up() -> None:
    response = CounterfactualRaceSimulator(_baseline()).simulate_deterministic(
        strategy_plans=_plan("AAA", "MEDIUM", (18, "HARD"), (30, "MEDIUM"))
    )
    why = response.explanation
    parts = (
        why.tyre_delta_sec,
        why.pit_delta_sec,
        why.traffic_delta_sec,
        why.other_delta_sec,
    )
    assert sum(parts) == pytest.approx(why.total_delta_sec, abs=1e-6)
    assert why.total_delta_sec == _focus(response).delta_vs_baseline_sec
    assert why.pit_delta_sec == pytest.approx(22.0, abs=1.0)
    assert why.tyre_delta_sec < 0
    assert why.main_cause == "pit"


def test_a_stop_costs_the_same_whatever_the_field_loses_behind_the_safety_car() -> None:
    laps = _laps(sc_laps=(17, 18, 19, 20, 21, 22))
    losses = estimate_pit_losses(laps)
    assert losses.observed_sc_stops >= 3
    # Every stop in this race costs 22 s on top of the 30 s per lap that everybody loses
    assert losses.sc_loss_sec == pytest.approx(22.0, abs=1.0)
    assert losses.sc_loss_sec <= losses.green_flag_loss_sec

    # Too few stops to judge: keep the usual share of a green stop
    few = estimate_pit_losses(_laps(sc_laps=(24, 25)))
    assert few.observed_sc_stops == 1
    assert few.sc_loss_sec == pytest.approx(few.green_flag_loss_sec * 0.49, abs=0.01)


def test_wet_races_are_refused_but_can_be_continued() -> None:
    laps = _laps(wet_laps=range(5, 12))
    calibration = calibrate_race(laps, "small_R", 2024, "Hungary", "R")
    baseline = build_race_baseline(calibration=calibration, laps_df=laps)
    with pytest.raises(WetRaceError):
        CounterfactualRaceSimulator(baseline).simulate_deterministic(focus_driver="AAA")
    with pytest.raises(WetRaceError):
        optimize_driver_strategy(baseline=baseline, driver="AAA", runs_per_candidate=20)
    assert run_historical_backtest(calibration=calibration, laps_df=laps).driver_count == len(FIELD)
    forecast = simulate_race_continuation(
        baseline=baseline, laps_df=laps, from_lap=20, monte_carlo_runs=50
    )
    assert len(forecast.standings) == len(FIELD)
    # Wet tyres on the first lap only: the rest is an ordinary dry race
    assert not _baseline(wet_laps=range(1, 2)).wet_race


def test_requests_that_are_not_honoured_give_warnings() -> None:
    sim = CounterfactualRaceSimulator(_baseline())

    def codes(**kwargs) -> list[tuple[str, int | None, str | None]]:
        response = sim.simulate_deterministic(focus_driver="AAA", **kwargs)
        return [(w.code, w.lap, w.compound) for w in response.warnings]

    assert codes() == []
    assert codes(strategy_plans=_plan("AAA", "MEDIUM", (18, "MEDIUM"))) == [
        ("one_compound", None, "MEDIUM")
    ]
    # An ignored stop does not count towards the two compounds
    assert codes(strategy_plans=_plan("AAA", "MEDIUM", (1, "HARD"))) == [
        ("lap1_stop_ignored", 1, "HARD"),
        ("one_compound", None, "MEDIUM"),
    ]
    assert codes(strategy_plans=_plan("AAA", "MEDIUM", (18, "SOFT"))) == [
        ("compound_not_used_in_race", 18, "SOFT")
    ]
    move = [StrategyOverride(driver="AAA", pit_lap=22, new_compound="HARD")]
    assert codes(overrides=move) == [("stop_replaced", 18, "HARD")]
    same_lap = [StrategyOverride(driver="AAA", pit_lap=18, new_compound="HARD")]
    assert codes(overrides=same_lap) == []


def test_an_unknown_compound_acts_the_same_in_both_simulations() -> None:
    baseline = _baseline()
    sim = CounterfactualRaceSimulator(baseline)

    def run(compound: str):
        response = sim.simulate_deterministic(
            strategy_plans=_plan("AAA", "HARD", (18, compound)),
            include_monte_carlo=True,
            monte_carlo_runs=200,
        )
        chances = response.monte_carlo.position_probabilities
        return _focus(response).total_race_time_sec, chances

    assert run("SOFT") == run(baseline.calibration.anchor_compound)


def test_the_optimizer_marks_plans_it_cannot_tell_apart() -> None:
    plans = optimize_driver_strategy(baseline=_baseline(), driver="BBB", runs_per_candidate=60)
    assert plans[0].equivalent_to_best
    assert [p.rank for p in plans] == [1, 2, 3]
    assert all(len({"MEDIUM", *(s.compound for s in p.stops)}) > 1 for p in plans)


def test_a_lapped_car_keeps_its_gap_when_the_forecast_starts_near_the_end() -> None:
    laps = _laps()
    # Two laps down: its last lap ended after the leader had finished lap 39
    behind = laps["Driver"] == "LAP"
    laps = laps[~(behind & (laps["LapNumber"] > LAPS - 2))].copy()
    laps.loc[laps["Driver"] == "LAP", "LapStartSeconds"] += 150.0
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    handoff, states = _extract_handoff_state(baseline, laps, LAPS - 1)
    assert not states["LAP"]["retired"]
    assert states["LAP"]["cum_time"] - handoff > 80.0
    assert states["OUT"]["retired"]


def _handoff(laps: pd.DataFrame, lap: int):
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    return _extract_handoff_state(baseline, laps[laps["LapNumber"] <= lap], lap)


def test_a_car_that_stopped_before_the_handoff_is_out_of_the_forecast() -> None:
    laps = _laps()
    # OUT completed 22 laps and stopped somewhere on lap 23
    started = laps[(laps["Driver"] == "OUT") & (laps["LapNumber"] == 22)].copy()
    started["LapNumber"] = 23
    started["LapStartSeconds"] += started["LapTimeSeconds"]
    started["LapTimeSeconds"] = np.nan
    laps = pd.concat([laps, started], ignore_index=True)
    assert not _handoff(laps, 22)[1]["OUT"]["retired"]
    for lap in (23, 24, 30):
        assert _handoff(laps, lap)[1]["OUT"]["retired"]

    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    standings = simulate_race_continuation(
        baseline=baseline, laps_df=laps, from_lap=24, flag_mode="green_only", monte_carlo_runs=50
    ).standings
    assert standings[-1].driver == "OUT"
    assert (standings[-1].dnf_prob, standings[-1].points_prob) == (1.0, 0.0)
    assert (standings[-1].laps_completed, standings[-1].retired_lap) == (22, 23)


def test_a_first_lap_without_a_time_is_a_retirement_only_if_it_was_not_completed() -> None:
    laps = _laps()
    laps["Sector3Seconds"] = 25.0
    first = laps["LapNumber"] == 1
    # The source has no lap time for a start from the pit lane, but it has the last sector
    pit_lane, crashed = laps["Driver"] == "BBB", laps["Driver"] == "OUT"
    laps.loc[first & (pit_lane | crashed), "LapTimeSeconds"] = np.nan
    laps.loc[crashed, "Sector3Seconds"] = np.nan
    laps = laps[~crashed | first]
    states = _handoff(laps, 1)[1]
    assert states["OUT"]["retired"]
    assert not states["BBB"]["retired"]
    assert states["OUT"]["start_pos"] == len(FIELD)

    # When the whole field lacks times, the source has a hole and nobody is called retired
    laps.loc[first, ["LapTimeSeconds", "Sector3Seconds"]] = np.nan
    assert not any(state["retired"] for state in _handoff(laps, 1)[1].values())


def _slow_race() -> pd.DataFrame:
    """LAP loses ten laps in the pits on lap 10 and is still running at the flag."""
    laps = _laps()
    slow = laps["Driver"] == "LAP"
    repair = 10 * 82.0
    laps.loc[slow & (laps["LapNumber"] == 10), "LapTimeSeconds"] += repair
    laps.loc[slow & (laps["LapNumber"] > 10), "LapStartSeconds"] += repair
    end = laps["LapStartSeconds"] + laps["LapTimeSeconds"]
    flag = end[laps["LapNumber"] == LAPS].min()
    return laps[~slow | (laps["LapStartSeconds"] < flag)]


def test_a_car_far_behind_but_running_did_not_retire() -> None:
    laps = _slow_race()
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    covered = baseline.actual_laps_completed["LAP"]
    assert covered < 0.8 * LAPS
    assert baseline.retired_after("LAP") is None
    response = CounterfactualRaceSimulator(baseline).simulate_deterministic(
        strategy_plans=_plan("LAP", "MEDIUM", (15, "HARD")),
        include_monte_carlo=True,
        monte_carlo_runs=50,
    )
    assert response.warnings == []
    assert response.monte_carlo.dnf_probability == 0.0
    # The time lost in the pits is not won back by another strategy
    assert len(_focus(response).lap_times_sec) == covered


@pytest.mark.parametrize("flag_mode", ["green_only", "historical"])
def test_lapped_cars_stop_at_their_first_crossing_after_the_winner(flag_mode: str) -> None:
    laps = _slow_race()
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    covered = baseline.actual_laps_completed["LAP"]
    result = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps,
        from_lap=25,
        flag_mode=flag_mode,
        # A safety car must not hand a car its lost laps back
        engineering=CarEngineeringSetup(inject_sc_lap=27),
        monte_carlo_runs=50,
    )
    rows = {row.driver: row for row in result.standings}
    winner = result.standings[0]
    assert winner.laps_completed == LAPS
    assert abs(rows["LAP"].laps_completed - covered) <= 1
    assert winner.total_race_time_sec <= rows["LAP"].total_race_time_sec
    assert result.simulated_finish_time_sec < winner.total_race_time_sec + 100.0
    assert rows["LAP"].gap_to_winner_sec > 9 * 80.0
    running = [r.laps_completed for r in result.standings if r.dnf_prob < 1.0]
    assert running == sorted(running, reverse=True)
    assert [d.driver for d in result.lap_frames[-1].drivers] == [
        r.driver for r in result.standings
    ]


def test_the_last_of_two_stops_on_one_lap_counts() -> None:
    sim = CounterfactualRaceSimulator(_baseline())
    response = sim.simulate_deterministic(
        strategy_plans=_plan("AAA", "MEDIUM", (18, "MEDIUM"), (18, "HARD"), (30, "MEDIUM"))
    )
    assert [(w.code, w.lap, w.compound) for w in response.warnings] == [
        ("stop_replaced", 18, "MEDIUM")
    ]
    assert [(s.pit_lap, s.compound) for s in _focus(response).pit_stops] == [
        (18, "HARD"),
        (30, "MEDIUM"),
    ]


def _game(orders=(), *, from_lap: int = 10, manual_pit: bool = False, odds_from_lap=None, **kwargs):
    laps = _laps()
    return simulate_race_continuation(
        baseline=_baseline(),
        laps_df=laps,
        from_lap=from_lap,
        monte_carlo_runs=kwargs.pop("monte_carlo_runs", 60),
        game=GameRequest(
            driver="BBB",
            manual_pit=manual_pit,
            orders=[GameOrder(lap=lap, pace=pace, pit_compound=pit) for lap, pace, pit in orders],
            odds_from_lap=odds_from_lap,
        ),
        **kwargs,
    )


@pytest.mark.parametrize("manual_pit", [False, True])
@pytest.mark.parametrize("flag_mode", ["realistic", "historical", "green_only"])
def test_a_game_order_leaves_every_earlier_lap_alone(flag_mode: str, manual_pit: bool) -> None:
    earlier = [(12, "push", None), (18, None, "HARD")]
    changed = 0
    for seed in range(6):
        options = {"flag_mode": flag_mode, "manual_pit": manual_pit, "random_seed": seed}
        before = _game(earlier, **options)
        for lap, pace, pit in ((19, "push", None), (25, "save", "MEDIUM"), (33, None, "SOFT")):
            after = _game([*earlier, (lap, pace, pit)], **options)
            for old, new in zip(before.lap_frames, after.lap_frames, strict=True):
                if old.lap < lap:
                    assert old == new
                changed += old != new
            for part in ("laps", "warnings"):
                assert [x for x in getattr(before.game, part) if x.lap < lap] == [
                    x for x in getattr(after.game, part) if x.lap < lap
                ]
    assert changed  # the orders did something


def _energy_game(*orders: GameOrder, year: int = 2024, **kwargs):
    baseline = _baseline()
    baseline.calibration.year = year
    return simulate_race_continuation(
        baseline=baseline,
        laps_df=_laps(),
        from_lap=10,
        flag_mode="green_only",
        monte_carlo_runs=60,
        game=GameRequest(driver="BBB", orders=list(orders), **kwargs),
    )


def test_fuel_and_battery_run_out_and_never_change_earlier_laps() -> None:
    plain = _energy_game()
    assert {(r.battery_pct, r.fuel_laps) for r in plain.game.laps} == {(50.0, 0.5)}
    played = _energy_game(GameOrder(lap=15, battery="deploy", fuel="rich"))
    rows = {r.lap: r for r in played.game.laps}
    for old, new in zip(plain.lap_frames, played.lap_frames, strict=True):
        assert old.lap >= 15 or old == new
    # Four laps of charge and ten of fuel, then normal use with one warning each
    assert [r.lap for r in played.game.laps if r.battery == "deploy"] == [15, 16, 17, 18]
    assert [r.lap for r in played.game.laps if r.fuel == "rich"] == list(range(15, 25))
    assert rows[18].battery_pct == 0.0 and rows[24].fuel_laps == 0.0
    codes = [(w.code, w.lap) for w in played.game.warnings]
    assert codes.count(("battery_empty", 19)) == 1 and codes.count(("fuel_empty", 25)) == 1
    assert sum(c.startswith(("battery_", "fuel_")) for c, _ in codes) == 2


def test_the_battery_matters_more_from_2026() -> None:
    def gained(year: int) -> float:
        def finish(*orders: GameOrder) -> float:
            result = _energy_game(*orders, year=year)
            return next(
                d.lap_time_sec
                for d in result.lap_frames[4].drivers
                if d.driver == "BBB"
            )

        return finish() - finish(GameOrder(lap=15, battery="deploy"))

    assert gained(2026) > 2 * gained(2025) > 0


def test_charging_first_costs_more_than_deploying_gives_back() -> None:
    for year in (2025, 2026):
        rules = game_module.energy_rules(year)
        assert rules.harvest_sec > -rules.deploy_sec > 0
        assert rules.lean_sec > -rules.rich_sec > 0


def test_game_odds_do_not_know_what_happens_next(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _game(odds_from_lap=20)
    luck = continuation.GameLuck

    class OtherFuture(luck):
        def __init__(self, seed: int, total_laps: int, drivers: list[str]) -> None:
            super().__init__(seed, total_laps, drivers)
            self.flag[21:] = 0.0  # a neutralisation at the first chance
            self._failure[21:, drivers.index("BBB")] = 0.0  # and the player breaks down
            self._lap_noise[21:] = 3.0

    monkeypatch.setattr(continuation, "GameLuck", OtherFuture)
    other = _game(odds_from_lap=20)
    assert other.standings != seen.standings
    assert other.lap_frames[:10] == seen.lap_frames[:10]
    assert other.game.odds == seen.game.odds


def test_without_a_game_the_continuation_draws_no_game_luck(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object) -> None:
        raise AssertionError("game code ran without a game")

    monkeypatch.setattr(continuation, "GameLuck", refuse)
    monkeypatch.setattr(continuation, "GamePlan", refuse)
    monkeypatch.setattr(continuation, "extra_wear_cost", lambda *args: float("nan"))
    result = simulate_race_continuation(
        baseline=_baseline(), laps_df=_laps(), from_lap=10, monte_carlo_runs=60
    )
    assert result.game is None
    assert all(np.isfinite(row.total_race_time_sec) for row in result.standings)


def test_manual_pit_stops_only_on_orders_and_warns_first() -> None:
    ordered = _game([(20, None, "HARD")], manual_pit=True, flag_mode="green_only")
    stops = {row.driver: row.pit_stops for row in ordered.standings}["BBB"]
    assert [(s.pit_lap, s.compound) for s in stops] == [(20, "HARD")]

    left_alone = _game(manual_pit=True, flag_mode="green_only")
    codes = [w.code for w in left_alone.game.warnings]
    assert any(c.startswith("forced_stop") for c in codes)
    first_forced = next(i for i, c in enumerate(codes) if c.startswith("forced_stop"))
    assert {"tyre_critical", "compound_rule_due"} & set(codes[:first_forced])
    assert "compound_rule_broken" not in codes


def test_a_pace_order_holds_and_trades_time_for_wear_and_risk() -> None:
    options = {"flag_mode": "green_only", "manual_pit": True}
    normal = _game([(20, None, "HARD")], **options)
    push = _game([(20, None, "HARD"), (22, "push", None), (30, "normal", None)], **options)
    paces = {row.lap: row.pace for row in push.game.laps}
    assert [paces[lap] for lap in (21, 22, 29, 30, LAPS)] == [
        "normal", "push", "push", "normal", "normal",
    ]
    life = [{r.lap: r.tyre_life_pct for r in game.game.laps} for game in (normal, push)]
    assert life[1][29] < life[0][29]

    orders = game_module.PACE_ORDERS
    assert orders["push"].lap_time_sec < 0 < orders["save"].lap_time_sec
    assert orders["push"].wear > 1 > orders["save"].wear
    assert orders["push"].risk > 1 > orders["save"].risk

    # Neither may always pay: a short stint favours pushing, a long one saving
    model = _baseline().compound_models["MEDIUM"].model_copy(
        update={"linear_deg_sec_per_lap": game_module.TYPICAL_TYRES["MEDIUM"][1]}
    )
    def cost(pace: str, stint: int) -> float:
        order = orders[pace]
        worn = (order.wear - 1.0) * stint * (stint - 1) / 2
        return stint * order.lap_time_sec + worn * model.linear_deg_sec_per_lap

    assert cost("push", 10) < 0 < cost("push", 35)
    assert cost("save", 45) < 0 < cost("save", 20)


def test_game_requests_that_cannot_be_followed() -> None:
    result = _game([(5, None, "HARD"), (LAPS, None, "SOFT")], flag_mode="green_only")
    assert [(w.code, w.lap) for w in result.game.warnings[:2]] == [
        ("pit_order_ignored", 5),
        ("pit_order_ignored", LAPS),
    ]
    with pytest.raises(ValueError, match="ZZZ"):
        simulate_race_continuation(
            baseline=_baseline(),
            laps_df=_laps(),
            from_lap=10,
            monte_carlo_runs=50,
            game=GameRequest(driver="ZZZ"),
        )


def test_a_car_several_laps_down_at_the_handoff_may_finish_on_a_lap_before_it() -> None:
    laps = _slow_race()
    baseline = build_race_baseline(
        calibration=calibrate_race(laps, "small_R", 2024, "Hungary", "R"), laps_df=laps
    )
    covered = baseline.actual_laps_completed["LAP"]
    result = simulate_race_continuation(
        baseline=baseline,
        laps_df=laps,
        from_lap=LAPS - 1,
        flag_mode="green_only",
        monte_carlo_runs=50,
    )
    row = next(r for r in result.standings if r.driver == "LAP")
    assert abs(row.laps_completed - covered) <= 1
    assert row.total_race_time_sec - result.standings[0].total_race_time_sec < 100.0
