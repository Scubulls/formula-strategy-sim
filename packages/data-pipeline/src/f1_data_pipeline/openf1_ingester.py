"""On-demand multi-circuit ingestion from OpenF1 v1 into canonical Formula Strategy Sim Parquet schemas."""

from __future__ import annotations

import asyncio
import logging
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from f1_data_pipeline.calibration import calibrate_race
from f1_data_pipeline.config import PipelineSettings, make_race_id
from f1_data_pipeline.geometry import compute_track_bounds, normalize_xy
from f1_data_pipeline.openf1_client import OpenF1Client, OpenF1RestrictedError
from f1_data_pipeline.race_story import fill_statuses, reconcile_stops
from f1_data_pipeline.schemas import SessionMeta
from f1_data_pipeline.storage import RaceStore
from f1_data_pipeline.telemetry import DRS_OPEN_CODES

logger = logging.getLogger(__name__)

# A driver whose download fails (OpenF1 rate limits, timeouts) is retried after a pause.
TELEMETRY_PASSES = 3
TELEMETRY_RETRY_WAIT_SEC = 15.0

# Downloads besides telemetry: nine tables and the reference lap
TABLE_DOWNLOADS = 10
TYPICAL_DRIVERS = 20


class SessionDataMissingError(ValueError):
    """OpenF1 does not have this session, or has no laps for it (yet)."""


