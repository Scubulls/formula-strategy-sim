"""Realistic partial-race continuation simulator with tyre life, pit AI & calibrated flag hazards."""

from __future__ import annotations

import copy
import math
import time
import unicodedata
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from f1_data_pipeline.schemas import CompoundModel
from f1_sim_engine.game import (
    RULE_WARNING_LAPS,
    TYRE_CRITICAL_PCT,
    TYRE_FINISHED_PCT,
    GameLuck,
    GamePlan,
    extra_wear_cost,
)
from f1_sim_engine.interfaces import (
    CarEngineeringSetup,
    ContinuationDriverLapState,
    ContinuationDriverSummary,
    ContinuationFlagEvent,
    ContinuationHazardAudit,
    ContinuationLapFrame,
    ContinuationPitEvent,
    ContinuationResponse,
    GameLap,
    GameOdds,
    GameRequest,
    GameResult,
    StrategyPlanStop,
)
from f1_sim_engine.pit_plan import (
    DRY,
    LONGEST_STINT_LIVES,
    MIN_LAPS_AFTER_STOP,
    RULE_WAIVED,
    PitPlan,
)
from f1_sim_engine.racecraft import (
    BUNCH_SPACING_SEC,
    LAP_NOISE_SEC,
    PACE_DRIFT_SEC,
    RED_SPACING_SEC,
    bunch_field,
    resolve_traffic,
)
from f1_sim_engine.retirement import retirement_probability
from f1_sim_engine.simulator import RaceBaselineState, _compound_delta, neutral_lap_loss
from f1_sim_engine.text import NO_TEXT, Text

DRY_COMPOUNDS = DRY
WET_COMPOUNDS = ("INTERMEDIATE", "WET")

YELLOW_LAP_LOSS_SEC = 1.8
VSC_LAP_LOSS_SEC = 16.0
SC_LAP_LOSS_SEC = 28.0
RED_LAP_LOSS_SEC = 34.0

# Teams do not all stop on the ideal lap: seconds a stop must gain on top of its cost
PIT_HESITATION_SEC = 2.0
UNDERCUT_THREAT_SEC = 1.5


@dataclass(frozen=True)
class CircuitHazardProfile:
    tier: str  # "Düşük" | "Orta" | "Yüksek"
    base_sc_prob: float  # Full-race probability (0..1)
    base_vsc_prob: float  # Full-race probability (0..1)
    red_share_of_sc: float  # Conditional P(RED | severe SC)
    aliases: tuple[str, ...]

    @property
    def tier_en(self) -> str:
        return {"Düşük": "Low", "Orta": "Medium", "Yüksek": "High"}[self.tier]


SECOND_COMPOUND_RULE = Text(
    "Zorunlu FIA 2. kuru hamur kuralı", "Mandatory FIA second dry compound rule"
)

CIRCUIT_HAZARD_PROFILES: tuple[CircuitHazardProfile, ...] = (
    # High risk (street/walls/gravel/variable weather)
    CircuitHazardProfile("Yüksek", 0.62, 0.35, 0.14, ("monaco", "monte carlo")),
    CircuitHazardProfile("Yüksek", 0.58, 0.34, 0.12, ("baku", "azerbaijan")),
    CircuitHazardProfile("Yüksek", 0.60, 0.36, 0.12, ("jeddah", "saudi")),
    CircuitHazardProfile("Yüksek", 0.62, 0.35, 0.09, ("singapore", "marina bay")),
    CircuitHazardProfile("Yüksek", 0.50, 0.32, 0.10, ("australia", "melbourne", "albert park")),
    CircuitHazardProfile("Yüksek", 0.52, 0.32, 0.10, ("brazil", "interlagos", "sao paulo")),
    CircuitHazardProfile("Yüksek", 0.48, 0.30, 0.08, ("las vegas", "vegas")),
    CircuitHazardProfile("Yüksek", 0.50, 0.30, 0.07, ("canada", "montreal", "villeneuve")),
    # Medium risk
    CircuitHazardProfile("Orta", 0.38, 0.28, 0.07, ("silverstone", "united kingdom", "great britain")),
    CircuitHazardProfile("Orta", 0.38, 0.26, 0.08, ("spa", "belgium", "francorchamps")),
    CircuitHazardProfile("Orta", 0.34, 0.25, 0.06, ("monza", "italy")),
    CircuitHazardProfile("Orta", 0.40, 0.28, 0.07, ("imola", "emilia romagna")),
    CircuitHazardProfile("Orta", 0.36, 0.25, 0.06, ("zandvoort", "netherlands", "dutch")),
    CircuitHazardProfile("Orta", 0.36, 0.26, 0.05, ("miami",)),
    CircuitHazardProfile("Orta", 0.35, 0.25, 0.05, ("austin", "cota", "united states", "usa")),
    CircuitHazardProfile("Orta", 0.34, 0.25, 0.06, ("mexico",)),
    CircuitHazardProfile("Orta", 0.34, 0.26, 0.05, ("china", "shanghai")),
    CircuitHazardProfile("Orta", 0.34, 0.26, 0.06, ("japan", "suzuka")),
    # Low risk (wide runoff, dry/stable)
    CircuitHazardProfile("Düşük", 0.22, 0.20, 0.04, ("hungary", "budapest", "hungaroring")),
    CircuitHazardProfile("Düşük", 0.18, 0.18, 0.03, ("united arab emirates", "abu dhabi", "yas marina", "uae")),
    CircuitHazardProfile("Düşük", 0.20, 0.18, 0.03, ("spain", "barcelona", "catalunya")),
    CircuitHazardProfile("Düşük", 0.22, 0.20, 0.04, ("bahrain", "sakhir")),
    CircuitHazardProfile("Düşük", 0.24, 0.22, 0.04, ("austria", "spielberg", "red bull ring")),
    CircuitHazardProfile("Düşük", 0.24, 0.22, 0.04, ("qatar", "lusail", "losail")),
)

DEFAULT_PROFILE = CircuitHazardProfile("Orta", 0.32, 0.24, 0.05, ())


def _norm(s: str | None) -> str:
    if not s:
        return ""
    dec = unicodedata.normalize("NFKD", str(s))
    return "".join(ch for ch in dec if not unicodedata.combining(ch)).lower().replace("_", " ")


def resolve_hazard_profile(gp: str | None, circuit_name: str | None = None, race_id: str | None = None) -> CircuitHazardProfile:
    blob = f"{_norm(gp)} {_norm(circuit_name)} {_norm(race_id)}"
    for prof in CIRCUIT_HAZARD_PROFILES:
        for al in prof.aliases:
            if al in blob:
                return prof
    return DEFAULT_PROFILE


def _compound_model_with_wet_synth(
    models: dict[str, CompoundModel], compound: str, anchor: str
) -> CompoundModel:
    comp = compound.upper().strip()
    if comp in models:
        return models[comp]
    if comp == "INTERMEDIATE":
        return CompoundModel(
            compound="INTERMEDIATE",
            base_offset_sec=1.6,
            linear_deg_sec_per_lap=0.055,
            quadratic_cliff_sec=0.015,
            cliff_start_lap=26,
            sample_count=0,
            median_stint_length=24,
        )
    if comp == "WET":
        return CompoundModel(
            compound="WET",
            base_offset_sec=3.8,
            linear_deg_sec_per_lap=0.04,
            quadratic_cliff_sec=0.01,
            cliff_start_lap=32,
            sample_count=0,
            median_stint_length=28,
        )
    if comp == "SOFT":
        return CompoundModel(
            compound="SOFT",
            base_offset_sec=-0.65,
            linear_deg_sec_per_lap=0.11,
            quadratic_cliff_sec=0.032,
            cliff_start_lap=14,
            sample_count=0,
            median_stint_length=15,
        )
    if comp == "HARD":
        return CompoundModel(
            compound="HARD",
            base_offset_sec=0.55,
            linear_deg_sec_per_lap=0.032,
            quadratic_cliff_sec=0.012,
            cliff_start_lap=34,
            sample_count=0,
            median_stint_length=32,
        )
    if anchor in models:
        return models[anchor]
    return next(iter(models.values()))


def _tyre_life_pct(model: CompoundModel, tyre_age: float, deg_mult: float = 1.0) -> float:
    """Remaining tyre life: 100% fresh, 5% at the age by which 90% of real stints had ended."""
    return float(_tyre_life(np.array(tyre_age), np.array(model.cliff_start_lap), deg_mult))


def _tyre_life(
    age: np.ndarray, cliff_start_lap: np.ndarray, wear: np.ndarray | float
) -> np.ndarray:
    used = np.maximum(1.0, age * np.maximum(0.6, wear)) - 1.0
    full_life = LONGEST_STINT_LIVES * np.maximum(10.0, cliff_start_lap)
    return np.round(np.clip(100.0 - 95.0 * used / (full_life - 1.0), 5.0, 100.0), 1)


def _lap_rain_series(
    total_laps: int,
    weather_mode: str,
    weather_df: pd.DataFrame | None = None,
    weather_radar: dict[str, Any] | None = None,
    laps_df: pd.DataFrame | None = None,
) -> dict[int, float]:
    """Return realistic estimated rain intensity (mm/h) per lap.

    With real laps in "actual" mode, the tyres the field ran decide whether the track was wet:
    the rain sensor also reports drizzle in which everyone stays on slicks.
    """
    out = _measured_rain_series(total_laps, weather_mode, weather_df, weather_radar)
    if weather_mode != "actual" or laps_df is None or laps_df.empty:
        return out
    compounds = laps_df["Compound"].astype(str).str.upper().str.strip()
    wets = compounds.isin(WET_COMPOUNDS).groupby(laps_df["LapNumber"].astype(int)).mean()
    full_wets = (compounds == "WET").groupby(laps_df["LapNumber"].astype(int)).mean()
    for lap in out:
        share = float(wets.get(lap, 0.0))
        if float(full_wets.get(lap, 0.0)) >= 0.5:
            out[lap] = max(out[lap], 3.0)
        elif share >= 0.5:
            out[lap] = min(2.5, max(out[lap], 0.9))
        else:
            out[lap] = min(out[lap], 0.2)
    return out


