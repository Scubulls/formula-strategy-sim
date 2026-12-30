"""Pit stop repair, retirements, pit loss and the race story, on a small made-up race."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from f1_api.main import create_app
from f1_data_pipeline import RaceStore, SessionMeta
from f1_data_pipeline.race_story import fill_statuses, reconcile_stops

RACE_ID = "2026_testland_R"
LAPS = 12
LAP_SEC = 90.0
VSC_LAPS = (5, 6)
# driver -> (grid, seconds slower per lap, last lap driven, laps that end in the pits)
FIELD: dict[str, tuple[int, float, int, tuple[int, ...]]] = {
    "AAA": (1, 0.0, LAPS, (5,)),
    "BBB": (2, 1.0, LAPS, (8,)),
    "CCC": (3, 3.0, LAPS, ()),
    "DDD": (4, 3.2, LAPS, ()),
    "EEE": (5, 3.4, LAPS, ()),
    "FFF": (6, 12.0, LAPS - 1, ()),  # lapped once
    "GGG": (7, 3.6, 4, ()),  # stops on lap 5
}


def _lap_time(driver: str, lap: int) -> float:
    _, slower, _, stops = FIELD[driver]
    seconds = LAP_SEC + slower + (30.0 if lap in VSC_LAPS else 0.0)
    if lap in stops:
        seconds += 5.0
    if lap - 1 in stops:
        seconds += 15.0
    return seconds


def _laps() -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for driver, (grid, _, last, stops) in FIELD.items():
        start = 0.1 * grid
        for lap in range(1, last + 1):
            seconds = _lap_time(driver, lap)
            changed = sum(1 for s in stops if s < lap)
            rows.append(
                {
                    "Driver": driver, "Team": f"Team {driver}", "LapNumber": lap,
                    "Stint": changed + 1, "Compound": "HARD" if changed else "MEDIUM",
                    "TyreLife": float(lap - max([s for s in stops if s < lap], default=0)),
                    "LapTimeSeconds": seconds, "LapStartSeconds": start, "Position": float(grid),
                    "TrackStatus": "6" if lap in VSC_LAPS else "1",
                    "IsPitIn": lap in stops, "IsPitOut": lap - 1 in stops,
                    "IsAccurate": lap not in stops and lap - 1 not in stops,
                }
            )
            start += seconds
    table = pd.DataFrame(rows)
    ends = table["LapStartSeconds"] + table["LapTimeSeconds"]
    table["Position"] = ends.groupby(table["LapNumber"]).rank()
    return table


def _stints(laps: pd.DataFrame) -> pd.DataFrame:
    grouped = laps.groupby(["Driver", "Team", "Stint", "Compound"], as_index=False)
    table = grouped["LapNumber"].agg(StartLap="min", EndLap="max", LapCount="count")
    return table.assign(StartTyreLife=1.0)


def _drivers() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "driver": d, "driver_number": str(i), "full_name": d, "team": f"Team {d}",
                "team_color": "#FFFFFF", "grid_position": FIELD[d][0], "finish_position": i,
                "status": "Finished",
            }
            for i, d in enumerate(FIELD, 1)
        ]
    )


def _race_control(laps: pd.DataFrame) -> pd.DataFrame:
    winner = laps[laps["Driver"] == "AAA"].iloc[-1]
    flag = float(winner["LapStartSeconds"] + winner["LapTimeSeconds"])
    return pd.DataFrame(
        [
            (400.0, 5.0, "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (CCC) - SPEEDING"),
            (900.0, 9.0, "FIA STEWARDS: PENALTY SERVED - 5 SECOND TIME PENALTY FOR CAR 3 (CCC)"),
            (950.0, 9.0, "CAR 1 (AAA) TIME 1:30.000 DELETED - TRACK LIMITS AT TURN 1 LAP 1"),
            (flag, float(LAPS), "CHEQUERED FLAG"),
        ],
        columns=["session_time_sec", "lap", "message"],
    ).assign(category="Other", flag="", scope="", sector=np.nan)


def _save(tmp_path: Path, laps: pd.DataFrame, stints: pd.DataFrame) -> RaceStore:
    store = RaceStore(tmp_path)
    meta = SessionMeta(
        race_id=RACE_ID, year=2026, gp="Testland", session_type="R", event_name="Test GP",
        circuit_name="Test", total_laps=LAPS, driver_count=len(FIELD), telemetry_hz=2.0,
        rotation_deg=0.0, bounds=None, session_duration_sec=1.0, has_telemetry=False,
        has_calibration=False, ingested_at_utc=datetime.now(UTC).isoformat(),
    )
    empty = pd.DataFrame({"point_index": pd.Series(dtype="int64")})
    store.save_race(
        RACE_ID, meta, _drivers(), laps, stints, empty, empty, pd.DataFrame(), _race_control(laps)
    )
    return store


def _break_like_openf1(laps: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stints one lap early, a pit entry on the wrong lap and one that is missing."""
    laps = laps.copy()
    laps["IsPitIn"] = (laps["Driver"] == "AAA") & (laps["LapNumber"] == 9)
    for driver, stop in (("AAA", 5), ("BBB", 8)):
        early = (laps["Driver"] == driver) & (laps["LapNumber"] == stop)
        laps.loc[early, ["Stint", "Compound"]] = [2, "HARD"]
        later = (laps["Driver"] == driver) & (laps["LapNumber"] >= stop)
        laps.loc[later, "TyreLife"] = laps.loc[later, "LapNumber"] - stop + 1.0
    return laps, _stints(laps)


