"""FastAPI REST & SSE gateway for Formula Strategy Sim (multi-season catalog, OpenF1 live, sim & AI)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from f1_ai_engineer import (
    AIProviderConfig,
    ChatRequest,
    ChatResponse,
    OllamaClient,
    OllamaHealth,
    OllamaSettings,
    RaceEngineerOrchestrator,
    SuggestionsRequest,
    SuggestionsResponse,
    build_unsloth_jsonl,
    load_ai_config,
    save_ai_config,
)
from f1_api.live_stream import OpenF1LiveService
from f1_data_pipeline import (
    ICONIC_PRESETS,
    SUPPORTED_SEASONS,
    DestructorsLedgerStore,
    GitHubDatasetStore,
    IngestProgress,
    OpenF1Client,
    OpenF1RestrictedError,
    PipelineSettings,
    RaceCalibration,
    RaceStore,
    SessionDataMissingError,
    SessionMeta,
    calibrate_as_of,
    get_race_weather_radar,
    ingest_openf1_session,
    prior_from_history,
)
from f1_data_pipeline.config import make_race_id
from f1_sim_engine import (
    BacktestReport,
    ContinuationRequest,
    ContinuationResponse,
    CounterfactualRaceSimulator,
    RetiredDriverError,
    SimulationRequest,
    SimulationResponse,
    StrategyCandidateResult,
    WetRaceError,
    build_race_baseline,
    optimize_driver_strategy,
    run_historical_backtest,
    simulate_race_continuation,
)
from f1_sim_engine.continuation import first_lap_with_data

OPENF1_CALENDAR_WAIT_SEC = 5.0


class IngestOpenF1Request(BaseModel):
    session_key: int
    telemetry_window_minutes: int = 8


class ChampionshipSimRequest(BaseModel):
    remaining_races: int = Field(default=5, ge=0)
    runs: int = 2000
    random_seed: int = Field(default=42, ge=0)


class DestructorsPart(BaseModel, extra="allow"):
    key: str


class DestructorsIncident(BaseModel, extra="allow"):
    parts: dict[str, Any] | None = None


class DestructorsUpdate(BaseModel):
    budget_cap_usd: float | None = None
    parts: list[DestructorsPart] | None = None
    incidents: list[DestructorsIncident] | None = None


def _openf1_error_code(exc: BaseException) -> str:
    """What went wrong with OpenF1; the web app has a sentence for each code."""
    if isinstance(exc, OpenF1RestrictedError):
        return "openf1_restricted"
    if isinstance(exc, SessionDataMissingError):
        return "openf1_no_data"
    if isinstance(exc, (httpx.HTTPError, TimeoutError)):
        return "openf1_unavailable"
    return "internal"


def _openf1_http_error(exc: Exception) -> HTTPException:
    code = _openf1_error_code(exc)
    return HTTPException(
        status_code=503 if code == "openf1_restricted" else 502,
        detail={"code": code, "message": str(exc)},
    )


def _parse_race_day(race_date: str) -> date | None:
    try:
        return datetime.strptime(race_date, "%d/%m/%Y").date()
    except ValueError:
        return None


def _match_by_day(day: date | None, by_date: dict[date, Any]) -> Any | None:
    """Look up a local race day; UTC start times can fall on the neighbouring day."""
    if day is not None:
        for offset in (0, 1, -1):
            match = by_date.get(day + timedelta(days=offset))
            if match is not None:
                return match
    return None


def _match_openf1_session(
    race_date: str,
    country: str,
    by_date: dict[date, int],
    by_country: dict[str, set[int]],
) -> int | None:
    """Find a calendar race's OpenF1 session.

    The date decides, because a country can host several races a year.
    The country is only used when it has a single session.
    """
    key = _match_by_day(_parse_race_day(race_date), by_date)
    if key is not None:
        return key
    keys = by_country.get(country, set())
    return next(iter(keys)) if len(keys) == 1 else None


def create_app(
    data_dir: Path | str | None = None,
    catalog_dir: Path | str | None = None,
    ollama_settings: OllamaSettings | None = None,
    openf1_client: OpenF1Client | None = None,
) -> FastAPI:
    """Create and configure the Formula Strategy Sim FastAPI application."""
    pipeline_cfg = PipelineSettings()
    resolved_data_dir = Path(data_dir) if data_dir is not None else pipeline_cfg.data_dir
    resolved_catalog_dir = Path(catalog_dir) if catalog_dir is not None else Path("data/catalog")
    store = RaceStore(resolved_data_dir)
    catalog = GitHubDatasetStore(resolved_catalog_dir)
    destructors = DestructorsLedgerStore(
        catalog_dir=resolved_catalog_dir,
        destructors_dir=resolved_data_dir.parent / "destructors",
    )
    of1_client = openf1_client or OpenF1Client(min_interval_sec=0.45)
    live_service = OpenF1LiveService(client=of1_client)
    ollama = OllamaClient(ollama_settings)
    ai_settings_path = resolved_data_dir.parent / "ai_settings.json"
    if ollama_settings is None:
        persisted = load_ai_config(ai_settings_path)
        if persisted is not None:
            ollama.reconfigure(persisted)
    orchestrator = RaceEngineerOrchestrator(
        store=store,
        ollama=ollama,
        catalog_dir=resolved_catalog_dir,
        destructors_dir=resolved_data_dir.parent / "destructors",
    )
    backtest_cache: dict[str, tuple[tuple[int, ...], BacktestReport]] = {}
    ingest_jobs: dict[str, dict[str, Any]] = {}
    # OpenF1 only enriches the calendar, so a slow or offline API must not block it.
    of1_calendar_tasks: dict[int, asyncio.Task[list[dict[str, Any]]]] = {}
    of1_calendar_failed: dict[int, tuple[float, BaseException]] = {}  # retry time, reason

    async def _openf1_race_sessions(year: int) -> list[dict[str, Any]]:
        retry_at, reason = of1_calendar_failed.get(year, (0.0, None))
        if reason is not None and time.monotonic() < retry_at:
            raise reason
        task = of1_calendar_tasks.get(year)
        if task is None:
            task = asyncio.create_task(of1_client.get_sessions(year=year, session_type="Race"))
            of1_calendar_tasks[year] = task

            def _done(finished: asyncio.Task[list[dict[str, Any]]]) -> None:
                of1_calendar_tasks.pop(year, None)
                reason = None if finished.cancelled() else finished.exception()
                if reason is not None:
                    of1_calendar_failed[year] = (time.monotonic() + 60.0, reason)

            task.add_done_callback(_done)
        # shield: on timeout the request keeps running and fills the client cache for next time.
        return await asyncio.wait_for(asyncio.shield(task), timeout=OPENF1_CALENDAR_WAIT_SEC)

    app = FastAPI(
        title="Formula Strategy Sim API",
        version="0.3.0",
        description=(
            "Multi-season Formula 1 telemetry, OpenF1 live SSE timing tower, Battle Mode, "
            "counterfactual strategy simulation, ML backtesting, and local Ollama AI Race Engineer."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _raise_404(exc: FileNotFoundError) -> None:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    def _raise_simulation_error(exc: ValueError) -> None:
        if isinstance(exc, WetRaceError):
            raise HTTPException(status_code=422, detail={"code": "wet_race"}) from exc
        if isinstance(exc, RetiredDriverError):
            raise HTTPException(status_code=422, detail={"code": "retired_driver"}) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _calibration_as_of(race_id: str, lap: int) -> tuple[RaceCalibration, int, bool]:
        """What could be known at the end of `lap`, the number of earlier races it rests on, and
        whether this weekend's qualifying was available."""
        finished = store.get_calibration(race_id)
        meta = store.get_meta(race_id)
        date = meta.race_date or f"{meta.year}-07-01"
        history = [s for s in store.load_history() if s.date and s.date < date]
        teams: dict[str, str] = {}
        qualifying: dict[str, float] = {}
        by_number = catalog.get_qualifying_pace(meta.year, meta.race_date, meta.gp)
        for d in store.get_drivers(race_id):
            driver, number = str(d["driver"]).upper(), str(d.get("driver_number") or "")
            teams[driver] = str(d.get("team") or "")
            if number.isdigit() and int(number) in by_number:
                qualifying[driver] = by_number[int(number)]
        prior = prior_from_history(
            history, date, meta.circuit_name, finished.base_lap_time_sec, teams, qualifying
        )
        calibration = calibrate_as_of(store.load_laps_df(race_id), lap, finished, prior)
        return calibration, len(history), bool(qualifying)

    def _load_baseline(race_id: str, calibration: RaceCalibration | None = None) -> Any:
        cal = calibration or store.get_calibration(race_id)
        laps_df = store.load_laps_df(race_id)
        stints_df = store.load_stints_df(race_id)
        drivers_df = store.load_drivers_df(race_id)
        return build_race_baseline(
            calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "formula-strategy-sim-api", "version": "0.3.0"}

    # --- Multi-Season GitHub Catalog (toUpperCase78/formula1-datasets) ---
    @app.get("/api/v1/catalog/seasons")
    def get_catalog_seasons() -> dict[str, Any]:
        return {
            "source": "toUpperCase78/formula1-datasets",
            "supported_seasons": sorted(SUPPORTED_SEASONS, reverse=True),
            "synced_seasons": catalog.list_available_seasons(),
        }

    @app.get("/api/v1/catalog/{year}/calendar")
    async def get_catalog_calendar(year: int) -> dict[str, Any]:
        try:
            items = catalog.get_calendar(year)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

        local_races = {r["race_id"]: r for r in store.list_races()}
        local_by_date: dict[date, str] = {
            date.fromisoformat(r["race_date"]): rid
            for rid, r in local_races.items()
            if r.get("race_date") and r["session_type"] == "R" and not rid.endswith("_sprint_R")
        }
        races_per_country = Counter(item["country"].strip().lower() for item in items)
        # Match OpenF1 session keys opportunistically if year >= 2023
        openf1_by_country: dict[str, set[int]] = {}
        openf1_by_date: dict[date, int] = {}
        openf1_error: str | None = None
        if year >= 2023:
            try:
                of1_rows = await _openf1_race_sessions(year)
                for row in of1_rows:
                    cn = str(row.get("country_name") or "").strip().lower()
                    if not row.get("session_key"):
                        continue
                    key = int(row["session_key"])
                    if cn:
                        openf1_by_country.setdefault(cn, set()).add(key)
                    # Sprints are also "Race" sessions, a day or more before the Grand Prix.
                    if row.get("date_start") and row.get("session_name", "Race") == "Race":
                        day = datetime.fromisoformat(str(row["date_start"])).date()
                        openf1_by_date[day] = key
            except Exception as exc:
                openf1_error = _openf1_error_code(exc)

        for item in items:
            cty_l = item["country"].strip().lower()
            # The date finds downloaded races whatever their id is; names differ between sources.
            rid = _match_by_day(_parse_race_day(str(item.get("race_date") or "")), local_by_date)
            if rid is None:
                several = races_per_country[cty_l] > 1
                rid = make_race_id(year, f"{cty_l} {item['city']}" if several else cty_l, "R")
            item["race_id"] = rid
            item["ingested"] = rid in local_races
            item["openf1_session_key"] = _match_openf1_session(
                str(item.get("race_date") or ""), cty_l, openf1_by_date, openf1_by_country
            )

        return {
            "year": year,
            "source": "toUpperCase78/formula1-datasets",
            "races": items,
            "openf1_error": openf1_error,
        }

    @app.get("/api/v1/catalog/{year}/standings")
    def get_catalog_standings(year: int) -> dict[str, Any]:
        try:
            return catalog.get_standings(year)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/catalog/{year}/results")
    def get_catalog_results(
        year: int, track: str | None = Query(default=None)
    ) -> dict[str, Any]:
        try:
            return {"year": year, "track": track, "results": catalog.get_race_results(year, track)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/catalog/{year}/qualifying")
    def get_catalog_qualifying(
        year: int, track: str | None = Query(default=None)
    ) -> dict[str, Any]:
        try:
            return catalog.get_qualifying(year, track=track)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/catalog/{year}/analytics")
    def get_catalog_analytics(year: int) -> dict[str, Any]:
        try:
            return catalog.get_season_analytics(year)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.post("/api/v1/catalog/{year}/championship-sim")
    async def simulate_catalog_championship(
        year: int, req: ChampionshipSimRequest
    ) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
                catalog.simulate_championship,
                year,
                req.remaining_races,
                req.runs,
                req.random_seed,
            )
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    # --- World Destructors' Championship (Damage & Cost Excel Ledger) ---
    @app.get("/api/v1/destructors/{year}")
    def get_destructors_ledger(year: int) -> dict[str, Any]:
        return destructors.get_ledger(year)

    @app.put("/api/v1/destructors/{year}")
    def save_destructors_ledger(year: int, payload: DestructorsUpdate) -> dict[str, Any]:
        return destructors.save_ledger(year, payload.model_dump())

    @app.post("/api/v1/destructors/{year}/reset")
    def reset_destructors_ledger(year: int) -> dict[str, Any]:
        return destructors.reset_ledger(year)

    @app.get("/api/v1/destructors/{year}/export")
    def export_destructors_ledger(
        year: int,
        format: str = Query(default="xlsx", pattern="^(xlsx|csv)$"),
        lang: str = Query(default="tr", pattern="^(tr|en)$"),
    ) -> Response:
        if format == "csv":
            data = destructors.export_csv_bytes(year, lang)
            return Response(
                content=data,
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="formula_strategy_sim_destructors_{year}.csv"'
                },
            )
        data = destructors.export_excel_bytes(year, lang)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="formula_strategy_sim_destructors_{year}.xlsx"'
            },
        )

    @app.get("/api/v1/ai/export-unsloth-dataset")
    async def export_unsloth_dataset(
        lang: str = Query(default="tr", pattern="^(tr|en)$"),
    ) -> Response:
        jsonl_text, count = await asyncio.to_thread(
            build_unsloth_jsonl, store, resolved_catalog_dir, destructors, lang
        )
        return Response(
            content=jsonl_text.encode("utf-8"),
            media_type="application/jsonl; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="formula_strategy_sim_unsloth_train.jsonl"',
                "X-Record-Count": str(count),
            },
        )

    # --- OpenF1 Live Stream & Sessions ---
    @app.get("/api/v1/live/sessions")
    async def list_live_sessions(
        year: int | None = Query(default=None),
        session_type: str | None = Query(default="Race"),
    ) -> dict[str, Any]:
        try:
            rows = await of1_client.get_sessions(year=year, session_type=session_type)
            rows_sorted = sorted(
                rows, key=lambda r: str(r.get("date_start") or ""), reverse=True
            )
            return {"sessions": rows_sorted}
        except Exception as exc:
            raise _openf1_http_error(exc) from exc

    @app.get("/api/v1/live/snapshot")
    async def get_live_snapshot(
        session_key: str = Query(default="latest"),
    ) -> dict[str, Any]:
        try:
            parsed: int | str = int(session_key) if session_key.isdigit() else session_key
            return await live_service.get_snapshot(parsed)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except Exception as exc:
            raise _openf1_http_error(exc) from exc

    @app.get("/api/v1/live/stream")
    async def stream_live_timing(
        session_key: str = Query(default="latest"),
        interval: float = Query(default=8.0, ge=4.0, le=30.0),
    ) -> StreamingResponse:
        parsed: int | str = int(session_key) if session_key.isdigit() else session_key

        async def _event_gen():
            while True:
                try:
                    snap = await live_service.get_snapshot(parsed)
                    yield f"data: {json.dumps(snap)}\n\n"
                except Exception as exc:
                    err_payload = json.dumps({"code": _openf1_error_code(exc), "error": str(exc)})
                    yield f"event: stream_error\ndata: {err_payload}\n\n"
                await asyncio.sleep(interval)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/v1/live/driver-telemetry")
    async def get_live_driver_telemetry(
        session_key: int = Query(...),
        driver_number: int = Query(...),
    ) -> dict[str, Any]:
        try:
            return await live_service.get_driver_telemetry(session_key, driver_number)
        except Exception as exc:
            raise _openf1_http_error(exc) from exc

    # --- On-Demand OpenF1 Ingestion ---
    def _job_view(job: dict[str, Any]) -> dict[str, Any]:
        view = {k: v for k, v in job.items() if k != "started_at"}
        view["elapsed_sec"] = round(time.monotonic() - job["started_at"], 1)
        return view

    @app.post("/api/v1/races/ingest-openf1")
    async def start_openf1_ingest(req: IngestOpenF1Request) -> dict[str, Any]:
        # Asked again, for example after a page reload: follow the import already running
        for running in ingest_jobs.values():
            if running["status"] == "running" and running["session_key"] == req.session_key:
                return _job_view(running)

        job_id = str(uuid.uuid4())[:8]
        job: dict[str, Any] = {
            "job_id": job_id,
            "session_key": req.session_key,
            "status": "running",
            "race_id": None,
            "error": None,
            "error_code": None,
            "progress": None,
            "started_at": time.monotonic(),
        }
        ingest_jobs[job_id] = job

        def _on_progress(progress: IngestProgress) -> None:
            job["progress"] = asdict(progress)

        async def _bg_job() -> None:
            try:
                cfg = PipelineSettings(data_dir=resolved_data_dir)
                out_dir = await ingest_openf1_session(
                    session_key=req.session_key,
                    settings=cfg,
                    client=of1_client,
                    telemetry_window_minutes=req.telemetry_window_minutes,
                    on_progress=_on_progress,
                )
                job["race_id"] = out_dir.name
                job["status"] = "completed"
            except Exception as exc:
                job["error"] = str(exc)
                job["error_code"] = _openf1_error_code(exc)
                job["status"] = "failed"

        asyncio.create_task(_bg_job())
        return _job_view(job)

    @app.get("/api/v1/races/ingest-status/{job_id}")
    def get_openf1_ingest_status(job_id: str) -> dict[str, Any]:
        job = ingest_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return _job_view(job)

    # --- Processed Race Store Endpoints ---
    @app.get("/api/v1/presets")
    def list_presets() -> dict[str, Any]:
        return {"presets": list(ICONIC_PRESETS.values())}

    @app.get("/api/v1/races")
    def list_races() -> dict[str, Any]:
        return {"races": store.list_races()}

    @app.get("/api/v1/races/{race_id}/meta", response_model=SessionMeta)
    def get_race_meta(race_id: str) -> SessionMeta:
        try:
            return store.get_meta(race_id)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/replay-window")
    def get_replay_window(race_id: str) -> dict[str, Any]:
        try:
            return store.get_replay_window(race_id)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/drivers")
    def get_race_drivers(race_id: str) -> dict[str, Any]:
        try:
            return {"race_id": race_id, "drivers": store.get_drivers(race_id)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/track")
    def get_race_track(race_id: str) -> dict[str, Any]:
        try:
            return store.get_track(race_id)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/weather")
    def get_race_weather(race_id: str) -> dict[str, Any]:
        try:
            store.get_meta(race_id)
            return {"race_id": race_id, "samples": store.get_weather(race_id)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/weather-radar")
    async def get_race_weather_radar_endpoint(
        race_id: str,
        refresh: bool = Query(default=False),
    ) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
                get_race_weather_radar,
                store,
                race_id,
                resolved_catalog_dir,
                refresh,
            )
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/race-control")
    def get_race_control(race_id: str) -> dict[str, Any]:
        try:
            store.get_meta(race_id)
            return {"race_id": race_id, "events": store.get_race_control(race_id)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/calibration", response_model=RaceCalibration)
    def get_race_calibration(race_id: str) -> RaceCalibration:
        try:
            return store.get_calibration(race_id)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/laps")
    def get_race_laps(
        race_id: str,
        driver: str | None = Query(default=None, description="Optional 3-letter driver code."),
    ) -> dict[str, Any]:
        try:
            return {"race_id": race_id, "driver": driver, "laps": store.get_laps(race_id, driver)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/stints")
    def get_race_stints(
        race_id: str,
        driver: str | None = Query(default=None, description="Optional 3-letter driver code."),
    ) -> dict[str, Any]:
        try:
            return {
                "race_id": race_id,
                "driver": driver,
                "stints": store.get_stints(race_id, driver),
            }
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/pits")
    def get_race_pits(race_id: str) -> dict[str, Any]:
        try:
            store.get_meta(race_id)
            return {"race_id": race_id, "pits": store.get_pit_stops(race_id)}
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/story")
    def get_race_story(race_id: str) -> Response:
        try:
            # Already plain JSON values, so the slow generic encoder can be skipped
            return JSONResponse(store.get_story(race_id))
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/telemetry/frame")
    def get_telemetry_frame(
        race_id: str,
        t: float = Query(..., allow_inf_nan=False, description="Requested session time in seconds."),
    ) -> dict[str, Any]:
        try:
            return store.get_telemetry_frame(race_id, t_sec=t)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/telemetry/slice")
    def get_telemetry_slice(
        race_id: str,
        t_start: float = Query(..., allow_inf_nan=False, description="Start session time in seconds."),
        t_end: float = Query(..., allow_inf_nan=False, description="End session time in seconds."),
        driver: str | None = Query(default=None, description="Optional 3-letter driver code."),
    ) -> dict[str, Any]:
        if t_end < t_start:
            raise HTTPException(status_code=400, detail="t_end must be >= t_start.")
        try:
            rows = store.get_telemetry_slice(race_id, t_start=t_start, t_end=t_end, driver=driver)
            return {
                "race_id": race_id,
                "t_start": t_start,
                "t_end": t_end,
                "driver": driver,
                "count": len(rows),
                "samples": rows,
            }
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.get("/api/v1/races/{race_id}/battle")
    def get_battle_mode(
        race_id: str,
        driver_a: str = Query(..., description="Primary driver code (e.g. LEC)."),
        driver_b: str = Query(..., description="Comparison driver code (e.g. VER)."),
        lap_a: int | None = Query(default=None),
        lap_b: int | None = Query(default=None),
    ) -> dict[str, Any]:
        try:
            return store.get_battle_comparison(
                race_id=race_id,
                driver_a=driver_a,
                driver_b=driver_b,
                lap_a=lap_a,
                lap_b=lap_b,
            )
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/races/{race_id}/simulate", response_model=SimulationResponse)
    def simulate_race(race_id: str, req: SimulationRequest) -> SimulationResponse:
        try:
            baseline = _load_baseline(race_id)
            sim = CounterfactualRaceSimulator(baseline)
            return sim.run_request(req.model_copy(update={"race_id": race_id}))
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except ValueError as exc:
            _raise_simulation_error(exc)
            raise

    @app.post("/api/v1/races/{race_id}/continue-simulation", response_model=ContinuationResponse)
    async def continue_race_simulation(
        race_id: str, req: ContinuationRequest
    ) -> ContinuationResponse:
        def _run() -> ContinuationResponse:
            laps_df = store.load_laps_df(race_id)
            weather_df = store.load_weather_df(race_id)
            win = store.get_replay_window(race_id)
            radar_path = store.race_dir(race_id) / "weather_radar.json"
            radar_json = (
                json.loads(radar_path.read_text(encoding="utf-8"))
                if radar_path.is_file()
                else None
            )
            chosen_lap = req.from_lap if req.from_lap is not None else int(win["telemetry_covered_lap"])
            total_laps = store.get_calibration(race_id).total_laps
            chosen_lap = first_lap_with_data(laps_df, max(1, min(total_laps - 1, chosen_lap)))
            # The odds must not use laps that had not been run yet
            calibration, history_races, qualifying = _calibration_as_of(race_id, chosen_lap)
            baseline = _load_baseline(race_id, calibration)
            result = simulate_race_continuation(
                baseline=baseline,
                laps_df=laps_df,
                from_lap=chosen_lap,
                focus_driver=req.focus_driver,
                flag_mode=req.flag_mode,
                weather_mode=req.weather_mode,
                focus_stops=req.focus_stops,
                engineering=req.engineering,
                weather_df=weather_df,
                weather_radar=radar_json,
                telemetry_max_sec=float(win["telemetry_max_sec"]),
                monte_carlo_runs=req.monte_carlo_runs,
                random_seed=req.random_seed,
                game=req.game,
            )
            return result.model_copy(
                update={"history_races": history_races, "uses_qualifying": qualifying}
            )

        try:
            return await asyncio.to_thread(_run)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except ValueError as exc:
            _raise_simulation_error(exc)
            raise

    @app.post("/api/v1/races/{race_id}/optimize", response_model=list[StrategyCandidateResult])
    def optimize_race_strategy(
        race_id: str,
        driver: str = Query(..., description="Target 3-letter driver code."),
        runs: int = Query(default=400, ge=100, le=2000),
    ) -> list[StrategyCandidateResult]:
        try:
            baseline = _load_baseline(race_id)
            return optimize_driver_strategy(
                baseline=baseline,
                driver=driver,
                runs_per_candidate=runs,
                top_k=3,
            )
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except ValueError as exc:
            _raise_simulation_error(exc)
            raise

    @app.get("/api/v1/races/{race_id}/backtest", response_model=BacktestReport)
    def get_race_backtest(
        race_id: str,
        refresh: bool = Query(default=False),
    ) -> BacktestReport:
        stamp = store.file_stamp(
            race_id, "calibration.json", *(f"{n}.parquet" for n in ("laps", "stints", "drivers", "weather"))
        )
        cached = backtest_cache.get(race_id)
        if not refresh and cached is not None and cached[0] == stamp:
            return cached[1]
        try:
            cal = store.get_calibration(race_id)
            laps_df = store.load_laps_df(race_id)
            stints_df = store.load_stints_df(race_id)
            drivers_df = store.load_drivers_df(race_id)
            weather_df = store.load_weather_df(race_id)
            report = run_historical_backtest(
                calibration=cal,
                laps_df=laps_df,
                stints_df=stints_df,
                drivers_df=drivers_df,
                weather_df=weather_df,
            )
            backtest_cache[race_id] = (stamp, report)
            return report
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise
        except ValueError as exc:
            _raise_simulation_error(exc)
            raise

    @app.get("/api/v1/ai/status", response_model=OllamaHealth)
    async def get_ai_status() -> OllamaHealth:
        return await ollama.health()

    @app.get("/api/v1/settings/ai")
    async def get_ai_settings() -> dict[str, Any]:
        cfg = ollama.current_config()
        health = await ollama.health()
        return {
            "provider": cfg.provider,
            "base_url": cfg.base_url,
            "model": cfg.model,
            "has_api_key": bool(cfg.api_key),
            "health": health.model_dump(),
        }

    @app.put("/api/v1/settings/ai")
    async def update_ai_settings(cfg: AIProviderConfig) -> dict[str, Any]:
        ollama.reconfigure(cfg)
        save_ai_config(ai_settings_path, ollama.current_config())
        health = await ollama.health()
        return {
            "provider": cfg.provider,
            "base_url": cfg.base_url,
            "model": cfg.model,
            "has_api_key": bool(ollama.api_key),
            "health": health.model_dump(),
        }

    @app.post("/api/v1/settings/ai/test", response_model=OllamaHealth)
    async def test_ai_settings(cfg: AIProviderConfig) -> OllamaHealth:
        return await ollama.probe(cfg)

    @app.post("/api/v1/ai/chat", response_model=ChatResponse)
    async def chat_with_engineer(req: ChatRequest) -> ChatResponse:
        try:
            store.get_calibration(req.race_id)
            return await orchestrator.chat(req)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    @app.post("/api/v1/ai/suggestions", response_model=SuggestionsResponse)
    async def suggest_engineer_prompts(req: SuggestionsRequest) -> SuggestionsResponse:
        try:
            store.get_calibration(req.race_id)
            return await orchestrator.suggest_prompts(req)
        except FileNotFoundError as exc:
            _raise_404(exc)
            raise

    return app


app = create_app()