@dataclass(frozen=True)
class IngestProgress:
    """How far an import is. `done` and `total` count downloads; `total` is a guess until the
    drivers are known. `cars_done` counts the cars whose telemetry has arrived."""

    stage: str  # "tables", "telemetry" or "saving"
    done: int
    total: int
    cars_done: int = 0
    cars_total: int = 0


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _infer_corners_from_curvature(track_df: pd.DataFrame, max_corners: int = 16) -> pd.DataFrame:
    """Estimate numbered corner apex markers from local heading curvature peaks."""
    if len(track_df) < 20:
        return pd.DataFrame(
            columns=["number", "letter", "x", "y", "norm_x", "norm_y", "distance", "angle"]
        )

    x = track_df["x"].to_numpy(dtype=np.float64)
    y = track_df["y"].to_numpy(dtype=np.float64)
    dx = np.gradient(x)
    dy = np.gradient(y)
    angles = np.unwrap(np.arctan2(dy, dx))
    curv = np.abs(np.gradient(angles))
    # Smooth slightly with moving average
    kernel = np.ones(5) / 5.0
    curv_smooth = np.convolve(curv, kernel, mode="same")

    min_sep = max(10, len(track_df) // 22)
    peaks: list[int] = []
    threshold = float(np.percentile(curv_smooth, 80))
    for i in range(2, len(curv_smooth) - 2):
        if curv_smooth[i] >= threshold and curv_smooth[i] >= curv_smooth[i - 1] and curv_smooth[i] >= curv_smooth[i + 1]:
            if not peaks or (i - peaks[-1]) >= min_sep:
                peaks.append(i)
            elif curv_smooth[i] > curv_smooth[peaks[-1]]:
                peaks[-1] = i

    peaks = peaks[:max_corners]
    rows = [
        {
            "number": idx + 1,
            "letter": "",
            "x": float(track_df.iloc[p]["x"]),
            "y": float(track_df.iloc[p]["y"]),
            "norm_x": float(track_df.iloc[p]["norm_x"]),
            "norm_y": float(track_df.iloc[p]["norm_y"]),
            "distance": float(track_df.iloc[p]["distance"]),
            "angle": float(np.rad2deg(angles[p])),
        }
        for idx, p in enumerate(peaks)
    ]
    return pd.DataFrame(rows)


def _resample_openf1_driver_telemetry(
    driver_abbr: str,
    loc_rows: list[dict[str, Any]],
    car_rows: list[dict[str, Any]],
    t0_dt: datetime,
    hz: float,
    bounds: Any,
) -> pd.DataFrame:
    if len(loc_rows) < 3:
        return pd.DataFrame()

    ldf = pd.DataFrame(loc_rows)
    ldf["_dt"] = pd.to_datetime(ldf["date"], utc=True, errors="coerce")
    ldf = ldf.dropna(subset=["_dt", "x", "y"]).sort_values("_dt")
    if len(ldf) < 3:
        return pd.DataFrame()
    lt = (ldf["_dt"] - pd.Timestamp(t0_dt)).dt.total_seconds().to_numpy(dtype=np.float64)
    _, uniq_l = np.unique(lt, return_index=True)
    lt = lt[uniq_l]
    lx = pd.to_numeric(ldf["x"], errors="coerce").to_numpy(dtype=np.float64)[uniq_l]
    ly = pd.to_numeric(ldf["y"], errors="coerce").to_numpy(dtype=np.float64)[uniq_l]
    lz = (
        pd.to_numeric(ldf["z"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)[uniq_l]
        if "z" in ldf.columns
        else np.zeros_like(lx)
    )

    t_min = float(lt[0])
    t_max = float(lt[-1])
    if t_max <= t_min:
        return pd.DataFrame()
    dt = 1.0 / max(hz, 0.5)
    grid = np.arange(np.ceil(t_min / dt) * dt, t_max, dt, dtype=np.float64)
    if len(grid) == 0:
        return pd.DataFrame()

    x_i = np.interp(grid, lt, lx)
    y_i = np.interp(grid, lt, ly)
    z_i = np.interp(grid, lt, lz)
    nx, ny = normalize_xy(x_i, y_i, bounds)

    if car_rows:
        cdf = pd.DataFrame(car_rows)
        cdf["_dt"] = pd.to_datetime(cdf["date"], utc=True, errors="coerce")
        cdf = cdf.dropna(subset=["_dt"]).sort_values("_dt")
        ct = (cdf["_dt"] - pd.Timestamp(t0_dt)).dt.total_seconds().to_numpy(dtype=np.float64)
        _, uniq_c = np.unique(ct, return_index=True)
        ct = ct[uniq_c]
        speed = np.clip(
            np.interp(grid, ct, pd.to_numeric(cdf.get("speed", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]),
            0.0,
            400.0,
        )
        rpm = np.clip(
            np.interp(grid, ct, pd.to_numeric(cdf.get("rpm", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]),
            0.0,
            16000.0,
        )
        throttle = np.clip(
            np.interp(grid, ct, pd.to_numeric(cdf.get("throttle", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]),
            0.0,
            100.0,
        )
        brake_src = pd.to_numeric(cdf.get("brake", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]
        gear_src = pd.to_numeric(cdf.get("n_gear", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]
        drs_src = pd.to_numeric(cdf.get("drs", 0), errors="coerce").fillna(0).to_numpy()[uniq_c]
        idx_c = np.clip(np.searchsorted(ct, grid, side="right") - 1, 0, len(ct) - 1)
        brake = (brake_src[idx_c] > 0).astype(np.int64)
        gear = np.clip(np.rint(gear_src[idx_c]), 0, 8).astype(np.int64)
        drs = np.rint(drs_src[idx_c]).astype(np.int64)
    else:
        speed = np.zeros_like(grid)
        rpm = np.zeros_like(grid)
        throttle = np.zeros_like(grid)
        brake = np.zeros(len(grid), dtype=np.int64)
        gear = np.zeros(len(grid), dtype=np.int64)
        drs = np.zeros(len(grid), dtype=np.int64)

    return pd.DataFrame(
        {
            "session_time_sec": np.round(grid, 3),
            "driver": driver_abbr,
            "x": x_i,
            "y": y_i,
            "z": z_i,
            "norm_x": nx,
            "norm_y": ny,
            "speed": speed,
            "rpm": rpm,
            "gear": gear,
            "throttle": throttle,
            "brake": brake,
            "drs": drs,
            "drs_active": np.isin(drs, DRS_OPEN_CODES),
        }
    )


def _neutralisation_windows(
    rc_raw: list[dict[str, Any]],
) -> tuple[list[tuple[datetime, datetime]], list[tuple[datetime, datetime]]]:
    """Return (safety car, virtual safety car) time windows from race control messages.

    Race control wrote "VIRTUAL SAFETY CAR DEPLOYED" for years and "VSC DEPLOYED" since 2026.
    """
    sc_windows: list[tuple[datetime, datetime]] = []
    vsc_windows: list[tuple[datetime, datetime]] = []
    sc_open: datetime | None = None
    vsc_open: datetime | None = None
    last_dt: datetime | None = None
    for rc in sorted(rc_raw, key=lambda r: str(r.get("date") or "")):
        dt_rc = _parse_iso(rc.get("date"))
        if dt_rc is None:
            continue
        last_dt = dt_rc
        msg = str(rc.get("message") or "").upper().strip()
        msg = msg.replace("VIRTUAL SAFETY CAR", "VSC")
        if msg.startswith("SAFETY CAR DEPLOYED"):
            sc_open = sc_open or dt_rc
        elif msg.startswith("VSC DEPLOYED"):
            vsc_open = vsc_open or dt_rc
        elif msg.startswith("SAFETY CAR IN THIS LAP") and sc_open is not None:
            sc_windows.append((sc_open, dt_rc))
            sc_open = None
        elif msg.startswith("VSC ENDING") and vsc_open is not None:
            vsc_windows.append((vsc_open, dt_rc))
            vsc_open = None
        elif "TRACK CLEAR" in msg:
            if sc_open is not None:
                sc_windows.append((sc_open, dt_rc))
                sc_open = None
            if vsc_open is not None:
                vsc_windows.append((vsc_open, dt_rc))
                vsc_open = None
    # A race can finish behind the safety car, without a closing message.
    if last_dt is not None:
        if sc_open is not None:
            sc_windows.append((sc_open, last_dt))
        if vsc_open is not None:
            vsc_windows.append((vsc_open, last_dt))
    return sc_windows, vsc_windows


def _lap_track_status(
    start: datetime | None,
    end: datetime | None,
    sc_windows: list[tuple[datetime, datetime]],
    vsc_windows: list[tuple[datetime, datetime]],
) -> str:
    """FastF1-style status of a lap: "4" safety car, "6" virtual safety car, else "1"."""
    if start is None or end is None:
        return "1"
    if any(a <= end and start <= b for a, b in sc_windows):
        return "4"
    if any(a <= end and start <= b for a, b in vsc_windows):
        return "6"
    return "1"


async def ingest_openf1_session(
    session_key: int,
    settings: PipelineSettings | None = None,
    client: OpenF1Client | None = None,
    telemetry_window_minutes: int = 5,
    on_progress: Callable[[IngestProgress], None] | None = None,
) -> Path:
    """Ingest any 2023–2026 OpenF1 race session into Formula Strategy Sim canonical Parquet + calibration."""
    cfg = settings or PipelineSettings()
    of1 = client or OpenF1Client(min_interval_sec=0.5)
    with_telemetry = telemetry_window_minutes > 0
    cars = TYPICAL_DRIVERS if with_telemetry else 0
    done = 0

    def _report(stage: str, downloads: int = 0, cars_done: int = 0) -> None:
        nonlocal done
        done += downloads
        if on_progress is not None:
            on_progress(IngestProgress(stage, done, TABLE_DOWNLOADS + 2 * cars, cars_done, cars))

    _report("tables")
    sessions = await of1.get_sessions(session_key=session_key)
    _report("tables", 1)
    if not sessions:
        raise SessionDataMissingError(f"OpenF1 session_key={session_key} not found.")
    sess = sessions[0]
    year = int(sess.get("year") or 2024)
    country = str(sess.get("country_name") or sess.get("location") or f"session_{session_key}")
    circuit_name = str(sess.get("circuit_short_name") or sess.get("location") or country)
    s_type = "R" if str(sess.get("session_type", "")).lower() == "race" else "Q"
    # A country can host several races a year, and a sprint shares its weekend with the Grand Prix.
    # Each needs its own id, otherwise one would overwrite the other.
    id_name = country
    year_races = await of1.get_sessions(year=year, session_type="Race")
    _report("tables", 1)
    same_country = {
        s.get("session_key")
        for s in year_races
        if s.get("country_name") == country and (s.get("session_name") or "Race") == "Race"
    }
    if len(same_country) > 1:
        id_name = f"{id_name} {circuit_name}"
    if "sprint" in str(sess.get("session_name") or "").lower():
        id_name = f"{id_name} sprint"
    race_id = make_race_id(year, id_name, s_type)

    drivers_raw = await of1.get_drivers(session_key)
    if with_telemetry and drivers_raw:
        cars = len(drivers_raw)
    _report("tables", 1)
    laps_raw = await of1.get_laps(session_key, ttl_sec=600.0)
    _report("tables", 1)
    stints_raw = await of1.get_stints(session_key, ttl_sec=600.0)
    _report("tables", 1)
    pit_raw = await of1.get_pit(session_key, ttl_sec=600.0)
    _report("tables", 1)
    pos_raw = await of1.get_position(session_key, ttl_sec=600.0)
    _report("tables", 1)
    weather_raw = await of1.get_weather(session_key, ttl_sec=600.0)
    _report("tables", 1)
    rc_raw = await of1.get_race_control(session_key, ttl_sec=600.0)
    _report("tables", 1)

    if not drivers_raw or not laps_raw:
        raise SessionDataMissingError(f"Insufficient drivers/laps returned for OpenF1 session_key={session_key}.")

    # Determine session t0 from earliest lap date_start or session date_start
    lap_starts = [_parse_iso(r.get("date_start")) for r in laps_raw]
    valid_starts = [d for d in lap_starts if d is not None]
    t0_dt = min(valid_starts) if valid_starts else (_parse_iso(sess.get("date_start")) or datetime.now(UTC))

    # Map driver_number -> info
    num_to_abbr: dict[int, str] = {}
    num_to_team: dict[int, str] = {}
    final_pos: dict[int, int] = {}
    # (timestamps, positions) per driver, for the race order at any moment
    pos_history: dict[int, tuple[list[datetime], list[int]]] = {}
    if pos_raw:
        pos_df_raw = pd.DataFrame(pos_raw)
        if {"driver_number", "position", "date"}.issubset(pos_df_raw.columns):
            pos_df_raw["_dt"] = pd.to_datetime(
                pos_df_raw["date"], utc=True, errors="coerce", format="ISO8601"
            )
            pos_df_raw = pos_df_raw.dropna(subset=["_dt", "position"]).sort_values("_dt")
            for dnum, group in pos_df_raw.groupby("driver_number"):
                times = [ts.to_pydatetime() for ts in group["_dt"]]
                values = [int(v) for v in group["position"]]
                pos_history[int(dnum)] = (times, values)
                final_pos[int(dnum)] = values[-1]

    def _position_at(dnum: int, when: datetime | None) -> int | None:
        """Position at a given moment; the first record is the starting grid."""
        if dnum not in pos_history or when is None:
            return final_pos.get(dnum)
        times, values = pos_history[dnum]
        return values[max(0, bisect_right(times, when) - 1)]

    driver_rows: list[dict[str, Any]] = []
    for d in drivers_raw:
        dnum = int(d["driver_number"])
        abbr = str(d.get("name_acronym") or dnum).upper()
        team = str(d.get("team_name") or "F1 Team")
        color = str(d.get("team_colour") or "9CA3AF").strip().lstrip("#")
        if len(color) != 6:
            color = "9CA3AF"
        num_to_abbr[dnum] = abbr
        num_to_team[dnum] = team
        driver_rows.append(
            {
                "driver": abbr,
                "driver_number": str(dnum),
                "full_name": str(d.get("full_name") or abbr),
                "team": team,
                "team_color": f"#{color.upper()}",
                "grid_position": _position_at(dnum, t0_dt),
                "finish_position": final_pos.get(dnum),
                "status": "Finished",
            }
        )
    drivers_df = pd.DataFrame(driver_rows)

    # Pit-in lookup (driver_number, lap_number)
    pit_in_set: set[tuple[int, int]] = set()
    for p in pit_raw:
        if p.get("driver_number") is not None and p.get("lap_number") is not None:
            pit_in_set.add((int(p["driver_number"]), int(p["lap_number"])))

    # Stint lookup for compound & tyre age
    stints_by_drv: dict[int, list[dict[str, Any]]] = {}
    stint_rows: list[dict[str, Any]] = []
    for s in sorted(stints_raw, key=lambda x: (int(x["driver_number"]), int(x.get("stint_number") or 1))):
        dnum = int(s["driver_number"])
        if dnum not in num_to_abbr:
            continue
        ls = int(s.get("lap_start") or 1)
        le = int(s.get("lap_end") or ls)
        comp = str(s.get("compound") or "MEDIUM").upper()
        tyre_age_start = float(s.get("tyre_age_at_start") or 0.0)
        stints_by_drv.setdefault(dnum, []).append(
            {
                "stint": int(s.get("stint_number") or 1),
                "lap_start": ls,
                "lap_end": le,
                "compound": comp,
                "age_start": tyre_age_start,
            }
        )
        stint_rows.append(
            {
                "Driver": num_to_abbr[dnum],
                "Team": num_to_team[dnum],
                "Stint": int(s.get("stint_number") or 1),
                "Compound": comp,
                "StartLap": ls,
                "EndLap": le,
                "LapCount": max(1, le - ls + 1),
                "StartTyreLife": tyre_age_start + 1.0,
            }
        )
    stints_df = pd.DataFrame(stint_rows)

    # Race Control SC/VSC time windows to flag TrackStatus cleanly
    sc_windows, vsc_windows = _neutralisation_windows(rc_raw)
    rc_rows: list[dict[str, Any]] = []
    for rc in sorted(rc_raw, key=lambda r: str(r.get("date") or "")):
        dt_rc = _parse_iso(rc.get("date"))
        msg = str(rc.get("message") or "")
        rc_rows.append(
            {
                "session_time_sec": (dt_rc - t0_dt).total_seconds() if dt_rc else np.nan,
                "lap": float(rc["lap_number"]) if rc.get("lap_number") is not None else np.nan,
                "category": str(rc.get("category") or ""),
                "message": msg,
                "flag": str(rc.get("flag") or ""),
                "scope": str(rc.get("scope") or ""),
                "sector": float(rc["sector"]) if rc.get("sector") is not None else np.nan,
            }
        )
    rc_df = pd.DataFrame(rc_rows) if rc_rows else pd.DataFrame(
        columns=["session_time_sec", "lap", "category", "message", "flag", "scope", "sector"]
    )

    # Weather dataframe
    weather_rows: list[dict[str, Any]] = []
    for w in weather_raw:
        wdt = _parse_iso(w.get("date"))
        weather_rows.append(
            {
                "session_time_sec": (wdt - t0_dt).total_seconds() if wdt else 0.0,
                "air_temp": float(w["air_temperature"]) if w.get("air_temperature") is not None else np.nan,
                "track_temp": float(w["track_temperature"]) if w.get("track_temperature") is not None else np.nan,
                "humidity": float(w["humidity"]) if w.get("humidity") is not None else np.nan,
                "pressure": float(w["pressure"]) if w.get("pressure") is not None else np.nan,
                "rainfall": bool(w.get("rainfall")),
                "wind_direction": float(w["wind_direction"]) if w.get("wind_direction") is not None else np.nan,
                "wind_speed": float(w["wind_speed"]) if w.get("wind_speed") is not None else np.nan,
            }
        )
    weather_df = pd.DataFrame(weather_rows) if weather_rows else pd.DataFrame(
        columns=["session_time_sec", "air_temp", "track_temp", "humidity", "pressure", "rainfall", "wind_direction", "wind_speed"]
    )

    # Build canonical laps_df
    lap_rows: list[dict[str, Any]] = []
    for lp in laps_raw:
        dnum = int(lp["driver_number"])
        if dnum not in num_to_abbr:
            continue
        lnum = int(lp["lap_number"])
        ldt = _parse_iso(lp.get("date_start"))
        lap_start_sec = (ldt - t0_dt).total_seconds() if ldt else np.nan
        dur = lp.get("lap_duration")
        # Order at the end of this lap; position updates arrive around the line crossing.
        lap_end = ldt + timedelta(seconds=float(dur or 0.0) + 1.0) if ldt else None
        lap_pos = _position_at(dnum, lap_end)

        # Match stint
        stint_num, comp, tyre_life = 1, "MEDIUM", float(lnum)
        # A stint's lap_end can miss a retiring car's last lap, so take the latest one started
        started = [st for st in stints_by_drv.get(dnum, []) if st["lap_start"] <= lnum]
        if started:
            st = started[-1]
            stint_num = st["stint"]
            comp = st["compound"]
            tyre_life = float(lnum - st["lap_start"] + 1) + st["age_start"]

        lap_finish = ldt + timedelta(seconds=float(dur or 0.0)) if ldt else None
        status = _lap_track_status(ldt, lap_finish, sc_windows, vsc_windows)

        is_pit_in = (dnum, lnum) in pit_in_set
        is_pit_out = bool(lp.get("is_pit_out_lap"))
        lap_rows.append(
            {
                "Driver": num_to_abbr[dnum],
                "DriverNumber": str(dnum),
                "Team": num_to_team[dnum],
                "LapNumber": lnum,
                "Stint": stint_num,
                "Compound": comp,
                "TyreLife": tyre_life,
                "LapTimeSeconds": float(dur) if dur is not None else np.nan,
                "Sector1Seconds": float(lp["duration_sector_1"]) if lp.get("duration_sector_1") is not None else np.nan,
                "Sector2Seconds": float(lp["duration_sector_2"]) if lp.get("duration_sector_2") is not None else np.nan,
                "Sector3Seconds": float(lp["duration_sector_3"]) if lp.get("duration_sector_3") is not None else np.nan,
                "LapStartSeconds": lap_start_sec,
                "Position": float(lap_pos) if lap_pos is not None else np.nan,
                "TrackStatus": status,
                "IsPitIn": is_pit_in,
                "IsPitOut": is_pit_out,
                "IsAccurate": bool(dur is not None and not is_pit_in and not is_pit_out),
                "FreshTyre": True,
            }
        )
    laps_df = pd.DataFrame(lap_rows).sort_values(["Driver", "LapNumber"]).reset_index(drop=True)
    # OpenF1's pit list and stint laps can be wrong; the pit-out laps are not
    laps_df, stints_df = reconcile_stops(laps_df, stints_df)
    drivers_df = fill_statuses(drivers_df, laps_df, rc_df)

    # Extract reference track geometry from the fastest clean lap's /location stream
    clean_candidates = [
        lp for lp in laps_raw
        if lp.get("lap_duration") and not lp.get("is_pit_out_lap") and lp.get("date_start")
        and float(lp["lap_duration"]) > 55.0
    ]
    clean_candidates.sort(key=lambda lp: float(lp["lap_duration"]))

    track_df = pd.DataFrame()
    corners_df = pd.DataFrame()
    bounds = None
    if clean_candidates:
        ref_lp = clean_candidates[0]
        ref_drv = int(ref_lp["driver_number"])
        ref_start = _parse_iso(ref_lp["date_start"])
        if ref_start is not None:
            ref_end = ref_start + timedelta(seconds=float(ref_lp["lap_duration"]) + 1.0)
            ref_loc = await of1.get_location(
                session_key,
                driver_number=ref_drv,
                date_gte=_iso_utc(ref_start),
                date_lte=_iso_utc(ref_end),
                ttl_sec=600.0,
            )
            if len(ref_loc) >= 15:
                rl = pd.DataFrame(ref_loc)
                rl["x"] = pd.to_numeric(rl["x"], errors="coerce")
                rl["y"] = pd.to_numeric(rl["y"], errors="coerce")
                rl["z"] = pd.to_numeric(rl.get("z", 0.0), errors="coerce").fillna(0.0)
                rl = rl.dropna(subset=["x", "y"]).reset_index(drop=True)
                x_arr = rl["x"].to_numpy(dtype=np.float64)
                y_arr = rl["y"].to_numpy(dtype=np.float64)
                z_arr = rl["z"].to_numpy(dtype=np.float64)
                bounds = compute_track_bounds(x_arr, y_arr, padding=0.05)
                nx, ny = normalize_xy(x_arr, y_arr, bounds)
                step = np.hypot(np.diff(x_arr, prepend=x_arr[0]), np.diff(y_arr, prepend=y_arr[0]))
                dist_arr = np.cumsum(step)
                rel = dist_arr / max(float(dist_arr[-1]), 1e-6)
                track_df = pd.DataFrame(
                    {
                        "point_index": np.arange(len(x_arr), dtype=np.int64),
                        "x": x_arr,
                        "y": y_arr,
                        "z": z_arr,
                        "distance": dist_arr,
                        "norm_x": nx,
                        "norm_y": ny,
                        "sector_hint": np.where(rel < 1 / 3, 1, np.where(rel < 2 / 3, 2, 3)).astype(np.int64),
                        "drs_active": False,
                    }
                )
                corners_df = _infer_corners_from_curvature(track_df)

    # Fetch replay telemetry window for all active drivers
    _report("telemetry" if bounds is not None and with_telemetry else "saving", 1)
    tel_frames: list[pd.DataFrame] = []
    if bounds is not None and with_telemetry:
        target_nums = [
            int(r["driver_number"])
            for _, r in drivers_df.sort_values(
                "finish_position", na_position="last"
            ).iterrows()
        ]
        win_start = t0_dt
        win_end = t0_dt + timedelta(minutes=min(telemetry_window_minutes, 12))
        s_iso = _iso_utc(win_start)
        e_iso = _iso_utc(win_end)
        cars_done = 0
        pending = target_nums
        for attempt in range(TELEMETRY_PASSES):
            failed: list[int] = []
            for dnum in pending:
                try:
                    loc_d = await of1.get_location(
                        session_key, driver_number=dnum, date_gte=s_iso, date_lte=e_iso, ttl_sec=600.0
                    )
                    car_d = await of1.get_car_data(
                        session_key, driver_number=dnum, date_gte=s_iso, date_lte=e_iso, ttl_sec=600.0
                    )
                    frame = _resample_openf1_driver_telemetry(
                        driver_abbr=num_to_abbr[dnum],
                        loc_rows=loc_d,
                        car_rows=car_d,
                        t0_dt=t0_dt,
                        hz=cfg.telemetry_hz,
                        bounds=bounds,
                    )
                    if not frame.empty:
                        tel_frames.append(frame)
                    cars_done += 1
                    _report("telemetry", 2, cars_done)
                except OpenF1RestrictedError:
                    # Every other car would fail too; saving now would leave a race without cars
                    raise
                except Exception as exc:
                    failed.append(dnum)
                    logger.warning(
                        "Telemetry download failed for %s (pass %d/%d): %r",
                        num_to_abbr.get(dnum, dnum),
                        attempt + 1,
                        TELEMETRY_PASSES,
                        exc,
                    )
            pending = failed
            if not pending:
                break
            if attempt + 1 < TELEMETRY_PASSES:
                await asyncio.sleep(TELEMETRY_RETRY_WAIT_SEC)

        _report("saving", 0, cars_done)

    telemetry_df = pd.concat(tel_frames, ignore_index=True) if tel_frames else pd.DataFrame()
    duration_sec = (
        float(telemetry_df["session_time_sec"].max() - telemetry_df["session_time_sec"].min())
        if not telemetry_df.empty
        else float(laps_df["LapStartSeconds"].max() or 5400.0)
    )

    calibration = None
    if s_type == "R" and not laps_df.empty:
        calibration = calibrate_race(
            laps_df=laps_df,
            race_id=race_id,
            year=year,
            gp=country,
            session_type="R",
            fuel_effect_sec_per_lap=cfg.fuel_effect_sec_per_lap,
        )

    meta = SessionMeta(
        race_id=race_id,
        year=year,
        gp=country,
        session_type=s_type,
        event_name=f"{year} {country} Grand Prix",
        circuit_name=circuit_name,
        total_laps=int(laps_df["LapNumber"].max()) if not laps_df.empty else 0,
        driver_count=int(len(drivers_df)),
        telemetry_hz=cfg.telemetry_hz,
        rotation_deg=0.0,
        bounds=bounds,
        session_duration_sec=round(max(duration_sec, 0.0), 2),
        has_telemetry=not telemetry_df.empty,
        has_calibration=calibration is not None,
        race_date=(_parse_iso(sess.get("date_start")) or t0_dt).astimezone(UTC).date().isoformat(),
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )

    store = RaceStore(cfg.data_dir)
    return store.save_race(
        race_id=race_id,
        meta=meta,
        drivers=drivers_df,
        laps=laps_df,
        stints=stints_df,
        track_geometry=track_df,
        corners=corners_df,
        weather=weather_df,
        race_control=rc_df,
        telemetry=telemetry_df if not telemetry_df.empty else None,
        calibration=calibration,
    )
