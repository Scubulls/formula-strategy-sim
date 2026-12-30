"""What happened in a race: consistent tyre stints, pit stops, retirements and the lap-by-lap story.

Every function works on the tables of one race and never reads or writes files.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

LAP_FLAGS = {"Driver", "LapNumber", "Stint", "Compound", "TyreLife", "IsPitIn", "IsPitOut"}
STINT_COLUMNS = {"Driver", "Stint", "Compound", "StartLap", "EndLap", "LapCount", "StartTyreLife"}

# A lapped car takes the flag after the winner; a car that stopped before it has retired.
FINISH_SLACK_SEC = 5.0
MAX_JITTER_SEC = 1.0

_DELETED = re.compile(r"CAR \d+ \((\w+)\) TIME (\d+):(\d+\.\d+) DELETED")
_PENALTY = re.compile(r"PENALTY FOR CAR \d+ \((\w+)\)")


# --- Tyre stints and pit flags ---------------------------------------------------------------


def _flags(rows: pd.DataFrame, column: str) -> pd.Series:
    return rows[column].fillna(False).astype(bool)


def _pit_out_laps(laps: pd.DataFrame) -> dict[str, list[int]]:
    """Laps started in the pit lane, per driver. On lap 1 that is a pit lane start, not a stop."""
    rows = laps.loc[_flags(laps, "IsPitOut") & (laps["LapNumber"] > 1)]
    return {
        str(d): sorted(int(n) for n in g["LapNumber"].unique()) for d, g in rows.groupby("Driver")
    }


def _stint_offset(stints: pd.DataFrame, outs: dict[str, list[int]]) -> int:
    """1 when the source counts every stint of this race one lap early, else 0."""
    votes: Counter[int] = Counter()
    for driver, group in stints.groupby("Driver"):
        for start in group.sort_values("Stint")["StartLap"].iloc[1:]:
            near = [o - int(start) for o in outs.get(str(driver), []) if o - int(start) in (0, 1)]
            votes.update(near[:1])
    return 1 if votes[1] > votes[0] else 0


def _stint_starts(starts: list[int], outs: list[int], known: set[int]) -> dict[int, int]:
    """Map stint index to the lap it began on. Indexes left out were not real tyre changes.

    `starts` are the listed first laps of the stints after the first one.
    """
    placed: dict[int, int] = {}
    for out in outs:
        same = [i for i, s in enumerate(starts) if s == out]
        if same:  # an empty stint can share its lap with the one that was really driven
            placed[same[-1]] = out
    result = dict(placed)
    edges = [-1, *sorted(placed), len(starts)]
    for left, right in zip(edges, edges[1:], strict=False):
        rest = list(range(left + 1, right))
        low = placed.get(left, 1)
        high = placed.get(right, 10**6)
        free = [o for o in outs if low < o < high]
        if len(rest) > len(free):
            surplus = len(rest) - len(free)
            for i in rest[:surplus]:
                # Only a lap missing from the data can hide a real stop
                if low < starts[i] < high and starts[i] not in known and starts[i] <= max(known):
                    result[i] = starts[i]
            rest = rest[surplus:]
        for later, i in zip(range(len(rest) - 1, -1, -1), rest, strict=True):
            # Leave enough pit exits for the stints that follow
            out = min(free[: len(free) - later], key=lambda o: abs(o - starts[i]))
            free = [o for o in free if o > out]
            result[i] = out
    return result


def reconcile_stops(
    laps: pd.DataFrame, stints: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Make stints, pit-in flags and positions agree with the timing of the laps.

    OpenF1 counts the stints of some races a lap early, splits stints where nobody stopped and
    lists pit entries on wrong laps. The pit-out flag of a lap comes with its timing and is right.
    """
    laps = order_at_the_line(laps)
    if laps.empty or not set(laps.columns) >= LAP_FLAGS or not _flags(laps, "IsPitOut").any():
        return laps, stints
    laps = laps.copy()
    outs = _pit_out_laps(laps)
    pit_in, pit_out = _flags(laps, "IsPitIn"), _flags(laps, "IsPitOut")
    keys = list(zip(laps["Driver"].astype(str), laps["LapNumber"].astype(int), strict=True))
    row_keys = set(keys)
    stopped = {(d, out - 1) for d, driver_outs in outs.items() for out in driver_outs}
    # Without the next lap (a car retired in the pits, or a gap in the data) the flag stands
    fixed = pd.Series(
        [k in stopped or (bool(p) and (k[0], k[1] + 1) not in row_keys)
         for k, p in zip(keys, pit_in, strict=True)],
        index=laps.index,
    )
    changed = fixed != pit_in
    laps["IsPitIn"] = fixed
    if "IsAccurate" in laps.columns and changed.any():
        clean = laps["LapTimeSeconds"].notna() & ~fixed & ~pit_out
        laps.loc[changed, "IsAccurate"] = clean[changed]
    if stints.empty or not set(stints.columns) >= STINT_COLUMNS:
        return laps, stints

    offset = _stint_offset(stints, outs)
    tables: list[pd.DataFrame] = []
    for driver, group in stints.groupby("Driver", sort=False):
        mine = laps["Driver"] == driver
        known = {int(n) for n in laps.loc[mine, "LapNumber"]}
        group = group.sort_values("Stint")
        if not known:
            tables.append(group)
            continue
        listed = [int(s) for s in group["StartLap"]]
        starts = _stint_starts([s + offset for s in listed[1:]], outs.get(str(driver), []), known)
        kept = [0, *(i + 1 for i in sorted(starts))]
        firsts = [min(listed[0], 1), *(starts[i] for i in sorted(starts))]
        ends = [*(f - 1 for f in firsts[1:]), max(known)]
        table = group.iloc[kept].copy()
        table["Stint"] = np.arange(1, len(kept) + 1)
        table["StartLap"], table["EndLap"] = firsts, ends
        table["LapCount"] = [max(1, e - f + 1) for f, e in zip(firsts, ends, strict=True)]
        if (
            len(kept) == len(group)
            and firsts == listed
            and ends[:-1] == [int(e) for e in group["EndLap"]][:-1]
        ):
            tables.append(group)
            continue
        tables.append(table)
        numbers = laps.loc[mine, "LapNumber"].astype(int)
        which = np.searchsorted(firsts, numbers.to_numpy(), side="right") - 1
        row = table.iloc[np.clip(which, 0, len(table) - 1)]
        laps.loc[mine, "Stint"] = row["Stint"].to_numpy()
        laps.loc[mine, "Compound"] = row["Compound"].to_numpy()
        laps.loc[mine, "TyreLife"] = (
            numbers.to_numpy() - row["StartLap"].to_numpy() + row["StartTyreLife"].to_numpy()
        ).astype(float)
    return laps, pd.concat(tables, ignore_index=True)


