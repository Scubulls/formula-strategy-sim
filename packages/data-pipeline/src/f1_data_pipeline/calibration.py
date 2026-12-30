"""Physics-based race pace, tyre degradation, and pit-lane loss calibration engine."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from f1_data_pipeline.config import get_overtake_delta_prior
from f1_data_pipeline.schemas import (
    CalibrationFitMetrics,
    CompoundModel,
    DriverPaceResidual,
    PitLossEstimate,
    RaceCalibration,
)

if TYPE_CHECKING:
    from f1_data_pipeline.history import RacePrior

DEFAULT_GREEN_PIT_LOSS_SEC = 21.5
DEFAULT_VSC_PIT_LOSS_SEC = 13.5
DEFAULT_SC_PIT_LOSS_SEC = 10.5
# Three is the smallest sample whose median one botched or double-stacked stop cannot set
MIN_NEUTRAL_STOPS = 3

# Typical (offset to MEDIUM, wear per lap) of each compound, from the compounds with plenty of
# laps in 46 races (2023-2024). They count about as much as PRIOR_LAPS real laps, so a compound
# that hardly ran stays near them instead of being guessed from a lap or two.
TYPICAL_TYRES: dict[str, tuple[float, float]] = {
    "SOFT": (0.0, 0.077),
    "MEDIUM": (0.0, 0.053),
    "HARD": (0.14, 0.046),
    "INTERMEDIATE": (1.6, 0.055),
    "WET": (3.8, 0.040),
}
PRIOR_LAPS = 40.0
PRIOR_AGE_SPREAD = 6.0


def _filter_clean_laps(df: pd.DataFrame) -> pd.DataFrame:
    """Filter clean green-flag racing laps and remove per-driver outliers."""
    work = df.copy()
    if "LapTimeSeconds" not in work.columns:
        raise ValueError("laps dataframe must include LapTimeSeconds column.")

    work["LapTimeSeconds"] = pd.to_numeric(work["LapTimeSeconds"], errors="coerce")
    work["LapNumber"] = pd.to_numeric(work["LapNumber"], errors="coerce")
    work["TyreLife"] = pd.to_numeric(work.get("TyreLife", 1.0), errors="coerce").fillna(1.0)
    work["Compound"] = work["Compound"].astype(str).str.upper().str.strip()

    valid = (
        work["LapTimeSeconds"].notna()
        & np.isfinite(work["LapTimeSeconds"])
        & (work["LapTimeSeconds"] > 40.0)
        & (work["LapNumber"] > 1)
        & work["Compound"].isin(["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET"])
    )

    if "TrackStatus" in work.columns:
        ts = work["TrackStatus"].astype(str).str.strip()
        valid &= ts.isin(["1", "", "nan", "None"])

    if "IsPitIn" in work.columns:
        valid &= ~work["IsPitIn"].fillna(False).astype(bool)

    if "IsPitOut" in work.columns:
        valid &= ~work["IsPitOut"].fillna(False).astype(bool)

    if "IsAccurate" in work.columns:
        valid &= work["IsAccurate"].fillna(True).astype(bool)

    clean = work.loc[valid].copy()
    if clean.empty:
        return clean

    # Per-driver 107% median rejection removes off-track excursions & slow traffic laps
    driver_medians = clean.groupby("Driver")["LapTimeSeconds"].transform("median")
    clean = clean.loc[clean["LapTimeSeconds"] <= driver_medians * 1.07].copy()

    # Global safety guard against extreme outlier rows
    global_median = float(clean["LapTimeSeconds"].median())
    clean = clean.loc[
        (clean["LapTimeSeconds"] >= global_median * 0.85)
        & (clean["LapTimeSeconds"] <= global_median * 1.15)
    ].copy()

    return clean.reset_index(drop=True)


def _compute_cliff_starts(
    clean: pd.DataFrame, compounds: list[str], prior: RacePrior | None = None
) -> tuple[dict[str, int], dict[str, float]]:
    """Determine median stint length and cliff onset lap for each compound."""
    cliff_starts: dict[str, int] = {}
    median_lengths: dict[str, float] = {}

    has_stint = "Stint" in clean.columns
    for comp in compounds:
        sub = clean.loc[clean["Compound"] == comp]
        if sub.empty:
            cliff_starts[comp] = 15
            median_lengths[comp] = 0.0
            continue

        if has_stint:
            lengths = sub.groupby(["Driver", "Stint"])["TyreLife"].max()
            med_len = float(lengths.median()) if len(lengths) else float(sub["TyreLife"].max())
        else:
            med_len = float(sub["TyreLife"].max())

        median_lengths[comp] = med_len
        cliff_starts[comp] = max(8, int(round(0.75 * med_len)))
        if prior is not None:
            # A tyre still in use has not shown its life yet: only finished stints count
            ended = 0
            seen = 0.0
            if has_stint:
                last = clean.groupby("Driver")["Stint"].transform("max")
                done = sub.loc[sub["Stint"] < last.loc[sub.index]]
                lengths = done.groupby(["Driver", "Stint"])["TyreLife"].max()
                ended = len(lengths)
                seen = 0.75 * float(lengths.median()) if ended else 0.0
            life = (ended * seen + prior.life_stints * prior.life[comp]) / (
                ended + prior.life_stints
            )
            cliff_starts[comp] = max(8, int(round(life)))

    return cliff_starts, median_lengths


def _neutral_flags(work: pd.DataFrame) -> dict[int, str]:
    """Laps under a safety car or VSC, as the simulators read them: any car's status counts."""
    if "TrackStatus" not in work.columns:
        return {}
    out: dict[int, str] = {}
    for lap, statuses in work.groupby("LapNumber")["TrackStatus"]:
        joined = "|".join(statuses.astype(str))
        if "4" in joined:
            out[int(lap)] = "SC"
        elif "6" in joined or "7" in joined:
            out[int(lap)] = "VSC"
    return out


