"""Vectorized NumPy Monte Carlo race simulator (5,000 runs in < 1 second)."""

from __future__ import annotations

import time

import numpy as np

from f1_sim_engine.interfaces import CarEngineeringSetup, MonteCarloSummary
from f1_sim_engine.racecraft import (
    BUNCH_SPACING_SEC,
    LAP_NOISE_SEC,
    REPLAY_PACE_DRIFT_SEC,
    bunch_field,
    resolve_traffic,
)
from f1_sim_engine.retirement import retirement_probability
from f1_sim_engine.simulator import RaceBaselineState, _pick_compound_model, neutral_lap_loss


def _engineering_modifiers(eng: CarEngineeringSetup | None) -> tuple[float, float, float, float, float, int | None]:
    """Return (pace_delta, deg_mult, overtake_delta_adj, pit_delta, temp_deg_mult, inject_sc_lap)."""
    if eng is None:
        return 0.0, 1.0, 0.0, 0.0, 1.0, None
    pace = 0.0
    deg = 1.0
    ov_adj = 0.0
    if eng.aero_trim == "high":
        pace -= 0.14
        deg *= 0.88
        ov_adj += 0.18
    elif eng.aero_trim == "low":
        pace += 0.10
        deg *= 1.10
        ov_adj -= 0.22
    if eng.push_mode == "attack":
        pace -= 0.22
        deg *= 1.22
    elif eng.push_mode == "conserve":
        pace += 0.18
        deg *= 0.80
    pace += (eng.fuel_load_kg - 105.0) * 0.032
    temp_mult = max(0.70, 1.0 + eng.track_temp_offset_c * 0.015)
    return pace, deg, ov_adj, float(eng.pit_crew_delta_sec), temp_mult, eng.inject_sc_lap


