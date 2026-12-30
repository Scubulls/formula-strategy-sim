"""Command-line interface for Formula Strategy Sim data ingestion, GitHub catalog sync & calibration."""

from __future__ import annotations

import argparse
import asyncio
import sys

from f1_data_pipeline.calibration import calibrate_race
from f1_data_pipeline.config import ICONIC_PRESETS, PipelineSettings
from f1_data_pipeline.extractor import ingest_session
from f1_data_pipeline.github_datasets import SUPPORTED_SEASONS, GitHubDatasetStore
from f1_data_pipeline.openf1_client import OpenF1Client
from f1_data_pipeline.openf1_ingester import ingest_openf1_session
from f1_data_pipeline.storage import RaceStore


def _cmd_presets() -> int:
    print("Iconic Formula Strategy Sim Presets:")
    print("-" * 72)
    for preset in ICONIC_PRESETS.values():
        print(f"{preset['race_id']:<18} | {preset['title']} ({preset['circuit']})")
        print(f"  What-If: {preset['what_if_prompt']}")
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    settings = PipelineSettings()
    if args.hz is not None:
        settings = settings.model_copy(update={"telemetry_hz": args.hz})
    out_dir = ingest_session(
        year=args.year,
        gp=args.gp,
        session_type=args.session,
        settings=settings,
        include_telemetry=not args.no_telemetry,
    )
    print(f"Successfully ingested session to: {out_dir}")
    return 0


def _cmd_sync_github(args: argparse.Namespace) -> int:
    store = GitHubDatasetStore()
    years = args.years if args.years else SUPPORTED_SEASONS
    summary = store.sync_all(years=years, force=args.force)
    print("Synced toUpperCase78/formula1-datasets:")
    for y, counts in summary.items():
        print(f"  {y}: {counts}")
    return 0


def _cmd_openf1_sessions(args: argparse.Namespace) -> int:
    async def _run() -> None:
        client = OpenF1Client()
        rows = await client.get_sessions(year=args.year, session_type=args.session_type)
        for s in rows:
            print(
                f"{s.get('session_key'):<8} | {s.get('year')} | "
                f"{str(s.get('country_name')):<22} | {str(s.get('circuit_short_name')):<22} | "
                f"{s.get('session_name')}"
            )

    asyncio.run(_run())
    return 0


def _cmd_ingest_openf1(args: argparse.Namespace) -> int:
    settings = PipelineSettings()
    out_dir = asyncio.run(
        ingest_openf1_session(
            session_key=args.session_key,
            settings=settings,
            telemetry_window_minutes=args.window_min,
        )
    )
    print(f"Successfully ingested OpenF1 session {args.session_key} to: {out_dir}")
    return 0