def _shared_neutral_loss(
    work: pd.DataFrame, flags: dict[int, str], pace: dict[tuple[str, int], float]
) -> dict[int, float]:
    """Seconds the cars that stayed out lost on each neutralised lap, where 3 or more show it."""
    out: dict[int, float] = {}
    stayed_out = work[
        ~work["IsPitIn"].fillna(False).astype(bool) & ~work["IsPitOut"].fillna(False).astype(bool)
    ]
    for lap, rows in stayed_out[stayed_out["LapNumber"].isin(flags)].groupby("LapNumber"):
        lost = [
            t - pace[(d, int(lap))]
            for d, t in zip(rows["Driver"], rows["LapTimeSeconds"], strict=True)
            if (d, int(lap)) in pace
        ]
        if len(lost) >= 3:
            out[int(lap)] = max(0.0, float(np.median(lost)))
    return out


def estimate_pit_losses(df: pd.DataFrame, prior: RacePrior | None = None) -> PitLossEstimate:
    """Estimate Green, VSC, and SC pit-lane losses from consecutive in-lap + out-lap pairs.

    A loss is what the stop costs on top of the flag: the lap time everybody loses behind the
    safety car is not part of it, because the simulators add that to every car.
    """
    if df.empty or "IsPitIn" not in df.columns or "IsPitOut" not in df.columns:
        return PitLossEstimate(
            green_flag_loss_sec=DEFAULT_GREEN_PIT_LOSS_SEC,
            vsc_loss_sec=DEFAULT_VSC_PIT_LOSS_SEC,
            sc_loss_sec=DEFAULT_SC_PIT_LOSS_SEC,
        )

    work = df.copy()
    work["LapTimeSeconds"] = pd.to_numeric(work["LapTimeSeconds"], errors="coerce")
    work["LapNumber"] = pd.to_numeric(work["LapNumber"], errors="coerce")
    work = work.dropna(subset=["Driver", "LapNumber", "LapTimeSeconds"]).sort_values(
        ["Driver", "LapNumber"]
    )

    # Green pace of each driver around a lap, and every stop as (driver, in-lap, time lost)
    pace: dict[tuple[str, int], float] = {}
    times_by_stop: list[tuple[str, int, float]] = []
    for name, drv_df in work.groupby("Driver", sort=False):
        drv = drv_df.reset_index(drop=True)
        times = drv["LapTimeSeconds"].to_numpy(dtype=np.float64)
        laps = drv["LapNumber"].to_numpy(dtype=np.int64)
        pit_in = drv["IsPitIn"].fillna(False).astype(bool).to_numpy()
        pit_out = drv["IsPitOut"].fillna(False).astype(bool).to_numpy()
        statuses = (
            drv["TrackStatus"].astype(str).to_numpy()
            if "TrackStatus" in drv.columns
            else np.full(len(drv), "1", dtype=object)
        )

        clean_mask = (~pit_in) & (~pit_out) & (laps > 1) & np.isin(statuses, ["1", "", "nan", "None"])
        clean_laps = laps[clean_mask]
        clean_times = times[clean_mask]
        if len(clean_times) < 3:
            continue

        for i, lap in enumerate(laps):
            # Local clean baseline around the lap (±6 laps)
            near = np.abs(clean_laps - lap) <= 6
            local = clean_times[near] if int(np.sum(near)) >= 2 else clean_times
            pace[(name, int(lap))] = float(np.median(local))
            if i + 1 < len(drv) and pit_in[i] and pit_out[i + 1] and laps[i + 1] == lap + 1:
                lost = float((times[i] + times[i + 1]) - 2.0 * pace[(name, int(lap))])
                times_by_stop.append((str(name), int(lap), lost))

    flags = _neutral_flags(work)
    shared = _shared_neutral_loss(work, flags, pace)
    losses: dict[str, list[float]] = {"green": [], "VSC": [], "SC": []}
    for _, lap, lost in times_by_stop:
        # The simulators charge a stop by the flag on its in-lap
        flag = flags.get(lap, "green")
        neutral = [n for n in (lap, lap + 1) if n in flags]
        if any(n not in shared for n in neutral) or (flag == "green" and neutral):
            continue
        # Everybody drives slowly under a neutralisation: only the rest is the cost of the stop
        lost -= sum(shared[n] for n in neutral)
        # Green stops are filtered harder (wing change / very slow stop)
        low, high = (14.0, 35.0) if flag == "green" else (4.0, 45.0)
        if low <= lost <= high:
            losses[flag].append(lost)
    green_losses, vsc_losses, sc_losses = losses["green"], losses["VSC"], losses["SC"]

    green_est = (
        float(np.median(green_losses)) if green_losses else DEFAULT_GREEN_PIT_LOSS_SEC
    )
    if prior is not None:
        green_est = (
            len(green_losses) * green_est + prior.pit_stops * prior.green_pit_loss_sec
        ) / (len(green_losses) + prior.pit_stops)

    def neutral_estimate(stops: list[float], ratio: float) -> float:
        if len(stops) < MIN_NEUTRAL_STOPS:
            return round(green_est * ratio, 3)
        # The pit lane takes as long as ever while rivals lap slower, so it never costs more
        return min(green_est, float(np.median(stops)))

    vsc_est = neutral_estimate(vsc_losses, 0.63)
    sc_est = neutral_estimate(sc_losses, 0.49)

    return PitLossEstimate(
        green_flag_loss_sec=round(green_est, 3),
        vsc_loss_sec=round(vsc_est, 3),
        sc_loss_sec=round(sc_est, 3),
        observed_green_stops=len(green_losses),
        observed_vsc_stops=len(vsc_losses),
        observed_sc_stops=len(sc_losses),
    )


