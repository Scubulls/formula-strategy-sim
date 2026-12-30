"""Parquet + DuckDB storage layer for zero-copy race and telemetry queries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from f1_data_pipeline.history import RaceSummary, summarize_race
from f1_data_pipeline.race_story import build_story, fill_statuses, pit_losses, reconcile_stops
from f1_data_pipeline.replay_fill import MIN_TRACK_POINTS, ReplayFill
from f1_data_pipeline.schemas import RaceCalibration, SessionMeta

# Opening part of a race used to learn where cars are at each moment of a lap
LEARNING_SEC = 900.0
COVERAGE_SLACK_SEC = 1.0


def _sql_path(path: Path) -> str:
    """Format a filesystem path safely for DuckDB SQL string literals."""
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _clean_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert DataFrame rows to JSON-safe Python dicts (NaN/NaT -> None)."""
    return df.where(pd.notna(df), None).to_dict(orient="records")


class RaceStore:
    """Manages processed Parquet datasets and serves fast DuckDB queries."""

    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self._fills: dict[str, tuple[tuple[int, ...], ReplayFill]] = {}
        self._stories: dict[str, tuple[tuple[int, ...], dict[str, Any]]] = {}
        self._stops: dict[str, tuple[tuple[int, ...], pd.DataFrame, pd.DataFrame]] = {}

    def race_dir(self, race_id: str) -> Path:
        return self.data_dir / race_id

    def file_stamp(self, race_id: str, *names: str) -> tuple[int, ...]:
        """Modification times of a race's files (0 when missing), to notice a new download."""
        files = [self.race_dir(race_id) / name for name in names]
        return tuple(f.stat().st_mtime_ns if f.is_file() else 0 for f in files)

    def _laps_and_stints(self, race_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Laps and stints that agree about every stop, also for races saved with bad pit data."""
        stamp = self.file_stamp(race_id, "laps.parquet", "stints.parquet")
        cached = self._stops.get(race_id)
        if cached is None or cached[0] != stamp:
            folder = self.race_dir(race_id)
            laps = pd.read_parquet(folder / "laps.parquet") if stamp[0] else pd.DataFrame()
            stints = pd.read_parquet(folder / "stints.parquet") if stamp[1] else pd.DataFrame()
            laps, stints = reconcile_stops(laps, stints)
            if {"Driver", "LapNumber"} <= set(laps.columns):
                laps = laps.sort_values(["Driver", "LapNumber"], ignore_index=True)
            if {"Driver", "Stint"} <= set(stints.columns):
                stints = stints.sort_values(["Driver", "Stint"], ignore_index=True)
            cached = self._stops[race_id] = (stamp, laps, stints)
        return cached[1].copy(), cached[2].copy()

    def exists(self, race_id: str) -> bool:
        return (self.race_dir(race_id) / "session_meta.json").is_file()

    def save_race(
        self,
        race_id: str,
        meta: SessionMeta,
        drivers: pd.DataFrame,
        laps: pd.DataFrame,
        stints: pd.DataFrame,
        track_geometry: pd.DataFrame,
        corners: pd.DataFrame,
        weather: pd.DataFrame,
        race_control: pd.DataFrame,
        telemetry: pd.DataFrame | None = None,
        calibration: RaceCalibration | None = None,
    ) -> Path:
        target = self.race_dir(race_id)
        target.mkdir(parents=True, exist_ok=True)

        (target / "session_meta.json").write_text(
            meta.model_dump_json(indent=2), encoding="utf-8"
        )
        drivers.to_parquet(target / "drivers.parquet", index=False)
        laps.to_parquet(target / "laps.parquet", index=False)
        stints.to_parquet(target / "stints.parquet", index=False)
        track_geometry.to_parquet(target / "track_geometry.parquet", index=False)
        corners.to_parquet(target / "corners.parquet", index=False)
        weather.to_parquet(target / "weather.parquet", index=False)
        race_control.to_parquet(target / "race_control.parquet", index=False)

        if telemetry is not None and not telemetry.empty:
            telemetry.to_parquet(target / "telemetry.parquet", index=False)

        if calibration is not None:
            self.save_calibration(race_id, calibration)

        return target

    def save_calibration(self, race_id: str, calibration: RaceCalibration) -> Path:
        target = self.race_dir(race_id)
        target.mkdir(parents=True, exist_ok=True)
        path = target / "calibration.json"
        path.write_text(calibration.model_dump_json(indent=2), encoding="utf-8")
        return path

    @property
    def history_path(self) -> Path:
        return self.data_dir / "race_history.json"

    def load_history(self) -> list[RaceSummary]:
        """Summaries of the saved history file and of every race in this store."""
        found: dict[str, RaceSummary] = {}
        if self.history_path.is_file():
            for item in json.loads(self.history_path.read_text(encoding="utf-8")):
                found[item["race_id"]] = RaceSummary.model_validate(item)
        for race in self.list_races():
            date = race.get("race_date")
            if date and race.get("has_calibration") and race.get("session_type") == "R":
                race_id = race["race_id"]
                found[race_id] = summarize_race(
                    self.get_calibration(race_id), date, race["circuit_name"]
                )
        return sorted(found.values(), key=lambda s: s.date)

    def save_history(self, summaries: list[RaceSummary]) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps([s.model_dump() for s in summaries], ensure_ascii=False)
        self.history_path.write_text(text, encoding="utf-8")
        return self.history_path

    def list_races(self) -> list[dict[str, Any]]:
        if not self.data_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for entry in sorted(self.data_dir.iterdir()):
            meta_file = entry / "session_meta.json"
            if meta_file.is_file():
                items.append(json.loads(meta_file.read_text(encoding="utf-8")))
        return items

    def get_meta(self, race_id: str) -> SessionMeta:
        meta_file = self.race_dir(race_id) / "session_meta.json"
        if not meta_file.is_file():
            raise FileNotFoundError(f"Race '{race_id}' not found in {self.data_dir}.")
        return SessionMeta.model_validate_json(meta_file.read_text(encoding="utf-8"))

    def get_calibration(self, race_id: str) -> RaceCalibration:
        cal_file = self.race_dir(race_id) / "calibration.json"
        if not cal_file.is_file():
            raise FileNotFoundError(f"Calibration for race '{race_id}' not found.")
        return RaceCalibration.model_validate_json(cal_file.read_text(encoding="utf-8"))

    def get_telemetry_drivers(self, race_id: str) -> set[str]:
        path = self.race_dir(race_id) / "telemetry.parquet"
        if not path.is_file():
            return set()
        with duckdb.connect(":memory:") as con:
            rows = con.execute(
                f"SELECT DISTINCT upper(driver) FROM read_parquet('{_sql_path(path)}')"
            ).fetchall()
        return {str(r[0]) for r in rows if r and r[0]}

    def get_drivers(self, race_id: str) -> list[dict[str, Any]]:
        path = self.race_dir(race_id) / "drivers.parquet"
        if not path.is_file():
            raise FileNotFoundError(f"drivers.parquet missing for '{race_id}'.")
        tel_drivers = self.get_telemetry_drivers(race_id)
        records = _clean_records(self.load_drivers_df(race_id))
        for rec in records:
            drv = str(rec.get("driver") or "").upper()
            rec["has_telemetry"] = drv in tel_drivers
        return records

    def get_track(self, race_id: str) -> dict[str, Any]:
        meta = self.get_meta(race_id)
        track_path = self.race_dir(race_id) / "track_geometry.parquet"
        corners_path = self.race_dir(race_id) / "corners.parquet"
        if not track_path.is_file():
            raise FileNotFoundError(f"track_geometry.parquet missing for '{race_id}'.")

        with duckdb.connect(":memory:") as con:
            points_df = con.execute(
                f"SELECT * FROM read_parquet('{_sql_path(track_path)}') ORDER BY point_index"
            ).df()
            corners_df = (
                con.execute(
                    f"SELECT * FROM read_parquet('{_sql_path(corners_path)}') ORDER BY number, letter"
                ).df()
                if corners_path.is_file()
                else pd.DataFrame()
            )

        points_records = _clean_records(points_df)
        # If no DRS flags were recorded on the fastest lap, infer primary straightaway zones from low curvature
        if len(points_df) >= 30 and not any(bool(r.get("drs_active")) for r in points_records):
            dx = np.gradient(points_df["norm_x"].to_numpy(dtype=np.float64))
            dy = np.gradient(points_df["norm_y"].to_numpy(dtype=np.float64))
            hdg = np.unwrap(np.arctan2(dy, dx))
            curv = np.abs(np.gradient(hdg))
            straight = curv < np.percentile(curv, 38)
            # Keep contiguous straight runs of sufficient length (>= 5% of track points)
            min_run = max(6, int(len(points_df) * 0.05))
            runs: list[tuple[int, int]] = []
            start: int | None = None
            for i, flag in enumerate(straight):
                if flag and start is None:
                    start = i
                elif not flag and start is not None:
                    if i - start >= min_run:
                        runs.append((start, i))
                    start = None
            if start is not None and len(points_df) - start >= min_run:
                runs.append((start, len(points_df)))
            # Highlight up to 2 longest straightaways as DRS zones
            runs.sort(key=lambda ab: ab[1] - ab[0], reverse=True)
            for s, e in runs[:2]:
                for idx in range(s, e):
                    points_records[idx]["drs_active"] = True

        pit_lane: dict[str, Any] | None = None
        if len(points_df) >= 20:
            nx = points_df["norm_x"].to_numpy(dtype=np.float64)
            ny = points_df["norm_y"].to_numpy(dtype=np.float64)
            n = len(nx)
            # Inward signed-area check so pit lane always sits neatly inside the circuit
            area = 0.5 * float(np.sum(nx * np.roll(ny, -1) - np.roll(nx, -1) * ny))
            sign = 1.0 if area >= 0 else -1.0

            def _offset_pt(idx: int, dist: float = 0.032) -> dict[str, float]:
                i_prev = (idx - 2) % n
                i_next = (idx + 2) % n
                tx = nx[i_next] - nx[i_prev]
                ty = ny[i_next] - ny[i_prev]
                mag = float(np.hypot(tx, ty)) or 1.0
                in_x = -ty / mag * sign
                in_y = tx / mag * sign
                return {
                    "norm_x": round(float(np.clip(nx[idx] + in_x * dist, 0.02, 0.98)), 5),
                    "norm_y": round(float(np.clip(ny[idx] + in_y * dist, 0.02, 0.98)), 5),
                }

            idx_in = int(n * 0.93) % n
            idx_box = 0
            idx_out = int(n * 0.06) % n
            pit_lane = {
                "entry": _offset_pt(idx_in, 0.030),
                "box": _offset_pt(idx_box, 0.038),
                "exit": _offset_pt(idx_out, 0.030),
                "track_entry": {"norm_x": round(float(nx[idx_in]), 5), "norm_y": round(float(ny[idx_in]), 5)},
                "track_exit": {"norm_x": round(float(nx[idx_out]), 5), "norm_y": round(float(ny[idx_out]), 5)},
            }

        return {
            "race_id": race_id,
            "rotation_deg": meta.rotation_deg,
            "bounds": meta.bounds.model_dump() if meta.bounds else None,
            "points": points_records,
            "corners": _clean_records(corners_df),
            "pit_lane": pit_lane,
        }

    def get_pit_stops(self, race_id: str) -> list[dict[str, Any]]:
        """Extract all pit stops with real lap-time loss and estimated stationary duration."""
        laps_df = self.load_laps_df(race_id)
        if laps_df.empty:
            return []

        stints_path = self.race_dir(race_id) / "stints.parquet"
        stints_df = (
            self.load_stints_df(race_id) if stints_path.is_file() else pd.DataFrame()
        )

        if not {"Driver", "LapNumber", "LapTimeSeconds"} <= set(laps_df.columns):
            return []
        laps_df["Driver"] = laps_df["Driver"].str.upper()
        losses = pit_losses(laps_df) if {"IsPitIn", "IsPitOut"} <= set(laps_df.columns) else {}
        lap_keys = set(zip(laps_df["Driver"], laps_df["LapNumber"].astype(int), strict=True))
        last_lap = laps_df.groupby("Driver")["LapNumber"].max().to_dict()

        stops: list[dict[str, Any]] = []
        pit_candidates: list[tuple[str, int]] = []
        if "IsPitIn" in laps_df.columns:
            p_rows = laps_df.loc[laps_df["IsPitIn"].fillna(False).astype(bool)]
            pit_candidates = [
                (str(d), int(n))
                for d, n in zip(p_rows["Driver"], p_rows["LapNumber"], strict=True)
                if n < last_lap[d]  # a car that never came out again has retired, not stopped
            ]
        # Tyre changes on laps that are missing from the data
        old_new: dict[tuple[str, int], tuple[str, str]] = {}
        if not stints_df.empty:
            for drv, g in stints_df.groupby("Driver"):
                sg = g.sort_values("Stint")
                name, compounds = str(drv).upper(), sg["Compound"].tolist()
                for i, start in enumerate(sg["StartLap"].tolist()[1:]):
                    stop = (name, int(start) - 1)
                    old_new[stop] = (str(compounds[i]).upper(), str(compounds[i + 1]).upper())
                    if (name, int(start)) not in lap_keys or not losses:
                        pit_candidates.append(stop)

        # Deduplicate & order
        seen_keys: set[tuple[str, int]] = set()
        stop_counter: dict[str, int] = {}
        for drv, pit_lap in sorted(pit_candidates, key=lambda x: (x[1], x[0])):
            if (drv, pit_lap) in seen_keys:
                continue
            seen_keys.add((drv, pit_lap))
            d_laps = laps_df.loc[laps_df["Driver"] == drv]
            in_row = d_laps.loc[d_laps["LapNumber"] == pit_lap]
            out_row = d_laps.loc[d_laps["LapNumber"] == pit_lap + 1]
            if d_laps.empty or pit_lap < 1:
                continue
            missing = d_laps.iloc[0][["Driver"]]
            r_in = in_row.iloc[0] if not in_row.empty else missing
            r_out = out_row.iloc[0] if not out_row.empty else missing

            in_sec = float(r_in["LapTimeSeconds"]) if pd.notna(r_in.get("LapTimeSeconds")) else None
            out_sec = float(r_out["LapTimeSeconds"]) if pd.notna(r_out.get("LapTimeSeconds")) else None
            # Repairs, penalties served and red flag stops are not a pit loss
            pit_loss = losses.get((drv, pit_lap))
            pit_loss = round(pit_loss, 2) if pit_loss is not None and 4.0 <= pit_loss <= 55.0 else None
            old_compound, new_compound = old_new.get(
                (drv, pit_lap), (r_in.get("Compound"), r_out.get("Compound"))
            )

            # Typical F1 pit lane transit is ~19.5s; residual estimates stationary wheel-change time
            est_stationary: float | None = None
            if pit_loss is not None and not set("4567") & set(str(r_in.get("TrackStatus"))):
                est_stationary = round(float(np.clip(pit_loss - 19.3, 1.9, 12.0)), 2)

            lap_start = (
                float(r_in["LapStartSeconds"]) if pd.notna(r_in.get("LapStartSeconds")) else None
            )
            pit_time = (
                round(lap_start + in_sec - 4.0, 2)
                if lap_start is not None and in_sec is not None
                else None
            )

            stop_counter[drv] = stop_counter.get(drv, 0) + 1
            stops.append(
                {
                    "driver": drv,
                    "team": str(d_laps.iloc[0].get("Team") or ""),
                    "lap": pit_lap,
                    "stop_number": stop_counter[drv],
                    "old_compound": str(old_compound or "UNKNOWN").upper(),
                    "new_compound": str(new_compound or "UNKNOWN").upper(),
                    "in_lap_sec": round(in_sec, 3) if in_sec is not None else None,
                    "out_lap_sec": round(out_sec, 3) if out_sec is not None else None,
                    "pit_loss_sec": pit_loss,
                    "est_stationary_sec": est_stationary,
                    "session_time_sec": pit_time,
                }
            )
        return stops

    def get_laps(self, race_id: str, driver: str | None = None) -> list[dict[str, Any]]:
        df = self.load_laps_df(race_id, driver=driver)
        return _clean_records(df)

    def load_laps_df(self, race_id: str, driver: str | None = None) -> pd.DataFrame:
        path = self.race_dir(race_id) / "laps.parquet"
        if not path.is_file():
            raise FileNotFoundError(f"laps.parquet missing for '{race_id}'.")
        laps, _ = self._laps_and_stints(race_id)
        if driver:
            laps = laps.loc[laps["Driver"].str.upper() == driver.strip().upper()]
        return laps.reset_index(drop=True)

    def get_stints(self, race_id: str, driver: str | None = None) -> list[dict[str, Any]]:
        stints = self.load_stints_df(race_id)
        if driver:
            stints = stints.loc[stints["Driver"].str.upper() == driver.strip().upper()]
        return _clean_records(stints)

    def _telemetry_coverage(self, race_id: str) -> dict[str, tuple[float, float]]:
        """First and last moment with downloaded telemetry, per driver."""
        path = self.race_dir(race_id) / "telemetry.parquet"
        if not path.is_file():
            return {}
        with duckdb.connect(":memory:") as con:
            rows = con.execute(
                "SELECT upper(driver), MIN(session_time_sec), MAX(session_time_sec) "
                f"FROM read_parquet('{_sql_path(path)}') GROUP BY 1"
            ).fetchall()
        # Telemetry starts within a second of the lights; the cars are still standing until then
        return {
            str(d): (float(a) - COVERAGE_SLACK_SEC, float(b)) for d, a, b in rows if d and a is not None
        }

    def _replay_fill(self, race_id: str) -> ReplayFill | None:
        """Positions from lap times, or None when laps or track shape are missing."""
        folder = self.race_dir(race_id)
        if not all((folder / f"{n}.parquet").is_file() for n in ("laps", "track_geometry")):
            return None
        files = [folder / f"{n}.parquet" for n in ("laps", "track_geometry", "telemetry")]
        stamp = tuple(f.stat().st_mtime_ns if f.is_file() else 0 for f in files)
        cached = self._fills.get(race_id)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        laps = self.load_laps_df(race_id)
        needed = {"Driver", "LapNumber", "LapStartSeconds", "LapTimeSeconds"}
        if not needed <= set(laps.columns):
            return None
        if not (pd.to_numeric(laps["LapTimeSeconds"], errors="coerce") > 55.0).any():
            return None
        try:
            track = self.get_track(race_id)
        except duckdb.Error:  # saved without any track points
            return None
        if len(track["points"]) < MIN_TRACK_POINTS:
            return None
        grid = {
            str(d["driver"]).upper(): d.get("grid_position") for d in self.get_drivers(race_id)
        }
        telemetry = None
        if files[2].is_file():
            start = pd.to_numeric(laps["LapStartSeconds"], errors="coerce").min()
            with duckdb.connect(":memory:") as con:
                telemetry = con.execute(
                    "SELECT driver, session_time_sec, x, y, norm_x, norm_y "
                    f"FROM read_parquet('{_sql_path(files[2])}') "
                    "WHERE session_time_sec BETWEEN ? AND ?",
                    [float(start), float(start) + LEARNING_SEC],
                ).df()
        fill = ReplayFill(laps, track, grid, telemetry)
        self._fills[race_id] = (stamp, fill)
        return fill

    def _estimated_samples(
        self, race_id: str, times: np.ndarray, driver: str | None = None
    ) -> list[dict[str, Any]]:
        """Rows for the drivers and moments that have no downloaded telemetry."""
        coverage = self._telemetry_coverage(race_id)
        wanted = driver.strip().upper() if driver else None
        if coverage and len(times):
            asked = [wanted] if wanted else list(coverage)
            racing = {str(d).upper() for d in self.load_laps_df(race_id)["Driver"].unique()}
            needed = {wanted} if wanted else racing
            if needed <= set(coverage) and all(
                coverage[d][0] <= times[0] and times[-1] <= coverage[d][1] for d in asked
            ):
                return []
        fill = self._replay_fill(race_id)
        if fill is None:
            return []
        rows: list[dict[str, Any]] = []
        for drv in [wanted] if wanted else sorted(fill.schedules):
            span = fill.covered(drv)
            if span is None:
                continue
            missing = (times >= span[0]) & (times <= span[1])
            if drv in coverage:
                first, last = coverage[drv]
                missing &= (times < first) | (times > last)
            rows.extend(fill.samples(drv, times[missing]))
        return rows

    def get_telemetry_frame(self, race_id: str, t_sec: float) -> dict[str, Any]:
        path = self.race_dir(race_id) / "telemetry.parquet"
        rows: list[dict[str, Any]] = []
        actual_t: float | None = None
        if path.is_file():
            sql_file = _sql_path(path)
            with duckdb.connect(":memory:") as con:
                nearest = con.execute(
                    f"SELECT session_time_sec FROM read_parquet('{sql_file}') "
                    "ORDER BY abs(session_time_sec - ?) LIMIT 1",
                    [float(t_sec)],
                ).fetchone()
                if nearest is not None:
                    actual_t = float(nearest[0])
                    rows = _clean_records(
                        con.execute(
                            f"SELECT * FROM read_parquet('{sql_file}') "
                            "WHERE session_time_sec = ? ORDER BY driver",
                            [actual_t],
                        ).df()
                    )

        if actual_t is not None and abs(actual_t - t_sec) <= 1.0:
            rows += self._estimated_samples(race_id, np.array([actual_t]))
        else:
            estimated = self._estimated_samples(race_id, np.array([float(t_sec)]))
            if estimated:
                rows, actual_t = estimated, float(t_sec)
            elif not path.is_file():
                raise FileNotFoundError(f"telemetry.parquet missing for '{race_id}'.")

        return {
            "race_id": race_id,
            "requested_time_sec": float(t_sec),
            "actual_time_sec": actual_t,
            "drivers": rows,
        }

    def get_telemetry_slice(
        self,
        race_id: str,
        t_start: float,
        t_end: float,
        driver: str | None = None,
    ) -> list[dict[str, Any]]:
        """Downloaded telemetry, with positions from lap times (`estimated`) where it is missing."""
        path = self.race_dir(race_id) / "telemetry.parquet"
        rows: list[dict[str, Any]] = []
        if path.is_file():
            sql_file = _sql_path(path)
            with duckdb.connect(":memory:") as con:
                if driver:
                    df = con.execute(
                        f"SELECT * FROM read_parquet('{sql_file}') "
                        "WHERE session_time_sec BETWEEN ? AND ? AND upper(driver) = upper(?) "
                        "ORDER BY session_time_sec",
                        [float(t_start), float(t_end), driver.strip()],
                    ).df()
                else:
                    df = con.execute(
                        f"SELECT * FROM read_parquet('{sql_file}') "
                        "WHERE session_time_sec BETWEEN ? AND ? "
                        "ORDER BY session_time_sec, driver",
                        [float(t_start), float(t_end)],
                    ).df()
            rows = _clean_records(df)
        elif self._replay_fill(race_id) is None:
            raise FileNotFoundError(f"telemetry.parquet missing for '{race_id}'.")

        step = 1.0 / max(0.5, float(self.get_meta(race_id).telemetry_hz))
        times = np.arange(np.ceil(t_start / step), np.floor(t_end / step) + 1) * step
        estimated = self._estimated_samples(race_id, times, driver)
        if estimated:
            rows = sorted([*rows, *estimated], key=lambda x: (x["session_time_sec"], x["driver"]))
        return rows

    def load_drivers_df(self, race_id: str) -> pd.DataFrame:
        path = self.race_dir(race_id) / "drivers.parquet"
        if not path.is_file():
            raise FileNotFoundError(f"drivers.parquet missing for '{race_id}'.")
        drivers = pd.read_parquet(path)
        if "status" not in drivers.columns or not (drivers["status"] == "Finished").all():
            return drivers
        laps, _ = self._laps_and_stints(race_id)
        return fill_statuses(drivers, laps, self.load_race_control_df(race_id))

    def load_stints_df(self, race_id: str) -> pd.DataFrame:
        path = self.race_dir(race_id) / "stints.parquet"
        if not path.is_file():
            raise FileNotFoundError(f"stints.parquet missing for '{race_id}'.")
        return self._laps_and_stints(race_id)[1]

    def load_weather_df(self, race_id: str) -> pd.DataFrame:
        path = self.race_dir(race_id) / "weather.parquet"
        if not path.is_file():
            return pd.DataFrame()
        with duckdb.connect(":memory:") as con:
            return con.execute(
                f"SELECT * FROM read_parquet('{_sql_path(path)}') ORDER BY session_time_sec"
            ).df()

    def get_weather(self, race_id: str) -> list[dict[str, Any]]:
        df = self.load_weather_df(race_id)
        return _clean_records(df) if not df.empty else []

    def load_race_control_df(self, race_id: str) -> pd.DataFrame:
        path = self.race_dir(race_id) / "race_control.parquet"
        if not path.is_file():
            return pd.DataFrame()
        messages = pd.read_parquet(path)
        if "session_time_sec" not in messages.columns:
            return messages
        return messages.sort_values("session_time_sec", kind="stable", ignore_index=True)

    def get_race_control(self, race_id: str) -> list[dict[str, Any]]:
        messages = self.load_race_control_df(race_id)
        return _clean_records(messages) if not messages.empty else []

    def get_story(self, race_id: str) -> dict[str, Any]:
        """Lap-by-lap order, gaps, stops and key moments of a race."""
        meta = self.get_meta(race_id)
        stamp = self.file_stamp(
            race_id, "laps.parquet", "stints.parquet", "drivers.parquet", "race_control.parquet"
        )
        cached = self._stories.get(race_id)
        if cached is None or cached[0] != stamp:
            story = build_story(
                race_id=race_id,
                total_laps=meta.total_laps,
                drivers=self.load_drivers_df(race_id),
                laps=self.load_laps_df(race_id),
                pits=self.get_pit_stops(race_id),
                race_control=self.load_race_control_df(race_id),
            )
            cached = self._stories[race_id] = (stamp, story)
        return cached[1]

    def get_replay_window(self, race_id: str) -> dict[str, Any]:
        """Return race Lights-Out start and finish timestamps for scrubber framing."""
        meta = self.get_meta(race_id)
        laps_path = self.race_dir(race_id) / "laps.parquet"
        tel_path = self.race_dir(race_id) / "telemetry.parquet"

        can_fill = self._replay_fill(race_id) is not None
        tel_min = 0.0
        tel_max = 0.0 if can_fill else float(meta.session_duration_sec)
        if tel_path.is_file():
            with duckdb.connect(":memory:") as con:
                row = con.execute(
                    f"SELECT MIN(session_time_sec), MAX(session_time_sec) "
                    f"FROM read_parquet('{_sql_path(tel_path)}')"
                ).fetchone()
                if row and row[0] is not None and row[1] is not None:
                    tel_min = float(row[0])
                    tel_max = float(row[1])

        race_start = tel_min
        race_end = tel_max
        covered_lap = 1
        if laps_path.is_file():
            with duckdb.connect(":memory:") as con:
                row = con.execute(
                    f"""
                    SELECT
                        MIN(CASE WHEN LapNumber = 1 THEN LapStartSeconds END),
                        MIN(LapStartSeconds),
                        MAX(LapStartSeconds + LapTimeSeconds)
                    FROM read_parquet('{_sql_path(laps_path)}')
                    WHERE LapStartSeconds IS NOT NULL AND isfinite(LapStartSeconds)
                    """
                ).fetchone()
                if row:
                    start_cand = row[0] if row[0] is not None else row[1]
                    if start_cand is not None:
                        race_start = max(tel_min, float(start_cand) - 5.0)
                        if can_fill:
                            race_start = min(race_start, float(start_cand))
                    if row[2] is not None and float(row[2]) > race_start:
                        # Lap times carry the replay on to the flag where telemetry stops
                        race_end = float(row[2]) + 15.0
                        if not can_fill:
                            race_end = min(tel_max, race_end)

                cov_row = con.execute(
                    f"""
                    SELECT MAX(LapNumber)
                    FROM read_parquet('{_sql_path(laps_path)}')
                    WHERE LapStartSeconds IS NOT NULL
                      AND isfinite(LapStartSeconds)
                      AND LapStartSeconds <= {tel_max + 2.0}
                    """
                ).fetchone()
                if cov_row and cov_row[0] is not None:
                    covered_lap = int(cov_row[0])

        total_laps = max(1, int(meta.total_laps))
        covered_lap = max(1, min(total_laps, covered_lap))
        is_partial = covered_lap < total_laps

        return {
            "race_id": race_id,
            "race_start_sec": round(race_start, 2),
            "race_end_sec": round(race_end, 2),
            "telemetry_min_sec": round(tel_min, 2),
            "telemetry_max_sec": round(tel_max, 2),
            "session_duration_sec": round(max(race_end - race_start, 0.0), 2),
            "telemetry_hz": meta.telemetry_hz,
            "total_laps": total_laps,
            "telemetry_covered_lap": covered_lap,
            "is_partial_telemetry": is_partial,
        }

    def get_battle_comparison(
        self,
        race_id: str,
        driver_a: str,
        driver_b: str,
        lap_a: int | None = None,
        lap_b: int | None = None,
        n_points: int = 200,
    ) -> dict[str, Any]:
        """Compare two drivers' laps on a shared 0..100% progress axis with track dominance."""
        tel_path = self.race_dir(race_id) / "telemetry.parquet"
        if not tel_path.is_file():
            raise FileNotFoundError(f"telemetry.parquet missing for '{race_id}'.")

        laps_df = self.load_laps_df(race_id)
        if laps_df.empty:
            raise ValueError(f"No laps available for '{race_id}'.")

        # Discover exact telemetry time coverage per driver so we pick a covered lap
        with duckdb.connect(":memory:") as con:
            cov_rows = con.execute(
                f"""
                SELECT upper(driver), MIN(session_time_sec), MAX(session_time_sec), COUNT(*)
                FROM read_parquet('{_sql_path(tel_path)}')
                GROUP BY 1
                """
            ).fetchall()
        tel_cov: dict[str, tuple[float, float]] = {
            str(r[0]): (float(r[1]), float(r[2])) for r in cov_rows if r and int(r[3]) >= 2
        }

        def _check_driver_cov(drv: str) -> tuple[float, float]:
            up = drv.upper()
            if up not in tel_cov:
                avail = ", ".join(sorted(tel_cov.keys()))
                raise ValueError(
                    f"No telemetry recorded for driver '{up}' in '{race_id}'. "
                    f"Drivers with telemetry: {avail}"
                )
            return tel_cov[up]

        def _candidate_laps(drv: str, requested_lap: int | None) -> list[pd.Series]:
            t_min, t_max = _check_driver_cov(drv)
            sub = laps_df.loc[laps_df["Driver"].str.upper() == drv.upper()].copy()
            if sub.empty:
                raise FileNotFoundError(f"Driver '{drv}' not found in '{race_id}'.")
            sub = sub.loc[sub["LapTimeSeconds"].notna() & sub["LapStartSeconds"].notna()].copy()
            if sub.empty:
                raise ValueError(f"No valid timed lap found for driver '{drv}'.")

            if requested_lap is not None:
                req = sub.loc[sub["LapNumber"] == requested_lap]
                if not req.empty:
                    return [req.iloc[0]]

            end_sec = sub["LapStartSeconds"] + sub["LapTimeSeconds"]
            covered = sub.loc[
                (sub["LapStartSeconds"] >= t_min - 2.0) & (end_sec <= t_max + 2.0)
            ].copy()
            pool = covered if not covered.empty else sub

            is_pit = pool.get("IsPitIn", False)
            is_out = pool.get("IsPitOut", False)
            pit_in_mask = (
                is_pit.fillna(False).astype(bool)
                if isinstance(is_pit, pd.Series)
                else pd.Series(False, index=pool.index)
            )
            pit_out_mask = (
                is_out.fillna(False).astype(bool)
                if isinstance(is_out, pd.Series)
                else pd.Series(False, index=pool.index)
            )

            clean_gt1 = pool.loc[(pool["LapNumber"] > 1) & (~pit_in_mask) & (~pit_out_mask)].sort_values(
                "LapTimeSeconds"
            )
            clean_all = pool.loc[(~pit_in_mask) & (~pit_out_mask)].sort_values("LapTimeSeconds")
            rest = pool.sort_values("LapTimeSeconds")

            ordered: list[pd.Series] = []
            seen: set[int] = set()
            for df_part in (clean_gt1, clean_all, rest):
                for _, row in df_part.iterrows():
                    ln = int(row["LapNumber"])
                    if ln not in seen:
                        seen.add(ln)
                        ordered.append(row)
            return ordered

        def _resample_lap(
            drv: str, requested_lap: int | None
        ) -> tuple[pd.Series, dict[str, np.ndarray]]:
            candidates = _candidate_laps(drv, requested_lap)
            last_err: Exception | None = None
            for row in candidates:
                t0 = float(row["LapStartSeconds"])
                dur = float(row["LapTimeSeconds"])
                t1 = t0 + dur
                samples = self.get_telemetry_slice(race_id, t0, t1, driver=drv)
                if len(samples) < 2:
                    last_err = ValueError(
                        f"Insufficient telemetry samples for {drv} lap {int(row['LapNumber'])}."
                    )
                    continue
                # Telemetry is sparse (2 Hz), so interpolate the exact start/finish line crossings;
                # otherwise the delta curve starts up to one sample interval away from zero.
                raw = pd.DataFrame(self.get_telemetry_slice(race_id, t0 - 1.0, t1 + 1.0, driver=drv))
                raw_t = raw["session_time_sec"].to_numpy(dtype=np.float64) - t0
                src_t = raw_t[(raw_t >= 0.0) & (raw_t <= dur)]
                if raw_t[0] <= 0.0:
                    src_t = np.append(0.0, src_t)
                if raw_t[-1] >= dur:
                    src_t = np.append(src_t, dur)
                src_t = np.unique(src_t)
                sdf = pd.DataFrame(
                    {
                        col: np.interp(src_t, raw_t, raw[col].astype(float).to_numpy())
                        for col in (
                            "norm_x",
                            "norm_y",
                            "speed",
                            "throttle",
                            "brake",
                            "gear",
                            "drs_active",
                        )
                    }
                )
                src_x = sdf["norm_x"].to_numpy(dtype=np.float64)
                src_y = sdf["norm_y"].to_numpy(dtype=np.float64)
                step = np.hypot(np.diff(src_x, prepend=src_x[0]), np.diff(src_y, prepend=src_y[0]))
                cum_d = np.cumsum(step)
                total_d = float(cum_d[-1]) if cum_d[-1] > 1e-9 else 1.0
                src_pct = (cum_d / total_d) * 100.0
                _, uniq = np.unique(src_pct, return_index=True)
                if len(uniq) < 2:
                    continue
                src_pct = src_pct[uniq]
                grid = np.linspace(0.0, 100.0, n_points)
                return row, {
                    "progress": grid,
                    "elapsed": np.interp(grid, src_pct, src_t[uniq]),
                    "speed": np.interp(grid, src_pct, sdf["speed"].to_numpy(dtype=np.float64)[uniq]),
                    "throttle": np.interp(
                        grid, src_pct, sdf["throttle"].to_numpy(dtype=np.float64)[uniq]
                    ),
                    "brake": np.rint(
                        np.interp(grid, src_pct, sdf["brake"].to_numpy(dtype=np.float64)[uniq])
                    ),
                    "gear": np.rint(
                        np.interp(grid, src_pct, sdf["gear"].to_numpy(dtype=np.float64)[uniq])
                    ),
                    "drs": np.rint(
                        np.interp(grid, src_pct, sdf["drs_active"].astype(float).to_numpy()[uniq])
                    ),
                    "norm_x": np.interp(grid, src_pct, src_x[uniq]),
                    "norm_y": np.interp(grid, src_pct, src_y[uniq]),
                }
            raise last_err or ValueError(f"No usable telemetry lap found for driver '{drv}'.")

        row_a, ra = _resample_lap(driver_a, lap_a)
        row_b, rb = _resample_lap(driver_b, lap_b)
        delta_t = ra["elapsed"] - rb["elapsed"]

        samples_out = [
            {
                "progress_pct": round(float(ra["progress"][i]), 2),
                "speed_a": round(float(ra["speed"][i]), 1),
                "speed_b": round(float(rb["speed"][i]), 1),
                "throttle_a": round(float(ra["throttle"][i]), 1),
                "throttle_b": round(float(rb["throttle"][i]), 1),
                "brake_a": int(ra["brake"][i]),
                "brake_b": int(rb["brake"][i]),
                "gear_a": int(ra["gear"][i]),
                "gear_b": int(rb["gear"][i]),
                "drs_a": bool(ra["drs"][i] > 0),
                "drs_b": bool(rb["drs"][i] > 0),
                "delta_t_sec": round(float(delta_t[i]), 3),
                "norm_x": round(float(ra["norm_x"][i]), 5),
                "norm_y": round(float(ra["norm_y"][i]), 5),
            }
            for i in range(n_points)
        ]

        n_seg = 20
        seg_size = n_points // n_seg
        dominance: list[dict[str, Any]] = []
        for s in range(n_seg):
            i0 = s * seg_size
            i1 = n_points if s == n_seg - 1 else (s + 1) * seg_size
            avg_a = float(np.mean(ra["speed"][i0:i1]))
            avg_b = float(np.mean(rb["speed"][i0:i1]))
            coords = [
                {
                    "norm_x": round(float(ra["norm_x"][j]), 5),
                    "norm_y": round(float(ra["norm_y"][j]), 5),
                }
                for j in range(i0, min(i1 + 1, n_points))
            ]
            dominance.append(
                {
                    "segment": s + 1,
                    "leader": "A" if avg_a >= avg_b else "B",
                    "avg_speed_a": round(avg_a, 1),
                    "avg_speed_b": round(avg_b, 1),
                    "speed_delta": round(avg_a - avg_b, 1),
                    "coords": coords,
                }
            )

        # Corner-by-corner driving DNA breakdown using corners.parquet (if present)
        corner_breakdown: list[dict[str, Any]] = []
        corners_path = self.race_dir(race_id) / "corners.parquet"
        if corners_path.is_file():
            try:
                with duckdb.connect(":memory:") as con:
                    cdf = con.execute(
                        f"SELECT * FROM read_parquet('{_sql_path(corners_path)}') ORDER BY number"
                    ).df()
            except Exception:
                cdf = pd.DataFrame()
            seen_corners: set[int] = set()
            ref_x = ra["norm_x"]
            ref_y = ra["norm_y"]
            for _, crow in cdf.iterrows():
                cnum_raw = crow.get("number")
                if cnum_raw is None or not np.isfinite(float(cnum_raw)):
                    continue
                cnum = int(float(cnum_raw))
                if cnum in seen_corners:
                    continue
                seen_corners.add(cnum)
                cx = float(crow.get("norm_x", 0.5))
                cy = float(crow.get("norm_y", 0.5))
                dists = np.hypot(ref_x - cx, ref_y - cy)
                apex_i = int(np.argmin(dists))
                win_lo = max(0, apex_i - 5)
                win_hi = min(n_points, apex_i + 6)
                if win_hi <= win_lo + 1:
                    continue
                min_spd_a = float(np.min(ra["speed"][win_lo:win_hi]))
                min_spd_b = float(np.min(rb["speed"][win_lo:win_hi]))

                # Braking start point (earliest brake index inside wider approach window)
                br_lo = max(0, apex_i - 10)
                br_a_idx = np.nonzero(ra["brake"][br_lo:apex_i + 1] > 0)[0]
                br_b_idx = np.nonzero(rb["brake"][br_lo:apex_i + 1] > 0)[0]
                br_pct_a = float(ra["progress"][br_lo + int(br_a_idx[0])]) if len(br_a_idx) else float(ra["progress"][apex_i])
                br_pct_b = float(rb["progress"][br_lo + int(br_b_idx[0])]) if len(br_b_idx) else float(rb["progress"][apex_i])

                # Throttle pickup point after apex
                th_hi = min(n_points, apex_i + 10)
                th_a_idx = np.nonzero(ra["throttle"][apex_i:th_hi] >= 90.0)[0]
                th_b_idx = np.nonzero(rb["throttle"][apex_i:th_hi] >= 90.0)[0]
                th_pct_a = float(ra["progress"][apex_i + int(th_a_idx[0])]) if len(th_a_idx) else float(ra["progress"][min(n_points - 1, th_hi - 1)])
                th_pct_b = float(rb["progress"][apex_i + int(th_b_idx[0])]) if len(th_b_idx) else float(rb["progress"][min(n_points - 1, th_hi - 1)])

                seg_dt = float(delta_t[win_hi - 1] - delta_t[win_lo])
                winner = "A" if seg_dt < -0.015 else ("B" if seg_dt > 0.015 else "TIE")
                corner_breakdown.append(
                    {
                        "corner_number": cnum,
                        "progress_pct": round(float(ra["progress"][apex_i]), 1),
                        "min_speed_a": round(min_spd_a, 1),
                        "min_speed_b": round(min_spd_b, 1),
                        "speed_delta_kmh": round(min_spd_a - min_spd_b, 1),
                        "brake_pct_a": round(br_pct_a, 1),
                        "brake_pct_b": round(br_pct_b, 1),
                        "throttle_pickup_pct_a": round(th_pct_a, 1),
                        "throttle_pickup_pct_b": round(th_pct_b, 1),
                        "time_delta_sec": round(seg_dt, 3),
                        "winner": winner,
                    }
                )

        return {
            "race_id": race_id,
            "driver_a": {
                "driver": driver_a.upper(),
                "lap_number": int(row_a["LapNumber"]),
                "lap_time_sec": round(float(row_a["LapTimeSeconds"]), 3),
                "compound": str(row_a.get("Compound", "UNKNOWN")),
                "top_speed": round(float(np.max(ra["speed"])), 1),
            },
            "driver_b": {
                "driver": driver_b.upper(),
                "lap_number": int(row_b["LapNumber"]),
                "lap_time_sec": round(float(row_b["LapTimeSeconds"]), 3),
                "compound": str(row_b.get("Compound", "UNKNOWN")),
                "top_speed": round(float(np.max(rb["speed"])), 1),
            },
            "samples": samples_out,
            "track_dominance": dominance,
            "corner_breakdown": corner_breakdown,
        }
