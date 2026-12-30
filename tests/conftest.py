"""Skip tests that need downloaded race data when that data is not on this machine."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
CATALOG = ROOT / "data" / "catalog"

HUNGARY = PROCESSED / "2022_hungary_R" / "telemetry.parquet"
AUSTRALIA = PROCESSED / "2026_australia_R" / "calibration.json"
ABU_DHABI = PROCESSED / "2026_united_arab_emirates_R" / "calibration.json"
SEASON_2024 = CATALOG / "2024" / "qualifying_results.parquet"
ALL_DATA = (HUNGARY, AUSTRALIA, ABU_DHABI, SEASON_2024)

NEEDS_DATA: dict[str, tuple[Path, ...]] = {
    "test_continuation.py": ALL_DATA,
    "test_api_game_mode.py": (HUNGARY,),
    "test_english_texts_of_real_simulations": ALL_DATA,
    "test_english_chat_and_exports": ALL_DATA,
    "test_destructors_ledger_seed_edit_and_excel_export": (SEASON_2024,),
    "test_qualifying_analytics_and_championship_sim": (SEASON_2024,),
    "test_battle_comparison_includes_corner_breakdown": (HUNGARY,),
    "test_unsloth_jsonl_dataset_export": ALL_DATA,
    "test_flagship_api_endpoints": ALL_DATA,
    "test_keypoint_router_1shot_prevents_tool_loops": ALL_DATA,
    "test_open_ended_tool_loop_still_synthesizes_final_reply": ALL_DATA,
    "test_ai_engineer_english_language_mode": ALL_DATA,
    "test_dynamic_ai_suggestions_and_caching": ALL_DATA,
    "test_cjk_leak_and_english_first_translation_guard": ALL_DATA,
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        required = NEEDS_DATA.get(item.path.name) or NEEDS_DATA.get(item.name, ())
        missing = [str(p.relative_to(ROOT).parent) for p in required if not p.exists()]
        if missing:
            item.add_marker(pytest.mark.skip(reason="data not downloaded: " + ", ".join(missing)))
