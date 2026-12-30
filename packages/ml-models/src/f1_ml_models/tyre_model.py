"""Gradient-boosted tyre degradation & lap-time ML model with cross-validation."""

from __future__ import annotations

import numpy as np
import pandas as pd
from pydantic import BaseModel
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import KFold

COMPOUND_TO_ID: dict[str, int] = {
    "SOFT": 0,
    "MEDIUM": 1,
    "HARD": 2,
    "INTERMEDIATE": 3,
    "WET": 4,
}


class MLTyreFitMetrics(BaseModel):
    """Cross-validated ML accuracy vs parametric physics calibration baseline."""

    ml_cv_mae_sec: float
    ml_cv_rmse_sec: float
    ml_cv_r2_score: float
    physics_mae_sec: float | None = None
    mae_improvement_sec: float | None = None
    clean_lap_count: int
    model_type: str = "HistGradientBoostingRegressor"


class MLTyreDegradationModel:
    """Predicts lap-time degradation deltas using scikit-learn HistGradientBoostingRegressor."""

    def __init__(self, random_state: int = 42) -> None:
        self.random_state = random_state
        self._model = HistGradientBoostingRegressor(
            max_depth=4,
            max_iter=120,
            learning_rate=0.07,
            min_samples_leaf=10,
            random_state=random_state,
        )
        self._driver_encoding: dict[str, float] = {}
        self._global_median: float = 80.0
        self._fresh_baseline_by_comp: dict[str, float] = {}
        self._fitted = False
        self.metrics: MLTyreFitMetrics | None = None

    @staticmethod
    def _filter_clean(laps_df: pd.DataFrame) -> pd.DataFrame:
        work = laps_df.copy()
        work["LapTimeSeconds"] = pd.to_numeric(work["LapTimeSeconds"], errors="coerce")
        work["LapNumber"] = pd.to_numeric(work["LapNumber"], errors="coerce")
        work["TyreLife"] = pd.to_numeric(work.get("TyreLife", 1.0), errors="coerce").fillna(1.0)
        work["Compound"] = work["Compound"].astype(str).str.upper().str.strip()

        mask = (
            work["LapTimeSeconds"].notna()
            & np.isfinite(work["LapTimeSeconds"])
            & (work["LapTimeSeconds"] > 40.0)
            & (work["LapNumber"] > 1)
            & work["Compound"].isin(COMPOUND_TO_ID.keys())
        )
        if "TrackStatus" in work.columns:
            mask &= work["TrackStatus"].astype(str).str.strip().isin(["1", "", "nan", "None"])
        if "IsPitIn" in work.columns:
            mask &= ~work["IsPitIn"].fillna(False).astype(bool)
        if "IsPitOut" in work.columns:
            mask &= ~work["IsPitOut"].fillna(False).astype(bool)
        if "IsAccurate" in work.columns:
            mask &= work["IsAccurate"].fillna(True).astype(bool)

        clean = work.loc[mask].copy()
        if clean.empty:
            return clean
        med = clean.groupby("Driver")["LapTimeSeconds"].transform("median")
        return clean.loc[clean["LapTimeSeconds"] <= med * 1.07].reset_index(drop=True)

    def _build_features(self, df: pd.DataFrame, track_temp_c: float) -> np.ndarray:
        comp_id = df["Compound"].map(COMPOUND_TO_ID).fillna(1).to_numpy(dtype=np.float64)
        age = np.maximum(df["TyreLife"].to_numpy(dtype=np.float64), 1.0)
        lap_num = df["LapNumber"].to_numpy(dtype=np.float64)
        drv_enc = (
            df["Driver"].astype(str).map(self._driver_encoding).fillna(0.0).to_numpy(dtype=np.float64)
        )
        temp = np.full(len(df), track_temp_c, dtype=np.float64)
        return np.column_stack([comp_id, age, age**2, lap_num, drv_enc, temp])

    def fit(
        self,
        laps_df: pd.DataFrame,
        weather_df: pd.DataFrame | None = None,
        physics_mae_sec: float | None = None,
    ) -> MLTyreFitMetrics:
        clean = self._filter_clean(laps_df)
        if len(clean) < 25:
            raise ValueError(f"Insufficient clean laps ({len(clean)}) to train ML tyre model.")

        track_temp = 30.0
        if weather_df is not None and not weather_df.empty and "track_temp" in weather_df.columns:
            t_vals = pd.to_numeric(weather_df["track_temp"], errors="coerce").dropna()
            if not t_vals.empty:
                track_temp = float(t_vals.median())

        self._global_median = float(clean["LapTimeSeconds"].median())
        drv_med = clean.groupby("Driver")["LapTimeSeconds"].median()
        self._driver_encoding = {
            str(k): float(v - self._global_median) for k, v in drv_med.items()
        }

        X = self._build_features(clean, track_temp)
        y = clean["LapTimeSeconds"].to_numpy(dtype=np.float64)

        n_splits = min(5, max(2, len(clean) // 15))
        kf = KFold(n_splits=n_splits, shuffle=True, random_state=self.random_state)
        oof = np.zeros_like(y)
        for train_idx, val_idx in kf.split(X):
            fold_model = HistGradientBoostingRegressor(
                max_depth=4,
                max_iter=120,
                learning_rate=0.07,
                min_samples_leaf=10,
                random_state=self.random_state,
            )
            fold_model.fit(X[train_idx], y[train_idx])
            oof[val_idx] = fold_model.predict(X[val_idx])

        err = y - oof
        mae = float(np.mean(np.abs(err)))
        rmse = float(np.sqrt(np.mean(err**2)))
        ss_res = float(np.sum(err**2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-9 else 0.0

        self._model.fit(X, y)
        self._fitted = True

        # Store fresh-tyre baselines at median lap for delta predictions
        med_lap = float(clean["LapNumber"].median())
        for comp, cid in COMPOUND_TO_ID.items():
            row = np.array([[float(cid), 1.0, 1.0, med_lap, 0.0, track_temp]])
            self._fresh_baseline_by_comp[comp] = float(self._model.predict(row)[0])

        improvement = (
            round(physics_mae_sec - mae, 4) if physics_mae_sec is not None else None
        )
        self.metrics = MLTyreFitMetrics(
            ml_cv_mae_sec=round(mae, 4),
            ml_cv_rmse_sec=round(rmse, 4),
            ml_cv_r2_score=round(r2, 4),
            physics_mae_sec=round(physics_mae_sec, 4) if physics_mae_sec is not None else None,
            mae_improvement_sec=improvement,
            clean_lap_count=int(len(clean)),
        )
        return self.metrics

    def predict_delta_sec(
        self,
        *,
        compound: str,
        tyre_age: int,
        track_temp_c: float,
        fuel_load_kg: float,
        circuit_id: str,
    ) -> float:
        del circuit_id  # single-race calibrated model
        if not self._fitted:
            raise RuntimeError("MLTyreDegradationModel must be fitted before prediction.")
        comp = compound.upper().strip()
        cid = float(COMPOUND_TO_ID.get(comp, 1))
        age = max(float(tyre_age), 1.0)
        approx_lap = max(1.0, 70.0 - fuel_load_kg / 1.6)
        x_now = np.array([[cid, age, age**2, approx_lap, 0.0, float(track_temp_c)]])
        pred = float(self._model.predict(x_now)[0])
        baseline = self._fresh_baseline_by_comp.get(comp, self._global_median)
        return float(max(0.0, pred - baseline))
