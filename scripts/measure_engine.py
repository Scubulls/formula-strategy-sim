"""Blind test of the race continuation engine (Devam Sim).

At several points of each finished race the engine sees only what was known at that moment: the
laps so far, this weekend's qualifying and earlier races. Its forecast is then compared with the
real result, and with the simplest guess: "everyone holds position".

    python scripts/measure_engine.py download --year 2027
    python scripts/measure_engine.py measure --years 2027 --save data/measure/2027.csv
    python scripts/measure_engine.py measure --years 2027 --against data/measure/2027.csv

`download` fetches races without telemetry from OpenF1 and skips those already on disk. Run
`f1-pipeline sync-github` as well, for the season's qualifying times. `--against` compares with an
earlier `--save`, for instance from before a change; use the same --at, --seeds and --runs.

Do not tune the engine on the races it is measured on. 2023-2024 were used for tuning, and
2025-2026 have been looked at twice.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from f1_data_pipeline import (
    GitHubDatasetStore,
    RaceStore,
    calibrate_as_of,
    prior_from_history,
)
from f1_data_pipeline.config import PipelineSettings
from f1_data_pipeline.openf1_client import OpenF1Client
from f1_data_pipeline.openf1_ingester import ingest_openf1_session
from f1_sim_engine import build_race_baseline
from f1_sim_engine.continuation import simulate_race_continuation

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FOLDER = ROOT / "data" / "measure" / "processed"
# Predicted chance -> the finishing position it stands for
CHANCES = {"win": 1, "podium": 3, "points": 10}


async def _download(year: int, folder: Path) -> int:
    settings = PipelineSettings().model_copy(update={"data_dir": folder})
    client = OpenF1Client(min_interval_sec=0.5)
    have = {race.get("race_date") for race in RaceStore(folder).list_races()}
    failed = 0
    for session in await client.get_sessions(year=year, session_type="Race"):
        day = str(session.get("date_start") or "")[:10]
        ended = session.get("date_end")
        over = bool(ended) and datetime.fromisoformat(ended) < datetime.now(UTC)
        # A sprint is listed as a race too, under its own name
        if session.get("session_name") != "Race" or not over or day in have:
            continue
        name = f"{day} {session.get('circuit_short_name')}"
        try:
            await ingest_openf1_session(
                session_key=session["session_key"],
                settings=settings,
                client=client,
                telemetry_window_minutes=0,
            )
            print("ok    ", name, flush=True)
        except Exception as exc:  # one bad race must not stop the rest
            failed += 1
            print("FAILED", name, repr(exc)[:200], flush=True)
    return failed


def _forecast_race(job: tuple[str, str, tuple[float, ...], int, int]) -> list[dict]:
    """One row per driver and moment: the forecast next to what really happened."""
    race_id, folder, moments, seeds, runs = job
    store = RaceStore(folder)
    meta, finished = store.get_meta(race_id), store.get_calibration(race_id)
    laps, drivers = store.load_laps_df(race_id), store.load_drivers_df(race_id)
    total_laps = int(laps["LapNumber"].max())
    real = build_race_baseline(
        calibration=finished,
        laps_df=laps,
        stints_df=store.load_stints_df(race_id),
        drivers_df=drivers,
    )
    wet_share = laps.groupby("LapNumber")["Compound"].apply(
        lambda c: c.isin(["INTERMEDIATE", "WET"]).mean()
    )

    # The app's own history covers races that are not in this folder
    known = {s.race_id: s for s in RaceStore(ROOT / "data" / "processed").load_history()}
    known |= {s.race_id: s for s in store.load_history()}
    by_number = GitHubDatasetStore(ROOT / "data" / "catalog").get_qualifying_pace(
        meta.year, meta.race_date, meta.gp
    )
    teams = {str(d.driver).upper(): str(d.team) for d in drivers.itertuples()}
    qualifying = {
        str(d.driver).upper(): by_number[int(d.driver_number)]
        for d in drivers.itertuples()
        if int(d.driver_number) in by_number
    }
    prior = prior_from_history(
        known.values(),
        meta.race_date,
        meta.circuit_name,
        finished.base_lap_time_sec,
        teams,
        qualifying,
    )

    rows: list[dict] = []
    for moment in moments:
        lap = max(1, int(total_laps * moment))
        so_far = laps[laps["LapNumber"] <= lap]
        try:
            baseline = build_race_baseline(
                calibration=calibrate_as_of(so_far, lap, finished, prior),
                laps_df=so_far,
                stints_df=None,
                drivers_df=drivers.assign(finish_position=np.nan),
            )
            results = [
                simulate_race_continuation(
                    baseline=baseline,
                    laps_df=so_far,
                    from_lap=lap,
                    random_seed=seed,
                    # The chances come from the first run only
                    monte_carlo_runs=runs if seed == 0 else 1,
                    weather_mode="wet" if wet_share.get(lap, 0) >= 0.5 else "dry",
                    weather_df=None,
                ).standings
                for seed in range(seeds)
            ]
        except (ValueError, IndexError) as exc:
            print(f"skipped {race_id} at {moment:.0%}: {exc}", file=sys.stderr, flush=True)
            continue
        for row in results[0]:
            drv = row.driver
            if real.actual_laps_completed.get(drv, 0) < lap - 1:
                continue  # already out of the race
            same = [r for standings in results for r in standings if r.driver == drv]
            rows.append(
                {
                    "race": race_id,
                    "moment": moment,
                    "driver": drv,
                    "forecast": float(np.mean([r.simulated_finish_pos for r in same])),
                    "stops": float(np.mean([len(r.pit_stops) for r in same])),
                    "win": row.win_prob,
                    "podium": row.podium_prob,
                    "points": row.points_prob,
                    "position": real.actual_pos_by_lap[drv].get(lap, np.nan),
                    "finish": real.actual_finish_pos.get(drv, np.nan),
                    "real_stops": sum(stop > lap for stop in real.pit_schedules[drv]),
                    "finished": real.actual_laps_completed[drv] >= total_laps - 3,
                }
            )
    return rows


def score(rows: pd.DataFrame) -> pd.DataFrame:
    """Per race and moment: mean position error of the engine and of holding position, whether the
    favourite and the leader won, the squared error of the chances, and the pit stops.

    Positions are ranked among the drivers who finished, because nobody can foresee a retirement.
    """
    key = ["race", "moment"]
    rows = rows[rows["finish"].notna() & rows["position"].notna()].reset_index(drop=True)
    done = rows[rows["finished"]].copy()
    ranks = done.groupby(key)[["forecast", "position", "finish"]].rank()
    done["engine"] = (ranks["forecast"] - ranks["finish"]).abs()
    done["hold"] = (ranks["position"] - ranks["finish"]).abs()
    out = done.groupby(key)[["engine", "hold", "stops", "real_stops"]].mean()

    for chance, last in CHANCES.items():
        rows[f"{chance}_error"] = (rows[chance] - (rows["finish"] <= last)) ** 2
    out = out.join(rows.groupby(key)[[f"{c}_error" for c in CHANCES]].mean())
    favourite = rows.loc[rows.groupby(key)["win"].idxmax()].set_index(key)
    leader = rows[rows["position"] == 1].set_index(key)
    out["favourite_won"] = (favourite["finish"] == 1).astype(float)
    out["leader_won"] = (leader["finish"] == 1).astype(float)
    return out


def _difference(values: pd.Series, digits: int = 2) -> str:
    """Mean difference with its 95% range, from redrawing whole races."""
    v = values.dropna().to_numpy(float)
    if len(v) < 2:
        return "too few races"
    rng = np.random.default_rng(0)
    low, high = np.percentile(rng.choice(v, (4000, len(v))).mean(axis=1), [2.5, 97.5])
    verdict = "better" if high < 0 else "worse" if low > 0 else "within chance"
    return f"{v.mean():+.{digits}f} [{low:+.{digits}f}, {high:+.{digits}f}] {verdict}"


def _report(scores: pd.DataFrame, before: pd.DataFrame | None) -> None:
    print("\nPosition error (lower is better); ranges cover 95%")
    for moment, s in scores.groupby("moment"):
        print(f"\n{moment:.0%} of the race, {len(s)} races")
        print(f"  engine {s.engine.mean():.2f} | everyone holds position {s.hold.mean():.2f}")
        print(f"  engine minus hold: {_difference(s.engine - s.hold)}")
        print(f"  winner right: engine {s.favourite_won.mean():.0%}, leader {s.leader_won.mean():.0%}")
        print(f"  stops still to come: engine {s.stops.mean():.2f}, real {s.real_stops.mean():.2f}")
        errors = ", ".join(f"{c} {s[f'{c}_error'].mean():.4f}" for c in CHANCES)
        print(f"  squared error of the chances: {errors}")
        if before is not None:
            # Rows without a partner drop out, so only races in both files count
            change = s - before.reindex(s.index)
            print(f"  now minus before: {_difference(change.engine)}")
            for c in CHANCES:
                print(f"    {c} chance: {_difference(change[f'{c}_error'], 4)}")


def _measure(args: argparse.Namespace) -> int:
    races = [
        race["race_id"]
        for race in RaceStore(args.folder).list_races()
        if race.get("race_date")
        and race.get("session_type") == "R"
        and (not args.years or race["year"] in args.years)
    ]
    if not races:
        print(f"No races for these years in {args.folder}. Run `download` first.")
        return 1
    # The engine is mostly small arrays: one thread per process is faster
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    jobs = [(r, str(args.folder), tuple(args.at), args.seeds, args.runs) for r in races]
    with Pool(args.workers) as pool:
        rows = [row for part in pool.imap_unordered(_forecast_race, jobs) for row in part]
    if not rows:
        print("The engine could not run on any of these races.")
        return 1
    scores = score(pd.DataFrame(rows))
    before = pd.read_csv(args.against, index_col=["race", "moment"]) if args.against else None
    _report(scores, before)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        scores.to_csv(args.save)
        print(f"\nSaved to {args.save}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    down = sub.add_parser("download", help="Fetch a season's finished races from OpenF1.")
    down.add_argument("--year", type=int, required=True)
    meas = sub.add_parser("measure", help="Forecast finished races and compare with the result.")
    meas.add_argument("--years", type=int, nargs="*", help="Default: every race in the folder.")
    meas.add_argument("--at", type=float, nargs="+", default=[0.01, 0.1, 0.25, 0.5, 0.75])
    meas.add_argument("--seeds", type=int, default=12, help="Races simulated per forecast.")
    meas.add_argument("--runs", type=int, default=1000, help="Monte Carlo runs for the chances.")
    meas.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    meas.add_argument("--save", type=Path, help="Write the score of every race to this CSV.")
    meas.add_argument("--against", type=Path, help="Compare with a CSV written by --save.")
    for command in (down, meas):
        command.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    args = parser.parse_args()
    if args.command == "download":
        return 1 if asyncio.run(_download(args.year, args.folder)) else 0
    return _measure(args)


if __name__ == "__main__":
    sys.exit(main())
