"""Tests for Destructors' Excel ledger, season analytics, qualifying, Battle DNA & Unsloth export."""

from __future__ import annotations

import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from f1_ai_engineer import build_unsloth_jsonl
from f1_api.main import create_app
from f1_data_pipeline import DestructorsLedgerStore, GitHubDatasetStore, RaceStore


def test_destructors_ledger_seed_edit_and_excel_export(tmp_path: Path) -> None:
    store = DestructorsLedgerStore(
        catalog_dir=Path("data/catalog"),
        destructors_dir=tmp_path / "destructors",
    )
    ledger = store.get_ledger(2024)
    assert ledger["year"] == 2024
    assert len(ledger["parts"]) == 11
    assert len(ledger["incidents"]) > 0
    assert ledger["season_totals"]["total_cost_usd"] > 0
    assert len(ledger["team_standings"]) > 0

    # Edit first incident + change unit cost, save, reload, then verify persistence
    orig_cost = ledger["season_totals"]["total_cost_usd"]
    edited_parts = [dict(p) for p in ledger["parts"]]
    edited_parts[0]["unit_cost_usd"] = 500_000  # hike front_wing price
    saved = store.save_ledger(
        2024,
        {
            "budget_cap_usd": 135_000_000,
            "parts": edited_parts,
            "incidents": ledger["incidents"],
        },
    )
    assert saved["is_custom_edited"] is True
    assert saved["season_totals"]["total_cost_usd"] > orig_cost

    # Styled Excel export must contain all 5 sheets
    xlsx_bytes = store.export_excel_bytes(2024)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert set(wb.sheetnames) == {
        "Takim_Ozeti",
        "Pilot_Siralamasi",
        "Yaris_Matrisi",
        "Kaza_ve_Parca_Detay",
        "Parca_Birim_Fiyatlari",
    }

    # CSV export uses UTF-8 BOM and has rows
    csv_bytes = store.export_csv_bytes(2024)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")
    assert len(csv_bytes.decode("utf-8-sig").splitlines()) > 5

    # Reset restores baseline
    reset = store.reset_ledger(2024)
    assert reset["is_custom_edited"] is False
    assert reset["season_totals"]["total_cost_usd"] == orig_cost


def test_qualifying_analytics_and_championship_sim() -> None:
    cat = GitHubDatasetStore(Path("data/catalog"))
    quali = cat.get_qualifying(2024)
    assert len(quali["tracks"]) > 10
    assert len(quali["results"]) >= 18

    analytics = cat.get_season_analytics(2024)
    assert len(analytics["teammate_h2h"]) >= 8
    assert len(analytics["start_masters"]) >= 10
    assert len(analytics["circuits_dna"]) >= 20

    champ = cat.simulate_championship(2024, remaining_races=5, runs=500, random_seed=42)
    assert sum(d["title_prob_pct"] for d in champ["wdc"]) > 95.0
    assert sum(t["title_prob_pct"] for t in champ["wcc"]) > 95.0


def test_battle_comparison_includes_corner_breakdown() -> None:
    store = RaceStore(Path("data/processed"))
    res = store.get_battle_comparison("2022_hungary_R", "VER", "LEC")
    assert "corner_breakdown" in res
    assert len(res["corner_breakdown"]) >= 5
    first = res["corner_breakdown"][0]
    assert first["winner"] in ("A", "B", "TIE")
    # The delta curve starts level and ends on the official lap time difference.
    lap_delta = res["driver_a"]["lap_time_sec"] - res["driver_b"]["lap_time_sec"]
    assert abs(res["samples"][0]["delta_t_sec"]) < 0.01
    assert abs(res["samples"][-1]["delta_t_sec"] - lap_delta) < 0.05


def test_unsloth_jsonl_dataset_export(tmp_path: Path) -> None:
    store = RaceStore(Path("data/processed"))
    dest = DestructorsLedgerStore(Path("data/catalog"), tmp_path / "dest")
    text, count = build_unsloth_jsonl(store, Path("data/catalog"), dest)
    assert count >= 5
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    assert len(lines) == count
    sample = json.loads(lines[0])
    assert [m["role"] for m in sample["messages"]] == ["system", "user", "assistant"]


def test_flagship_api_endpoints(tmp_path: Path) -> None:
    app = create_app(data_dir=Path("data/processed"), catalog_dir=Path("data/catalog"))
    client = TestClient(app)

    r_dest = client.get("/api/v1/destructors/2024")
    assert r_dest.status_code == 200
    assert len(r_dest.json()["team_standings"]) > 0

    r_xlsx = client.get("/api/v1/destructors/2024/export?format=xlsx")
    assert r_xlsx.status_code == 200
    assert "spreadsheetml" in r_xlsx.headers["content-type"]

    r_q = client.get("/api/v1/catalog/2024/qualifying")
    assert r_q.status_code == 200
    assert len(r_q.json()["results"]) >= 18

    r_an = client.get("/api/v1/catalog/2024/analytics")
    assert r_an.status_code == 200
    assert len(r_an.json()["teammate_h2h"]) >= 8

    r_ch = client.post("/api/v1/catalog/2024/championship-sim", json={"remaining_races": 4, "runs": 400})
    assert r_ch.status_code == 200
    assert len(r_ch.json()["wdc"]) >= 5

    r_ds = client.get("/api/v1/ai/export-unsloth-dataset")
    assert r_ds.status_code == 200
    assert int(r_ds.headers["x-record-count"]) >= 5
