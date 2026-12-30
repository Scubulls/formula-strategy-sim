"""Calibrated logistic + physics-fallback overtake probability model."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


class MLOvertakeModel:
    """Predicts single-lap overtake probability given pace delta, DRS, tyre delta, and track delta."""

    def __init__(self, steepness: float = 2.6) -> None:
        self.steepness = steepness
        self._clf: LogisticRegression | None = None
        self.sample_count: int = 0

    def fit(self, laps_df: pd.DataFrame, circuit_overtake_delta_sec: float = 1.0) -> int:
        """Fit logistic classifier from observed on-track position swaps in green-flag laps."""
        if laps_df.empty or "Position" not in laps_df.columns or "LapTimeSeconds" not in laps_df.columns:
            return 0

        work = laps_df.copy()
        work["LapTimeSeconds"] = pd.to_numeric(work["LapTimeSeconds"], errors="coerce")
        work["Position"] = pd.to_numeric(work["Position"], errors="coerce")
        work["TyreLife"] = pd.to_numeric(work.get("TyreLife", 1.0), errors="coerce").fillna(1.0)
        work = work.dropna(subset=["Driver", "LapNumber", "Position", "LapTimeSeconds"])

        if "IsPitIn" in work.columns:
            work = work.loc[~work["IsPitIn"].fillna(False).astype(bool)]
        if "IsPitOut" in work.columns:
            work = work.loc[~work["IsPitOut"].fillna(False).astype(bool)]
        if "TrackStatus" in work.columns:
            work = work.loc[work["TrackStatus"].astype(str).str.strip().isin(["1", "", "nan", "None"])]

        work = work.sort_values(["LapNumber", "Position"])
        by_lap = {int(lap): g.reset_index(drop=True) for lap, g in work.groupby("LapNumber")}

        features: list[list[float]] = []
        labels: list[int] = []
        sorted_laps = sorted(by_lap.keys())
        for lap in sorted_laps[:-1]:
            cur = by_lap[lap]
            nxt = by_lap.get(lap + 1)
            if nxt is None or len(cur) < 2:
                continue
            nxt_pos = dict(zip(nxt["Driver"], nxt["Position"], strict=False))
            for idx in range(len(cur) - 1):
                defender = cur.iloc[idx]
                attacker = cur.iloc[idx + 1]
                d_drv = str(defender["Driver"])
                a_drv = str(attacker["Driver"])
                if d_drv not in nxt_pos or a_drv not in nxt_pos:
                    continue
                pace_delta = float(defender["LapTimeSeconds"] - attacker["LapTimeSeconds"])
                if abs(pace_delta) > 5.0:
                    continue
                tyre_delta = float(defender["TyreLife"] - attacker["TyreLife"])
                overtook = 1 if nxt_pos[a_drv] < nxt_pos[d_drv] else 0
                features.append([pace_delta, tyre_delta, circuit_overtake_delta_sec])
                labels.append(overtook)

        self.sample_count = len(labels)
        if len(labels) >= 40 and len(set(labels)) == 2:
            X = np.asarray(features, dtype=np.float64)
            y = np.asarray(labels, dtype=np.int64)
            clf = LogisticRegression(C=1.0, max_iter=500)
            clf.fit(X, y)
            self._clf = clf
        return self.sample_count

    def predict_overtake_prob(
        self,
        *,
        pace_delta_sec: float,
        tyre_age_delta: int,
        drs_available: bool,
        circuit_overtake_delta_sec: float,
    ) -> float:
        drs_bonus = 0.28 if drs_available else 0.0
        tyre_bonus = float(np.clip(tyre_age_delta * 0.025, -0.35, 0.5))

        if self._clf is not None:
            x = np.array([[pace_delta_sec + drs_bonus, float(tyre_age_delta), circuit_overtake_delta_sec]])
            ml_prob = float(self._clf.predict_proba(x)[0, 1])
            # Blend smoothly with physics sigmoid so extreme deltas remain monotonic
            margin = (pace_delta_sec + drs_bonus + tyre_bonus) - circuit_overtake_delta_sec
            phys_prob = float(1.0 / (1.0 + np.exp(-self.steepness * margin)))
            return float(np.clip(0.6 * ml_prob + 0.4 * phys_prob, 0.01, 0.99))

        margin = (pace_delta_sec + drs_bonus + tyre_bonus) - circuit_overtake_delta_sec
        return float(np.clip(1.0 / (1.0 + np.exp(-self.steepness * margin)), 0.01, 0.99))
