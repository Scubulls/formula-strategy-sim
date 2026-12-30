"""Historical zero-override backtest proving simulation accuracy & physics vs ML comparison."""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1_data_pipeline.schemas import RaceCalibration
from f1_ml_models import MLTyreDegradationModel
from f1_sim_engine.interfaces import (
    BacktestDriverComparison,
    BacktestReport,
    PhysicsVsMLMetrics,
)
from f1_sim_engine.simulator import CounterfactualRaceSimulator, build_race_baseline


def run_historical_backtest(
    *,
    calibration: RaceCalibration,
    laps_df: pd.DataFrame,
    stints_df: pd.DataFrame | None = None,
    drivers_df: pd.DataFrame | None = None,
    weather_df: pd.DataFrame | None = None,
) -> BacktestReport:
    """Re-simulate a historical race using ACTUAL pit strategies and compare to real results."""
    baseline = build_race_baseline(
        calibration=calibration,
        laps_df=laps_df,
        stints_df=stints_df,
        drivers_df=drivers_df,
    )
    sim = CounterfactualRaceSimulator(baseline)
    resp = sim.simulate_deterministic(_compare=False)

    comparisons: list[BacktestDriverComparison] = []
    pos_errors: list[int] = []
    actual_top10: set[str] = set()
    pred_top10: set[str] = set()
    actual_winner: str | None = None
    pred_winner: str | None = None

    for res in resp.deterministic_results:
        act_p = res.actual_finish_position or 20
        pred_p = res.simulated_finish_position
        err = abs(pred_p - act_p)
        pos_errors.append(err)
        if act_p <= 10:
            actual_top10.add(res.driver)
        if pred_p <= 10:
            pred_top10.add(res.driver)
        if act_p == 1:
            actual_winner = res.driver
        if pred_p == 1:
            pred_winner = res.driver

        act_tot = baseline.actual_total_sec.get(res.driver)
        comparisons.append(
            BacktestDriverComparison(
                driver=res.driver,
                team=res.team,
                actual_pos=act_p,
                predicted_pos=pred_p,
                position_error=err,
                actual_total_sec=round(act_tot, 2) if act_tot is not None else None,
                predicted_total_sec=round(res.total_race_time_sec, 2),
            )
        )

    comparisons.sort(key=lambda c: c.actual_pos)
    position_mae = float(np.mean(pos_errors)) if pos_errors else 0.0
    top10_denom = min(10, max(len(actual_top10), 1))
    top10_overlap = len(actual_top10 & pred_top10) / top10_denom
    winner_match = bool(actual_winner and pred_winner and actual_winner == pred_winner)

    ml_cv_mae: float | None = None
    ml_cv_r2: float | None = None
    ml_imp: float | None = None
    try:
        ml_model = MLTyreDegradationModel()
        ml_metrics = ml_model.fit(
            laps_df=laps_df,
            weather_df=weather_df,
            physics_mae_sec=calibration.fit_metrics.lap_time_mae_sec,
        )
        ml_cv_mae = ml_metrics.ml_cv_mae_sec
        ml_cv_r2 = ml_metrics.ml_cv_r2_score
        ml_imp = ml_metrics.mae_improvement_sec
    except ValueError:
        pass

    return BacktestReport(
        race_id=calibration.race_id,
        driver_count=len(comparisons),
        total_laps=baseline.total_laps,
        position_mae=round(position_mae, 3),
        top10_overlap=round(top10_overlap, 3),
        winner_match=winner_match,
        lap_time_mae_sec=calibration.fit_metrics.lap_time_mae_sec,
        physics_vs_ml=PhysicsVsMLMetrics(
            physics_lap_mae_sec=calibration.fit_metrics.lap_time_mae_sec,
            physics_r2_score=calibration.fit_metrics.r2_score,
            ml_cv_mae_sec=ml_cv_mae,
            ml_cv_r2_score=ml_cv_r2,
            ml_improvement_sec=ml_imp,
        ),
        drivers=comparisons,
    )