def simulate_ranks(
    *,
    baseline: RaceBaselineState,
    focus_driver: str,
    start_compounds: dict[str, str],
    pit_schedules: dict[str, dict[int, str]],
    engineering: CarEngineeringSetup | None = None,
    runs: int = 1000,
    random_seed: int = 42,
    sc_random_prob: float = 0.15,
) -> tuple[np.ndarray, np.ndarray]:
    """Finishing position of the focus driver in each simulated race, and whether they retired.

    Cars that retired in the real race retire on the same lap, whatever their strategy. Every
    other car has a random chance to retire. The same seed gives every strategy the same luck in
    run i, so two plans can be compared run by run.
    """
    rng = np.random.default_rng(random_seed)

    drivers = baseline.drivers
    n_drv = len(drivers)
    n_laps = baseline.total_laps
    cal = baseline.calibration

    if focus_driver not in drivers:
        raise ValueError(f"Focus driver '{focus_driver}' not present in baseline.")
    focus_idx = drivers.index(focus_driver)

    # Pre-encode compound parameters into compact arrays
    comp_names = list(baseline.compound_models.keys())
    comp_to_id = {c: i for i, c in enumerate(comp_names)}
    n_comp = len(comp_names)
    comp_offset = np.zeros(n_comp, dtype=np.float64)
    comp_deg = np.zeros(n_comp, dtype=np.float64)
    comp_cliff = np.zeros(n_comp, dtype=np.float64)
    comp_cliff_start = np.zeros(n_comp, dtype=np.float64)
    for c_name, cid in comp_to_id.items():
        m = baseline.compound_models[c_name]
        comp_offset[cid] = m.base_offset_sec
        comp_deg[cid] = m.linear_deg_sec_per_lap
        comp_cliff[cid] = m.quadratic_cliff_sec
        comp_cliff_start[cid] = float(m.cliff_start_lap)

    anchor = _pick_compound_model(baseline.compound_models, "", cal.anchor_compound)
    anchor_id = comp_to_id[anchor.compound.upper()]

    # Pre-encode deterministic schedules as (n_laps, n_drv) integer matrices (-1 = no pit)
    pit_matrix = np.full((n_laps + 1, n_drv), -1, dtype=np.int16)
    init_comp = np.zeros(n_drv, dtype=np.int16)
    drv_res_arr = np.zeros(n_drv, dtype=np.float64)
    lap1_arr = np.zeros(n_drv, dtype=np.float64)
    for d_idx, drv in enumerate(drivers):
        c0 = start_compounds.get(drv, cal.anchor_compound).upper()
        init_comp[d_idx] = comp_to_id.get(c0, anchor_id)
        drv_res_arr[d_idx] = baseline.driver_residuals.get(drv, 0.0)
        lap1_arr[d_idx] = baseline.lap1_times.get(drv, cal.base_lap_time_sec + 5.0)
        for p_lap, p_comp in pit_schedules.get(drv, {}).items():
            if 1 <= p_lap <= n_laps:
                pit_matrix[p_lap, d_idx] = comp_to_id.get(p_comp.upper(), anchor_id)

    eng_pace, eng_deg, eng_ov_adj, eng_pit, temp_deg_mult, inject_sc = _engineering_modifiers(engineering)
    drv_res_arr[focus_idx] += eng_pace

    # Stochastic per-run multipliers
    deg_mult = np.clip(rng.normal(1.0, 0.08, size=(runs, n_drv)), 0.75, 1.30) * temp_deg_mult
    deg_mult[:, focus_idx] *= eng_deg
    form = rng.normal(0.0, REPLAY_PACE_DRIFT_SEC, size=(runs, n_drv))
    has_real_sc = any(v == "4" for v in baseline.lap_track_status.values()) or inject_sc is not None
    rand_sc_laps = np.zeros((runs, n_laps + 1), dtype=bool)
    if not has_real_sc and n_laps > 20 and sc_random_prob > 0.0:
        trigger = rng.random(runs) < sc_random_prob
        sc_start = rng.integers(int(n_laps * 0.2), int(n_laps * 0.8), size=runs)
        for r_idx in np.nonzero(trigger)[0]:
            s = int(sc_start[r_idx])
            rand_sc_laps[r_idx, s : min(s + 3, n_laps + 1)] = True

    dnf_risk = engineering.dnf_risk if engineering is not None else 1.0
    tyre_dnf_weight = engineering.tyre_dnf_weight if engineering is not None else 1.0
    wear = np.full(n_drv, temp_deg_mult)
    wear[focus_idx] *= eng_deg
    real_laps = np.array([baseline.laps_to_run(d) for d in drivers])
    stops_short = real_laps < n_laps
    out = np.zeros((runs, n_drv), dtype=bool)

    cum_time = np.zeros((runs, n_drv), dtype=np.float64)
    cur_comp = np.broadcast_to(init_comp, (runs, n_drv)).copy()
    tyre_age = np.ones((runs, n_drv), dtype=np.float64)

    # Lap 1
    cum_time += lap1_arr[None, :] + rng.normal(0.0, 0.35, size=(runs, n_drv))

    green_pit = float(baseline.what_if_pit_loss.green_flag_loss_sec)
    sc_pit = float(baseline.what_if_pit_loss.sc_loss_sec)
    vsc_pit = float(baseline.what_if_pit_loss.vsc_loss_sec)
    base_lap = float(cal.base_lap_time_sec)
    fuel_eff = float(cal.fuel_effect_sec_per_lap)
    track_evo = float(cal.track_evolution_sec_per_lap)
    overtake_delta = max(0.2, float(cal.overtake_delta_sec) + eng_ov_adj)

    for lap in range(2, n_laps + 1):
        status = baseline.lap_track_status.get(lap, "1")
        if inject_sc is not None and inject_sc <= lap <= inject_sc + 2:
            status = "4"
        is_sc = rand_sc_laps[:, lap] | (status == "4")
        is_vsc = status in ("6", "7")

        # Retired cars move far behind; the later they stop, the better they are classified
        p_dnf = retirement_probability(
            tyre_age,
            comp_cliff_start[cur_comp],
            wear=wear,
            risk=dnf_risk,
            tyre_weight=tyre_dnf_weight,
        )
        stops_now = ~out & np.where(stops_short, lap > real_laps, rng.random((runs, n_drv)) < p_dnf)
        out |= stops_now
        cum_time += stops_now * 1e6 * (n_laps - lap + 1)

        # Clean pace calculation vectorized across (runs, n_drv)
        fuel = (n_laps - lap) * fuel_eff
        evo = (lap - 1) * track_evo
        c_off = comp_offset[cur_comp]
        c_deg = comp_deg[cur_comp] * deg_mult
        c_cliff = comp_cliff[cur_comp]
        c_start = comp_cliff_start[cur_comp]
        cliff_age = np.maximum(0.0, tyre_age - c_start)
        lap_t = (
            base_lap
            + fuel
            + evo
            + drv_res_arr[None, :]
            + form
            + c_off
            + c_deg * (tyre_age - 1.0)
            + c_cliff * (cliff_age**2)
        )
        expected_t = lap_t.copy()
        lap_t += rng.normal(0.0, LAP_NOISE_SEC, size=(runs, n_drv))

        # SC / VSC pace penalty
        real_loss = neutral_lap_loss(
            baseline, lap, status, sc_default=28.0, vsc_default=18.0
        )
        lap_t += np.where(rand_sc_laps[:, lap], 28.0, real_loss)[:, None]

        # Pit stop application + stochastic stop jitter + 4% slow stop tail
        pit_row = pit_matrix[lap]
        pit_mask = pit_row >= 0
        # Drawn for every car on every lap, so that moving a stop leaves all other luck alone
        jitter = rng.normal(0.0, 0.45, size=(runs, n_drv))
        slow_tail = (rng.random((runs, n_drv)) < 0.04) * rng.uniform(1.5, 4.0, size=(runs, n_drv))
        if np.any(pit_mask):
            p_cols = np.nonzero(pit_mask)[0]
            base_loss = np.where(is_sc, sc_pit, vsc_pit if is_vsc else green_pit)
            lap_t[:, p_cols] += base_loss[:, None] + (jitter + slow_tail)[:, p_cols]
            if focus_idx in p_cols and eng_pit != 0.0:
                lap_t[:, focus_idx] += eng_pit
            cur_comp[:, p_cols] = pit_row[None, p_cols]
            tyre_age[:, p_cols] = 1.0

        non_pit_cols = ~pit_mask
        if np.any(non_pit_cols):
            tyre_age[:, non_pit_cols] += 1.0

        # Following and passing under green, bunching behind the safety car
        finish = cum_time + lap_t
        exempt = out | pit_mask[None, :]
        green = ~is_sc & (status == "1")
        if green.any():
            order = np.argsort(cum_time, axis=1, kind="stable")
            u = rng.random((runs, n_drv))
            followed = finish.copy()
            np.put_along_axis(
                followed,
                order,
                resolve_traffic(
                    *(
                        np.take_along_axis(x, order, axis=1)
                        for x in (cum_time, finish, expected_t, exempt)
                    ),
                    overtake_delta,
                    lambda i, chance, u=u: u[:, i] < chance,
                ),
                axis=1,
            )
            finish = np.where(green[:, None], followed, finish)
        if is_sc.any():
            finish = np.where(
                is_sc[:, None], bunch_field(finish, exempt, BUNCH_SPACING_SEC), finish
            )
        cum_time = finish

    # Rank final positions for each run (1-indexed)
    final_order = np.argsort(cum_time, axis=1)
    ranks = np.empty_like(final_order)
    ranks[np.arange(runs)[:, None], final_order] = np.arange(1, n_drv + 1)[None, :]
    retired = out[:, focus_idx]
    if stops_short[focus_idx]:  # nothing random about it: retired, or running but far behind
        retired = np.full(runs, baseline.retired_after(focus_driver) is not None)
    return ranks[:, focus_idx], retired