def test_bad_pit_data_on_disk_is_repaired_on_read(tmp_path: Path) -> None:
    good = _laps()
    store = _save(tmp_path, *_break_like_openf1(good))
    laps = store.load_laps_df(RACE_ID)
    for column in ("Stint", "Compound", "TyreLife", "IsPitIn", "IsAccurate"):
        assert laps[column].tolist() == good[column].tolist(), column
    aaa = [(s["StartLap"], s["EndLap"], s["Compound"]) for s in store.get_stints(RACE_ID, "aaa")]
    assert aaa == [(1, 5, "MEDIUM"), (6, 12, "HARD")]
    stops = [
        (p["driver"], p["lap"], p["old_compound"], p["new_compound"])
        for p in store.get_pit_stops(RACE_ID)
    ]
    assert stops == [("AAA", 5, "MEDIUM", "HARD"), ("BBB", 8, "MEDIUM", "HARD")]


def test_good_pit_data_is_left_alone() -> None:
    laps = _laps()
    stints = _stints(laps)
    new_laps, new_stints = reconcile_stops(laps, stints)
    pd.testing.assert_frame_equal(new_laps, laps)
    pd.testing.assert_frame_equal(new_stints, stints, check_dtype=False)


def _one_car(out_laps: tuple[int, ...], stints: list[tuple[int, int, str]], missing: tuple = ()):
    numbers = [n for n in range(1, 21) if n not in missing]
    laps = pd.DataFrame(
        {
            "Driver": "AAA", "LapNumber": numbers, "Stint": 1, "Compound": "?", "TyreLife": 1.0,
            "LapTimeSeconds": 90.0, "IsPitIn": False, "IsPitOut": [n in out_laps for n in numbers],
        }
    )
    table = pd.DataFrame(
        [
            {"Driver": "AAA", "Stint": i, "Compound": c, "StartLap": a, "EndLap": b,
             "LapCount": b - a + 1, "StartTyreLife": 1.0}
            for i, (a, b, c) in enumerate(stints, 1)
        ]
    )
    _, fixed = reconcile_stops(laps, table)
    return list(zip(fixed["StartLap"], fixed["EndLap"], fixed["Compound"], strict=True))


@pytest.mark.parametrize(
    ("out_laps", "stints", "missing", "expected"),
    [
        # Abu Dhabi 2026, LAW: a change listed 21 laps before the car came in
        ((13,), [(1, 1, "SOFT"), (2, 20, "MEDIUM")], (), [(1, 12, "SOFT"), (13, 20, "MEDIUM")]),
        # Belgium 2025: a tyre change that never happened
        (
            (13,), [(1, 1, "INTER"), (2, 12, "MEDIUM"), (13, 20, "MEDIUM")], (),
            [(1, 12, "INTER"), (13, 20, "MEDIUM")],
        ),
        # Monaco 2025, RUS: a drive-through penalty is not a tyre change
        ((6, 10), [(1, 5, "HARD"), (6, 20, "SOFT")], (), [(1, 5, "HARD"), (6, 20, "SOFT")]),
        # Miami 2025: the stop happened on laps the feed has lost
        (
            (15,), [(1, 7, "MEDIUM"), (8, 14, "HARD"), (15, 20, "SOFT")], (7, 8, 9),
            [(1, 7, "MEDIUM"), (8, 14, "HARD"), (15, 20, "SOFT")],
        ),
        # A tyre change after the car's last lap
        ((13,), [(1, 12, "SOFT"), (13, 20, "HARD"), (21, 21, "SOFT")], (),
         [(1, 12, "SOFT"), (13, 20, "HARD")]),
    ],
)
def test_stints_follow_the_pit_exits(out_laps, stints, missing, expected) -> None:
    assert _one_car(out_laps, stints, missing) == expected


def test_pit_loss_compares_with_cars_on_the_same_laps(tmp_path: Path) -> None:
    laps = _laps()
    store = _save(tmp_path, laps, _stints(laps))
    losses = {p["driver"]: p["pit_loss_sec"] for p in store.get_pit_stops(RACE_ID)}
    # Both stops cost 20 s; the virtual safety car laps are not part of the loss
    assert losses["AAA"] == pytest.approx(20.0, abs=0.3)
    assert losses["BBB"] == pytest.approx(20.0, abs=0.3)


def test_retired_and_lapped_cars_are_told_apart(tmp_path: Path) -> None:
    laps = _laps()
    store = _save(tmp_path, laps, _stints(laps))
    status = {d["driver"]: d["status"] for d in store.get_drivers(RACE_ID)}
    assert status == {
        "AAA": "Finished", "BBB": "Finished", "CCC": "Finished", "DDD": "Finished",
        "EEE": "Finished", "FFF": "+1 Lap", "GGG": "Retired",
    }
    official = _drivers().assign(status=["Finished"] * 6 + ["Power Unit"])
    assert fill_statuses(official, laps, _race_control(laps)) is official


