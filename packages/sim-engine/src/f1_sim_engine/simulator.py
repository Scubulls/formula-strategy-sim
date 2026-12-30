"""Counterfactual lap-by-lap race simulator with dirty air, overtaking, SC/VSC & reactive rivals."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import estimate_pit_losses
from f1_data_pipeline.schemas import CompoundModel, PitLossEstimate, RaceCalibration
from f1_ml_models import ReactiveStrategistPolicy
from f1_sim_engine.interfaces import (
    CarEngineeringSetup,
    DriverStrategyOverride,
    GhostPositionSample,
    RaceTracePoint,
    SimulatedDriverResult,
    SimulationRequest,
    SimulationResponse,
    SimulationWarning,
    StrategyExplanation,
    StrategyOverride,
    StrategyPlanStop,
    UnchangedOutcome,
)
from f1_sim_engine.racecraft import (
    BUNCH_SPACING_SEC,
    MedianPass,
    bunch_field,
    resolve_traffic,
)
from f1_sim_engine.text import Text

# Cars that cover 90% of the distance are classified (sporting regulations)
CLASSIFIED_SHARE = 0.9


class WetRaceError(ValueError):
    """What-if and optimizer cannot answer: they know no rain, so slicks would always win."""

    def __init__(self, race_id: str) -> None:
        super().__init__(
            f"'{race_id}' was run partly on intermediate or wet tyres. What-if and optimizer only "
            "model a dry track."
        )


class RetiredDriverError(ValueError):
    """The optimizer cannot answer: the driver retired, whatever the strategy."""

    def __init__(self, driver: str, lap: int) -> None:
        super().__init__(f"{driver} retired after lap {lap}, so no strategy can be ranked.")


@dataclass
class RaceBaselineState:
    """Prepared baseline arrays and schedules extracted from real race Parquet tables."""

    race_id: str
    total_laps: int
    drivers: list[str]
    teams: dict[str, str]
    actual_finish_pos: dict[str, int]
    actual_total_sec: dict[str, float]
    actual_cum_by_lap: dict[str, dict[int, float]]
    actual_pos_by_lap: dict[str, dict[int, int]]
    actual_laps_completed: dict[str, int]
    lap1_times: dict[str, float]
    lap_track_status: dict[int, str]
    start_compounds: dict[str, str]
    pit_schedules: dict[str, dict[int, str]]
    driver_residuals: dict[str, float]
    compound_models: dict[str, CompoundModel]
    available_compounds: list[str]
    calibration: RaceCalibration
    driver_calibration_shift: dict[str, float] = field(default_factory=dict)
    # Seconds the field really lost on each SC/VSC lap; laps without enough data are left out
    neutral_loss_by_lap: dict[int, float] = field(default_factory=dict)
    # Most of the field was on intermediates or wets on some lap after the first
    wet_race: bool = False
    # Whether each car was still running when the winner finished, where the session clock tells
    running_at_flag: dict[str, bool] = field(default_factory=dict)
    # Pit losses from all the laps given. Only for what-ifs of finished races: a forecast must use
    # `calibration`, which knows no later laps. (Stored calibrations may predate a fix here.)
    observed_pit_loss: PitLossEstimate | None = None

    @property
    def what_if_pit_loss(self) -> PitLossEstimate:
        return self.observed_pit_loss or self.calibration.pit_loss

    def retired_after(self, driver: str) -> int | None:
        """Last lap of a car that retired, or None if it was running at the flag.

        The session clock decides. Without one, a car short of the classified distance retired.
        """
        laps = self.actual_laps_completed.get(driver, self.total_laps)
        short = laps < CLASSIFIED_SHARE * self.total_laps
        return None if self.running_at_flag.get(driver, not short) else laps

    def laps_to_run(self, driver: str) -> int:
        """Laps a car covers in every simulation, whatever its strategy.

        A real retirement or a long repair is not a matter of strategy, so those cars stop at
        their real distance. Every other car runs the full distance: a lapped car only stops
        early because the winner has finished, which must not change its place against edited cars.
        """
        laps = self.actual_laps_completed.get(driver, self.total_laps)
        if self.retired_after(driver) is not None or laps < CLASSIFIED_SHARE * self.total_laps:
            return laps
        return self.total_laps


def _compound_delta(model: CompoundModel, tyre_age: int) -> float:
    age = max(tyre_age, 1)
    lin = model.linear_deg_sec_per_lap * (age - 1)
    cliff_age = max(0, age - model.cliff_start_lap)
    quad = model.quadratic_cliff_sec * (cliff_age**2)
    return float(model.base_offset_sec + lin + quad)


def _pick_compound_model(
    models: dict[str, CompoundModel], compound: str, anchor: str
) -> CompoundModel:
    comp = compound.upper().strip()
    if comp in models:
        return models[comp]
    if anchor in models:
        return models[anchor]
    return next(iter(models.values()))


def _fill_missing_lap_times(ddf: pd.DataFrame) -> pd.Series:
    """One driver's lap times, with gaps filled from consecutive lap start times."""
    times = ddf["LapTimeSeconds"].copy()
    if "LapStartSeconds" not in ddf.columns:
        return times
    starts = pd.to_numeric(ddf["LapStartSeconds"], errors="coerce")
    consecutive = ddf["LapNumber"].shift(-1) == ddf["LapNumber"] + 1
    from_starts = (starts.shift(-1) - starts).where(consecutive)
    return times.fillna(from_starts.where(from_starts > 0))


