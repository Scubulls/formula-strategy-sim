"""Car positions for the parts of a race that have no downloaded telemetry.

OpenF1 races come with position data for the opening minutes only, but with the lap and sector
times of the whole race. Those times say when each car passed the line and the two sector
boundaries; in between, the car is placed where the cars with telemetry were at the same point of their laps.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

MIN_TRACK_POINTS = 20
COLUMNS = ["x", "y", "norm_x", "norm_y"]
# The reference lap was downloaded with this much extra after the finish line
REFERENCE_TAIL_SEC = 1.0
# Share of a lap at which the pit lane starts and ends, as drawn on the map
PIT_ENTRY = 0.93
PIT_EXIT = 0.06
PIT_STANDING_SEC = 2.5
# A lap this many times slower than the reference was interrupted (red flag, long repair)
INTERRUPTED_LAP = 2.2
GRID_SLOT_SEC = 0.1
# Laps with telemetry needed to learn where cars are at each moment of a lap
MIN_LEARNING_LAPS = 8
PROFILE_POINTS = 400
COOL_DOWN_PACE = 0.5


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


class ReplayFill:
    """Places cars from their lap times, for one race."""

    def __init__(
        self,
        laps: pd.DataFrame,
        track: dict[str, Any],
        grid: dict[str, float],
        telemetry: pd.DataFrame | None = None,
    ) -> None:
        points = pd.DataFrame(track["points"])
        self.xy = points[COLUMNS].to_numpy(dtype=np.float64)
        times = pd.to_numeric(laps["LapTimeSeconds"], errors="coerce")
        reference = laps.loc[times.where(times > 55.0).idxmin()]
        self.ref_lap = float(reference["LapTimeSeconds"])
        self.point_times = np.linspace(0.0, 1.0 + REFERENCE_TAIL_SEC / self.ref_lap, len(self.xy))
        s1, s2 = (_number(reference.get(f"Sector{i}Seconds")) for i in (1, 2))
        self.sectors = (
            (s1 / self.ref_lap, (s1 + s2) / self.ref_lap) if np.isfinite(s1 + s2) else None
        )
        self.pit_path = self._pit_path(track.get("pit_lane"))

        self.schedules: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.pit_windows: dict[str, list[tuple[float, float]]] = {}
        self.finished_from = int(laps["LapNumber"].max()) - 3
        for driver, own in laps.groupby("Driver"):
            self._schedule(str(driver).upper(), own.sort_values("LapNumber"), grid)
        if telemetry is not None and not telemetry.empty:
            self._learn_lap(laps, telemetry)

        # Positions are in tenths of a metre
        steps = np.hypot(np.diff(self.xy[:, 0]), np.diff(self.xy[:, 1])) / 10.0
        self.metres = np.concatenate([[0.0], np.cumsum(steps)])
        self.lap_metres = float(np.interp(1.0, self.point_times, self.metres))

    def _learn_lap(self, laps: pd.DataFrame, telemetry: pd.DataFrame) -> None:
        """Replace the single reference lap by the median position over real racing laps."""
        share = np.linspace(0.0, 1.0, PROFILE_POINTS)
        paths: list[np.ndarray] = []
        for driver, tel in telemetry.groupby("driver"):
            name = str(driver).upper()
            if name not in self.schedules:
                continue
            at, known = self.schedules[name]
            tel = tel.sort_values("session_time_sec")
            t = tel["session_time_sec"].to_numpy(dtype=np.float64)
            for lap in laps[laps["Driver"].str.upper() == name].to_dict("records"):
                number, duration = int(lap["LapNumber"]), _number(lap["LapTimeSeconds"])
                pitting = bool(lap.get("IsPitIn")) or bool(lap.get("IsPitOut"))
                if number < 2 or pitting or not duration < 1.12 * self.ref_lap:
                    continue
                when = np.interp(number - 1 + share, known, at)
                if when[0] < t[0] or when[-1] > t[-1]:
                    continue
                paths.append(
                    np.column_stack(
                        [np.interp(when, t, tel[c].to_numpy(dtype=np.float64)) for c in COLUMNS]
                    )
                )
        if len(paths) >= MIN_LEARNING_LAPS:
            self.xy = np.median(np.stack(paths), axis=0)
            self.point_times = share

    @staticmethod
    def _pit_path(pit: dict[str, Any] | None) -> tuple[np.ndarray, np.ndarray] | None:
        if not pit:
            return None
        names = ("track_entry", "entry", "box", "exit", "track_exit")
        at = np.array([PIT_ENTRY, PIT_ENTRY + 0.015, 1.0, 1.0 + PIT_EXIT - 0.015, 1.0 + PIT_EXIT])
        return at, np.array([[pit[n]["norm_x"], pit[n]["norm_y"]] for n in names])

    def _schedule(self, driver: str, own: pd.DataFrame, grid: dict[str, float]) -> None:
        """Moments at which the driver's progress (laps completed) is known."""
        rows = own.to_dict("records")
        times: list[float] = []
        progress: list[float] = []
        pits: list[tuple[float, float]] = []
        previous_end = float("nan")
        for i, lap in enumerate(rows):
            number = int(lap["LapNumber"])
            start = _number(lap.get("LapStartSeconds"))
            if not np.isfinite(start):
                start = previous_end
            end = start + _number(lap.get("LapTimeSeconds"))
            if i + 1 < len(rows) and int(rows[i + 1]["LapNumber"]) == number + 1:
                following = _number(rows[i + 1].get("LapStartSeconds"))
                if np.isfinite(following):
                    end = following
            previous_end = end
            if not (np.isfinite(start) and end > start):
                continue

            t, p = self._lap_points(lap, end - start)
            if number == 1:
                slot = _number(grid.get(driver, 0.0))
                p[0] = -(slot if np.isfinite(slot) else 0.0) * GRID_SLOT_SEC / self.ref_lap
            times.extend(start + x for x in t)
            progress.extend(number - 1 + x for x in p)
            if bool(lap.get("IsPitIn")):
                pits.append((number - 1 + PIT_ENTRY, float(number)))
            if bool(lap.get("IsPitOut")):
                pits.append((float(number - 1), number - 1 + PIT_EXIT))
        if len(times) >= 2 and int(rows[-1]["LapNumber"]) >= self.finished_from:
            # Finishers roll on slowly after the flag instead of disappearing on the line
            times.append(times[-1] + self.ref_lap / COOL_DOWN_PACE)
            progress.append(progress[-1] + 1.0)
        if len(times) >= 2:
            order = np.maximum.accumulate(np.array(times))
            self.schedules[driver] = (order, np.maximum.accumulate(np.array(progress)))
            self.pit_windows[driver] = pits

    def _lap_points(self, lap: dict[str, Any], duration: float) -> tuple[list[float], list[float]]:
        if duration > INTERRUPTED_LAP * self.ref_lap:
            # Back to the pit lane, wait there, then cross the line
            return [0.0, 1.3 * self.ref_lap, duration - 3.0, duration], [0.0, 0.97, 0.97, 1.0]

        t, p = [0.0], [0.0]
        s1, s2 = (_number(lap.get(f"Sector{i}Seconds")) for i in (1, 2))
        sectors_known = self.sectors is not None and s1 > 0 and s2 > 0 and s1 + s2 < duration
        if bool(lap.get("IsPitOut")):
            normal = self.sectors[0] * self.ref_lap if sectors_known else self.ref_lap
            lost = max(0.0, (s1 if sectors_known else duration) - normal)
            t += [min(PIT_STANDING_SEC, lost), lost + PIT_EXIT * self.ref_lap]
            p += [0.0, PIT_EXIT]
        if sectors_known:
            t += [s1, s1 + s2]
            p += [self.sectors[0], self.sectors[1]]
        if bool(lap.get("IsPitIn")) and p[-1] < PIT_ENTRY:
            t.append(min(t[-1] + (PIT_ENTRY - p[-1]) * self.ref_lap, duration - 1.0))
            p.append(PIT_ENTRY)
        return [*t, duration], [*p, 1.0]

    def covered(self, driver: str) -> tuple[float, float] | None:
        schedule = self.schedules.get(driver)
        return (float(schedule[0][0]), float(schedule[0][-1])) if schedule else None

    def samples(self, driver: str, t: np.ndarray) -> list[dict[str, Any]]:
        """Telemetry rows for the driver at the given times inside the driver's race."""
        if driver not in self.schedules or len(t) == 0:
            return []
        at, known = self.schedules[driver]
        progress = np.interp(t, at, known)
        place = np.column_stack(
            [np.interp(progress % 1.0, self.point_times, self.xy[:, k]) for k in range(4)]
        )

        def travelled(when: np.ndarray) -> np.ndarray:
            p = np.interp(when, at, known)
            return np.floor(p) * self.lap_metres + np.interp(
                p % 1.0, self.point_times, self.metres
            )

        half = 0.5
        speed = np.clip((travelled(t + half) - travelled(t - half)) / (2 * half) * 3.6, 0.0, 350.0)
        change = (travelled(t + half) - 2 * travelled(t) + travelled(t - half)) / half**2

        in_pit = np.zeros(len(t), dtype=bool)
        for first, last in self.pit_windows[driver]:
            in_pit |= (progress >= first) & (progress <= last)
        if self.pit_path is not None and in_pit.any():
            where, line = self.pit_path
            lane = progress % 1.0
            lane = np.where(lane < 0.5, lane + 1.0, lane)
            for k in range(2):
                place[in_pit, 2 + k] = np.interp(lane, where, line[:, k])[in_pit]
        speed[in_pit] = np.minimum(speed[in_pit], 80.0)

        braking = (change < -8.0) & (speed > 20.0)
        gear = np.where(speed < 5.0, 0, np.clip(np.ceil(speed / 41.0), 1, 8)).astype(int)
        throttle = np.where(braking | (speed < 5.0), 0.0, np.clip(55.0 + 6.0 * change, 15.0, 100.0))
        rpm = np.where(speed < 5.0, 4000.0, np.clip(8000.0 + (speed / 41.0 % 1.0) * 3800.0, 0, 12000))
        return [
            {
                "session_time_sec": float(t[i]),
                "driver": driver,
                "x": float(place[i, 0]),
                "y": float(place[i, 1]),
                "z": 0.0,
                "norm_x": float(place[i, 2]),
                "norm_y": float(place[i, 3]),
                "speed": round(float(speed[i]), 1),
                "rpm": round(float(rpm[i])),
                "gear": int(gear[i]),
                "throttle": round(float(throttle[i]), 1),
                "brake": int(braking[i]),
                "drs": 0,
                "drs_active": False,
                "estimated": True,
            }
            for i in range(len(t))
        ]