# --- Retirements -----------------------------------------------------------------------------


def _steady_starts(laps: pd.DataFrame) -> pd.Series:
    """Lap start times of one driver, without the jitter of the feed.

    OpenF1 stamps lap starts up to 0.3 s off, enough to swap cars that cross the line together,
    while lap times are exact. Adding up lap times and taking the median offset removes it.
    """
    starts = laps["LapStartSeconds"]
    # A missing lap time or lap, or a jump such as a red flag, starts a new run of laps
    run_time = laps["LapTimeSeconds"].shift(1)
    follows = laps["LapNumber"].diff() == 1
    broken = ~follows | run_time.isna() | ((starts.diff() - run_time).abs() > MAX_JITTER_SEC)
    runs = broken.cumsum()
    elapsed = run_time.where(~broken, 0.0).groupby(runs).cumsum()
    offset = (starts - elapsed).groupby(runs).transform("median")
    return (offset + elapsed).where(starts.notna())


def lap_ends(laps: pd.DataFrame) -> pd.Series:
    """Session time at the end of each lap; the start of the next lap fills missing lap times."""
    ordered = laps.sort_values(["Driver", "LapNumber"])
    starts = pd.Series(np.nan, index=ordered.index, dtype="float64")
    for _, group in ordered.groupby("Driver"):
        starts.loc[group.index] = _steady_starts(group)
    following = starts.groupby(ordered["Driver"]).shift(-1)
    next_lap = ordered.groupby("Driver")["LapNumber"].shift(-1)
    following = following.where(next_lap == ordered["LapNumber"] + 1)
    return (starts + ordered["LapTimeSeconds"]).fillna(following).reindex(laps.index)