def _running_at_flag(laps: pd.DataFrame, total_laps: int) -> dict[str, bool]:
    """Whether each car was still running when the winner finished.

    A running car crosses the line about once per lap, so one last seen two laps' time before the
    finish had stopped. Cars without a session clock are left out.
    """
    if "LapStartSeconds" not in laps.columns:
        return {}
    start = pd.to_numeric(laps["LapStartSeconds"], errors="coerce")
    crossed = (start + laps["LapTimeSeconds"]).fillna(start)
    timed = laps["LapTimeSeconds"].notna()
    finish = (start + laps["LapTimeSeconds"])[(laps["LapNumber"] == total_laps) & timed].min()
    if not np.isfinite(finish):
        return {}
    last_seen = crossed.groupby(laps["Driver"]).max()
    typical = float(laps["LapTimeSeconds"].median())
    return {str(d): bool(t >= finish - 2.0 * typical) for d, t in last_seen.items() if t == t}


def _observed_neutral_loss(
    laps: pd.DataFrame,
    lap_track_status: dict[int, str],
    calibration: RaceCalibration,
    comp_models: dict[str, CompoundModel],
    driver_residuals: dict[str, float],
) -> dict[int, float]:
    """Median time lost per SC/VSC lap against the calibrated green-flag pace."""
    out: dict[int, float] = {}
    for lap, status in lap_track_status.items():
        if lap < 2 or status == "1":
            continue
        losses: list[float] = []
        for _, row in laps.loc[laps["LapNumber"] == lap].iterrows():
            if bool(row.get("IsPitIn", False)) or bool(row.get("IsPitOut", False)):
                continue
            lap_time = row["LapTimeSeconds"]
            if pd.isna(lap_time) or not np.isfinite(lap_time):
                continue
            age = row.get("TyreLife", 1.0)
            model = _pick_compound_model(
                comp_models, str(row["Compound"]), calibration.anchor_compound
            )
            expected = (
                calibration.base_lap_time_sec
                + (calibration.total_laps - lap) * calibration.fuel_effect_sec_per_lap
                + (lap - 1) * calibration.track_evolution_sec_per_lap
                + _compound_delta(model, int(age) if pd.notna(age) else 1)
                + driver_residuals.get(str(row["Driver"]), 0.0)
            )
            losses.append(float(lap_time) - expected)
        if len(losses) >= 3:
            out[lap] = round(max(0.0, float(np.median(losses))), 3)
    return out