def _measured_rain_series(
    total_laps: int,
    weather_mode: str,
    weather_df: pd.DataFrame | None = None,
    weather_radar: dict[str, Any] | None = None,
) -> dict[int, float]:
    """Rain intensity (mm/h) per lap from the weather radar and the trackside sensor."""
    out: dict[int, float] = {}
    if weather_mode == "dry":
        return {lap: 0.0 for lap in range(1, total_laps + 1)}
    if weather_mode == "wet":
        for lap in range(1, total_laps + 1):
            frac = lap / max(1, total_laps)
            out[lap] = round(1.1 + 1.8 * math.sin(frac * math.pi), 2)
        return out

    # "actual": combine weather_radar ERA5 rain_mm frames + trackside weather.parquet rainfall
    radar_rain: list[float] = []
    if weather_radar and isinstance(weather_radar.get("frames"), list):
        frames = weather_radar["frames"]
        start_h = int(weather_radar.get("race_start_utc_hour", 13))
        race_frames = [f for f in frames if int(f.get("hour_utc", 0)) >= start_h][:3]
        if not race_frames:
            race_frames = frames[:3]
        for f in race_frames:
            c = f.get("center") or {}
            mm = float(c.get("precipitation_mm") or c.get("rain_mm") or 0.0)
            radar_rain.append(max(0.0, mm))

    track_rain_frac = 0.0
    if weather_df is not None and not weather_df.empty and "rainfall" in weather_df.columns:
        rain_series = weather_df["rainfall"].fillna(False).astype(bool).to_numpy()
        track_rain_frac = float(np.mean(rain_series))
        idxs = np.linspace(0, len(rain_series) - 1, total_laps, dtype=int)
        for lap in range(1, total_laps + 1):
            is_wet_lap = bool(rain_series[int(idxs[lap - 1])])
            base_mm = 0.0
            if radar_rain:
                r_idx = min(
                    len(radar_rain) - 1,
                    int(((lap - 1) / max(1, total_laps)) * len(radar_rain)),
                )
                base_mm = radar_rain[r_idx]
            if is_wet_lap:
                out[lap] = round(max(base_mm, 0.9 if track_rain_frac > 0.35 else 0.45), 2)
            else:
                out[lap] = round(base_mm if base_mm >= 0.4 else 0.0, 2)
        return out

    if radar_rain:
        for lap in range(1, total_laps + 1):
            r_idx = min(
                len(radar_rain) - 1,
                int(((lap - 1) / max(1, total_laps)) * len(radar_rain)),
            )
            out[lap] = round(radar_rain[r_idx], 2)
        return out

    return {lap: 0.0 for lap in range(1, total_laps + 1)}


def _weather_multiplier(rain_mm: float) -> float:
    if rain_mm < 0.1:
        return 1.0
    if rain_mm < 1.0:
        return 1.45
    if rain_mm < 3.0:
        return 2.0
    return 2.7


def _phase_multiplier(lap: int, total_laps: int) -> float:
    if lap <= 2:
        return 2.2
    if lap <= 8:
        return 1.1
    if lap >= max(1, total_laps - 7):
        return 1.12
    return 0.78


def first_lap_with_data(laps_df: pd.DataFrame, lap: int) -> int:
    """`lap`, or the next one the whole field has data for when the source lost some laps."""
    counts = laps_df.groupby(pd.to_numeric(laps_df["LapNumber"], errors="coerce")).size()
    for candidate in range(lap, int(counts.index.max()) + 1):
        here, following = counts.get(candidate, 0), counts.get(candidate + 1, 0)
        if here > 0 and here >= 0.9 * following:
            return candidate
    raise ValueError(f"No lap data from lap {lap} onwards.")


def _lap_completed(laps: pd.DataFrame) -> pd.Series:
    """Laps driven to the line. Some lap times are missing, but a last sector time proves it."""
    completed = laps["LapTimeSeconds"].notna()
    if "Sector3Seconds" in laps.columns:
        completed |= pd.to_numeric(laps["Sector3Seconds"], errors="coerce").notna()
    return completed


def _extract_handoff_state(
    baseline: RaceBaselineState,
    laps_df: pd.DataFrame,
    from_lap: int,
    telemetry_max_sec: float | None = None,
) -> tuple[float, dict[str, dict[str, Any]]]:
    """Extract exact driver positions, session-clock cumulative times, tyre age & compounds at from_lap."""
    work = laps_df.copy()
    work["Driver"] = work["Driver"].astype(str).str.upper().str.strip()
    work["LapNumber"] = pd.to_numeric(work["LapNumber"], errors="coerce").fillna(0).astype(int)
    work["LapStartSeconds"] = pd.to_numeric(work.get("LapStartSeconds", np.nan), errors="coerce")
    work["LapTimeSeconds"] = pd.to_numeric(work.get("LapTimeSeconds", np.nan), errors="coerce")
    work["TyreLife"] = pd.to_numeric(work.get("TyreLife", np.nan), errors="coerce")
    work["Compound"] = work.get("Compound", baseline.calibration.anchor_compound).astype(str).str.upper().str.strip()
    work["Position"] = pd.to_numeric(work.get("Position", np.nan), errors="coerce")

    sub_all = work.loc[work["LapNumber"] <= from_lap]
    leader_end_candidates: list[float] = []
    at_from = sub_all.loc[
        (sub_all["LapNumber"] == from_lap)
        & sub_all["LapStartSeconds"].notna()
        & sub_all["LapTimeSeconds"].notna()
        & np.isfinite(sub_all["LapStartSeconds"])
        & np.isfinite(sub_all["LapTimeSeconds"])
    ]
    if not at_from.empty:
        leader_end_candidates.extend(
            (at_from["LapStartSeconds"] + at_from["LapTimeSeconds"]).tolist()
        )
    if leader_end_candidates:
        handoff_sec = float(min(leader_end_candidates))
    elif telemetry_max_sec is not None and telemetry_max_sec > 0:
        handoff_sec = float(telemetry_max_sec)
    else:
        handoff_sec = float(from_lap * (baseline.calibration.base_lap_time_sec + 3.0))

    # Sources lose laps of the whole field: then a missing lap says nothing about one car
    data_hole = int(_lap_completed(work[work["LapNumber"] == from_lap]).sum()) < 0.5 * int(
        (work["LapNumber"] == from_lap).sum()
    )
    before = sub_all.loc[sub_all["LapNumber"] == from_lap - 1]
    leader_before = float((before["LapStartSeconds"] + before["LapTimeSeconds"]).min())
    if not np.isfinite(leader_before):
        leader_before = handoff_sec  # nothing to compare with: go by the handoff itself

    raw_states: dict[str, dict[str, Any]] = {}
    for drv in baseline.drivers:
        ddf = sub_all.loc[sub_all["Driver"] == drv].sort_values("LapNumber")
        if ddf.empty:
            raw_states[drv] = {
                "cum_time": handoff_sec + 30.0,
                "compound": baseline.start_compounds.get(drv, baseline.calibration.anchor_compound),
                "tyre_age": max(1, from_lap),
                "used_compounds": {baseline.start_compounds.get(drv, baseline.calibration.anchor_compound)},
                "pos_hint": baseline.actual_finish_pos.get(drv, 20),
                "retired": True,
                "laps_done": 0,
                "crossings": {},
                "pit_stops": [],
            }
            continue

        last = ddf.iloc[-1]
        done = ddf.loc[_lap_completed(ddf)]
        last_done = int(done["LapNumber"].max()) if not done.empty else 0
        ends = (done["LapStartSeconds"] + done["LapTimeSeconds"]).to_numpy(dtype=np.float64)
        crossings = {
            int(n): float(t)
            for n, t in zip(done["LapNumber"], ends, strict=True)
            if np.isfinite(t)
        }
        comp = str(last["Compound"] or "").upper().strip()
        if comp not in (*DRY_COMPOUNDS, *WET_COMPOUNDS):
            comp = baseline.start_compounds.get(drv, baseline.calibration.anchor_compound)

        used = {
            c for c in ddf["Compound"].dropna().astype(str).str.upper().str.strip().tolist()
            if c in (*DRY_COMPOUNDS, *WET_COMPOUNDS)
        }
        if not used:
            used = {comp}

        t_life = last["TyreLife"]
        if pd.notna(t_life) and float(t_life) >= 1:
            age = int(round(float(t_life)))
        else:
            # Infer stint age from compound run length
            same_comp_cnt = 0
            for c_val in reversed(ddf["Compound"].tolist()):
                if str(c_val).upper().strip() == comp:
                    same_comp_cnt += 1
                else:
                    break
            age = max(1, same_comp_cnt)

        # Anchor driver's cumulative time to real session clock
        pos_val = last["Position"]
        pos_hint = int(pos_val) if pd.notna(pos_val) else baseline.actual_finish_pos.get(drv, 15)
        if from_lap in crossings:
            cum_t = crossings[from_lap]
            retired = False
        else:
            # Without a time for `from_lap` this is a car that stopped, a lapped car at the end
            # of the race, or a hole in the data. When it last crossed the line tells its gap.
            own_lap = float(
                ddf["LapTimeSeconds"].median()
                if ddf["LapTimeSeconds"].notna().any()
                else baseline.calibration.base_lap_time_sec
            )
            seen_lap = max(crossings, default=0)
            crossed = crossings.get(seen_lap, -np.inf)
            if data_hole:
                retired = int(last["LapNumber"]) < from_lap - 1
            elif last_done == from_lap or crossed >= handoff_sec:
                retired = False
            else:
                # The state is read as each car ends `from_lap`. One lap short, it should have
                # come round and did not. Further behind it may still be on its way, unless the
                # leader has done a whole lap without seeing it cross the line.
                retired = last_done >= from_lap - 1 or crossed < leader_before
            if crossings:
                cum_t = max(handoff_sec, crossed + (from_lap - seen_lap) * own_lap)
            else:
                cum_t = handoff_sec + max(0, pos_hint - 1) * 0.9
            if not retired:
                # Every lap in between too: the car may finish on any of them
                missing = range(seen_lap + 1, from_lap + 1)
                start = crossed if crossings else cum_t - len(missing) * own_lap
                for i, lap in enumerate(missing, start=1):
                    crossings[lap] = start + (cum_t - start) * i / len(missing)

        # Ensure gaps relative to handoff_sec are sane
        if cum_t < handoff_sec - 5.0:
            cum_t = handoff_sec + max(0, pos_hint - 1) * 0.9

        raw_states[drv] = {
            "cum_time": cum_t,
            "compound": comp,
            "tyre_age": max(1, age),
            "used_compounds": used,
            "pos_hint": pos_hint,
            "retired": retired,
            "laps_done": last_done,
            "crossings": crossings,
            "pit_stops": [],
        }

    # Re-rank start positions cleanly at handoff
    ordered = sorted(
        baseline.drivers,
        key=lambda d: (
            raw_states[d]["retired"],
            -raw_states[d]["laps_done"] if raw_states[d]["retired"] else 0,
            raw_states[d]["cum_time"],
            raw_states[d]["pos_hint"],
        ),
    )
    for pos_i, d in enumerate(ordered, start=1):
        raw_states[d]["start_pos"] = pos_i

    return round(handoff_sec, 3), raw_states


