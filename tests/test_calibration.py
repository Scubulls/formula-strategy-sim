"""Offline unit tests verifying physics calibration recovers exact ground-truth parameters."""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import calibrate_race


def _build_synthetic_race_laps(seed: int = 123) -> pd.DataFrame:
    """Generate a 60-lap, 6-driver, 3-compound synthetic race with known ground truth."""
    rng = np.random.default_rng(seed)

    total_laps = 60
    base_time = 80.0
    fuel_effect = 0.055
    track_evo = -0.015

    driver_offsets = {
        "VER": -0.55,
        "LEC": -0.35,
        "HAM": -0.10,
        "RUS": 0.15,
        "ALO": 0.35,
        "OCO": 0.50,
    }
    teams = {
        "VER": "Red Bull",
        "LEC": "Ferrari",
        "HAM": "Mercedes",
        "RUS": "Mercedes",
        "ALO": "Alpine",
        "OCO": "Alpine",
    }
    compound_offsets = {"SOFT": -0.65, "MEDIUM": 0.0, "HARD": 0.55}
    compound_deg = {"SOFT": 0.09, "MEDIUM": 0.05, "HARD": 0.025}

    strategies = {
        "VER": [("SOFT", 1, 16), ("MEDIUM", 17, 38), ("HARD", 39, 60)],
        "LEC": [("MEDIUM", 1, 22), ("HARD", 23, 44), ("SOFT", 45, 60)],
        "HAM": [("MEDIUM", 1, 25), ("SOFT", 26, 42), ("HARD", 43, 60)],
        "RUS": [("HARD", 1, 28), ("MEDIUM", 29, 46), ("SOFT", 47, 60)],
        "ALO": [("SOFT", 1, 15), ("HARD", 16, 40), ("MEDIUM", 41, 60)],
        "OCO": [("MEDIUM", 1, 24), ("HARD", 25, 45), ("MEDIUM", 46, 60)],
    }

    green_pit_loss = 21.5
    sc_pit_loss = 11.0
    sc_laps = {30, 31}

    rows: list[dict[str, object]] = []
    for drv, stints in strategies.items():
        for stint_idx, (comp, start_lap, end_lap) in enumerate(stints, start=1):
            for lap in range(start_lap, end_lap + 1):
                tyre_life = lap - start_lap + 1
                is_pit_in = lap == end_lap and lap < total_laps
                is_pit_out = lap == start_lap and stint_idx > 1
                track_status = "4" if lap in sc_laps else "1"

                true_time = (
                    base_time
                    + (total_laps - lap) * fuel_effect
                    + (lap - 1) * track_evo
                    + driver_offsets[drv]
                    + compound_offsets[comp]
                    + compound_deg[comp] * (tyre_life - 1)
                )
                noise = float(rng.normal(0.0, 0.03))
                lap_time = true_time + noise

                # Split pit loss across in-lap and out-lap
                if is_pit_in:
                    lap_time += green_pit_loss * 0.45
                if is_pit_out:
                    lap_time += green_pit_loss * 0.55

                if lap in sc_laps:
                    lap_time += 28.0

                # Inject an SC pit stop on lap 30->31 for OCO? Keep clean synthetic SC pair
                if drv == "RUS" and lap == 29:
                    lap_time = true_time + sc_pit_loss * 0.5
                    track_status = "4"
                    is_pit_out = True

                rows.append(
                    {
                        "Driver": drv,
                        "Team": teams[drv],
                        "LapNumber": lap,
                        "Stint": stint_idx,
                        "Compound": comp,
                        "TyreLife": float(tyre_life),
                        "LapTimeSeconds": lap_time,
                        "TrackStatus": track_status,
                        "IsPitIn": is_pit_in,
                        "IsPitOut": is_pit_out,
                        "IsAccurate": not (is_pit_in or is_pit_out or lap in sc_laps),
                    }
                )

    df = pd.DataFrame(rows)
    # Inject a few extreme outlier laps (e.g. off-track excursions)
    outlier_idx = df.loc[(df["Driver"] == "ALO") & (df["LapNumber"] == 10)].index
    df.loc[outlier_idx, "LapTimeSeconds"] += 12.0
    return df


def test_calibrate_race_recovers_ground_truth() -> None:
    laps = _build_synthetic_race_laps()
    cal = calibrate_race(
        laps_df=laps,
        race_id="2022_synthetic_R",
        year=2022,
        gp="Hungary",
        session_type="R",
        fuel_effect_sec_per_lap=0.055,
    )

    assert cal.anchor_compound == "MEDIUM"
    assert cal.fit_metrics.lap_time_mae_sec < 0.15
    assert cal.fit_metrics.r2_score > 0.90
    assert cal.fit_metrics.excluded_lap_count > 0

    by_comp = {c.compound: c for c in cal.compounds}
    assert abs(by_comp["SOFT"].base_offset_sec - (-0.65)) < 0.2
    assert abs(by_comp["MEDIUM"].base_offset_sec - 0.0) < 1e-6
    assert abs(by_comp["HARD"].base_offset_sec - 0.55) < 0.15

    assert abs(by_comp["SOFT"].linear_deg_sec_per_lap - 0.09) < 0.02
    assert abs(by_comp["MEDIUM"].linear_deg_sec_per_lap - 0.05) < 0.02
    assert abs(by_comp["HARD"].linear_deg_sec_per_lap - 0.025) < 0.02

    assert abs(cal.pit_loss.green_flag_loss_sec - 21.5) < 1.0
    assert cal.pit_loss.observed_green_stops >= 8

    residuals = {r.driver: r.pace_offset_sec for r in cal.driver_residuals}
    assert residuals["VER"] < residuals["LEC"] < residuals["HAM"] < residuals["OCO"]
    assert abs(cal.track_evolution_sec_per_lap - (-0.015)) < 0.015