def build_race_baseline(
    *,
    calibration: RaceCalibration,
    laps_df: pd.DataFrame,
    stints_df: pd.DataFrame | None = None,
    drivers_df: pd.DataFrame | None = None,
) -> RaceBaselineState:
    """Construct baseline state from historical Parquet tables and RaceCalibration."""
    total_laps = int(calibration.total_laps)
    if total_laps <= 0 and not laps_df.empty:
        total_laps = int(pd.to_numeric(laps_df["LapNumber"], errors="coerce").max())

    work = laps_df.copy()
    work["Driver"] = work["Driver"].astype(str).str.upper().str.strip()
    work["LapNumber"] = pd.to_numeric(work["LapNumber"], errors="coerce").fillna(0).astype(int)
    work["LapTimeSeconds"] = pd.to_numeric(work["LapTimeSeconds"], errors="coerce")
    work["Compound"] = work.get("Compound", "MEDIUM").astype(str).str.upper().str.strip()
    work["Position"] = pd.to_numeric(work.get("Position", np.nan), errors="coerce")
    work["TrackStatus"] = work.get("TrackStatus", "1").astype(str).str.strip()

    comp_models = {c.compound.upper(): c for c in calibration.compounds}
    if not comp_models:
        raise ValueError(f"Calibration for '{calibration.race_id}' has no compound models.")
    available_compounds = list(comp_models.keys())

    # Active drivers sorted by actual finishing position if available
    teams: dict[str, str] = {}
    actual_finish_pos: dict[str, int] = {}
    if drivers_df is not None and not drivers_df.empty:
        for _, r in drivers_df.iterrows():
            drv = str(r.get("driver", "")).upper().strip()
            if not drv:
                continue
            teams[drv] = str(r.get("team", "") or "")
            fp = r.get("finish_position")
            if pd.notna(fp):
                actual_finish_pos[drv] = int(fp)

    observed_drivers = sorted(work["Driver"].unique().tolist())
    drivers = sorted(
        observed_drivers,
        key=lambda d: (actual_finish_pos.get(d, 99), d),
    )

    # Extract race-level TrackStatus per lap (mode / priority SC > VSC > Green)
    lap_track_status: dict[int, str] = {}
    for lap_num in range(1, total_laps + 1):
        sub = work.loc[work["LapNumber"] == lap_num, "TrackStatus"]
        if sub.empty:
            lap_track_status[lap_num] = "1"
            continue
        joined = "|".join(sub.tolist())
        if "4" in joined:
            lap_track_status[lap_num] = "4"
        elif "6" in joined or "7" in joined:
            lap_track_status[lap_num] = "6"
        else:
            lap_track_status[lap_num] = "1"

    residual_map = {r.driver.upper(): float(r.pace_offset_sec) for r in calibration.driver_residuals}
    mean_resid = float(np.mean(list(residual_map.values()))) if residual_map else 0.0

    # Extract actual pit schedules, start compounds, lap-1 times, and cumulative times
    start_compounds: dict[str, str] = {}
    pit_schedules: dict[str, dict[int, str]] = {}
    lap1_times: dict[str, float] = {}
    actual_cum_by_lap: dict[str, dict[int, float]] = {}
    actual_pos_by_lap: dict[str, dict[int, int]] = {}
    actual_total_sec: dict[str, float] = {}
    actual_laps_completed: dict[str, int] = {}

    for drv in drivers:
        ddf = work.loc[work["Driver"] == drv].sort_values("LapNumber")
        if drv not in teams and "Team" in ddf.columns and not ddf.empty:
            teams[drv] = str(ddf["Team"].iloc[0])

        valid_laps = ddf.loc[ddf["LapTimeSeconds"].notna() & np.isfinite(ddf["LapTimeSeconds"])]
        actual_laps_completed[drv] = int(ddf["LapNumber"].max()) if not ddf.empty else 0

        # Cumulative actual elapsed time
        lap_seconds = _fill_missing_lap_times(ddf)
        cum_map: dict[int, float] = {}
        pos_map: dict[int, int] = {}
        running = 0.0
        for idx, row in ddf.iterrows():
            lnum = int(row["LapNumber"])
            lt = lap_seconds.loc[idx]
            pos_val = row["Position"]
            if pd.notna(pos_val):
                pos_map[lnum] = int(pos_val)
            if pd.notna(lt) and np.isfinite(lt):
                running += float(lt)
                cum_map[lnum] = running
        actual_cum_by_lap[drv] = cum_map
        actual_pos_by_lap[drv] = pos_map
        if running > 0.0:
            actual_total_sec[drv] = running

        # Lap 1 time (use actual lap 1 if realistic, else calibrated baseline + slight launch offset)
        l1_row = valid_laps.loc[valid_laps["LapNumber"] == 1]
        if not l1_row.empty and 40.0 < float(l1_row["LapTimeSeconds"].iloc[0]) < 160.0:
            lap1_times[drv] = float(l1_row["LapTimeSeconds"].iloc[0])
        else:
            pos_est = actual_finish_pos.get(drv, 10)
            lap1_times[drv] = (
                calibration.base_lap_time_sec
                + total_laps * calibration.fuel_effect_sec_per_lap
                + 4.5
                + 0.25 * pos_est
            )

        # Start compound & pit stop schedule from stints_df (preferred) or laps_df
        drv_pits: dict[int, str] = {}
        if stints_df is not None and not stints_df.empty:
            sdf = stints_df.loc[stints_df["Driver"].astype(str).str.upper() == drv].sort_values(
                "Stint"
            )
            if not sdf.empty:
                c0 = str(sdf.iloc[0]["Compound"]).upper().strip()
                start_compounds[drv] = c0 if c0 in comp_models else calibration.anchor_compound
                for i in range(1, len(sdf)):
                    pit_lap = int(sdf.iloc[i]["StartLap"]) - 1
                    new_comp = str(sdf.iloc[i]["Compound"]).upper().strip()
                    if 1 <= pit_lap < total_laps:
                        drv_pits[pit_lap] = (
                            new_comp if new_comp in comp_models else calibration.anchor_compound
                        )
        if drv not in start_compounds:
            c0 = str(ddf["Compound"].iloc[0]).upper().strip() if not ddf.empty else ""
            start_compounds[drv] = c0 if c0 in comp_models else calibration.anchor_compound
            if "IsPitIn" in ddf.columns:
                pit_rows = ddf.loc[ddf["IsPitIn"].fillna(False).astype(bool)]
                for _, prow in pit_rows.iterrows():
                    plap = int(prow["LapNumber"])
                    nxt = ddf.loc[ddf["LapNumber"] == plap + 1]
                    if not nxt.empty and 1 <= plap < total_laps:
                        nc = str(nxt["Compound"].iloc[0]).upper().strip()
                        drv_pits[plap] = nc if nc in comp_models else calibration.anchor_compound
        pit_schedules[drv] = drv_pits

    wets = work["Compound"].isin(["INTERMEDIATE", "WET"]).groupby(work["LapNumber"]).mean()

    # If finish positions missing (e.g. synthetic test), infer from actual total time
    if not actual_finish_pos:
        ranked = sorted(
            drivers,
            key=lambda d: (-actual_laps_completed.get(d, 0), actual_total_sec.get(d, 1e9)),
        )
        actual_finish_pos = {d: i + 1 for i, d in enumerate(ranked)}

    # Keep only drivers who have a valid residual or assign mean residual
    driver_residuals = {d: residual_map.get(d, mean_resid) for d in drivers}

    return RaceBaselineState(
        race_id=calibration.race_id,
        total_laps=total_laps,
        drivers=drivers,
        teams=teams,
        actual_finish_pos=actual_finish_pos,
        actual_total_sec=actual_total_sec,
        actual_cum_by_lap=actual_cum_by_lap,
        actual_pos_by_lap=actual_pos_by_lap,
        actual_laps_completed=actual_laps_completed,
        lap1_times=lap1_times,
        lap_track_status=lap_track_status,
        start_compounds=start_compounds,
        pit_schedules=pit_schedules,
        driver_residuals=driver_residuals,
        compound_models=comp_models,
        available_compounds=available_compounds,
        calibration=calibration,
        neutral_loss_by_lap=_observed_neutral_loss(
            work, lap_track_status, calibration, comp_models, driver_residuals
        ),
        # Lap 1 is taken from the real race, so wet tyres on that lap alone do no harm
        wet_race=bool((wets[wets.index >= 2] >= 0.5).any()),
        running_at_flag=_running_at_flag(work, total_laps),
        observed_pit_loss=estimate_pit_losses(work),
    )