def order_at_the_line(laps: pd.DataFrame) -> pd.DataFrame:
    """Set each lap's positions to the order in which the cars crossed the line.

    The feed's own order is sampled around the crossing, so it can give two cars one position or
    already include a penalty. It is only kept for laps where a crossing time is missing.
    """
    needed = {"Driver", "LapNumber", "LapStartSeconds", "LapTimeSeconds", "Position"}
    if laps.empty or not needed <= set(laps.columns):
        return laps
    work = laps[["Driver", "LapNumber", "Position"]].assign(end=lap_ends(laps))
    last = work.groupby("Driver")["LapNumber"].max()
    placed = laps["Position"].astype(float).copy()
    for lap, group in work.groupby("LapNumber"):
        crossed = group.dropna(subset=["end"])
        if set(last.index[last > lap]) <= set(crossed["Driver"]):
            # Equal times to the thousandth keep the order of the feed
            ranked = crossed.assign(at=crossed["end"].round(3)).sort_values(["at", "Position"])
            placed.loc[ranked.index] = np.arange(1.0, len(ranked) + 1)
    if placed.equals(laps["Position"].astype(float)):
        return laps
    return laps.assign(Position=placed)


def driver_outcomes(laps: pd.DataFrame, race_control: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Completed laps per driver, and whether the car stopped before the chequered flag."""
    needed = {"Driver", "LapNumber", "LapStartSeconds", "LapTimeSeconds"}
    if laps.empty or not needed <= set(laps.columns):
        return {}
    work = laps[["Driver", "LapNumber", "LapStartSeconds"]].assign(end=lap_ends(laps))
    timed = work.dropna(subset=["end"])
    if timed.empty:
        return {}
    flag = None
    if {"message", "session_time_sec"} <= set(race_control.columns):
        shown = race_control.loc[
            race_control["message"].astype(str).str.upper().str.startswith("CHEQUERED FLAG"),
            "session_time_sec",
        ].dropna()
        flag = float(shown.iloc[0]) if len(shown) else None
    if flag is None:
        flag = float(timed.loc[timed["LapNumber"] == timed["LapNumber"].max(), "end"].min())
    result: dict[str, dict[str, Any]] = {}
    for driver, group in work.groupby("Driver"):
        group = group.sort_values("LapNumber")
        last = group.iloc[-1]
        crossed = group["end"].notna()
        done = int(group.loc[crossed, "LapNumber"].max()) if crossed.any() else 0
        if pd.notna(last["LapStartSeconds"]):  # starting a lap means the one before was finished
            done = max(done, int(last["LapNumber"]) - 1)
        last_seen = group[["end", "LapStartSeconds"]].max().max()
        result[str(driver).upper()] = {
            "laps_completed": done,
            "retired": bool(pd.isna(last_seen) or last_seen < flag - FINISH_SLACK_SEC),
        }
    return result


def status_text(outcome: dict[str, Any], winner_laps: int) -> str:
    """Result status in the style of the official classification."""
    if outcome["retired"]:
        return "Retired"
    down = winner_laps - outcome["laps_completed"]
    if down <= 0:
        return "Finished"
    return f"+{down} Lap{'s' if down > 1 else ''}"


def fill_statuses(
    drivers: pd.DataFrame, laps: pd.DataFrame, race_control: pd.DataFrame
) -> pd.DataFrame:
    """Give OpenF1 races a real result status; OpenF1 has none and was saved as "Finished"."""
    if "status" not in drivers.columns or not (drivers["status"] == "Finished").all():
        return drivers
    outcomes = driver_outcomes(laps, race_control)
    if not outcomes:
        return drivers
    winner_laps = max(o["laps_completed"] for o in outcomes.values())
    drivers = drivers.copy()
    drivers["status"] = [
        status_text(outcomes[d], winner_laps) if d in outcomes else "Did not start"
        for d in drivers["driver"].astype(str).str.upper()
    ]
    return drivers


# --- Pit stops -------------------------------------------------------------------------------


def pit_losses(laps: pd.DataFrame) -> dict[tuple[str, int], float]:
    """Seconds lost by each stop, against the cars that stayed out on the same two laps.

    Comparing with the same laps keeps safety car and rain laps from counting as pit loss.
    A car's usual gap to the others is taken off, so that slow cars do not show slow stops.
    """
    table = laps.assign(Driver=laps["Driver"].astype(str).str.upper())
    if "LapTimeSeconds" not in table.columns:
        return {}
    visits = _flags(table, "IsPitIn") | _flags(table, "IsPitOut")
    clean = table.loc[~visits & (table["LapNumber"] > 1)]
    pace = clean.pivot_table(index="LapNumber", columns="Driver", values="LapTimeSeconds")
    if pace.empty:
        return {}
    field = pace.median(axis=1).where(pace.count(axis=1) >= 3)
    usual = pace.sub(field, axis=0).median()
    times = {
        (str(d), int(n)): float(t)
        for d, n, t in zip(table["Driver"], table["LapNumber"], table["LapTimeSeconds"], strict=True)
        if pd.notna(t)
    }
    losses: dict[tuple[str, int], float] = {}
    for driver, lap in table.loc[_flags(table, "IsPitIn"), ["Driver", "LapNumber"]].itertuples(
        index=False
    ):
        key, after = (str(driver), int(lap)), (str(driver), int(lap) + 1)
        if key not in times or after not in times or lap not in pace.index:
            continue
        if lap + 1 not in pace.index:
            continue
        both = pace.loc[[lap, lap + 1]].dropna(axis=1).drop(columns=driver, errors="ignore")
        own = float(usual.get(driver, 0.0))
        if both.shape[1] < 3 or not np.isfinite(own):
            continue
        rivals = both.sum(axis=0) - 2.0 * usual.reindex(both.columns)
        losses[key] = times[key] + times[after] - 2.0 * own - float(rivals.median())
    return losses


# --- The story -------------------------------------------------------------------------------


def _lap_status(code: Any) -> str:
    """FastF1 status digits of a lap, as the most serious flag it saw."""
    text = str(code or "")
    if "5" in text:
        return "red"
    if "4" in text:
        return "sc"
    if "6" in text or "7" in text:
        return "vsc"
    return "yellow" if "2" in text else "green"


def _red_flag_windows(race_control: pd.DataFrame) -> list[tuple[float, float]]:
    windows: list[tuple[float, float]] = []
    opened: float | None = None
    if not {"message", "session_time_sec"} <= set(race_control.columns):
        return windows
    for row in race_control.sort_values("session_time_sec").itertuples():
        text, at = str(row.message).upper().strip(), float(row.session_time_sec)
        if not np.isfinite(at):
            continue
        if text.startswith("RED FLAG"):
            opened = at if opened is None else opened
        elif opened is not None and re.search(r"RESUM|RESTART|GREEN LIGHT|SESSION STARTED", text):
            windows.append((opened, at))
            opened = None
    if opened is not None:
        windows.append((opened, opened + 1.0))
    return windows


def _int(value: Any) -> int | None:
    return int(value) if value is not None and pd.notna(value) else None


def _sec(value: Any) -> float | None:
    return round(float(value), 3) if value is not None and np.isfinite(value) else None


def _compound(value: Any) -> str | None:
    text = str(value).upper() if value is not None and pd.notna(value) else ""
    return text if text and text not in ("UNKNOWN", "NAN", "NONE") else None


def _lead_changes(leaders: dict[int, str]) -> list[tuple[int, str, str]]:
    """(lap, new leader, old leader) for every change at the line, pit cycles included."""
    laps = sorted(leaders)
    return [
        (lap, leaders[lap], leaders[before])
        for before, lap in zip(laps, laps[1:], strict=False)
        if leaders[lap] != leaders[before]
    ]


def build_story(
    race_id: str,
    total_laps: int,
    drivers: pd.DataFrame,
    laps: pd.DataFrame,
    pits: list[dict[str, Any]],
    race_control: pd.DataFrame,
) -> dict[str, Any]:
    """The whole race lap by lap: order, gaps, stops and the moments that mattered.

    `laps` and `pits` must come from the store, which has already reconciled them.
    """
    work = laps.assign(Driver=laps["Driver"].astype(str).str.upper()).reset_index(drop=True)
    for column in ("LapStartSeconds", "Position"):
        if column not in work.columns:
            work[column] = np.nan
    work["end"] = lap_ends(work)
    outcomes = driver_outcomes(work, race_control)
    done = {d: o["laps_completed"] for d, o in outcomes.items()}
    total = max(done.values(), default=0) or int(total_laps)
    work["LapNumber"] = work["LapNumber"].astype(int)
    # A lap counts once the car has crossed the line, also when its time is missing
    work = work.loc[work["LapNumber"] <= work["Driver"].map(done).fillna(0)]

    ends = {(r.Driver, r.LapNumber): float(r.end) for r in work.itertuples() if pd.notna(r.end)}
    crossings = sorted((at, d, n) for (d, n), at in ends.items())
    crossing_times = [c[0] for c in crossings]
    red = _red_flag_windows(race_control)

    lap_rows: list[dict[str, Any]] = []
    place: dict[tuple[str, int], int] = {}
    leaders: dict[int, str] = {}
    by_lap = {int(n): g for n, g in work.groupby("LapNumber")}
    for lap in range(1, total + 1):
        group = by_lap.get(lap)
        cars: list[dict[str, Any]] = []
        status = "green"
        if group is not None:
            absent = [d for d, n in done.items() if n >= lap and d not in set(group["Driver"])]
            stored = group["Position"]
            if group["end"].isna().any() or absent:
                # Some cars have no time here, so the feed's own order decides
                usable = stored.notna().all() and stored.is_unique
                group = group.sort_values("Position" if usable else "end")
                order = stored.loc[group.index].astype(int).tolist() if usable else None
            else:
                group, order = group.sort_values(["end", "Position"]), None
            order = order or list(range(1, len(group) + 1))
            first = group.iloc[0]
            lead_end = float(first["end"]) if order[0] == 1 and pd.notna(first["end"]) else None
            status = _lap_status(first["TrackStatus"]) if "TrackStatus" in group else "green"
            if pd.notna(first["end"]) and pd.notna(first["LapStartSeconds"]):
                begin, finish = float(first["LapStartSeconds"]), float(first["end"])
                if any(a < finish and begin < b for a, b in red):
                    status = "red"
            if order[0] == 1:
                leaders[lap] = str(first["Driver"])
            before: tuple[int, float] | None = None
            for position, row in zip(order, group.itertuples(), strict=True):
                end = float(row.end) if pd.notna(row.end) else None
                gap = end - lead_end if end is not None and lead_end is not None else None
                interval = (
                    end - before[1]
                    if end is not None and before is not None and before[0] == position - 1
                    else None
                )
                down = 0
                if end is not None and lead_end is not None:
                    leader_laps = [
                        n for n in range(lap + 1, total + 1)
                        if ends.get((leaders[lap], n), np.inf) <= end
                    ]
                    down = len(leader_laps)
                place[(row.Driver, lap)] = position
                cars.append(
                    {
                        "driver": row.Driver,
                        "position": position,
                        "gap_to_leader_sec": _sec(gap),
                        "interval_sec": _sec(interval),
                        "laps_down": down,
                        "compound": _compound(row.Compound),
                        "pitted": bool(row.IsPitIn),
                    }
                )
                before = (position, end) if end is not None else None
            # Lapped cars take the flag without driving the leader's last laps
            listed = {c["driver"] for c in cars}
            flagged = [
                d for d, n in done.items()
                if not outcomes[d]["retired"] and (n < lap or (lap == total and d not in listed))
            ]
            flagged.sort(key=lambda d: (-done[d], ends.get((d, done[d]), np.inf)))
            for driver in flagged:
                position = max((c["position"] for c in cars), default=0) + 1
                cars.append(
                    {
                        "driver": driver,
                        "position": position,
                        "gap_to_leader_sec": None,
                        "interval_sec": None,
                        "laps_down": lap - done[driver],
                        "compound": None,
                        "pitted": False,
                    }
                )
                place[(driver, lap)] = position
        lap_rows.append({"lap": lap, "track_status": status, "cars": cars})
    statuses = {row["lap"]: row["track_status"] for row in lap_rows}

    info: list[dict[str, Any]] = []
    for row in drivers.itertuples():
        driver = str(row.driver).upper()
        outcome = outcomes.get(driver, {"laps_completed": 0, "retired": True})
        info.append(
            {
                "driver": driver,
                "team": str(row.team),
                # 0 is a start from the pit lane
                "grid": _int(getattr(row, "grid_position", None)) or None,
                "finish_position": _int(getattr(row, "finish_position", None)),
                **outcome,
            }
        )
    grid = {d["driver"]: d["grid"] for d in info}
    finish = {d["driver"]: d["finish_position"] for d in info}

    # Cars reach a flag on different laps, so a stop goes by the driver's own lap
    own_status = {}
    if "TrackStatus" in work.columns:
        own_status = {
            (d, n): "red" if statuses.get(n) == "red" else _lap_status(code)
            for d, n, code in zip(work["Driver"], work["LapNumber"], work["TrackStatus"], strict=True)
        }
    stops: list[dict[str, Any]] = []
    for pit in pits:
        driver, lap = str(pit["driver"]).upper(), int(pit["lap"])
        if not 1 <= lap <= total:
            continue
        behind, rejoin_gap = None, None
        crossed = ends.get((driver, lap + 1))
        if crossed is not None:
            index = int(np.searchsorted(crossing_times, crossed, side="left")) - 1
            while index >= 0 and crossings[index][1] == driver:
                index -= 1
            if index >= 0:
                behind, rejoin_gap = crossings[index][1], crossed - crossings[index][0]
        stops.append(
            {
                "driver": driver,
                "lap": lap,
                "from_compound": _compound(pit["old_compound"]),
                "to_compound": _compound(pit["new_compound"]),
                "track_status": own_status.get((driver, lap)) or statuses.get(lap, "green"),
                "position_before": place.get((driver, lap - 1)) if lap > 1 else grid.get(driver),
                "position_after": place.get((driver, lap + 1)),
                "position_5_laps_later": place.get((driver, lap + 5)),
                "rejoin_behind": behind,
                "rejoin_gap_sec": _sec(rejoin_gap),
            }
        )

    events = _events(total, leaders, statuses, info, stops, grid, finish, work, race_control)
    return {
        "race_id": race_id,
        "total_laps": total,
        "drivers": info,
        "laps": lap_rows,
        "stops": stops,
        "events": events,
    }


def _events(
    total: int,
    leaders: dict[int, str],
    statuses: dict[int, str],
    info: list[dict[str, Any]],
    stops: list[dict[str, Any]],
    grid: dict[str, int | None],
    finish: dict[str, int | None],
    work: pd.DataFrame,
    race_control: pd.DataFrame,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    def add(lap: int, kind: str, driver: str | None = None, other: str | None = None,
            detail: str | None = None) -> None:
        events.append(
            {"lap": lap, "kind": kind, "driver": driver, "other_driver": other, "detail": detail}
        )

    pole = next((d for d, place in grid.items() if place == 1), None)
    add(1, "start", pole)
    for lap, new, old in _lead_changes(leaders):
        add(lap, "lead_change", new, old)
    previous = "green"
    for lap in sorted(statuses):
        if statuses[lap] != previous and statuses[lap] in ("sc", "vsc", "red"):
            add(lap, statuses[lap])
        previous = statuses[lap]
    for stop in stops:
        if (finish.get(stop["driver"]) or 99) <= 10:
            add(stop["lap"], "stop", stop["driver"], None, stop["to_compound"])
    for driver in info:
        if driver["retired"]:
            add(min(total, driver["laps_completed"] + 1), "retirement", driver["driver"])

    messages: list[tuple[int | None, str]] = []
    if {"message", "lap"} <= set(race_control.columns):
        messages = [
            (_int(n), str(m)) for n, m in zip(race_control["lap"], race_control["message"], strict=True)
        ]
    deleted: set[tuple[str, float]] = set()
    told: set[str] = set()
    for lap, text in messages:
        if match := _DELETED.search(text):
            deleted.add((match[1], round(int(match[2]) * 60 + float(match[3]), 3)))
        match = _PENALTY.search(text)
        if match and "PENALTY SERVED" not in text and "NO FURTHER" not in text and text not in told:
            told.add(text)
            add(max(1, min(total, lap or total)), "penalty", match[1], None, text)

    timed = work.dropna(subset=["LapTimeSeconds"])
    timed = timed.loc[
        [(d, round(float(t), 3)) not in deleted
         for d, t in zip(timed["Driver"], timed["LapTimeSeconds"], strict=True)]
    ]
    if not timed.empty:
        best = timed.loc[timed["LapTimeSeconds"].idxmin()]
        # Work in thousandths, so that 59.9996 cannot turn into "0:60.000"
        ms = round(float(best["LapTimeSeconds"]) * 1000)
        add(int(best["LapNumber"]), "fastest_lap", str(best["Driver"]), None,
            f"{ms // 60000}:{ms % 60000 / 1000:06.3f}")
    winner = next((d for d, place in finish.items() if place == 1), leaders.get(total))
    add(total, "finish", winner)
    rank = {"start": 0, "finish": 2}
    return sorted(events, key=lambda e: (e["lap"], rank.get(e["kind"], 1)))