def _rule_mask(used: set[str]) -> int:
    """Used dry compounds as bits for the pit plan; a wet tyre waives the two-compound rule."""
    if any(c in WET_COMPOUNDS for c in used):
        return RULE_WAIVED
    return sum(1 << i for i, c in enumerate(DRY_COMPOUNDS) if c in used)


def _build_pit_plans(
    baseline: RaceBaselineState, total_laps: int, temp_deg_mult: float, eng_deg: float
) -> tuple[PitPlan, PitPlan]:
    """Pit plans for the field and for the focus car, whose tyres can wear differently."""
    cal = baseline.calibration
    models = [
        _compound_model_with_wet_synth(baseline.compound_models, c, cal.anchor_compound)
        for c in DRY_COMPOUNDS
    ]
    field, focus = (
        PitPlan(
            models,
            baseline.available_compounds,
            total_laps,
            cal.pit_loss.green_flag_loss_sec,
            wear=wear,
        )
        for wear in (temp_deg_mult, temp_deg_mult * eng_deg)
    )
    return field, focus


def _decide_ai_pit(
    *,
    plan: PitPlan,
    lap: int,
    total_laps: int,
    flag: str,
    rain_mm: float,
    compound: str,
    tyre_age: int,
    tyre_life: float,
    used_compounds: set[str],
    stop_loss: float,
    hesitation: float,
    rival_just_pitted_near: bool,
) -> tuple[str | None, Text]:
    """Pit decision of a car without a user plan. The Monte Carlo follows the same rules."""
    remaining = total_laps - lap
    if remaining < MIN_LAPS_AFTER_STOP:
        return None, NO_TEXT

    # 1. Weather crossover
    if rain_mm >= 2.8 and compound != "WET":
        return "WET", Text(
            f"Şiddetli yağış ({rain_mm:.1f} mm/sa) → Wet geçişi",
            f"Heavy rain ({rain_mm:.1f} mm/h) → switch to Wets",
        )
    if 0.65 <= rain_mm < 2.8 and compound not in WET_COMPOUNDS:
        return "INTERMEDIATE", Text(
            f"Islak zemin ({rain_mm:.1f} mm/sa) → Intermediate geçişi",
            f"Wet track ({rain_mm:.1f} mm/h) → switch to Intermediates",
        )
    if rain_mm >= 0.65:
        if tyre_life <= 20.0 and remaining >= 6:
            nxt = "WET" if rain_mm >= 2.8 else "INTERMEDIATE"
            return nxt, Text(
                f"Islak lastik ömrü kritik (%{tyre_life:.0f}) → {nxt}",
                f"Wet tyre life critical ({tyre_life:.0f}%) → {nxt}",
            )
        return None, NO_TEXT
    mask = _rule_mask(used_compounds)
    nxt = DRY_COMPOUNDS[plan.choice[lap, mask]]
    if compound in WET_COMPOUNDS:
        if rain_mm >= 0.15:
            return None, NO_TEXT
        return nxt, Text(f"Pist kurudu → {nxt} slick geçişi", f"Track dried → {nxt} slicks")

    # 2. Dry: stop when fresh tyres win back more than the stop costs
    gain = float(
        plan.gain[lap, DRY_COMPOUNDS.index(compound), min(tyre_age, plan.max_age), mask]
    )
    threat = UNDERCUT_THREAT_SEC if rival_just_pitted_near else 0.0
    if gain <= stop_loss + hesitation - threat:
        return None, NO_TEXT
    if flag in ("SC", "VSC"):
        if flag == "SC":
            return nxt, Text("Güvenlik Aracı fırsat piti", "Opportunity stop under the Safety Car")
        return nxt, Text("VSC fırsat piti", "Opportunity stop under the VSC")
    if gain > 500.0:
        return nxt, SECOND_COMPOUND_RULE
    if gain <= stop_loss + hesitation:
        return nxt, Text(
            f"Rakip undercut tepkisi (Lastik %{tyre_life:.0f})",
            f"Covering a rival's undercut (tyre life {tyre_life:.0f}%)",
        )
    return nxt, Text(
        f"Lastik ömrü (%{tyre_life:.0f}) — planlı pit",
        f"Tyre life ({tyre_life:.0f}%) — planned stop",
    )


def _build_engineering_mods(eng: CarEngineeringSetup) -> tuple[float, float, float, float, float]:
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
    temp_deg_mult = max(0.70, 1.0 + eng.track_temp_offset_c * 0.015)
    return pace, deg, ov_adj, float(eng.pit_crew_delta_sec), temp_deg_mult


def _choose_flag_cause(
    flag_type: str,
    rain_mm: float,
    close_battles: int,
    cliff_cars: int,
    profile: CircuitHazardProfile,
) -> Text:
    if rain_mm >= 1.8:
        return Text(
            f"Yoğun yağış ({rain_mm:.1f} mm/sa) ve düşük tutuş",
            f"Heavy rain ({rain_mm:.1f} mm/h) and low grip",
        )
    if rain_mm >= 0.4:
        return Text(
            f"Islak zemin ({rain_mm:.1f} mm/sa) kaynaklı pist dışı taşma",
            f"Car off the track in wet conditions ({rain_mm:.1f} mm/h)",
        )
    if close_battles >= 6:
        return Text(
            f"Yoğun yakın takip paketi ({close_battles} yakın mücadele) — temas riski",
            f"Tightly packed field ({close_battles} close battles) — contact risk",
        )
    if cliff_cars >= 4:
        return Text(
            f"Aşınmış lastik uçurumu ({cliff_cars} araç kritik ömürde)",
            f"Tyres past the cliff ({cliff_cars} cars critically worn)",
        )
    if flag_type == "YELLOW":
        return Text(
            "Bölgesel pist dışı taşma / enkaz uyarısı", "Car off the track / debris warning"
        )
    if flag_type == "VSC":
        return Text(
            "Yol kenarında duran araç kurtarma operasyonu", "Recovery of a car stopped at the trackside"
        )
    if flag_type == "RED":
        return Text(
            f"{profile.tier} riskli bariyer hasarı — kırmızı bayrak durdurması",
            f"Barrier damage at a {profile.tier_en.lower()}-risk circuit — red flag stoppage",
        )
    return Text(
        f"{profile.tier} riskli pist sektöründe enkaz temizliği",
        f"Debris clearance at a {profile.tier_en.lower()}-risk circuit",
    )


_GREEN, _YELLOW, _VSC, _SC, _RED = range(5)
_MC_COMPOUNDS = (*DRY_COMPOUNDS, *WET_COMPOUNDS)


def _mc_step_flags(
    rng: np.random.Generator,
    flag: np.ndarray,
    remaining: np.ndarray,
    cooldown: np.ndarray,
    *,
    p_sc: np.ndarray,
    p_vsc: np.ndarray,
    p_yellow: np.ndarray,
    red_share: float,
    red_allowed: bool,
    laps_left: int,
) -> None:
    """Advance every run's flag state by one lap, in place (same rules as the shown race)."""
    runs = len(flag)
    running = remaining > 0
    remaining[running] -= 1
    cooldown[running & (remaining == 0) & (flag >= _VSC)] = 6
    flag[~running] = _GREEN

    cooling = ~running & (cooldown > 0)
    can_trigger = ~running & ~cooling
    cooldown[cooling] -= 1

    u = rng.random(runs)
    sc = can_trigger & (u < p_sc)
    red = sc & (rng.random(runs) < red_share) & red_allowed
    vsc = can_trigger & ~sc & (u < p_sc + p_vsc)
    yellow = can_trigger & ~sc & ~vsc & (u < p_sc + p_vsc + p_yellow)

    duration = np.ones(runs, dtype=np.int64)
    duration[sc & ~red] = rng.integers(3, 5, size=runs)[sc & ~red]
    duration[vsc] = rng.integers(1, 3, size=runs)[vsc]
    duration = np.minimum(duration, max(1, laps_left))

    flag[yellow] = _YELLOW
    flag[vsc] = _VSC
    flag[sc] = _SC
    flag[red] = _RED
    started = sc | vsc | yellow
    remaining[started] = duration[started] - 1
    cooldown[(sc | vsc) & (remaining == 0)] = 6