def _cmd_learn_history(args: argparse.Namespace) -> int:
    store = RaceStore(PipelineSettings().data_dir)
    known = {s.race_id: s for s in store.load_history()}
    for folder in args.folders:
        known |= {s.race_id: s for s in RaceStore(folder).load_history()}
    path = store.save_history(sorted(known.values(), key=lambda s: s.date))
    print(f"{len(known)} races in {path}")
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    settings = PipelineSettings()
    store = RaceStore(settings.data_dir)
    meta = store.get_meta(args.race_id)
    laps_df = store.load_laps_df(args.race_id)
    cal = calibrate_race(
        laps_df=laps_df,
        race_id=meta.race_id,
        year=meta.year,
        gp=meta.gp,
        session_type=meta.session_type,
        fuel_effect_sec_per_lap=settings.fuel_effect_sec_per_lap,
    )
    path = store.save_calibration(meta.race_id, cal)
    print(f"Saved calibration to: {path}")
    print(
        f"MAE={cal.fit_metrics.lap_time_mae_sec:.3f}s | "
        f"RMSE={cal.fit_metrics.lap_time_rmse_sec:.3f}s | "
        f"R2={cal.fit_metrics.r2_score:.3f}"
    )
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    settings = PipelineSettings()
    store = RaceStore(settings.data_dir)
    meta = store.get_meta(args.race_id)
    print(f"=== {meta.event_name} ({meta.race_id}) ===")
    print(
        f"Circuit: {meta.circuit_name} | Laps: {meta.total_laps} | "
        f"Drivers: {meta.driver_count} | Telemetry: {meta.has_telemetry} ({meta.telemetry_hz} Hz)"
    )
    print(f"Rotation: {meta.rotation_deg:.1f} deg | Duration: {meta.session_duration_sec:.1f} s")

    if meta.has_calibration:
        cal = store.get_calibration(args.race_id)
        fm = cal.fit_metrics
        pl = cal.pit_loss
        print("\n--- Calibration Fit ---")
        print(
            f"Base Lap: {cal.base_lap_time_sec:.3f}s (anchor={cal.anchor_compound}) | "
            f"Fuel: {cal.fuel_effect_sec_per_lap:.3f}s/lap | "
            f"Track Evo: {cal.track_evolution_sec_per_lap:+.4f}s/lap"
        )
        print(
            f"MAE: {fm.lap_time_mae_sec:.3f}s | RMSE: {fm.lap_time_rmse_sec:.3f}s | "
            f"R2: {fm.r2_score:.3f} | Clean laps: {fm.clean_lap_count}/{fm.total_lap_count}"
        )
        print(
            f"Pit Loss -> Green: {pl.green_flag_loss_sec:.2f}s (n={pl.observed_green_stops}) | "
            f"VSC: {pl.vsc_loss_sec:.2f}s (n={pl.observed_vsc_stops}) | "
            f"SC: {pl.sc_loss_sec:.2f}s (n={pl.observed_sc_stops})"
        )
        print("\n--- Compound Models ---")
        for c in cal.compounds:
            print(
                f"  {c.compound:<12} | offset={c.base_offset_sec:+.3f}s | "
                f"deg={c.linear_deg_sec_per_lap:.4f}s/lap | "
                f"cliff={c.quadratic_cliff_sec:.5f} (lap>={c.cliff_start_lap}) | "
                f"n={c.sample_count} | med_stint={c.median_stint_length:.1f}"
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="f1-pipeline", description="Formula Strategy Sim Data Pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("presets", help="List iconic What-If preset races.")

    p_ing = sub.add_parser("ingest", help="Download, normalize, and calibrate a FastF1 session.")
    p_ing.add_argument("--year", type=int, required=True)
    p_ing.add_argument("--gp", type=str, required=True)
    p_ing.add_argument("--session", type=str, default="R")
    p_ing.add_argument("--hz", type=float, default=None, help="Telemetry sampling rate (Hz).")
    p_ing.add_argument("--no-telemetry", action="store_true", help="Skip car/position telemetry.")

    p_gh = sub.add_parser("sync-github", help="Sync 2022–2026 seasons from formula1-datasets.")
    p_gh.add_argument("--years", type=int, nargs="*", default=None)
    p_gh.add_argument("--force", action="store_true")

    p_os = sub.add_parser("openf1-sessions", help="List OpenF1 sessions for a season.")
    p_os.add_argument("--year", type=int, default=2024)
    p_os.add_argument("--session-type", type=str, default="Race")

    p_oi = sub.add_parser("ingest-openf1", help="Ingest an OpenF1 race session into Parquet.")
    p_oi.add_argument("--session-key", type=int, required=True)
    p_oi.add_argument("--window-min", type=int, default=8)

    p_cal = sub.add_parser("calibrate", help="Re-run calibration on an ingested race.")
    p_cal.add_argument("--race-id", type=str, required=True)

    p_his = sub.add_parser(
        "learn-history", help="Keep summaries of downloaded races for the simulator to learn from."
    )
    p_his.add_argument("folders", nargs="*", help="Other folders with processed races.")

    p_ins = sub.add_parser("inspect", help="Display metadata and calibration summary.")
    p_ins.add_argument("--race-id", type=str, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "presets":
        return _cmd_presets()
    if args.command == "ingest":
        return _cmd_ingest(args)
    if args.command == "sync-github":
        return _cmd_sync_github(args)
    if args.command == "openf1-sessions":
        return _cmd_openf1_sessions(args)
    if args.command == "ingest-openf1":
        return _cmd_ingest_openf1(args)
    if args.command == "learn-history":
        return _cmd_learn_history(args)
    if args.command == "calibrate":
        return _cmd_calibrate(args)
    if args.command == "inspect":
        return _cmd_inspect(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