def test_story_endpoint(tmp_path: Path) -> None:
    laps = _laps()
    _save(tmp_path, laps, _stints(laps))
    client = TestClient(create_app(data_dir=tmp_path))
    response = client.get(f"/api/v1/races/{RACE_ID}/story")
    assert response.status_code == 200
    story = response.json()
    json.dumps(story, allow_nan=False)
    assert story["total_laps"] == LAPS
    assert [row["lap"] for row in story["laps"]] == list(range(1, LAPS + 1))
    drivers = {d["driver"]: d for d in story["drivers"]}
    assert (drivers["GGG"]["laps_completed"], drivers["GGG"]["retired"]) == (4, True)
    assert (drivers["FFF"]["laps_completed"], drivers["FFF"]["retired"]) == (11, False)

    for row in story["laps"]:
        assert [c["position"] for c in row["cars"]] == list(range(1, len(row["cars"]) + 1))
    first = story["laps"][0]["cars"]
    assert first[0]["gap_to_leader_sec"] == 0.0 and first[0]["interval_sec"] is None
    assert first[1]["interval_sec"] == pytest.approx(1.1)
    assert story["laps"][4]["track_status"] == "vsc"
    last = story["laps"][-1]["cars"][-1]
    assert (last["driver"], last["laps_down"], last["gap_to_leader_sec"]) == ("FFF", 1, None)

    stop = story["stops"][0]
    assert (stop["driver"], stop["lap"], stop["from_compound"], stop["to_compound"]) == (
        "AAA", 5, "MEDIUM", "HARD"
    )
    assert (stop["track_status"], stop["position_before"], stop["position_after"]) == ("vsc", 1, 4)
    assert stop["rejoin_behind"] == "DDD"
    assert stop["rejoin_gap_sec"] == pytest.approx(0.5)
    assert "pit_loss_sec" not in stop

    kinds = [e["kind"] for e in story["events"]]
    assert kinds[0] == "start" and kinds[-1] == "finish"
    assert kinds.count("penalty") == 1 and kinds.count("vsc") == 1 and kinds.count("stop") == 2
    retired = next(e for e in story["events"] if e["kind"] == "retirement")
    assert (retired["driver"], retired["lap"]) == ("GGG", 5)
    # AAA's best laps are all 1:30.000, which race control deleted
    fastest = next(e for e in story["events"] if e["kind"] == "fastest_lap")
    assert (fastest["driver"], fastest["detail"]) == ("BBB", "1:31.000")
    assert client.get("/api/v1/races/nope/story").status_code == 404


def test_story_with_lost_laps_has_no_invented_gaps(tmp_path: Path) -> None:
    laps = _laps()
    laps = laps[~laps["LapNumber"].isin([6, 7]) & ~((laps["Driver"] == "AAA") & (laps["LapNumber"] == 9))]
    store = _save(tmp_path, laps, _stints(laps))
    story = store.get_story(RACE_ID)
    json.dumps(story, allow_nan=False)
    assert story["laps"][5]["cars"] == []
    ninth = story["laps"][8]["cars"]
    assert "AAA" not in [c["driver"] for c in ninth]
    assert all(c["gap_to_leader_sec"] is None for c in ninth)


def test_positions_are_the_order_at_the_line_despite_jitter(tmp_path: Path) -> None:
    good = _laps()
    laps = good.copy()
    # A lap start stamped 0.6 s late must not cost CCC places
    late = (laps["Driver"] == "CCC") & (laps["LapNumber"] == 7)
    laps.loc[late, "LapStartSeconds"] += 0.6
    laps.loc[laps["LapNumber"] == LAPS, "Position"] = 1.0  # one position for everybody
    store = _save(tmp_path, laps, _stints(laps))
    assert store.load_laps_df(RACE_ID)["Position"].tolist() == good["Position"].tolist()
    listed = {(r["Driver"], r["LapNumber"]): r["Position"] for r in store.get_laps(RACE_ID)}
    for row in store.get_story(RACE_ID)["laps"]:
        for car in row["cars"]:
            if (car["driver"], row["lap"]) in listed:
                assert car["position"] == listed[car["driver"], row["lap"]]


def test_every_change_of_leader_is_told(tmp_path: Path) -> None:
    laps = _laps()
    story = _save(tmp_path, laps, _stints(laps)).get_story(RACE_ID)
    told = [(e["lap"], e["driver"], e["other_driver"]) for e in story["events"] if e["kind"] == "lead_change"]
    leaders = [row["cars"][0]["driver"] for row in story["laps"]]
    expected = [
        (lap, new, old)
        for lap, (old, new) in enumerate(zip(leaders, leaders[1:], strict=False), 2)
        if old != new
    ]
    assert told == expected
    assert len(told) == 2  # AAA pits on lap 5 and leads again after BBB's stop
