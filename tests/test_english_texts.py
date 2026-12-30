"""Every sentence the backend writes for the user exists in Turkish and in English."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from f1_api.main import create_app
from f1_data_pipeline import ICONIC_PRESETS, add_english_radar_text, wmo_description_en
from f1_data_pipeline.destructors import NOTES_EN, DestructorsLedgerStore
from f1_data_pipeline.weather_radar import CIRCUITS, SOURCES_EN, WMO_LABELS
from f1_sim_engine.continuation import (
    CIRCUIT_HAZARD_PROFILES,
    DEFAULT_PROFILE,
    _choose_flag_cause,
)

TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
# English field -> its Turkish partner, where the name is not simply `_tr`
PARTNER = {
    "notes_en": "notes",
    "summary_notes_en": "summary_notes",
    "circuit_risk_tier_en": "circuit_risk_tier",
    "note_en": "note",
    "circuit_name_en": "circuit_name",
    "source_en": "source",
    "what_if_prompt_en": "what_if_prompt",
}


def _check(value: Any, seen: set[str]) -> None:
    """Every English field is filled, free of Turkish letters, and as long as its Turkish partner."""
    if isinstance(value, list):
        for item in value:
            _check(item, seen)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("_tr"):
                assert value.get(f"{key[:-3]}_en"), key
            if key.endswith("_en"):
                seen.add(key)
                partner = value[PARTNER.get(key, f"{key[:-3]}_tr")]
                assert bool(item) == bool(partner), key
                if isinstance(item, list):
                    assert len(item) == len(partner), key
                assert not TURKISH.search(json.dumps(item, ensure_ascii=False)), (key, item)
            else:
                _check(item, seen)


def test_fixed_texts_have_english() -> None:
    _check(list(ICONIC_PRESETS.values()), set())
    english = [
        *NOTES_EN.values(),
        *SOURCES_EN.values(),
        *(label for _, label, _ in WMO_LABELS.values()),
        *(c.display_name_en or c.display_name for c in CIRCUITS),
        *(wmo_description_en(code) for code in (None, 0, 12345)),
        *(p.tier_en for p in (*CIRCUIT_HAZARD_PROFILES, DEFAULT_PROFILE)),
    ]
    # São Paulo and Rodríguez carry no Turkish letters
    assert all(text and not TURKISH.search(text) for text in english)


@pytest.mark.parametrize("flag", ["YELLOW", "VSC", "SC", "RED"])
@pytest.mark.parametrize(
    ("rain", "battles", "worn"), [(2.0, 0, 0), (0.5, 0, 0), (0.0, 6, 0), (0.0, 0, 4), (0.0, 0, 0)]
)
def test_flag_causes_have_english(flag: str, rain: float, battles: int, worn: int) -> None:
    cause = _choose_flag_cause(flag, rain, battles, worn, CIRCUIT_HAZARD_PROFILES[0])
    assert cause.tr and cause.en and cause.tr != cause.en
    assert not TURKISH.search(cause.en)


def test_radar_cached_before_english_existed() -> None:
    radar = add_english_radar_text(
        {
            "circuit_name": "Hungaroring, Budapeşte",
            "source": "Open-Meteo ERA5 Arşiv + FIA Pist Sensörü",
            "frames": [{"weather_code": 51, "condition_tr": "Hafif Çiseleme"}],
        }
    )
    assert radar["circuit_name_en"] == "Hungaroring, Budapest"
    assert radar["source_en"] == "Open-Meteo ERA5 Archive + FIA Trackside Sensor"
    assert radar["frames"][0]["condition_en"] == "Light Drizzle"
    assert radar["frames"][0]["condition_tr"] == "Hafif Çiseleme"


def test_edited_ledger_without_english_names(tmp_path: Path) -> None:
    store = DestructorsLedgerStore(catalog_dir=tmp_path, destructors_dir=tmp_path)
    incident = {"track": "Spa", "driver": "A", "team": "B", "parts": {"floor": 1}}
    store.save_ledger(
        2024,
        {
            "parts": [{"key": "floor", "label_tr": "Taban", "unit_cost_usd": 100}],
            "incidents": [{**incident, "note": next(iter(NOTES_EN))}, {**incident, "note": "my own"}],
        },
    )
    ledger = store.get_ledger(2024)
    assert [i["note_en"] for i in ledger["incidents"]] == [next(iter(NOTES_EN.values())), "my own"]
    assert ledger["season_totals"]["most_expensive_part"]["label_en"] == "Taban"
    english = load_workbook(io.BytesIO(store.export_excel_bytes(2024, "en")))
    assert english.sheetnames[0] == "Team_Summary"
    rows = store.export_csv_bytes(2024, "en").decode("utf-8-sig").splitlines()
    assert rows[0] == "Round,Race,Team,Driver,Lap,Status,Taban,Total_USD,Note"
    assert rows[1].endswith(next(iter(NOTES_EN.values())))
    assert store.export_csv_bytes(2024).decode("utf-8-sig").startswith("Round,Yarış,Takım")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(
        create_app(data_dir=Path("data/processed"), catalog_dir=Path("data/catalog"))
    )


def test_english_texts_of_real_simulations(client: TestClient) -> None:
    seen: set[str] = set()
    for race in ("2022_hungary_R", "2026_australia_R"):
        url = f"/api/v1/races/{race}"
        for flags in ("realistic", "green_only", "historical"):
            for weather in ("dry", "wet"):
                body = {
                    "race_id": race, "from_lap": 12, "flag_mode": flags, "weather_mode": weather,
                    "monte_carlo_runs": 50, "random_seed": 5,
                }
                answer = client.post(f"{url}/continue-simulation", json=body)
                assert answer.status_code == 200
                _check(answer.json(), seen)
    setup = {"aero_trim": "high", "pit_crew_delta_sec": 0.5, "inject_sc_lap": 20}
    answer = client.post(
        "/api/v1/races/2022_hungary_R/simulate",
        json={"race_id": "2022_hungary_R", "focus_driver": "LEC", "engineering": setup},
    )
    assert answer.status_code == 200
    _check(answer.json(), seen)
    assert {"cause_en", "reason_en", "explanation_en", "notes_en", "summary_notes_en"} <= seen


def test_english_chat_and_exports(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def offline(*_: Any, **__: Any) -> Any:
        from f1_ai_engineer.ollama_client import OllamaHealth

        return OllamaHealth(available=False, base_url="", model="")

    monkeypatch.setattr("f1_ai_engineer.ollama_client.OllamaClient.health", offline)
    questions = {
        "Best strategy for LEC": "optimize_strategy",
        "Compare LEC vs HAM": "compare_drivers",
        "How was the weather?": "get_weather_summary",
        "Highest crash cost?": "get_destructors_summary",
        "2022 standings": "get_season_standings",
        "accuracy report": "get_backtest_report",
    }
    for question, tool in questions.items():
        body = {"race_id": "2022_hungary_R", "message": question, "language": "en"}
        answer = client.post("/api/v1/ai/chat", json=body).json()
        assert [call["name"] for call in answer["tool_calls"]] == [tool]
        assert not TURKISH.search(json.dumps(answer, ensure_ascii=False)), question

    english = client.get("/api/v1/ai/export-unsloth-dataset?lang=en")
    turkish = client.get("/api/v1/ai/export-unsloth-dataset")
    assert english.headers["x-record-count"] == turkish.headers["x-record-count"]
    assert not TURKISH.search(english.text)
    assert TURKISH.search(turkish.text)