def calibrate_race(
    laps_df: pd.DataFrame,
    race_id: str,
    year: int,
    gp: str,
    session_type: str = "R",
    fuel_effect_sec_per_lap: float = 0.055,
    overtake_delta_sec: float | None = None,
    prior: RacePrior | None = None,
) -> RaceCalibration:
    """Calibrate lap-time decomposition model from race lap data using robust least squares.

    `prior` holds expectations from earlier races, for a race of which few laps are known.
    """
    total_lap_count = int(len(laps_df))
    total_laps = int(
        pd.to_numeric(laps_df["LapNumber"], errors="coerce").max()
    ) if total_lap_count else 0

    clean = _filter_clean_laps(laps_df)
    if len(clean) < 10:
        raise ValueError(
            f"Insufficient clean racing laps ({len(clean)}) to calibrate race '{race_id}'."
        )

    drivers = sorted(clean["Driver"].astype(str).unique().tolist())
    driver_to_idx = {d: i for i, d in enumerate(drivers)}

    comp_counts = clean["Compound"].value_counts()
    compounds = comp_counts.index.tolist()
    anchor_compound = "MEDIUM" if "MEDIUM" in compounds else compounds[0]
    other_compounds = [c for c in compounds if c != anchor_compound]
    comp_to_idx = {c: i for i, c in enumerate(other_compounds)}

    cliff_starts, median_lengths = _compute_cliff_starts(clean, compounds, prior)

    lap_nums = clean["LapNumber"].to_numpy(dtype=np.float64)
    tyre_life = np.maximum(clean["TyreLife"].to_numpy(dtype=np.float64), 1.0)
    lap_times = clean["LapTimeSeconds"].to_numpy(dtype=np.float64)

    # Remove fuel burn physical prior upfront to avoid collinearity with track evolution
    fuel_delta = (float(total_laps) - lap_nums) * fuel_effect_sec_per_lap
    y_fuel_corr = lap_times - fuel_delta

    n_obs = len(clean)
    n_drv = len(drivers)
    n_comp = len(compounds)
    n_other_comp = len(other_compounds)

    # Parameter vector layout:
    # [0]                intercept (base lap time at lap 1, fuel-corrected, anchor compound, tyre_life=1)
    # [1]                track_evolution_sec_per_lap
    # [2 .. 2+n_drv)     driver pace residuals
    # [.. +n_other_comp) compound base offsets relative to anchor_compound
    # [.. +n_comp)       linear tyre deg (>= 0) per compound
    # [.. +n_comp)       quadratic cliff (>= 0) per compound
    idx_intercept = 0
    idx_track = 1
    idx_drv = 2
    idx_comp_off = idx_drv + n_drv
    idx_deg = idx_comp_off + n_other_comp
    idx_cliff = idx_deg + n_comp
    n_params = idx_cliff + n_comp

    design = np.zeros((n_obs, n_params), dtype=np.float64)
    design[:, idx_intercept] = 1.0
    design[:, idx_track] = lap_nums - 1.0

    drv_indices = clean["Driver"].astype(str).map(driver_to_idx).to_numpy(dtype=np.int64)
    design[np.arange(n_obs), idx_drv + drv_indices] = 1.0

    comp_arr = clean["Compound"].to_numpy()
    for c_idx, comp in enumerate(compounds):
        mask = comp_arr == comp
        age = tyre_life[mask] - 1.0
        design[mask, idx_deg + c_idx] = age

        cliff_age = np.maximum(0.0, tyre_life[mask] - float(cliff_starts[comp]))
        # Enable quadratic cliff only if enough clean laps exist past cliff onset
        if int(np.sum(cliff_age > 0.0)) >= 5:
            design[mask, idx_cliff + c_idx] = cliff_age**2

        if comp != anchor_compound:
            design[mask, idx_comp_off + comp_to_idx[comp]] = 1.0

    # Bounds: keep degradation slopes & quadratic cliff terms non-negative; track evolution realistic
    lb = np.full(n_params, -np.inf, dtype=np.float64)
    ub = np.full(n_params, np.inf, dtype=np.float64)
    lb[idx_track] = -0.15
    ub[idx_track] = 0.05
    lb[idx_comp_off:idx_deg] = -3.0
    ub[idx_comp_off:idx_deg] = 5.0
    lb[idx_deg:idx_cliff] = 0.0
    ub[idx_deg:idx_cliff] = 0.5
    lb[idx_cliff:n_params] = 0.0
    ub[idx_cliff:n_params] = 0.05

    x0 = np.zeros(n_params, dtype=np.float64)
    x0[idx_intercept] = float(np.median(y_fuel_corr))
    x0[idx_deg:idx_cliff] = 0.04

    # Weak ridge regularization on driver residuals & cliff terms for numerical stability
    reg_weight_drv = 0.05
    reg_weight_cliff = 0.2

    tyres = prior.tyres if prior is not None else TYPICAL_TYRES
    anchor_offset = tyres[anchor_compound][0]
    offset_prior = np.array([tyres[c][0] - anchor_offset for c in other_compounds])
    wear_prior = np.array([tyres[c][1] for c in compounds])
    offset_weight = np.sqrt(prior.tyre_laps if prior is not None else PRIOR_LAPS)
    expected_pace = np.zeros(n_drv)
    pace_weight = np.full(n_drv, reg_weight_drv)
    if prior is not None and prior.pace:
        known = [prior.pace.get(d, (0.0, 0.0)) for d in drivers]
        expected_pace = np.array([value for value, _ in known])
        expected_pace -= expected_pace.mean()
        pace_weight = np.maximum(reg_weight_drv, np.sqrt([laps for _, laps in known]))
    wear_weight = offset_weight * PRIOR_AGE_SPREAD

    def residuals(theta: np.ndarray) -> np.ndarray:
        data_res = design @ theta - y_fuel_corr
        drv_mean_anchor = np.array([np.mean(theta[idx_drv:idx_comp_off]) * 5.0])
        reg_drv = pace_weight * (theta[idx_drv:idx_comp_off] - expected_pace)
        reg_cliff = reg_weight_cliff * theta[idx_cliff:n_params]
        reg_tyres = np.concatenate(
            [
                offset_weight * (theta[idx_comp_off:idx_deg] - offset_prior),
                wear_weight * (theta[idx_deg:idx_cliff] - wear_prior),
            ]
        )
        return np.concatenate([data_res, drv_mean_anchor, reg_drv, reg_cliff, reg_tyres])

    sol = least_squares(
        residuals,
        x0,
        bounds=(lb, ub),
        loss="soft_l1",
        f_scale=0.35,
        max_nfev=4000,
    )
    theta = sol.x

    # Re-center driver residuals around 0.0 (absorbed into base_lap_time_sec)
    raw_drv = theta[idx_drv:idx_comp_off]
    drv_mean = float(np.mean(raw_drv))
    centered_drv = raw_drv - drv_mean
    base_lap_time = float(theta[idx_intercept] + drv_mean)
    track_evo = float(theta[idx_track])

    # Build clean predictions back in raw LapTimeSeconds space
    pred_fuel_corr = design @ theta
    pred_raw = pred_fuel_corr + fuel_delta
    err = lap_times - pred_raw
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err**2)))
    ss_res = float(np.sum(err**2))
    ss_tot = float(np.sum((lap_times - np.mean(lap_times)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-9 else 0.0

    # Assemble compound models
    compound_models: list[CompoundModel] = []
    for c_idx, comp in enumerate(compounds):
        offset = 0.0 if comp == anchor_compound else float(theta[idx_comp_off + comp_to_idx[comp]])
        compound_models.append(
            CompoundModel(
                compound=comp,
                base_offset_sec=round(offset, 4),
                linear_deg_sec_per_lap=round(float(theta[idx_deg + c_idx]), 5),
                quadratic_cliff_sec=round(float(theta[idx_cliff + c_idx]), 6),
                cliff_start_lap=int(cliff_starts[comp]),
                sample_count=int(comp_counts[comp]),
                median_stint_length=round(float(median_lengths[comp]), 2),
            )
        )

    # Assemble driver residuals sorted fastest-first
    team_map = (
        clean.groupby("Driver")["Team"].first().astype(str).to_dict()
        if "Team" in clean.columns
        else {}
    )
    lap_counts = clean["Driver"].value_counts().to_dict()
    driver_residuals = [
        DriverPaceResidual(
            driver=drv,
            team=team_map.get(drv, ""),
            pace_offset_sec=round(float(centered_drv[i]), 4),
            clean_laps=int(lap_counts.get(drv, 0)),
        )
        for i, drv in enumerate(drivers)
    ]
    driver_residuals.sort(key=lambda r: r.pace_offset_sec)

    pit_loss = estimate_pit_losses(laps_df, prior)
    fit_metrics = CalibrationFitMetrics(
        lap_time_mae_sec=round(mae, 4),
        lap_time_rmse_sec=round(rmse, 4),
        r2_score=round(r2, 4),
        clean_lap_count=int(n_obs),
        total_lap_count=total_lap_count,
        excluded_lap_count=int(total_lap_count - n_obs),
    )

    return RaceCalibration(
        race_id=race_id,
        year=year,
        gp=gp,
        session_type=session_type,
        total_laps=total_laps,
        base_lap_time_sec=round(base_lap_time, 4),
        anchor_compound=anchor_compound,
        fuel_effect_sec_per_lap=round(fuel_effect_sec_per_lap, 5),
        track_evolution_sec_per_lap=round(track_evo, 5),
        overtake_delta_sec=(
            float(overtake_delta_sec)
            if overtake_delta_sec is not None
            else get_overtake_delta_prior(gp)
        ),
        compounds=compound_models,
        pit_loss=pit_loss,
        driver_residuals=driver_residuals,
        fit_metrics=fit_metrics,
    )