def run_monte_carlo(
    *,
    baseline: RaceBaselineState,
    focus_driver: str,
    start_compounds: dict[str, str],
    pit_schedules: dict[str, dict[int, str]],
    engineering: CarEngineeringSetup | None = None,
    runs: int = 1000,
    random_seed: int = 42,
    sc_random_prob: float = 0.15,
) -> MonteCarloSummary:
    """Finishing chances of the focus driver over `runs` simulated races (see `simulate_ranks`)."""
    t0 = time.perf_counter()
    focus_ranks, retired = simulate_ranks(
        baseline=baseline,
        focus_driver=focus_driver,
        start_compounds=start_compounds,
        pit_schedules=pit_schedules,
        engineering=engineering,
        runs=runs,
        random_seed=random_seed,
        sc_random_prob=sc_random_prob,
    )

    pos_probs: dict[int, float] = {}
    for p in range(1, len(baseline.drivers) + 1):
        count = int(np.sum(focus_ranks == p))
        if count > 0:
            pos_probs[p] = round(count / runs, 4)

    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return MonteCarloSummary(
        race_id=baseline.race_id,
        focus_driver=focus_driver,
        runs=runs,
        runtime_ms=runtime_ms,
        expected_finish_position=round(float(np.mean(focus_ranks)), 2),
        win_probability=round(float(np.mean(focus_ranks == 1)), 4),
        podium_probability=round(float(np.mean(focus_ranks <= 3)), 4),
        points_probability=round(float(np.mean(focus_ranks <= 10)), 4),
        dnf_probability=round(float(np.mean(retired)), 4),
        position_probabilities=pos_probs,
    )