def neutral_lap_loss(
    baseline: RaceBaselineState, lap: int, status: str, *, sc_default: float, vsc_default: float
) -> float:
    """Seconds lost on a lap: what the race really showed, else the default for its flag."""
    if status not in ("4", "6", "7"):
        return 0.0
    default = sc_default if status == "4" else vsc_default
    if status != baseline.lap_track_status.get(lap):
        return default  # injected by the user, not part of the real race
    return baseline.neutral_loss_by_lap.get(lap, default)


def _replaced_stop(schedule: dict[int, str], pit_lap: int) -> int | None:
    """The stop a single-stop edit moves: the nearest one within 6 laps."""
    nearest = [lp for lp in schedule if abs(lp - pit_lap) <= 6]
    return min(nearest, key=lambda lp: abs(lp - pit_lap)) if nearest else None


def apply_overrides_to_schedules(
    baseline: RaceBaselineState,
    overrides: list[StrategyOverride],
    strategy_plans: list[DriverStrategyOverride],
) -> tuple[dict[str, str], dict[str, dict[int, str]], set[str]]:
    """Return modified (start_compounds, pit_schedules, overridden_drivers) copies.

    Sending a driver's real strategy again is no change, so that driver is not `overridden`.
    """
    starts = dict(baseline.start_compounds)
    schedules = {d: dict(s) for d, s in baseline.pit_schedules.items()}
    overridden: set[str] = set()

    for plan in strategy_plans:
        drv = plan.driver.upper().strip()
        if drv not in schedules:
            continue
        if plan.start_compound:
            starts[drv] = plan.start_compound.upper().strip()
        schedules[drv] = {
            int(stop.pit_lap): stop.compound.upper().strip()
            for stop in sorted(plan.stops, key=lambda s: s.pit_lap)
            if 1 <= stop.pit_lap < baseline.total_laps
        }

    for ov in overrides:
        drv = ov.driver.upper().strip()
        if drv not in schedules:
            continue
        drv_sched = schedules[drv]
        # Replace nearest existing stop within ±6 laps (so "lap 39 Medium instead of Hard"
        # replaces the actual stop cleanly instead of creating an extra unintended pit stop!)
        old_lap = _replaced_stop(drv_sched, ov.pit_lap)
        if old_lap is not None:
            del drv_sched[old_lap]
        if 1 <= ov.pit_lap < baseline.total_laps:
            drv_sched[int(ov.pit_lap)] = ov.new_compound.upper().strip()

    def driven(start: str, stops: dict[int, str]) -> tuple[str, dict[int, str]]:
        """The strategy as the simulators run it: unknown tyres act as the anchor compound."""
        known, anchor = baseline.compound_models, baseline.calibration.anchor_compound
        return (
            start if start in known else anchor,
            {lap: c if c in known else anchor for lap, c in stops.items()},
        )

    for drv, stops in schedules.items():
        real = driven(baseline.start_compounds[drv], baseline.pit_schedules[drv])
        if driven(starts[drv], stops) != real:
            overridden.add(drv)
    return starts, schedules, overridden


def _request_warnings(
    baseline: RaceBaselineState,
    overrides: list[StrategyOverride],
    strategy_plans: list[DriverStrategyOverride],
    starts: dict[str, str],
    schedules: dict[str, dict[int, str]],
) -> list[SimulationWarning]:
    """What the simulation does not honour in the drivers' requested strategies."""
    found: list[SimulationWarning] = []

    def warn(code: str, lap: int | None = None, compound: str | None = None) -> None:
        warning = SimulationWarning(code=code, lap=lap, compound=compound)
        if warning not in found:
            found.append(warning)

    asked = {x.driver.upper().strip(): None for x in [*strategy_plans, *overrides]}
    # Edits build on the plan, so replay them in the same order
    current = {d: dict(s) for d, s in baseline.pit_schedules.items()}
    entered: set[tuple[str, int]] = set()
    for plan in strategy_plans:
        drv = plan.driver.upper().strip()
        if drv in current:
            current[drv] = {}
            for stop in plan.stops:
                # One stop per lap: the last one entered counts
                if stop.pit_lap in current[drv]:
                    warn("stop_replaced", stop.pit_lap, current[drv][stop.pit_lap])
                current[drv][stop.pit_lap] = stop.compound
                entered.add((drv, stop.pit_lap))
    for ov in overrides:
        drv = ov.driver.upper().strip()
        schedule = current.get(drv)
        if schedule is None:
            continue
        old_lap = _replaced_stop(schedule, ov.pit_lap)
        if old_lap is not None:
            old_compound = schedule.pop(old_lap)
            # Another tyre on a real stop's lap is what the user asked for, not a surprise
            if old_lap != ov.pit_lap or (drv, old_lap) in entered:
                warn("stop_replaced", old_lap, old_compound)
        schedule[ov.pit_lap] = ov.new_compound
        entered.add((drv, ov.pit_lap))

    for drv in asked:
        if drv not in schedules:
            continue
        retired = baseline.retired_after(drv)
        if retired is not None:
            warn("driver_retired", retired)
        if 1 in schedules[drv]:
            warn("lap1_stop_ignored", 1, schedules[drv][1])
        run = {lap: c for lap, c in schedules[drv].items() if lap > 1}
        if starts[drv] not in baseline.compound_models:
            warn("compound_not_used_in_race", None, starts[drv])
        for lap, compound in sorted(run.items()):
            if compound not in baseline.compound_models:
                warn("compound_not_used_in_race", lap, compound)
        # The rule binds finishers only
        if retired is None and len({starts[drv], *run.values()}) < 2:
            warn("one_compound", None, starts[drv])
    return found


