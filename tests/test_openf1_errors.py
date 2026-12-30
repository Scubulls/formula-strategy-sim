"""What the API tells the web app about imports and about OpenF1 being closed or unreachable."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from f1_api.main import create_app
from f1_data_pipeline import OpenF1Client

Handler = Callable[[httpx.Request], httpx.Response]


def _client(tmp_path: Path, handler: Handler, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(
        "f1_api.main.GitHubDatasetStore.get_calendar",
        lambda self, year: [{"country": "Australia", "city": "Melbourne", "race_date": "08/03/2026"}],
    )
    openf1 = OpenF1Client(
        min_interval_sec=0.0, max_retries=1, transport=httpx.MockTransport(handler)
    )
    return TestClient(create_app(data_dir=tmp_path, catalog_dir=tmp_path, openf1_client=openf1))


def _closed(_: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={"detail": "Live F1 session in progress."})


def _offline(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("no network", request=request)


def _finished_job(client: TestClient, session_key: int = 1) -> dict[str, Any]:
    job = client.post("/api/v1/races/ingest-openf1", json={"session_key": session_key}).json()
    for _ in range(100):
        job = client.get(f"/api/v1/races/ingest-status/{job['job_id']}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the import never ended")


def test_closed_openf1_is_reported_and_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hits = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal hits
        hits += 1
        return _closed(request)

    with _client(tmp_path, handler, monkeypatch) as client:
        snapshot = client.get("/api/v1/live/snapshot")
        assert snapshot.status_code == 503
        assert snapshot.json()["detail"]["code"] == "openf1_restricted"
        assert hits == 1

        # The second answer comes from the stored failure, and must still say why
        for _ in range(2):
            calendar = client.get("/api/v1/catalog/2026/calendar").json()
            assert calendar["openf1_error"] == "openf1_restricted"
            assert calendar["races"][0]["openf1_session_key"] is None
        assert hits == 2

        assert _finished_job(client)["error_code"] == "openf1_restricted"


def test_unreachable_openf1_is_not_mistaken_for_a_closed_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("f1_data_pipeline.openf1_client.asyncio.sleep", _no_sleep)
    with _client(tmp_path, _offline, monkeypatch) as client:
        snapshot = client.get("/api/v1/live/snapshot")
        assert snapshot.status_code == 502
        assert snapshot.json()["detail"]["code"] == "openf1_unavailable"
        calendar = client.get("/api/v1/catalog/2026/calendar").json()
        assert calendar["openf1_error"] == "openf1_unavailable"


def test_unknown_session_and_free_seasons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _client(tmp_path, lambda _: httpx.Response(200, json=[]), monkeypatch) as client:
        assert _finished_job(client)["error_code"] == "openf1_no_data"
        # OpenF1 starts in 2023, so for 2022 it is not even asked
        for year in (2022, 2026):
            assert client.get(f"/api/v1/catalog/{year}/calendar").json()["openf1_error"] is None


def test_same_race_is_not_imported_twice_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.5)
        return httpx.Response(200, json=[])

    with _client(tmp_path, slow, monkeypatch) as client:  # type: ignore[arg-type]
        first, again, other = (
            client.post("/api/v1/races/ingest-openf1", json={"session_key": key}).json()
            for key in (1, 1, 2)
        )
        assert first["job_id"] == again["job_id"] != other["job_id"]
        progress = client.get(f"/api/v1/races/ingest-status/{first['job_id']}").json()["progress"]
        assert progress["stage"] == "tables" and progress["done"] == 0


async def _no_sleep(_: float) -> None:
    return None
