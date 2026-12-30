"""Strategy optimizer: fastest plans on a clear track, then ranked with traffic by Monte Carlo."""

from __future__ import annotations

import itertools

import numpy as np

from f1_sim_engine.interfaces import (
    DriverStrategyOverride,
    StrategyCandidateResult,
    StrategyPlanStop,
)
from f1_sim_engine.monte_carlo import simulate_ranks
from f1_sim_engine.pit_plan import tyre_cost
from f1_sim_engine.simulator import (
    CounterfactualRaceSimulator,
    RaceBaselineState,
    RetiredDriverError,
    WetRaceError,
    _pick_compound_model,
)

MIN_STINT_LAPS = 6
MAX_STOPS = 3
PLANS_TO_SIMULATE = 8
SHIFT_LAPS = 4
# The best plans of the first round run again, each in this many times more races
FINALISTS = 6
FINAL_RUNS_FACTOR = 5


def _label(start: str, stops: list[StrategyPlanStop]) -> str:
    compounds = "→".join([start[0], *(s.compound[0] for s in stops)])
    laps = "/".join(f"L{s.pit_lap}" for s in stops)
    return f"{len(stops)}-Stop: {compounds} ({laps})"


def _candidate_plans(
    baseline: RaceBaselineState, start: str, compounds: list[str], n_laps: int
) -> list[list[StrategyPlanStop]]:
    """Plans worth simulating with traffic.

    Finds the fastest pit laps on a clear track for every legal compound order of up to three
    stops, keeps the quickest orders and adds an earlier and a later version of each.
    """
    cal = baseline.calibration
    # stint[c][k]: tyre time of a k-lap stint on compound c, from fresh
    ages = np.arange(1, n_laps + 1, dtype=np.float64)
    stint = {
        c: np.concatenate(
            [[0.0], np.cumsum(tyre_cost(_pick_compound_model(
                baseline.compound_models, c, cal.anchor_compound), ages))]
        )
        for c in {*compounds, start}
    }
    laps = np.arange(n_laps + 1)
    green_loss = baseline.what_if_pit_loss.green_flag_loss_sec

    timed: list[tuple[float, tuple[str, ...], list[int]]] = []
    for n_stops in range(1, MAX_STOPS + 1):
        for order in itertools.product(compounds, repeat=n_stops):
            if len({start, *order}) < 2:
                continue
            # best[k]: least tyre time up to a stop at the end of lap k, stint by stint
            best = np.where(laps >= MIN_STINT_LAPS, stint[start], np.inf)
            came_from: list[np.ndarray] = []
            for comp in order:
                length = laps[:, None] - laps[None, :]
                cost = np.where(
                    length >= MIN_STINT_LAPS,
                    best[None, :] + stint[comp][np.maximum(length, 0)],
                    np.inf,
                )
                came_from.append(np.argmin(cost, axis=1))
                best = cost.min(axis=1)
            if not np.isfinite(best[n_laps]):
                continue
            stop_laps: list[int] = []
            k = n_laps
            for previous in reversed(came_from):
                k = int(previous[k])
                stop_laps.insert(0, k)
            timed.append((float(best[n_laps]) + n_stops * green_loss, order, stop_laps))
    timed.sort(key=lambda t: t[0])

    plans: dict[tuple[tuple[str, int], ...], None] = {}
    for _, order, stop_laps in timed[:PLANS_TO_SIMULATE]:
        for shift in (0, -SHIFT_LAPS, SHIFT_LAPS):
            moved = [lap + shift for lap in stop_laps]
            if moved[0] >= MIN_STINT_LAPS and moved[-1] <= n_laps - MIN_STINT_LAPS:
                plans[tuple(zip(order, moved, strict=True))] = None
    return [[StrategyPlanStop(pit_lap=lap, compound=c) for c, lap in plan] for plan in plans]


def _score(ranks: np.ndarray) -> np.ndarray:
    """What a plan is judged by, per simulated race (lower is better): the place, a win extra."""
    return ranks - 0.5 * (ranks == 1)


def optimize_driver_strategy(
    *,
    baseline: RaceBaselineState,
    driver: str,
    runs_per_candidate: int = 400,
    top_k: int = 3,
    random_seed: int = 42,
) -> list[StrategyCandidateResult]:
    """Search legal plans of up to three stops and rank the best of them in simulated races.

    All plans meet the same luck. The best few then run again in many more, new races, and only
    those count: a plan that was merely lucky in the first round does not keep that result.
    """
    drv = driver.upper().strip()
    if drv not in baseline.drivers:
        raise ValueError(f"Driver '{drv}' not found in '{baseline.race_id}'.")
    if baseline.wet_race:
        raise WetRaceError(baseline.race_id)
    retired = baseline.retired_after(drv)
    if retired is not None:
        raise RetiredDriverError(drv, retired)

    n_laps = baseline.total_laps
    start_comp = baseline.start_compounds.get(drv, baseline.calibration.anchor_compound)
    dry_comps = [c for c in ("SOFT", "MEDIUM", "HARD") if c in baseline.compound_models]
    if not dry_comps:
        dry_comps = list(baseline.available_compounds)

    def simulate(stops: list[StrategyPlanStop], runs: int, seed: int) -> np.ndarray:
        schedules = {**baseline.pit_schedules, drv: {s.pit_lap: s.compound for s in stops}}
        ranks, _ = simulate_ranks(
            baseline=baseline,
            focus_driver=drv,
            start_compounds=baseline.start_compounds,
            pit_schedules=schedules,
            runs=runs,
            random_seed=seed,
        )
        return ranks

    plans = _candidate_plans(baseline, start_comp, dry_comps, n_laps)
    if not plans:
        return []
    plans.sort(key=lambda p: _score(simulate(p, runs_per_candidate, random_seed)).mean())
    finalists = plans[: max(top_k, FINALISTS)]
    # New races, or the first round's luck would count twice
    final = [
        (stops, simulate(stops, runs_per_candidate * FINAL_RUNS_FACTOR, random_seed + 1))
        for stops in finalists
    ]
    final.sort(key=lambda item: _score(item[1]).mean())
    best = _score(final[0][1])

    sim = CounterfactualRaceSimulator(baseline)
    out: list[StrategyCandidateResult] = []
    for place, (stops, ranks) in enumerate(final[:top_k], start=1):
        plan = [DriverStrategyOverride(driver=drv, start_compound=start_comp, stops=stops)]
        det = sim.simulate_deterministic(focus_driver=drv, strategy_plans=plan)
        result = next(r for r in det.deterministic_results if r.driver == drv)
        # Same races for both plans, so the scatter of the difference is what counts
        behind = _score(ranks) - best
        error = behind.std() / np.sqrt(len(behind))
        out.append(
            StrategyCandidateResult(
                rank=place,
                label=_label(start_comp, stops),
                stops=stops,
                expected_finish_position=round(float(ranks.mean()), 2),
                win_probability=round(float((ranks == 1).mean()), 4),
                podium_probability=round(float((ranks <= 3).mean()), 4),
                delta_vs_actual_sec=result.delta_vs_actual_sec,
                delta_vs_baseline_sec=result.delta_vs_baseline_sec,
                equivalent_to_best=bool(behind.mean() <= 1.96 * error),
            )
        )
    return out