class CounterfactualRaceSimulator:
    """Deterministic lap-by-lap F1 strategy simulator with dirty air and overtaking."""

    def __init__(
        self,
        baseline: RaceBaselineState,
        *,
        sc_pace_penalty_sec: float = 28.0,
        vsc_pace_penalty_sec: float = 18.0,
    ) -> None:
        self.baseline = baseline
        self.sc_pace_penalty_sec = sc_pace_penalty_sec
        self.vsc_pace_penalty_sec = vsc_pace_penalty_sec
        self.reactive_policy = ReactiveStrategistPolicy()
        self._unchanged_results: dict[
            tuple[int | None, float], tuple[dict[str, SimulatedDriverResult], dict[str, tuple[float, float, float]]]
        ] = {}
        self._parts: dict[str, tuple[float, float, float]] = {}

    def _clean_lap_time(
        self,
        driver: str,
        lap: int,
        compound: str,
        tyre_age: int,
        pace_adj_sec: float = 0.0,
        deg_mult: float = 1.0,
    ) -> float:
        cal = self.baseline.calibration
        model = _pick_compound_model(self.baseline.compound_models, compound, cal.anchor_compound)
        fuel = (self.baseline.total_laps - lap) * cal.fuel_effect_sec_per_lap
        evo = (lap - 1) * cal.track_evolution_sec_per_lap
        tyre = _compound_delta(model, tyre_age) * deg_mult
        drv = self.baseline.driver_residuals.get(driver, 0.0)
        return float(cal.base_lap_time_sec + fuel + evo + tyre + drv + pace_adj_sec)

    def _pit_loss(self, track_status: str) -> float:
        pl = self.baseline.what_if_pit_loss
        if track_status == "4":
            return float(pl.sc_loss_sec)
        if track_status in ("6", "7"):
            return float(pl.vsc_loss_sec)
        return float(pl.green_flag_loss_sec)

    def _unchanged_race(
        self, race_wide: CarEngineeringSetup
    ) -> tuple[dict[str, SimulatedDriverResult], dict[str, tuple[float, float, float]]]:
        """The race with every real strategy, the reference for "what changed", and its time parts.

        `race_wide` are the settings that hit every car, such as an extra safety car: they are
        part of the reference, not an effect of the strategy.
        """
        key = (race_wide.inject_sc_lap, race_wide.track_temp_offset_c)
        if key not in self._unchanged_results:
            run = self.simulate_deterministic(engineering=race_wide, _compare=False)
            self._unchanged_results[key] = (
                {r.driver: r for r in run.deterministic_results},
                self._parts,
            )
        return self._unchanged_results[key]

    @staticmethod
    def _explain(
        total: float,
        parts: tuple[float, float, float],
        reference: tuple[float, float, float],
    ) -> StrategyExplanation | None:
        """Split a time difference into its causes; None when nothing changed."""
        tyre, pit, traffic = (
            round(new - old, 3) + 0.0 for new, old in zip(parts, reference, strict=True)
        )
        other = round(total - tyre - pit - traffic, 3) + 0.0
        causes = {"tyre": tyre, "pit": pit, "traffic": traffic, "other": other}
        if not any(causes.values()):
            return None
        return StrategyExplanation(
            tyre_delta_sec=tyre,
            pit_delta_sec=pit,
            traffic_delta_sec=traffic,
            other_delta_sec=other,
            total_delta_sec=total,
            main_cause=max(causes, key=lambda c: abs(causes[c])),
        )

    def simulate_deterministic(
        self,
        *,
        focus_driver: str | None = None,
        overrides: list[StrategyOverride] | None = None,
        strategy_plans: list[DriverStrategyOverride] | None = None,
        engineering: CarEngineeringSetup | None = None,
        reactive_rivals: bool = False,
        include_monte_carlo: bool = False,
        monte_carlo_runs: int = 1000,
        random_seed: int = 42,
        _compare: bool = True,
    ) -> SimulationResponse:
        t0 = time.perf_counter()
        b = self.baseline
        # The replay of the real race (`_compare` off) is fine: it needs no comparison of tyres
        if _compare and b.wet_race:
            raise WetRaceError(b.race_id)
        cal = b.calibration
        eng = engineering or CarEngineeringSetup()
        ov_list = overrides or []
        plan_list = strategy_plans or []
        starts, schedules, overridden = apply_overrides_to_schedules(b, ov_list, plan_list)
        warnings = _request_warnings(b, ov_list, plan_list, starts, schedules)
        asked = [x.driver.upper().strip() for x in [*plan_list, *ov_list]]

        focus = (
            focus_driver.upper().strip()
            if focus_driver
            else (asked[0] if asked else b.drivers[0])
        )
        if focus not in b.drivers:
            focus = b.drivers[0]

        eng_pace = 0.0
        eng_deg = 1.0
        eng_ov_adj = 0.0
        if eng.aero_trim == "high":
            eng_pace -= 0.14
            eng_deg *= 0.88
            eng_ov_adj += 0.18
        elif eng.aero_trim == "low":
            eng_pace += 0.10
            eng_deg *= 1.10
            eng_ov_adj -= 0.22
        if eng.push_mode == "attack":
            eng_pace -= 0.22
            eng_deg *= 1.22
        elif eng.push_mode == "conserve":
            eng_pace += 0.18
            eng_deg *= 0.80
        eng_pace += (eng.fuel_load_kg - 105.0) * 0.032
        temp_deg_mult = max(0.70, 1.0 + eng.track_temp_offset_c * 0.015)
        effective_overtake_delta = max(0.2, cal.overtake_delta_sec + eng_ov_adj)

        n_laps = b.total_laps
        cum_time: dict[str, float] = {d: 0.0 for d in b.drivers}
        cur_comp: dict[str, str] = dict(starts)
        tyre_age: dict[str, int] = {d: 1 for d in b.drivers}
        used_comps: dict[str, set[str]] = {d: {starts[d]} for d in b.drivers}
        traffic_loss: dict[str, float] = {d: 0.0 for d in b.drivers}
        # Seconds from tyres, pit stops and traffic (losses and gains), to explain a difference
        tyre_part = dict(traffic_loss)
        pit_part = dict(traffic_loss)
        traffic_part = dict(traffic_loss)
        lap_times_hist: dict[str, list[float]] = {d: [] for d in b.drivers}
        cum_hist: dict[str, list[float]] = {d: [] for d in b.drivers}
        pos_hist: dict[str, list[int]] = {d: [] for d in b.drivers}
        comp_hist: dict[str, list[str]] = {d: [] for d in b.drivers}
        pit_hist: dict[str, list[bool]] = {d: [] for d in b.drivers}
        executed_stops: dict[str, list[StrategyPlanStop]] = {d: [] for d in b.drivers}
        rival_reactions: list[str] = []

        last_lap = {d: b.laps_to_run(d) for d in b.drivers}
        overridden_just_pitted_time: dict[str, float] = {}
        median_pass = MedianPass()

        for lap in range(1, n_laps + 1):
            status = b.lap_track_status.get(lap, "1")
            if eng.inject_sc_lap is not None and eng.inject_sc_lap <= lap <= eng.inject_sc_lap + 2:
                status = "4"
            active = [d for d in b.drivers if lap <= last_lap[d]]
            if not active:
                continue

            # Sort active drivers by track order entering this lap
            order = list(active) if lap == 1 else sorted(active, key=lambda d: cum_time[d])

            new_cum: dict[str, float] = {}
            new_lap_t: dict[str, float] = {}
            pitted_this_lap: dict[str, bool] = {}
            pace: dict[str, float] = {}

            # Reactive rival defensive check (1 lap after an overridden driver pitted)
            if reactive_rivals and overridden_just_pitted_time and status == "1":
                for d in order:
                    if d in overridden:
                        continue
                    # Already scheduled to pit soon? skip
                    upcoming = [lp for lp in schedules[d] if lap <= lp <= lap + 3]
                    if upcoming:
                        continue
                    for _ov_drv, ov_gap_ref in list(overridden_just_pitted_time.items()):
                        gap = cum_time[d] - ov_gap_ref
                        decision = self.reactive_policy.choose_action(
                            current_lap=lap,
                            total_laps=n_laps,
                            tyre_age=tyre_age[d],
                            current_compound=cur_comp[d],
                            used_compounds=used_comps[d],
                            available_compounds=b.available_compounds,
                            opponent_just_pitted=True,
                            gap_to_opponent_sec=gap,
                        )
                        if decision.action == "PIT" and decision.compound:
                            schedules[d][lap] = decision.compound
                            rival_reactions.append(f"{d}: {decision.reason}")
                            break
                overridden_just_pitted_time.clear()

            # Raw lap times before traffic interaction
            for d in order:
                if lap == 1:
                    raw_t = b.lap1_times[d]
                    pit_now = False
                else:
                    pit_comp = schedules[d].get(lap)
                    pit_now = pit_comp is not None
                    deg_mult = temp_deg_mult * (eng_deg if d == focus else 1.0)
                    model = _pick_compound_model(
                        b.compound_models, cur_comp[d], cal.anchor_compound
                    )
                    tyre_part[d] += _compound_delta(model, tyre_age[d]) * deg_mult
                    pace[d] = raw_t = self._clean_lap_time(
                        d,
                        lap,
                        cur_comp[d],
                        tyre_age[d],
                        pace_adj_sec=eng_pace if d == focus else 0.0,
                        deg_mult=deg_mult,
                    )
                    raw_t += neutral_lap_loss(
                        b,
                        lap,
                        status,
                        sc_default=self.sc_pace_penalty_sec,
                        vsc_default=self.vsc_pace_penalty_sec,
                    )
                    if pit_now and pit_comp:
                        stop = self._pit_loss(status) + (eng.pit_crew_delta_sec if d == focus else 0.0)
                        raw_t += stop
                        pit_part[d] += stop
                        cur_comp[d] = pit_comp
                        used_comps[d].add(pit_comp)
                        tyre_age[d] = 1
                        executed_stops[d].append(
                            StrategyPlanStop(pit_lap=lap, compound=pit_comp)
                        )
                        if d in overridden:
                            overridden_just_pitted_time[d] = cum_time[d] + raw_t
                    else:
                        tyre_age[d] += 1

                pitted_this_lap[d] = pit_now
                new_lap_t[d] = raw_t
                new_cum[d] = cum_time[d] + raw_t

            # Following and passing under green, bunching behind the safety car
            if lap >= 2 and status in ("1", "4"):
                exempt = [pitted_this_lap[d] for d in order]
                start = np.array([[cum_time[d] for d in order]])
                finish = np.array([[new_cum[d] for d in order]])
                if status == "1":
                    median_pass.new_lap(order, exempt)
                    finish = resolve_traffic(
                        start,
                        finish,
                        np.array([[pace[d] for d in order]]),
                        np.array([exempt]),
                        effective_overtake_delta,
                        median_pass,
                    )
                else:
                    finish = bunch_field(finish, np.array([exempt]), BUNCH_SPACING_SEC)
                for d, t_end in zip(order, finish[0], strict=True):
                    lost = float(t_end) - new_cum[d]
                    if status == "1":
                        traffic_loss[d] += max(0.0, lost)
                        traffic_part[d] += lost
                        new_lap_t[d] += lost
                    new_cum[d] = float(t_end)

            # Update cumulative times & record histories
            for d in order:
                cum_time[d] = new_cum[d]
                lap_times_hist[d].append(round(new_lap_t[d], 3))
                cum_hist[d].append(round(new_cum[d], 3))
                comp_hist[d].append(cur_comp[d])
                pit_hist[d].append(pitted_this_lap[d])

            ranked_lap = sorted(order, key=lambda d: cum_time[d])
            for pos_i, d in enumerate(ranked_lap, start=1):
                pos_hist[d].append(pos_i)

        # Final classification (most laps completed, then lowest total time)
        final_order = sorted(
            b.drivers,
            key=lambda d: (-len(cum_hist[d]), cum_time[d]),
        )
        sim_pos = {d: i + 1 for i, d in enumerate(final_order)}

        parts = {d: (tyre_part[d], pit_part[d], traffic_part[d]) for d in b.drivers}
        race_wide = CarEngineeringSetup(
            track_temp_offset_c=eng.track_temp_offset_c,
            inject_sc_lap=eng.inject_sc_lap,
            dnf_risk=eng.dnf_risk,
            tyre_dnf_weight=eng.tyre_dnf_weight,
        )
        unchanged, unchanged_parts = self._unchanged_race(race_wide) if _compare else ({}, {})
        self._parts = parts

        det_results: list[SimulatedDriverResult] = []
        for d in final_order:
            act_tot = b.actual_total_sec.get(d)
            sim_tot = cum_time[d]
            # Lapped cars covered fewer laps in reality: compare over those
            real_laps = b.actual_laps_completed.get(d, n_laps)
            delta = (
                round(cum_hist[d][real_laps - 1] - act_tot, 3)
                if act_tot is not None and 1 <= real_laps <= len(cum_hist[d])
                else None
            )
            ref = unchanged.get(d)
            same_distance = ref is not None and len(ref.lap_times_sec) == len(cum_hist[d])
            det_results.append(
                SimulatedDriverResult(
                    driver=d,
                    team=b.teams.get(d, ""),
                    actual_finish_position=b.actual_finish_pos.get(d),
                    simulated_finish_position=sim_pos[d],
                    total_race_time_sec=round(sim_tot, 3),
                    delta_vs_actual_sec=delta,
                    baseline_finish_position=ref.simulated_finish_position if ref else None,
                    delta_vs_baseline_sec=(
                        round(round(sim_tot, 3) - ref.total_race_time_sec, 3) + 0.0
                        if ref is not None and same_distance
                        else None
                    ),
                    traffic_loss_sec=round(traffic_loss[d], 3),
                    pit_stops=executed_stops[d],
                    lap_times_sec=lap_times_hist[d],
                    cum_times_sec=cum_hist[d],
                )
            )

        # Build Race Trace (gap relative to fixed reference pace = base + 1.0s)
        ref_pace = cal.base_lap_time_sec + 1.5
        race_trace: list[RaceTracePoint] = []
        ghost_samples: list[GhostPositionSample] = []
        focus_act_cum = b.actual_cum_by_lap.get(focus, {})
        focus_act_pos = b.actual_pos_by_lap.get(focus, {})
        # Draw the simulation as "real race + effect of the changes", so that the model's own
        # drift does not show up as time won or lost by the strategy.
        focus_ref = unchanged.get(focus)
        ref_cum_hist = focus_ref.cum_times_sec if focus_ref else []
        change = 0.0
        drift = 0.0
        for idx in range(len(cum_hist[focus])):
            lap = idx + 1
            ref_cum = lap * ref_pace
            act_c = focus_act_cum.get(lap)
            raw_c = cum_hist[focus][idx]
            if idx < len(ref_cum_hist):
                change = raw_c - ref_cum_hist[idx]
                if act_c is not None:
                    drift = ref_cum_hist[idx] - act_c
            sim_c = raw_c - drift
            race_trace.append(
                RaceTracePoint(
                    lap=lap,
                    actual_gap_sec=round(ref_cum - act_c, 3) if act_c is not None else None,
                    simulated_gap_sec=round(ref_cum - sim_c, 3),
                    actual_pos=focus_act_pos.get(lap),
                    simulated_pos=pos_hist[focus][idx],
                    compound=comp_hist[focus][idx],
                    pit_this_lap=pit_hist[focus][idx],
                )
            )
            ghost_samples.append(
                GhostPositionSample(
                    lap=lap,
                    driver=focus,
                    actual_cum_sec=round(act_c, 3) if act_c is not None else None,
                    simulated_cum_sec=round(sim_c, 3),
                    delta_sec=round(change, 3),
                )
            )

        mc_summary = None
        mc_unchanged = None
        if include_monte_carlo:
            from f1_sim_engine.monte_carlo import run_monte_carlo

            if _compare:
                mc_unchanged = run_monte_carlo(
                    baseline=b,
                    focus_driver=focus,
                    start_compounds=b.start_compounds,
                    pit_schedules=b.pit_schedules,
                    engineering=race_wide,
                    runs=monte_carlo_runs,
                    random_seed=random_seed,
                )
            mc_summary = run_monte_carlo(
                baseline=b,
                focus_driver=focus,
                start_compounds=starts,
                pit_schedules=schedules,
                engineering=eng,
                runs=monte_carlo_runs,
                random_seed=random_seed,
            )

        focus_res = next(r for r in det_results if r.driver == focus)
        unchanged_focus = None
        if focus in unchanged:
            unchanged_focus = UnchangedOutcome(
                finish_pos=unchanged[focus].simulated_finish_position
            )
            if mc_unchanged is not None:
                unchanged_focus.expected_pos = mc_unchanged.expected_finish_position
                unchanged_focus.win_prob = mc_unchanged.win_probability
                unchanged_focus.podium_prob = mc_unchanged.podium_probability
                unchanged_focus.points_prob = mc_unchanged.points_probability
        notes = [
            Text(
                f"{focus}: Değişikliksiz simülasyon P{focus_res.baseline_finish_position or '?'}"
                f" → Bu senaryo P{focus_res.simulated_finish_position}"
                f" (gerçek yarış P{focus_res.actual_finish_position or '?'})",
                f"{focus}: Unchanged simulation P{focus_res.baseline_finish_position or '?'}"
                f" → This scenario P{focus_res.simulated_finish_position}"
                f" (real race P{focus_res.actual_finish_position or '?'})",
            )
        ]
        if focus_res.delta_vs_baseline_sec is not None:
            if abs(focus_res.delta_vs_baseline_sec) < 0.005:
                notes.append(
                    Text(
                        "Değişikliğin yarış süresine etkisi yok",
                        "The change has no effect on race time",
                    )
                )
            else:
                delta = f"{focus_res.delta_vs_baseline_sec:+.2f}s"
                gained = focus_res.delta_vs_baseline_sec < 0
                notes.append(
                    Text(
                        f"Değişikliğin etkisi: {delta} ({'daha hızlı' if gained else 'daha yavaş'})",
                        f"Effect of the change: {delta} ({'faster' if gained else 'slower'})",
                    )
                )
        if focus_res.traffic_loss_sec > 0.5:
            notes.append(
                Text(
                    f"Kirli hava / DRS treni kaybı: +{focus_res.traffic_loss_sec:.2f}s",
                    f"Dirty air / DRS train loss: +{focus_res.traffic_loss_sec:.2f}s",
                )
            )
        if eng.aero_trim != "balanced" or eng.push_mode != "balanced" or eng.fuel_load_kg != 105.0:
            notes.append(
                Text(
                    f"Ayar: Aero={eng.aero_trim}, Mod={eng.push_mode}, Yakıt={eng.fuel_load_kg:.0f}kg",
                    f"Setup: Aero={eng.aero_trim}, Mode={eng.push_mode}, Fuel={eng.fuel_load_kg:.0f}kg",
                )
            )
        if eng.pit_crew_delta_sec != 0.0:
            notes.append(
                Text(
                    f"Pit ekibi farkı: {eng.pit_crew_delta_sec:+.1f}s",
                    f"Pit crew difference: {eng.pit_crew_delta_sec:+.1f}s",
                )
            )
        if eng.inject_sc_lap is not None:
            sc_laps = f"{eng.inject_sc_lap}–{eng.inject_sc_lap + 2}"
            notes.append(
                Text(f"Özel Güvenlik Aracı: Tur {sc_laps}", f"Custom Safety Car: Laps {sc_laps}")
            )
        if rival_reactions:
            notes.append(
                Text(
                    f"{len(rival_reactions)} rakip undercut savunması tetiklendi.",
                    f"Rival undercut covers triggered: {len(rival_reactions)}.",
                )
            )

        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return SimulationResponse(
            race_id=b.race_id,
            focus_driver=focus,
            total_laps=n_laps,
            reactive_rivals=reactive_rivals,
            deterministic_results=det_results,
            race_trace=race_trace,
            ghost_samples=ghost_samples,
            monte_carlo=mc_summary,
            rival_reactions=rival_reactions,
            runtime_ms=runtime_ms,
            summary_notes=[n.tr for n in notes],
            summary_notes_en=[n.en for n in notes],
            explanation=(
                self._explain(
                    focus_res.delta_vs_baseline_sec, parts[focus], unchanged_parts[focus]
                )
                if focus_res.delta_vs_baseline_sec is not None
                else None
            ),
            unchanged=unchanged_focus,
            warnings=warnings,
        )

    def run_request(self, req: SimulationRequest) -> SimulationResponse:
        return self.simulate_deterministic(
            focus_driver=req.focus_driver,
            overrides=req.overrides,
            strategy_plans=req.strategy_plans,
            engineering=req.engineering,
            reactive_rivals=req.reactive_rivals,
            include_monte_carlo=req.monte_carlo_runs > 1,
            monte_carlo_runs=req.monte_carlo_runs,
            random_seed=req.random_seed,
        )