def _run_continuation_monte_carlo(
    *,
    baseline: RaceBaselineState,
    handoff_states: dict[str, dict[str, Any]],
    from_lap: int,
    total_laps: int,
    profile: CircuitHazardProfile,
    flag_mode: str,
    rain_by_lap: dict[int, float],
    runs: int,
    random_seed: int,
    focus_driver: str,
    focus_schedule: dict[int, str],
    eng: CarEngineeringSetup,
    game: GamePlan | None = None,
    flag_now: tuple[int, int, int] = (_GREEN, 0, 0),
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Simulate the remaining laps `runs` times, vectorized over (runs, drivers).

    Follows the rules of the lap loop in `simulate_race_continuation`: tyres, pit decisions,
    the user's own stops, flags and traffic. `handoff_states` must be the state at `from_lap`.
    `flag_now` is the flag on `from_lap`, for how many laps it has been out, and the laps of calm
    that still follow an earlier one. With a `game`, the user's orders are followed; after the
    last ordered stop the driver stops when the engine would.
    """
    rng = np.random.default_rng(random_seed + 1009)
    cal = baseline.calibration
    eng_pace, eng_deg, eng_ov_adj, eng_pit_delta, temp_deg_mult = _build_engineering_mods(eng)
    overtake_delta = max(0.2, float(cal.overtake_delta_sec) + eng_ov_adj)
    h_sc = 1.0 - (1.0 - profile.base_sc_prob) ** (1.0 / max(1, total_laps))
    h_vsc = 1.0 - (1.0 - profile.base_vsc_prob) ** (1.0 / max(1, total_laps))
    h_yellow = min(0.06, 1.3 * h_vsc)

    active = [d for d in baseline.drivers if not handoff_states[d]["retired"]]
    n_drv = len(active)
    shape = (runs, n_drv)
    focus = np.array([d == focus_driver for d in active])

    # Compound tables
    comp_id = {c: i for i, c in enumerate(_MC_COMPOUNDS)}
    anchor_id = comp_id.get(cal.anchor_compound, comp_id["MEDIUM"])
    models = [
        _compound_model_with_wet_synth(baseline.compound_models, c, cal.anchor_compound)
        for c in _MC_COMPOUNDS
    ]
    offset = np.array([m.base_offset_sec for m in models])
    linear = np.array([m.linear_deg_sec_per_lap for m in models])
    cliff_gain = np.array([m.quadratic_cliff_sec for m in models])
    cliff_lap = np.array([m.cliff_start_lap for m in models], dtype=np.float64)
    n_dry = len(DRY_COMPOUNDS)
    field_plan, focus_plan = _build_pit_plans(baseline, total_laps, temp_deg_mult, eng_deg)
    inter_id, wet_id = comp_id["INTERMEDIATE"], comp_id["WET"]

    # State at the handoff lap
    def _start(value: Any) -> np.ndarray:
        return np.broadcast_to(np.array([value(handoff_states[d]) for d in active]), shape).copy()

    cum = _start(lambda s: float(s["cum_time"]))
    comp = _start(lambda s: comp_id.get(s["compound"], anchor_id))
    age = _start(lambda s: float(s["tyre_age"]))
    used = _start(lambda s: _rule_mask(s["used_compounds"]))
    residual = np.array([baseline.driver_residuals.get(d, 0.0) for d in active])
    pace = residual + np.where(focus, eng_pace, 0.0)
    wear = temp_deg_mult * np.where(focus, eng_deg, 1.0)
    wear_draw = np.clip(rng.normal(1.0, 0.09, size=shape), 0.78, 1.28)
    pace_draw = rng.normal(0.0, PACE_DRIFT_SEC, size=shape)
    hesitation = rng.normal(0.0, PIT_HESITATION_SEC, size=shape)
    pl = cal.pit_loss
    loss_by_flag = np.array(
        [pl.green_flag_loss_sec, pl.green_flag_loss_sec, pl.vsc_loss_sec, pl.sc_loss_sec, 0.0]
    )

    flag = np.zeros(runs, dtype=np.int64)
    flag_left = np.zeros(runs, dtype=np.int64)
    cooldown = np.zeros(runs, dtype=np.int64)
    flag[:], laps_out, cooldown[:] = flag_now
    if flag_now[0] in (_VSC, _SC):
        # How long it stays out is not known yet, only that it has lasted `laps_out` laps
        low, high = (3, 5) if flag_now[0] == _SC else (1, 3)
        flag_left[:] = rng.integers(max(low, laps_out), high, size=runs) - laps_out
        cooldown[flag_left == 0] = 6
    extra = _start(lambda s: float(s.get("extra_wear", 0.0)))  # ordered wear, in laps
    extra_cost = np.array([extra_wear_cost(m, 1.0) for m in models])
    seen = {f: np.zeros(runs, dtype=bool) for f in (_VSC, _SC, _RED)}
    out = np.zeros(shape, dtype=bool)
    rejoin = np.full(shape, np.nan)  # finish time of the in-lap for cars that just pitted

    for lap in range(from_lap + 1, total_laps + 1):
        laps_left = total_laps - lap
        rain = rain_by_lap.get(lap, 0.0)
        if flag_mode == "realistic":
            # Retired cars move far behind; the later they stop, the better they are classified
            p_dnf = retirement_probability(
                age, cliff_lap[comp], wear=wear, risk=eng.dnf_risk, tyre_weight=eng.tyre_dnf_weight
            )
            if game is not None:
                p_dnf[:, focus] *= game.order(lap).risk
            stops_now = ~out & (rng.random(shape) < p_dnf)
            out |= stops_now
            cum += stops_now * 1e6 * (laps_left + 1)
        order = np.argsort(cum, axis=1, kind="stable")
        cliff = cliff_lap[comp]

        # Flags
        status = "1"
        if flag_mode == "historical":
            status = baseline.lap_track_status.get(lap, "1")
            if eng.inject_sc_lap is not None and eng.inject_sc_lap <= lap <= eng.inject_sc_lap + 2:
                status = "4"
            flag[:] = _SC if status == "4" else _VSC if status in ("6", "7") else _GREEN
        elif flag_mode == "realistic":
            hazard = _weather_multiplier(rain) * _phase_multiplier(lap, total_laps)
            close = np.sum(np.diff(np.sort(cum, axis=1), axis=1) < 0.85, axis=1)
            traffic = np.where(close <= 2, 0.85, np.where(close <= 5, 1.0, 1.30))
            worn = np.minimum(1.35, 1.0 + 0.07 * np.sum((age > cliff + 3) & ~out, axis=1))
            _mc_step_flags(
                rng,
                flag,
                flag_left,
                cooldown,
                p_sc=np.minimum(0.18, h_sc * hazard * traffic * worn),
                p_vsc=np.minimum(0.15, h_vsc * hazard * traffic * worn),
                p_yellow=np.minimum(0.14, h_yellow * hazard * traffic),
                red_share=min(0.35, profile.red_share_of_sc * (1.7 if rain >= 2.0 else 1.0)),
                red_allowed=lap < total_laps - 3,
                laps_left=laps_left,
            )
        for f, hit in seen.items():
            hit |= flag == f

        # Pit decisions (same priorities as _decide_ai_pit)
        stop_loss = loss_by_flag[flag][:, None] + np.where(focus, eng_pit_delta, 0.0)
        dry_choice = field_plan.choice[lap, used]
        dry_comp = np.minimum(comp, n_dry - 1)
        plan_age = np.minimum(age.astype(np.int64), field_plan.max_age)
        gain = field_plan.gain[lap, dry_comp, plan_age, used]
        if focus.any():
            dry_choice[:, focus] = focus_plan.choice[lap, used[:, focus]]
            gain[:, focus] = focus_plan.gain[
                lap, dry_comp[:, focus], plan_age[:, focus], used[:, focus]
            ]
        on_wets = comp >= n_dry
        life = _tyre_life(age, cliff, wear)

        target = np.full(shape, -1, dtype=np.int64)
        if laps_left >= MIN_LAPS_AFTER_STOP:
            if rain >= 0.65:
                if rain >= 2.8:
                    target[comp != wet_id] = wet_id
                    worn_wets = comp == wet_id
                else:
                    target[~on_wets] = inter_id
                    worn_wets = on_wets
                if laps_left >= 6:
                    target[worn_wets & (life <= 20.0)] = wet_id if rain >= 2.8 else inter_id
            else:
                needed = stop_loss + hesitation
                if not np.all(np.isnan(rejoin)):
                    near = np.abs(cum[:, :, None] - rejoin[:, None, :]) <= 2.8
                    near[:, np.arange(n_drv), np.arange(n_drv)] = False
                    needed = needed - UNDERCUT_THREAT_SEC * near.any(axis=2)
                target = np.where(~on_wets & (gain > needed), dry_choice, target)
                if rain < 0.15:
                    target = np.where(on_wets, dry_choice, target)
        if focus_schedule:
            planned_comp = focus_schedule.get(lap)
            target[:, focus] = -1 if planned_comp is None else comp_id[planned_comp]
        if game is not None:
            if lap in game.stops:
                target[:, focus] = comp_id[game.stops[lap]]
            elif game.manual_pit and lap < game.last_stop:
                target[:, focus] = -1
        red = flag == _RED
        if red.any():  # free tyre change
            free = np.full(shape, -1, dtype=np.int64)
            if rain >= 2.8:
                free[comp != wet_id] = wet_id
            elif rain >= 0.65:
                free[~on_wets] = inter_id
            elif rain < 0.15:
                free = np.where(on_wets | (gain > 0.0), dry_choice, free)
            if game is not None and (
                lap in game.stops or (game.manual_pit and lap <= game.last_stop)
            ):
                free[:, focus] = target[:, focus]
            target = np.where(red[:, None], free, target)
        pits = target >= 0

        # Lap times
        expected_t = (
            float(cal.base_lap_time_sec)
            + laps_left * cal.fuel_effect_sec_per_lap
            + (lap - 1) * cal.track_evolution_sec_per_lap
            + (offset[comp] + linear[comp] * (age - 1.0)
               + cliff_gain[comp] * np.maximum(0.0, age - cliff) ** 2) * wear * wear_draw
            + pace
            + pace_draw
        )
        if game is not None:
            order_now = game.order(lap)
            expected_t += extra_cost[comp] * extra
            expected_t[:, focus] += game.lap_time(lap)
        lap_t = expected_t + rng.normal(0.0, LAP_NOISE_SEC, size=shape)
        if rain >= 0.8:
            lap_t += np.where(on_wets, 0.0, min(18.0, 7.5 + rain * 2.8))
        elif rain >= 0.25:
            lap_t += np.where(on_wets, 0.0, 2.0 + rain * 1.5)
        elif rain < 0.15:
            lap_t += np.where(comp == inter_id, 5.5, np.where(comp == wet_id, 9.0, 0.0))
        if flag_mode == "historical":
            lap_t += neutral_lap_loss(
                baseline, lap, status, sc_default=SC_LAP_LOSS_SEC, vsc_default=VSC_LAP_LOSS_SEC
            )
        else:
            lap_t += np.array(
                [0.0, YELLOW_LAP_LOSS_SEC, VSC_LAP_LOSS_SEC, SC_LAP_LOSS_SEC, RED_LAP_LOSS_SEC]
            )[flag][:, None]

        slow_stop = (rng.random(shape) < 0.04) * rng.uniform(1.5, 4.0, size=shape)
        stop_loss = np.maximum(
            0.0, stop_loss + rng.normal(0.0, 0.28, size=shape) + slow_stop * ~red[:, None]
        )
        lap_t = np.maximum(45.0, lap_t + np.where(pits, stop_loss, 0.0))

        comp = np.where(pits, target, comp)
        used = np.where(
            pits, np.where(target < n_dry, used | (1 << np.maximum(target, 0)), RULE_WAIVED), used
        )
        age = np.where(pits, 1.0, age + 1.0)
        if game is not None:
            more = np.where(focus & ~pits, order_now.wear - 1.0, 0.0)
            age += more
            extra = np.where(pits, 0.0, extra + more)
        new_cum = cum + lap_t
        rejoin = np.where(pits, new_cum, np.nan)

        # Traffic under green, bunching behind the safety car
        green = flag == _GREEN
        # With a game the draws may not depend on the flags, or orders would shift them
        u = rng.random(shape) if game is not None or green.any() else None
        if green.any():
            c = resolve_traffic(
                *(np.take_along_axis(x, order, axis=1) for x in (cum, new_cum, expected_t, pits | out)),
                overtake_delta,
                lambda i, chance, u=u: u[:, i] < chance,
            )
            followed = new_cum.copy()
            np.put_along_axis(followed, order, c, axis=1)
            new_cum = np.where(green[:, None], followed, new_cum)
        bunching = (flag == _SC) | red
        if bunching.any():
            spacing = np.where(red, RED_SPACING_SEC, BUNCH_SPACING_SEC)[:, None]
            new_cum = np.where(
                bunching[:, None], bunch_field(
                    new_cum,
                    pits | out,
                    spacing,
                    lap_sec=float(cal.base_lap_time_sec),
                    slow_lap_loss=np.where(red, RED_LAP_LOSS_SEC, SC_LAP_LOSS_SEC)[:, None],
                ),
                new_cum,
            )
        cum = new_cum

    ranks = np.argsort(np.argsort(cum, axis=1, kind="stable"), axis=1, kind="stable") + 1
    neutralised = seen[_VSC] | seen[_SC] | seen[_RED]
    mc_flags = {
        "mc_clean_green_pct": round(float(np.mean(~neutralised)) * 100.0, 1),
        "mc_vsc_pct": round(float(np.mean(seen[_VSC])) * 100.0, 1),
        "mc_sc_pct": round(float(np.mean(seen[_SC])) * 100.0, 1),
        "mc_red_flag_pct": round(float(np.mean(seen[_RED])) * 100.0, 1),
    }
    drv_probs = {
        d: {"win_prob": 0.0, "podium_prob": 0.0, "points_prob": 0.0, "dnf_prob": 1.0}
        for d in baseline.drivers
    }
    for idx, d in enumerate(active):
        drv_probs[d] = {
            key: round(float(np.mean(ranks[:, idx] <= limit)), 4)
            for key, limit in (("win_prob", 1), ("podium_prob", 3), ("points_prob", 10))
        }
        drv_probs[d]["dnf_prob"] = round(float(np.mean(out[:, idx])), 4)
        drv_probs[d]["expected_pos"] = round(float(np.mean(ranks[:, idx])), 2)
    return mc_flags, drv_probs


def _rule_met(used_compounds: set[str]) -> bool:
    return bin(_rule_mask(used_compounds)).count("1") >= 2


def _game_forced_stop(
    game: GamePlan,
    plan: PitPlan,
    *,
    lap: int,
    total_laps: int,
    tyre_life: float,
    rain_mm: float,
    used_compounds: set[str],
) -> tuple[str | None, Text]:
    """With manual stops the engine steps in twice only: finished tyres, and the last chance to
    meet the two-compound rule. It knows nothing of later orders, so an order never changes the
    laps before it."""
    remaining = total_laps - lap
    if remaining < MIN_LAPS_AFTER_STOP:
        return None, NO_TEXT
    if rain_mm >= 0.65:
        compound = "WET" if rain_mm >= 2.8 else "INTERMEDIATE"
    else:
        compound = DRY_COMPOUNDS[plan.choice[lap, _rule_mask(used_compounds)]]
    if remaining == MIN_LAPS_AFTER_STOP and not _rule_met(used_compounds):
        game.warn("forced_stop_compound", lap)
        return compound, SECOND_COMPOUND_RULE
    if tyre_life <= TYRE_FINISHED_PCT:
        game.warn("forced_stop_tyre", lap)
        return compound, Text("Lastik bitti — zorunlu pit", "Tyres finished — forced stop")
    return None, NO_TEXT


def _game_warnings(
    game: GamePlan,
    warned: set[str],
    *,
    lap: int,
    total_laps: int,
    tyre_life: float,
    rain_mm: float,
    compound: str,
    used_compounds: set[str],
) -> None:
    """Tell the user, once per stint, what needs a decision after this lap."""
    remaining = total_laps - lap
    on_wets = compound in WET_COMPOUNDS
    due = {
        "tyre_critical": tyre_life <= TYRE_CRITICAL_PCT and remaining > MIN_LAPS_AFTER_STOP,
        "compound_rule_due": not _rule_met(used_compounds)
        and MIN_LAPS_AFTER_STOP < remaining <= MIN_LAPS_AFTER_STOP + RULE_WARNING_LAPS,
        "compound_rule_broken": not _rule_met(used_compounds) and remaining == 0,
        "wrong_tyres": (rain_mm < 0.15 if on_wets else rain_mm >= 0.65)
        and remaining > MIN_LAPS_AFTER_STOP,
    }
    for code, applies in due.items():
        if applies and code not in warned:
            warned.add(code)
            game.warn(code, lap)


def _classification(states: dict[str, dict[str, Any]]) -> list[str]:
    """Finishing order: most laps, then first over the line. Retired cars follow."""
    return sorted(
        states,
        key=lambda d: (
            states[d]["retired"],
            -states[d].get("retired_lap", states[d]["laps_done"] + 1),
            states[d]["cum_time"],
        ),
    )


def _gap_at_same_lap(car: dict[str, Any], winner: dict[str, Any] | None) -> float:
    """Seconds behind the winner when both had covered the same number of laps."""
    reference = winner["crossings"].get(car["laps_done"]) if winner else None
    return max(0.0, float(car["cum_time"]) - reference) if reference is not None else 0.0


def _stop_lapped_cars(
    states: dict[str, dict[str, Any]],
    handoff_states: dict[str, dict[str, Any]],
    lap_frames: list[ContinuationLapFrame],
    total_laps: int,
) -> str | None:
    """End the race of every car the first time it crosses the line after the winner finished.

    The lap loop runs every car to the full distance. This takes the surplus laps back, also from
    `lap_frames`, where a finished car keeps the state of its last lap. Returns the winner.
    """
    finishers = [d for d, s in states.items() if total_laps in s["crossings"]]
    if not finishers:
        return None
    winner = min(finishers, key=lambda d: states[d]["crossings"][total_laps])
    flag_sec = states[winner]["crossings"][total_laps]
    by_lap = {f.lap: {row.driver: row for row in f.drivers} for f in lap_frames}

    for d, car in states.items():
        crossings = car["crossings"]
        if handoff_states[d]["retired"]:
            car["cum_time"] = crossings.get(car["laps_done"], car["cum_time"])
            continue
        last = next((lap for lap in sorted(crossings) if crossings[lap] >= flag_sec), None)
        if last is None:  # retired before the flag
            car["laps_done"] = max(crossings, default=0)
            continue
        car["laps_done"] = last
        if last == total_laps:
            continue
        # A breakdown simulated for a later lap never happened
        car["retired"] = False
        car.pop("retired_lap", None)
        car["cum_time"] = crossings[last]
        car["pit_stops"] = [s for s in car["pit_stops"] if s.pit_lap <= last]
        row = by_lap.get(last, {}).get(d)
        if row is None:  # its last lap was already under way at the handoff
            start = handoff_states[d]
            car["compound"], car["tyre_age"] = start["compound"], start["tyre_age"]
            row = next(iter(by_lap.values()))[d]
            lap_sec = crossings[last] - crossings.get(last - 1, crossings[last] - row.lap_time_sec)
            gap = _gap_at_same_lap(car, states[winner])
            row = row.model_copy(
                update={
                    "lap_start_sec": round(crossings[last] - lap_sec, 3),
                    "lap_time_sec": round(lap_sec, 3),
                    "cum_time_sec": round(crossings[last], 3),
                    "compound": start["compound"],
                    "tyre_age": int(start["tyre_age"]),
                    "in_pit": False,
                    "pit_loss_sec": None,
                    "gap_to_leader_sec": round(gap, 3),
                    "retired": False,
                }
            )
        else:
            car["compound"], car["tyre_age"] = row.compound, row.tyre_age
        for lap, rows in by_lap.items():
            if lap > last:
                rows[d] = row.model_copy(update={"pos": rows[d].pos})

    order = _classification(states)
    for frame in lap_frames:
        rows = list(by_lap[frame.lap].values())
        if frame.lap == total_laps:
            rows = [by_lap[total_laps][d] for d in order]
        else:
            rows.sort(key=lambda row: (row.retired, row.pos))
        frame.drivers = [row.model_copy(update={"pos": i}) for i, row in enumerate(rows, start=1)]
    return winner


def simulate_race_continuation(
    *,
    baseline: RaceBaselineState,
    laps_df: pd.DataFrame,
    from_lap: int,
    focus_driver: str | None = None,
    flag_mode: str = "realistic",
    weather_mode: str = "actual",
    focus_stops: list[StrategyPlanStop] | None = None,
    engineering: CarEngineeringSetup | None = None,
    weather_df: pd.DataFrame | None = None,
    weather_radar: dict[str, Any] | None = None,
    telemetry_max_sec: float | None = None,
    monte_carlo_runs: int = 500,
    random_seed: int = 42,
    game: GameRequest | None = None,
) -> ContinuationResponse:
    """Continue any race from `from_lap` to checkered flag with real tyre, pit & probabilistic flag physics.

    With a `game` the user gives one driver orders, see `game.py`.
    """
    t0 = time.perf_counter()
    eng = engineering or CarEngineeringSetup()
    total_laps = int(baseline.total_laps)
    safe_from = first_lap_with_data(laps_df, max(1, min(total_laps - 1, int(from_lap))))
    cal = baseline.calibration

    focus = (
        focus_driver.upper().strip()
        if focus_driver and focus_driver.upper().strip() in baseline.drivers
        else baseline.drivers[0]
    )
    focus_schedule = {
        int(s.pit_lap): s.compound.upper().strip()
        for s in (focus_stops or [])
        if safe_from < int(s.pit_lap) < total_laps
    }

    plan_of_user: GamePlan | None = None
    luck: GameLuck | None = None
    odds_from = safe_from
    if game is not None:
        plan_of_user = GamePlan(game, safe_from, total_laps, cal.year)
        if plan_of_user.driver not in baseline.drivers:
            raise ValueError(f"Driver '{plan_of_user.driver}' not found in '{baseline.race_id}'.")
        focus, focus_schedule = plan_of_user.driver, {}
        luck = GameLuck(random_seed, total_laps, baseline.drivers)
        odds_from = min(total_laps, max(safe_from, game.odds_from_lap or safe_from))

    eng_pace, eng_deg, eng_ov_adj, eng_pit_delta, temp_deg_mult = _build_engineering_mods(eng)
    overtake_delta = max(0.2, float(cal.overtake_delta_sec) + eng_ov_adj)

    profile = resolve_hazard_profile(cal.gp, race_id=baseline.race_id)
    rain_by_lap = _lap_rain_series(
        total_laps, weather_mode, weather_df=weather_df, weather_radar=weather_radar, laps_df=laps_df
    )
    handoff_sec, states = _extract_handoff_state(
        baseline, laps_df, safe_from, telemetry_max_sec=telemetry_max_sec
    )
    handoff_states = copy.deepcopy(states)  # the lap loop below changes `states` in place

    # Base per-lap hazard rates from calibrated full-race probabilities
    h_sc_base = 1.0 - (1.0 - profile.base_sc_prob) ** (1.0 / max(1, total_laps))
    h_vsc_base = 1.0 - (1.0 - profile.base_vsc_prob) ** (1.0 / max(1, total_laps))
    h_yel_base = min(0.06, 1.3 * h_vsc_base)

    rng = np.random.default_rng(random_seed)
    plan_by_focus = dict(
        zip(
            (False, True),
            _build_pit_plans(baseline, total_laps, temp_deg_mult, eng_deg),
            strict=True,
        )
    )
    form = {d: float(rng.normal(0.0, PACE_DRIFT_SEC)) for d in baseline.drivers}
    hesitation = {d: float(rng.normal(0.0, PIT_HESITATION_SEC)) for d in baseline.drivers}
    dnf_rng = np.random.default_rng(random_seed + 2003)  # keeps flags and pace per seed unchanged
    flag_events: list[ContinuationFlagEvent] = []
    pit_events: list[ContinuationPitEvent] = []
    lap_frames: list[ContinuationLapFrame] = []

    active_flag = "GREEN"
    flag_remaining = 0
    cooldown = 0
    just_pitted_times: dict[str, float] = {}
    flag_laps = 0  # laps the current flag has been out
    odds_state = (handoff_states, (_GREEN, 0, 0))
    game_laps: list[GameLap] = []
    warned: set[str] = set()  # once per stint

    green_pit = float(cal.pit_loss.green_flag_loss_sec)
    vsc_pit = float(cal.pit_loss.vsc_loss_sec)
    sc_pit = float(cal.pit_loss.sc_loss_sec)

    for lap in range(safe_from + 1, total_laps + 1):
        rain_mm = rain_by_lap.get(lap, 0.0)
        w_mult = _weather_multiplier(rain_mm)
        p_mult = _phase_multiplier(lap, total_laps)

        if flag_mode == "realistic":
            for d in baseline.drivers:
                st_d = states[d]
                if st_d["retired"]:
                    continue
                mdl = _compound_model_with_wet_synth(
                    baseline.compound_models, st_d["compound"], cal.anchor_compound
                )
                p_dnf = retirement_probability(
                    st_d["tyre_age"],
                    mdl.cliff_start_lap,
                    wear=temp_deg_mult * (eng_deg if d == focus else 1.0),
                    risk=eng.dnf_risk,
                    tyre_weight=eng.tyre_dnf_weight,
                )
                if luck is not None and plan_of_user is not None:
                    if d == focus:
                        p_dnf = p_dnf * plan_of_user.order(lap).risk
                    draw_dnf = luck.failure(lap, d)
                else:
                    draw_dnf = float(dnf_rng.random())
                if draw_dnf < p_dnf:
                    st_d["retired"] = True
                    st_d["retired_lap"] = lap
        active_drivers = [d for d in baseline.drivers if not states[d]["retired"]]
        order = sorted(active_drivers, key=lambda d: states[d]["cum_time"])
        leader_t = states[order[0]]["cum_time"] if order else handoff_sec

        # Traffic & tyre cliff metrics for realistic flag hazard
        close_battles = 0
        cliff_cars = 0
        for idx, d in enumerate(order):
            if idx > 0 and (states[d]["cum_time"] - states[order[idx - 1]]["cum_time"]) < 0.85:
                close_battles += 1
            mdl = _compound_model_with_wet_synth(
                baseline.compound_models, states[d]["compound"], cal.anchor_compound
            )
            if states[d]["tyre_age"] > mdl.cliff_start_lap + 3:
                cliff_cars += 1

        t_mult = 0.85 if close_battles <= 2 else (1.0 if close_battles <= 5 else 1.30)
        c_mult = min(1.35, 1.0 + 0.07 * cliff_cars)

        # Determine lap flag status
        flag_before = active_flag if flag_remaining > 0 else ""
        if flag_remaining > 0:
            flag_remaining -= 1
            if flag_remaining == 0 and active_flag in ("SC", "VSC", "RED"):
                cooldown = 6
        else:
            active_flag = "GREEN"
            if flag_mode == "historical":
                st = baseline.lap_track_status.get(lap, "1")
                if eng.inject_sc_lap is not None and eng.inject_sc_lap <= lap <= eng.inject_sc_lap + 2:
                    st = "4"
                if st == "4":
                    active_flag = "SC"
                    flag_events.append(
                        ContinuationFlagEvent(
                            lap=lap,
                            end_lap=lap,
                            flag_type="SC",
                            duration_laps=1,
                            cause_tr="Tarihsel yarış verisindeki Güvenlik Aracı",
                            cause_en="Safety Car from the real race",
                            trigger_probability_pct=100.0,
                            session_time_sec=round(leader_t, 2),
                        )
                    )
                elif st in ("6", "7"):
                    active_flag = "VSC"
                    flag_events.append(
                        ContinuationFlagEvent(
                            lap=lap,
                            end_lap=lap,
                            flag_type="VSC",
                            duration_laps=1,
                            cause_tr="Tarihsel yarış verisindeki Sanal Güvenlik Aracı (VSC)",
                            cause_en="Virtual Safety Car (VSC) from the real race",
                            trigger_probability_pct=100.0,
                            session_time_sec=round(leader_t, 2),
                        )
                    )
            elif flag_mode == "realistic":
                if cooldown > 0:
                    cooldown -= 1
                else:
                    p_sc = min(0.18, h_sc_base * p_mult * w_mult * t_mult * c_mult)
                    p_vsc = min(0.15, h_vsc_base * p_mult * w_mult * t_mult * c_mult)
                    p_yel = min(0.14, h_yel_base * p_mult * w_mult * t_mult)
                    draw = float(rng.random()) if luck is None else float(luck.flag[lap, 0])

                    triggered: str | None = None
                    dur = 1
                    trig_prob = 0.0
                    if draw < p_sc:
                        red_p = min(0.35, profile.red_share_of_sc * (1.7 if rain_mm >= 2.0 else 1.0))
                        red_draw = float(rng.random()) if luck is None else float(luck.flag[lap, 1])
                        if red_draw < red_p and lap < total_laps - 3:
                            triggered = "RED"
                            dur = 1
                            trig_prob = round(p_sc * red_p * 100.0, 2)
                        else:
                            triggered = "SC"
                            dur = (
                                int(rng.integers(3, 5))
                                if luck is None
                                else 3 + int(2 * luck.flag[lap, 2])
                            )
                            trig_prob = round(p_sc * 100.0, 2)
                    elif draw < p_sc + p_vsc:
                        triggered = "VSC"
                        dur = (
                            int(rng.integers(1, 3))
                            if luck is None
                            else 1 + int(2 * luck.flag[lap, 2])
                        )
                        trig_prob = round(p_vsc * 100.0, 2)
                    elif draw < p_sc + p_vsc + p_yel:
                        triggered = "YELLOW"
                        dur = 1
                        trig_prob = round(p_yel * 100.0, 2)

                    if triggered is not None:
                        dur = min(dur, max(1, total_laps - lap))
                        active_flag = triggered
                        flag_remaining = dur - 1
                        if flag_remaining == 0 and triggered in ("SC", "VSC", "RED"):
                            cooldown = 6
                        cause = _choose_flag_cause(
                            triggered, rain_mm, close_battles, cliff_cars, profile
                        )
                        flag_events.append(
                            ContinuationFlagEvent(
                                lap=lap,
                                end_lap=lap + dur - 1,
                                flag_type=triggered,
                                duration_laps=dur,
                                cause_tr=cause.tr,
                                cause_en=cause.en,
                                trigger_probability_pct=trig_prob,
                                session_time_sec=round(leader_t, 2),
                            )
                        )

        flag_laps = flag_laps + 1 if flag_before == active_flag else 1

        new_just_pitted: dict[str, float] = {}
        new_lap_t: dict[str, float] = {}
        new_cum: dict[str, float] = {}
        pit_flag_map: dict[str, tuple[bool, float | None]] = {}
        lap_starts: dict[str, float] = {}

        expected_t: dict[str, float] = {}
        stop_loss = {"SC": sc_pit, "VSC": vsc_pit, "RED": 0.0}.get(active_flag, green_pit)
        for d in order:
            st_d = states[d]
            lap_starts[d] = st_d["cum_time"]
            cur_comp = st_d["compound"]
            # Ordered wear only exists in a game: elsewhere ages are whole laps
            extra_wear = float(st_d.get("extra_wear", 0.0))
            cur_age = int(st_d["tyre_age"])
            worn_age = cur_age + extra_wear if extra_wear else cur_age
            deg_m = temp_deg_mult * (eng_deg if d == focus else 1.0)
            mdl = _compound_model_with_wet_synth(baseline.compound_models, cur_comp, cal.anchor_compound)
            t_life = _tyre_life_pct(mdl, worn_age, deg_mult=deg_m)

            # Decide pit stop
            pit_comp: str | None = None
            pit_reason = NO_TEXT
            played = plan_of_user if d == focus else None
            if played is not None and lap in played.stops:
                pit_comp = played.stops[lap]
                swap = f"{cur_comp[0]}→{pit_comp[0]}"
                pit_reason = Text(f"Oyuncu emri ({swap})", f"Player order ({swap})")
            elif played is not None and played.manual_pit:
                pit_comp, pit_reason = _game_forced_stop(
                    played,
                    plan_by_focus[True],
                    lap=lap,
                    total_laps=total_laps,
                    tyre_life=t_life,
                    rain_mm=rain_mm,
                    used_compounds=st_d["used_compounds"],
                )
            elif active_flag == "RED":
                # Free tyre change under Red Flag!
                if rain_mm >= 2.8 and cur_comp != "WET":
                    pit_comp = "WET"
                    pit_reason = Text(
                        "Kırmızı bayrak ücretsiz lastik değişimi → Wet",
                        "Free tyre change under the red flag → Wet",
                    )
                elif 0.65 <= rain_mm < 2.8 and cur_comp not in ("INTERMEDIATE", "WET"):
                    pit_comp = "INTERMEDIATE"
                    pit_reason = Text(
                        "Kırmızı bayrak ücretsiz değişim → Inter",
                        "Free tyre change under the red flag → Inter",
                    )
                elif rain_mm < 0.15:
                    plan = plan_by_focus[d == focus]
                    mask = _rule_mask(st_d["used_compounds"])
                    if cur_comp in WET_COMPOUNDS or (
                        plan.gain[
                            lap,
                            DRY_COMPOUNDS.index(cur_comp),
                            min(int(worn_age), plan.max_age),
                            mask,
                        ]
                        > 0
                    ):
                        pit_comp = DRY_COMPOUNDS[plan.choice[lap, mask]]
                        swap = f"{cur_comp[0]}→{pit_comp[0]}"
                        pit_reason = Text(
                            f"Kırmızı bayrak ücretsiz lastik değişimi ({swap})",
                            f"Free tyre change under the red flag ({swap})",
                        )
            elif d == focus and focus_schedule:
                if lap in focus_schedule:
                    pit_comp = focus_schedule[lap]
                    swap = f"{cur_comp[0]}→{pit_comp[0]}"
                    pit_reason = Text(
                        f"Kullanıcı planlı pit ({swap})", f"Stop planned by the user ({swap})"
                    )
            else:
                rival_near = any(
                    abs(st_d["cum_time"] - pt) <= 2.8 for od, pt in just_pitted_times.items() if od != d
                )
                pit_comp, pit_reason = _decide_ai_pit(
                    plan=plan_by_focus[d == focus],
                    lap=lap,
                    total_laps=total_laps,
                    flag=active_flag,
                    rain_mm=rain_mm,
                    compound=cur_comp,
                    tyre_age=int(worn_age),
                    tyre_life=t_life,
                    used_compounds=st_d["used_compounds"],
                    stop_loss=stop_loss + (eng_pit_delta if d == focus else 0.0),
                    hesitation=hesitation[d],
                    rival_just_pitted_near=rival_near,
                )

            # Base clean pace
            fuel = (total_laps - lap) * cal.fuel_effect_sec_per_lap
            evo = (lap - 1) * cal.track_evolution_sec_per_lap
            tyre_delta = _compound_delta(mdl, worn_age) * deg_m
            drv_pace = baseline.driver_residuals.get(d, 0.0) + (eng_pace if d == focus else 0.0)
            expected_t[d] = float(
                cal.base_lap_time_sec + fuel + evo + tyre_delta + drv_pace + form[d]
            )
            if played is not None:
                expected_t[d] += played.lap_time(lap) + float(
                    extra_wear_cost(mdl, extra_wear)
                )
            lap_t = expected_t[d] + (
                float(rng.normal(0.0, LAP_NOISE_SEC))
                if luck is None
                else LAP_NOISE_SEC * luck.lap_noise(lap, d)
            )

            # Weather / compound mismatch physics
            if rain_mm >= 0.8 and cur_comp in DRY_COMPOUNDS:
                lap_t += min(18.0, 7.5 + rain_mm * 2.8)
            elif rain_mm < 0.15 and cur_comp in WET_COMPOUNDS:
                lap_t += 5.5 if cur_comp == "INTERMEDIATE" else 9.0
            elif rain_mm >= 0.25 and cur_comp in DRY_COMPOUNDS:
                lap_t += 2.0 + rain_mm * 1.5

            # Flag pace adjustments
            if active_flag == "YELLOW":
                lap_t += YELLOW_LAP_LOSS_SEC
            elif active_flag == "RED":
                lap_t += RED_LAP_LOSS_SEC
            elif flag_mode == "historical":
                lap_t += neutral_lap_loss(
                    baseline,
                    lap,
                    {"SC": "4", "VSC": "6"}.get(active_flag, "1"),
                    sc_default=SC_LAP_LOSS_SEC,
                    vsc_default=VSC_LAP_LOSS_SEC,
                )
            elif active_flag == "VSC":
                lap_t += VSC_LAP_LOSS_SEC
            elif active_flag == "SC":
                lap_t += SC_LAP_LOSS_SEC

            in_pit = False
            pit_loss_val: float | None = None
            if pit_comp is not None:
                in_pit = True
                pit_loss_val = stop_loss + (eng_pit_delta if d == focus else 0.0)
                if active_flag != "RED":
                    pit_loss_val += (
                        float(rng.normal(0.0, 0.28))
                        if luck is None
                        else 0.28 * luck.pit_noise(lap, d)
                    )
                pit_loss_val = round(max(0.0, pit_loss_val), 2)
                lap_t += pit_loss_val

                pit_events.append(
                    ContinuationPitEvent(
                        driver=d,
                        team=baseline.teams.get(d, ""),
                        lap=lap,
                        old_compound=cur_comp,
                        new_compound=pit_comp,
                        pit_loss_sec=pit_loss_val,
                        reason_tr=pit_reason.tr,
                        reason_en=pit_reason.en,
                        session_time_sec=round(st_d["cum_time"] + lap_t, 2),
                    )
                )
                st_d["pit_stops"].append(StrategyPlanStop(pit_lap=lap, compound=pit_comp))
                st_d["compound"] = pit_comp
                st_d["used_compounds"].add(pit_comp)
                st_d["tyre_age"] = 1
                if played is not None:
                    st_d["extra_wear"] = 0.0
                    warned.clear()
                new_just_pitted[d] = st_d["cum_time"] + lap_t
            else:
                st_d["tyre_age"] = cur_age + 1
                if played is not None:
                    st_d["extra_wear"] = extra_wear + played.order(lap).wear - 1.0

            pit_flag_map[d] = (in_pit, pit_loss_val)
            new_lap_t[d] = max(45.0, lap_t)
            new_cum[d] = st_d["cum_time"] + new_lap_t[d]

        # Following and passing under green, bunching behind the safety car
        finish = np.array([[new_cum[d] for d in order]])
        pitted = np.array([[pit_flag_map[d][0] for d in order]])
        if active_flag == "GREEN":
            u = rng.random(len(order)) if luck is None else luck.passing(lap, order)
            finish = resolve_traffic(
                np.array([[states[d]["cum_time"] for d in order]]),
                finish,
                np.array([[expected_t[d] for d in order]]),
                pitted,
                overtake_delta,
                lambda i, chance, u=u: u[i] < chance,
            )
        elif active_flag in ("SC", "RED"):
            finish = bunch_field(
                finish,
                pitted,
                RED_SPACING_SEC if active_flag == "RED" else BUNCH_SPACING_SEC,
                lap_sec=float(cal.base_lap_time_sec),
                slow_lap_loss=RED_LAP_LOSS_SEC if active_flag == "RED" else SC_LAP_LOSS_SEC,
            )
        for d, t_end in zip(order, finish[0], strict=True):
            new_cum[d] = float(t_end)
            new_lap_t[d] = max(1.0, new_cum[d] - lap_starts[d])

        just_pitted_times = new_just_pitted
        for d in order:
            states[d]["cum_time"] = new_cum[d]
            states[d]["crossings"][lap] = new_cum[d]

        ranked = sorted(order, key=lambda d: states[d]["cum_time"])
        new_leader = states[ranked[0]]["cum_time"] if ranked else handoff_sec
        frame_drivers: list[ContinuationDriverLapState] = []
        for pos_i, d in enumerate(ranked, start=1):
            st_d = states[d]
            deg_m = temp_deg_mult * (eng_deg if d == focus else 1.0)
            mdl = _compound_model_with_wet_synth(baseline.compound_models, st_d["compound"], cal.anchor_compound)
            t_life_end = _tyre_life_pct(
                mdl, st_d["tyre_age"] + st_d.get("extra_wear", 0), deg_mult=deg_m
            )
            in_p, p_loss = pit_flag_map[d]
            frame_drivers.append(
                ContinuationDriverLapState(
                    driver=d,
                    pos=pos_i,
                    lap_start_sec=round(lap_starts[d], 3),
                    lap_time_sec=round(new_lap_t[d], 3),
                    cum_time_sec=round(new_cum[d], 3),
                    compound=st_d["compound"],
                    tyre_age=int(st_d["tyre_age"]),
                    tyre_life_pct=t_life_end,
                    in_pit=in_p,
                    pit_loss_sec=p_loss,
                    gap_to_leader_sec=round(max(0.0, new_cum[d] - new_leader), 3),
                    retired=False,
                )
            )

            if plan_of_user is not None and d == focus:
                energy = plan_of_user.energy(lap)
                game_laps.append(
                    GameLap(
                        lap=lap,
                        pace=plan_of_user.pace(lap),
                        tyre_life_pct=t_life_end,
                        compound=st_d["compound"],
                        position=pos_i,
                        fuel=energy.fuel,
                        battery=energy.battery,
                        fuel_laps=energy.fuel_laps,
                        battery_pct=energy.battery_pct,
                    )
                )
                _game_warnings(
                    plan_of_user,
                    warned,
                    lap=lap,
                    total_laps=total_laps,
                    tyre_life=t_life_end,
                    rain_mm=rain_mm,
                    compound=st_d["compound"],
                    used_compounds=st_d["used_compounds"],
                )
        if plan_of_user is not None and lap == odds_from:
            code = {"YELLOW": _YELLOW, "VSC": _VSC, "SC": _SC, "RED": _RED}.get(active_flag, _GREEN)
            odds_state = (copy.deepcopy(states), (code, flag_laps, cooldown))

        # Keep retired drivers listed at back
        for d in baseline.drivers:
            if states[d]["retired"]:
                frame_drivers.append(
                    ContinuationDriverLapState(
                        driver=d,
                        pos=len(frame_drivers) + 1,
                        lap_start_sec=round(handoff_sec, 3),
                        lap_time_sec=0.0,
                        cum_time_sec=round(states[d]["cum_time"], 3),
                        compound=states[d]["compound"],
                        tyre_age=int(states[d]["tyre_age"]),
                        tyre_life_pct=0.0,
                        in_pit=False,
                        pit_loss_sec=None,
                        gap_to_leader_sec=999.0,
                        retired=True,
                    )
                )

        lap_frames.append(
            ContinuationLapFrame(
                lap=lap,
                flag=active_flag,
                rain_mm=round(rain_mm, 2),
                drivers=frame_drivers,
            )
        )

    winner = _stop_lapped_cars(states, handoff_states, lap_frames, total_laps)
    pit_events = [e for e in pit_events if e.lap <= states[e.driver]["laps_done"]]

    # Monte Carlo odds across N runs (honest flag frequency & finish probabilities)
    mc_flags, drv_probs = _run_continuation_monte_carlo(
        baseline=baseline,
        handoff_states=handoff_states,
        from_lap=safe_from,
        total_laps=total_laps,
        profile=profile,
        flag_mode=flag_mode,
        rain_by_lap=rain_by_lap,
        runs=monte_carlo_runs,
        random_seed=random_seed,
        focus_driver=focus,
        focus_schedule=focus_schedule,
        eng=eng,
        game=plan_of_user,
    )

    game_result: GameResult | None = None
    if plan_of_user is not None:
        chances = drv_probs[focus]
        if odds_from > safe_from:
            chances = _run_continuation_monte_carlo(
                baseline=baseline,
                handoff_states=odds_state[0],
                from_lap=odds_from,
                total_laps=total_laps,
                profile=profile,
                flag_mode=flag_mode,
                rain_by_lap=rain_by_lap,
                runs=monte_carlo_runs,
                random_seed=random_seed,
                focus_driver=focus,
                focus_schedule={},
                eng=eng,
                game=plan_of_user,
                flag_now=odds_state[1],
            )[1][focus]
        # A car that is already out only loses no more places
        place_out = _classification(odds_state[0]).index(focus) + 1
        game_result = GameResult(
            driver=focus,
            odds=GameOdds(
                from_lap=odds_from,
                expected_pos=chances.get("expected_pos", float(place_out)),
                win_prob=chances["win_prob"],
                podium_prob=chances["podium_prob"],
                points_prob=chances["points_prob"],
                runs=monte_carlo_runs,
            ),
            laps=[row for row in game_laps if row.lap <= states[focus]["laps_done"]],
            warnings=[
                w
                for w in plan_of_user.warnings
                if w.code == "pit_order_ignored" or w.lap <= states[focus]["laps_done"]
            ],
        )

    avg_rain = float(np.mean([rain_by_lap.get(lp, 0.0) for lp in range(safe_from + 1, total_laps + 1)]))
    w_mult_avg = _weather_multiplier(avg_rain)
    remaining_cnt = max(1, total_laps - safe_from)
    eff_sc_rem = (
        0.0
        if flag_mode == "green_only"
        else round((1.0 - (1.0 - min(0.22, h_sc_base * w_mult_avg)) ** remaining_cnt) * 100.0, 1)
    )

    if flag_mode == "green_only":
        explanation = Text(
            "Temiz yarış modu seçildi: tüm turlar %100 yeşil bayrak altında koşuldu.",
            "Clean race mode: every lap was run under the green flag.",
        )
    elif flag_mode == "historical":
        explanation = Text(
            "Sadece gerçek yarış kaydındaki tarihsel SC/VSC bayrakları kullanıldı.",
            "Only the SC/VSC periods of the real race were used.",
        )
    else:
        explanation = Text(
            f"{profile.tier} riskli pist profili + hava çarpanı ({w_mult_avg:.2f}x). "
            f"{monte_carlo_runs} Monte Carlo simülasyonunun %{mc_flags['mc_clean_green_pct']:.1f} kadarı "
            f"hiç SC/VSC olmadan yeşil bayrakla bitti.",
            f"{profile.tier_en}-risk circuit profile + weather multiplier ({w_mult_avg:.2f}x). "
            f"{mc_flags['mc_clean_green_pct']:.1f}% of {monte_carlo_runs} Monte Carlo simulations "
            f"finished green, with no SC or VSC.",
        )

    hazard_audit = ContinuationHazardAudit(
        circuit_risk_tier=profile.tier,
        circuit_risk_tier_en=profile.tier_en,
        base_race_sc_prob_pct=round(profile.base_sc_prob * 100.0, 1),
        base_race_vsc_prob_pct=round(profile.base_vsc_prob * 100.0, 1),
        weather_multiplier=round(w_mult_avg, 2),
        effective_remaining_sc_prob_pct=eff_sc_rem,
        mc_clean_green_pct=mc_flags["mc_clean_green_pct"],
        mc_vsc_pct=mc_flags["mc_vsc_pct"],
        mc_sc_pct=mc_flags["mc_sc_pct"],
        mc_red_flag_pct=mc_flags["mc_red_flag_pct"],
        explanation_tr=explanation.tr,
        explanation_en=explanation.en,
    )

    # Build final standings
    final_order = _classification(states)
    standings: list[ContinuationDriverSummary] = []
    for pos_i, d in enumerate(final_order, start=1):
        st_d = states[d]
        mdl = _compound_model_with_wet_synth(baseline.compound_models, st_d["compound"], cal.anchor_compound)
        deg_m = temp_deg_mult * (eng_deg if d == focus else 1.0)
        probs = drv_probs[d]
        standings.append(
            ContinuationDriverSummary(
                driver=d,
                team=baseline.teams.get(d, ""),
                start_pos_at_handoff=int(st_d["start_pos"]),
                simulated_finish_pos=pos_i,
                total_race_time_sec=round(float(st_d["cum_time"]), 3),
                gap_to_winner_sec=round(_gap_at_same_lap(st_d, states.get(winner or "")), 3),
                laps_completed=int(st_d["laps_done"]),
                win_prob=probs["win_prob"],
                podium_prob=probs["podium_prob"],
                points_prob=probs["points_prob"],
                dnf_prob=probs["dnf_prob"],
                retired_lap=st_d.get("retired_lap", st_d["laps_done"] + 1 if st_d["retired"] else None),
                pit_stops=st_d["pit_stops"],
                final_compound=st_d["compound"],
                final_tyre_life_pct=(
                    _tyre_life_pct(mdl, st_d["tyre_age"] + st_d.get("extra_wear", 0), deg_mult=deg_m)
                    if not st_d["retired"]
                    else 0.0
                ),
            )
        )

    sim_finish_sec = max(
        (d.cum_time_sec for f in lap_frames for d in f.drivers if not d.retired),
        default=handoff_sec,
    )
    notes = [
        Text(
            f"Tur {safe_from} → {total_laps} simüle edildi ({len(pit_events)} pit stop, {len(flag_events)} bayrak olayı).",
            f"Simulated laps {safe_from} → {total_laps} ({len(pit_events)} pit stops, {len(flag_events)} flag events).",
        ),
    ]
    if not flag_events:
        notes.append(
            Text(
                "Bu senaryoda pist tamamen yeşil bayrakta kaldı (0 SC, 0 VSC).",
                "The track stayed green throughout this scenario (0 SC, 0 VSC).",
            )
        )
    else:
        counts: dict[str, int] = {}
        for ev in flag_events:
            counts[ev.flag_type] = counts.get(ev.flag_type, 0) + 1
        tally = ", ".join(f"{k}: {v}" for k, v in counts.items())
        notes.append(Text(f"Bayrak özeti: {tally}", f"Flag summary: {tally}"))
    dnfs = [(d, states[d]["retired_lap"]) for d in final_order if "retired_lap" in states[d]]
    if dnfs:
        notes.append(
            Text(
                "Yarış dışı kalan: " + ", ".join(f"{d} (tur {lap})" for d, lap in dnfs),
                "Retired: " + ", ".join(f"{d} (lap {lap})" for d, lap in dnfs),
            )
        )
    if avg_rain >= 0.4:
        notes.append(
            Text(
                f"Ortalama yağış {avg_rain:.1f} mm/sa — ıslak zemin geçiş kuralları aktifti.",
                f"Average rain {avg_rain:.1f} mm/h — wet-track tyre rules were active.",
            )
        )

    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return ContinuationResponse(
        race_id=baseline.race_id,
        from_lap=safe_from,
        total_laps=total_laps,
        handoff_time_sec=handoff_sec,
        simulated_finish_time_sec=round(sim_finish_sec, 3),
        flag_mode=flag_mode,
        weather_mode=weather_mode,
        random_seed=random_seed,
        runtime_ms=runtime_ms,
        hazard_audit=hazard_audit,
        flag_events=flag_events,
        pit_events=pit_events,
        standings=standings,
        lap_frames=lap_frames,
        notes=[n.tr for n in notes],
        notes_en=[n.en for n in notes],
        game=game_result,
    )
