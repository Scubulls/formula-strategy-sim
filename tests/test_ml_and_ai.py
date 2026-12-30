"""Offline tests for ML models, reactive rival policy, and AI Race Engineer orchestrator."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from f1_ai_engineer import ChatRequest, OllamaClient, OllamaSettings, RaceEngineerOrchestrator
from f1_api import create_app
from f1_data_pipeline import (
    CalibrationFitMetrics,
    CompoundModel,
    DriverPaceResidual,
    PitLossEstimate,
    RaceCalibration,
    RaceStore,
    SessionMeta,
    TrackBounds,
)
from f1_ml_models import MLOvertakeModel, MLTyreDegradationModel, ReactiveStrategistPolicy


def test_reactive_policy_covers_undercut() -> None:
    policy = ReactiveStrategistPolicy()
    dec = policy.choose_action(
        current_lap=20,
        total_laps=60,
        tyre_age=18,
        current_compound="MEDIUM",
        used_compounds={"MEDIUM"},
        available_compounds=["SOFT", "MEDIUM", "HARD"],
        opponent_just_pitted=True,
        gap_to_opponent_sec=-1.5,
    )
    assert dec.action == "PIT"
    assert dec.compound in {"SOFT", "MEDIUM", "HARD"}


def test_ml_tyre_and_overtake_models() -> None:
    rng = np.random.default_rng(1)
    rows = []
    for drv, base in [("VER", 80.0), ("LEC", 80.3), ("ALO", 81.0)]:
        for lap in range(2, 45):
            comp = "MEDIUM" if lap < 22 else "HARD"
            age = lap if lap < 22 else lap - 21
            rows.append(
                {
                    "Driver": drv,
                    "LapNumber": lap,
                    "Compound": comp,
                    "TyreLife": float(age),
                    "LapTimeSeconds": base + (0.04 * age) + float(rng.normal(0.0, 0.05)),
                    "Position": 1.0 if drv == "VER" else (2.0 if drv == "LEC" else 3.0),
                    "TrackStatus": "1",
                    "IsPitIn": False,
                    "IsPitOut": False,
                    "IsAccurate": True,
                }
            )
    laps_df = pd.DataFrame(rows)
    tyre_model = MLTyreDegradationModel()
    metrics = tyre_model.fit(laps_df, physics_mae_sec=0.3)
    assert metrics.ml_cv_mae_sec < 0.5
    delta = tyre_model.predict_delta_sec(
        compound="MEDIUM", tyre_age=15, track_temp_c=32.0, fuel_load_kg=60.0, circuit_id="hungary"
    )
    assert delta >= 0.0

    ov_model = MLOvertakeModel()
    ov_model.fit(laps_df, circuit_overtake_delta_sec=1.2)
    p_low = ov_model.predict_overtake_prob(
        pace_delta_sec=0.2, tyre_age_delta=0, drs_available=False, circuit_overtake_delta_sec=1.2
    )
    p_high = ov_model.predict_overtake_prob(
        pace_delta_sec=2.0, tyre_age_delta=10, drs_available=True, circuit_overtake_delta_sec=1.2
    )
    assert p_high > p_low


def test_ai_engineer_deterministic_turkish_what_if(tmp_path: Path) -> None:
    store = RaceStore(tmp_path)
    race_id = "2022_hungary_R"
    rows = []
    for drv, base, fp in [("VER", 80.0, 1), ("LEC", 80.1, 2)]:
        for lap in range(1, 51):
            comp = "MEDIUM" if lap <= 30 else ("HARD" if drv == "LEC" else "SOFT")
            age = lap if lap <= 30 else lap - 30
            rows.append(
                {
                    "Driver": drv,
                    "Team": "Ferrari" if drv == "LEC" else "Red Bull",
                    "LapNumber": lap,
                    "Stint": 1 if lap <= 30 else 2,
                    "Compound": comp,
                    "TyreLife": float(age),
                    "LapTimeSeconds": base + (1.2 if comp == "HARD" else 0.0) + 0.04 * age,
                    "LapStartSeconds": float(lap * 82.0),
                    "Sector1Seconds": 27.0,
                    "Sector2Seconds": 28.0,
                    "Sector3Seconds": 25.0,
                    "Position": float(fp),
                    "TrackStatus": "1",
                    "IsPitIn": lap == 30,
                    "IsPitOut": lap == 31,
                    "IsAccurate": lap not in (30, 31),
                }
            )
    laps_df = pd.DataFrame(rows)
    stints_df = pd.DataFrame(
        [
            {"Driver": "VER", "Team": "Red Bull", "Stint": 1, "Compound": "MEDIUM", "StartLap": 1, "EndLap": 30, "LapCount": 30, "StartTyreLife": 1.0},
            {"Driver": "VER", "Team": "Red Bull", "Stint": 2, "Compound": "SOFT", "StartLap": 31, "EndLap": 50, "LapCount": 20, "StartTyreLife": 1.0},
            {"Driver": "LEC", "Team": "Ferrari", "Stint": 1, "Compound": "MEDIUM", "StartLap": 1, "EndLap": 30, "LapCount": 30, "StartTyreLife": 1.0},
            {"Driver": "LEC", "Team": "Ferrari", "Stint": 2, "Compound": "HARD", "StartLap": 31, "EndLap": 50, "LapCount": 20, "StartTyreLife": 1.0},
        ]
    )
    drivers_df = pd.DataFrame(
        [
            {"driver": "VER", "driver_number": "1", "full_name": "Max Verstappen", "team": "Red Bull", "team_color": "#3671C6", "grid_position": 2, "finish_position": 1, "status": "Finished"},
            {"driver": "LEC", "driver_number": "16", "full_name": "Charles Leclerc", "team": "Ferrari", "team_color": "#E80020", "grid_position": 1, "finish_position": 2, "status": "Finished"},
        ]
    )
    cal = RaceCalibration(
        race_id=race_id,
        year=2022,
        gp="Hungary",
        session_type="R",
        total_laps=50,
        base_lap_time_sec=80.0,
        anchor_compound="MEDIUM",
        fuel_effect_sec_per_lap=0.055,
        track_evolution_sec_per_lap=0.0,
        overtake_delta_sec=1.2,
        compounds=[
            CompoundModel(compound="SOFT", base_offset_sec=-0.4, linear_deg_sec_per_lap=0.06, quadratic_cliff_sec=0.0, cliff_start_lap=15, sample_count=20, median_stint_length=20.0),
            CompoundModel(compound="MEDIUM", base_offset_sec=0.0, linear_deg_sec_per_lap=0.04, quadratic_cliff_sec=0.0, cliff_start_lap=20, sample_count=60, median_stint_length=30.0),
            CompoundModel(compound="HARD", base_offset_sec=1.2, linear_deg_sec_per_lap=0.02, quadratic_cliff_sec=0.0, cliff_start_lap=25, sample_count=20, median_stint_length=20.0),
        ],
        pit_loss=PitLossEstimate(green_flag_loss_sec=22.0, vsc_loss_sec=14.0, sc_loss_sec=10.5, observed_green_stops=2),
        driver_residuals=[
            DriverPaceResidual(driver="LEC", team="Ferrari", pace_offset_sec=-0.2, clean_laps=48),
            DriverPaceResidual(driver="VER", team="Red Bull", pace_offset_sec=0.2, clean_laps=48),
        ],
        fit_metrics=CalibrationFitMetrics(lap_time_mae_sec=0.2, lap_time_rmse_sec=0.25, r2_score=0.95, clean_lap_count=96, total_lap_count=100, excluded_lap_count=4),
    )
    meta = SessionMeta(
        race_id=race_id,
        year=2022,
        gp="Hungary",
        session_type="R",
        event_name="Hungarian GP",
        circuit_name="Hungaroring",
        total_laps=50,
        driver_count=2,
        bounds=TrackBounds(min_x=0, max_x=1, min_y=0, max_y=1, width=1, height=1, scale=1),
        has_calibration=True,
        ingested_at_utc=datetime.now(UTC).isoformat(),
    )
    empty = pd.DataFrame()
    store.save_race(race_id, meta, drivers_df, laps_df, stints_df, empty, empty, empty, empty, calibration=cal)

    orchestrator = RaceEngineerOrchestrator(
        store=store,
        ollama=OllamaClient(OllamaSettings(ollama_base_url="http://127.0.0.1:19999")),
    )
    resp = asyncio.run(
        orchestrator.chat(
            ChatRequest(
                race_id=race_id,
                message="Leclerc 30. turda Hard yerine Soft taksaydı ne olurdu?",
            )
        )
    )
    assert resp.mode == "deterministic_offline"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "run_what_if_simulation"
    assert resp.attached_simulation is not None
    assert "LEC" in resp.reply
    assert "SOFT" in resp.reply
    assert "**" not in resp.reply
    assert "`" not in resp.reply
    assert len(resp.metrics) >= 3


def test_openai_compatible_lm_studio_and_settings_api(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5-7b-instruct"}]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Lokal model bağlantısı başarılı."}}]},
            )
        return httpx.Response(404)

    client = OllamaClient(
        OllamaSettings(
            provider="openai_compatible",
            ollama_base_url="http://localhost:1234/v1",
            ollama_model="qwen2.5-7b-instruct",
        ),
        transport=httpx.MockTransport(handler),
    )

    async def _check() -> None:
        h = await client.health()
        assert h.available is True
        assert h.model_installed is True
        assert "qwen2.5-7b-instruct" in h.installed_models
        out = await client.chat([{"role": "user", "content": "Merhaba"}])
        assert out["message"]["content"] == "Lokal model bağlantısı başarılı."

    asyncio.run(_check())

    # Settings persistence endpoints
    app = create_app(data_dir=tmp_path / "processed", catalog_dir=tmp_path / "catalog")
    tc = TestClient(app)
    get_res = tc.get("/api/v1/settings/ai")
    assert get_res.status_code == 200

    put_res = tc.put(
        "/api/v1/settings/ai",
        json={
            "provider": "offline",
            "base_url": "http://localhost:1234/v1",
            "model": "deterministic-offline",
        },
    )
    assert put_res.status_code == 200
    assert put_res.json()["provider"] == "offline"
    assert (tmp_path / "ai_settings.json").is_file()


def test_keypoint_router_1shot_prevents_tool_loops() -> None:
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "unsloth/gemma-4-12b-it-GGUF"}]})
        if request.url.path.endswith("/chat/completions"):
            import json as _json

            payload = _json.loads(request.content.decode("utf-8"))
            seen_payloads.append(payload)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "<thought>Internal check</thought>LEC vs VER kıyası hazır: veriler doğrulandı."
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = OllamaClient(
        OllamaSettings(
            provider="openai_compatible",
            ollama_base_url="http://127.0.0.1:8888/v1",
            ollama_model="unsloth/gemma-4-12b-it-GGUF",
        ),
        transport=httpx.MockTransport(handler),
    )
    orch = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=client,
        catalog_dir=Path("data/catalog"),
        destructors_dir=Path("data/destructors"),
    )

    resp = asyncio.run(orch.chat(ChatRequest(race_id="2022_hungary_R", message="LEC vs VER kıyasla")))
    assert resp.mode == "openai_compatible"
    assert "Internal check" not in resp.reply
    assert "LEC vs VER" in resp.reply
    assert len(seen_payloads) == 1
    assert "tools" not in seen_payloads[0]  # 1-shot grounded synthesis, no loop possible!
    assert len(resp.metrics) >= 3
    assert len(resp.tool_calls) >= 1

    # Also test weather & destructors key-point routing offline
    offline_orch = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(OllamaSettings(provider="offline")),
        catalog_dir=Path("data/catalog"),
        destructors_dir=Path("data/destructors"),
    )
    w_resp = asyncio.run(
        offline_orch.chat(ChatRequest(race_id="2022_hungary_R", message="Bu yarışta hava durumu nasıldı?"))
    )
    assert any(tc.name == "get_weather_summary" for tc in w_resp.tool_calls)
    assert "°C" in w_resp.reply

    d_resp = asyncio.run(
        offline_orch.chat(
            ChatRequest(race_id="2022_hungary_R", message="2024 sezonunda hasar maliyeti en yüksek takım?")
        )
    )
    assert any(tc.name == "get_destructors_summary" for tc in d_resp.tool_calls)
    assert "$" in d_resp.reply


def test_open_ended_tool_loop_still_synthesizes_final_reply() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gemma-test"}]})
        if request.url.path.endswith("/chat/completions"):
            import json as _json

            payload = _json.loads(request.content.decode("utf-8"))
            call_count += 1
            if "tools" in payload:
                # Simulate a stubborn GGUF model repeating the same tool call
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": f"c_{call_count}",
                                            "type": "function",
                                            "function": {
                                                "name": "get_race_calibration",
                                                "arguments": '{"race_id": "2022_hungary_R"}',
                                            },
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                )
            # Final tools=None synthesis turn
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Nihai özet başarıyla üretildi."}}]},
            )
        return httpx.Response(404)

    client = OllamaClient(
        OllamaSettings(
            provider="openai_compatible",
            ollama_base_url="http://127.0.0.1:8888/v1",
            ollama_model="gemma-test",
        ),
        transport=httpx.MockTransport(handler),
    )
    orch = RaceEngineerOrchestrator(store=RaceStore(Path("data/processed")), ollama=client)
    resp = asyncio.run(
        orch.chat(ChatRequest(race_id="2022_hungary_R", message="Genel yarış özeti ver"))
    )
    assert "nihai özet üretilemedi" not in resp.reply.lower()
    assert resp.reply == "Nihai özet başarıyla üretildi."
    assert len(resp.tool_calls) == 1  # deduplicated!


def test_ai_engineer_english_language_mode() -> None:
    orch = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(OllamaSettings(provider="offline")),
        catalog_dir=Path("data/catalog"),
        destructors_dir=Path("data/destructors"),
    )
    cmp_resp = asyncio.run(
        orch.chat(ChatRequest(race_id="2022_hungary_R", message="Compare LEC vs VER", language="en"))
    )
    assert "finished P" in cmp_resp.reply
    assert any(m.label == "Faster Pace" for m in cmp_resp.metrics)

    opt_resp = asyncio.run(
        orch.chat(ChatRequest(race_id="2022_hungary_R", message="Best strategy for LEC", language="en"))
    )
    assert "Top 3 legal strategies" in opt_resp.reply
    assert any(m.label == "Win Prob" for m in opt_resp.metrics)


def test_dynamic_ai_suggestions_and_caching() -> None:
    from f1_ai_engineer import SuggestionsRequest

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "unsloth/gemma-4-12b-it-GGUF"}]})
        if request.url.path.endswith("/chat/completions"):
            calls += 1
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '```json\n'
                                    '["RUS için en iyi strateji nedir?", '
                                    '"ANT vs RUS hız kıyası yap", '
                                    '"2026 Avustralya hava durumu nasıldı?", '
                                    '"2026 en yüksek hasar maliyetli takım?"]\n'
                                    '```'
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = OllamaClient(
        OllamaSettings(
            provider="openai_compatible",
            ollama_base_url="http://127.0.0.1:8888/v1",
            ollama_model="unsloth/gemma-4-12b-it-GGUF",
        ),
        transport=httpx.MockTransport(handler),
    )
    orch = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=client,
        catalog_dir=Path("data/catalog"),
        destructors_dir=Path("data/destructors"),
    )

    req = SuggestionsRequest(
        race_id="2026_australia_R",
        language="tr",
        selected_driver="RUS",
        active_tab="tracker",
    )
    res1 = asyncio.run(orch.suggest_prompts(req))
    assert res1.source == "openai_compatible"
    assert len(res1.suggestions) == 4
    assert "RUS" in res1.suggestions[0]
    assert calls == 1

    # Cache hit on same context
    res2 = asyncio.run(orch.suggest_prompts(req))
    assert calls == 1
    assert res2.suggestions == res1.suggestions

    # Offline fallback adapts dynamically to 2026_australia_R (NOT hardcoded Leclerc!)
    off = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(OllamaSettings(provider="offline")),
    )
    fb_en = asyncio.run(
        off.suggest_prompts(
            SuggestionsRequest(race_id="2026_australia_R", language="en", selected_driver="RUS")
        )
    )
    assert fb_en.source == "deterministic_offline"
    assert any("RUS" in s for s in fb_en.suggestions)
    assert all("Leclerc 39" not in s for s in fb_en.suggestions)

    # API endpoint smoke test
    app = create_app(data_dir=Path("data/processed"), catalog_dir=Path("data/catalog"))
    tc = TestClient(app)
    api_res = tc.post(
        "/api/v1/ai/suggestions",
        json={"race_id": "2026_australia_R", "language": "en", "selected_driver": "RUS"},
    )
    assert api_res.status_code == 200
    assert len(api_res.json()["suggestions"]) == 4


def test_cjk_leak_and_english_first_translation_guard() -> None:
    from f1_ai_engineer.orchestrator import detect_language_issue

    assert detect_language_issue("维斯塔潘赢得了比赛", "en") == "foreign_script"
    assert detect_language_issue("维斯塔潘赢得了比赛", "tr") == "foreign_script"
    assert detect_language_issue("VER finished P1 and LEC was faster on clean lap pace.", "tr") == "needs_tr"
    assert detect_language_issue("VER yarışı birinci bitirdi, LEC daha hızlı tempo gösterdi.", "tr") is None
    assert detect_language_issue("VER won P1, LEC finished P6 with faster clean pace.", "en") is None

    # 1) Chinese output on EN request -> auto-translated to English
    calls_en = 0

    def handler_cjk_en(request: httpx.Request) -> httpx.Response:
        nonlocal calls_en
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen-test"}]})
        calls_en += 1
        if calls_en == 1:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "维斯塔潘赢得第一名，勒克莱尔第六名。"}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "VER finished P1 and LEC finished P6."}}]},
        )

    orch_en = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(
            OllamaSettings(provider="openai_compatible", ollama_base_url="http://127.0.0.1:8888/v1", ollama_model="qwen-test"),
            transport=httpx.MockTransport(handler_cjk_en),
        ),
    )
    resp_en = asyncio.run(
        orch_en.chat(ChatRequest(race_id="2022_hungary_R", message="Compare LEC vs VER", language="en"))
    )
    assert calls_en == 2
    assert "维" not in resp_en.reply
    assert "VER" in resp_en.reply

    # 2) English-first reasoning on TR request -> auto-translated to Turkish
    calls_tr = 0
    seen_sys_prompts: list[str] = []

    def handler_en_to_tr(request: httpx.Request) -> httpx.Response:
        nonlocal calls_tr
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gemma-test"}]})
        import json as _json

        payload = _json.loads(request.content.decode("utf-8"))
        seen_sys_prompts.append(payload["messages"][0]["content"])
        calls_tr += 1
        if calls_tr == 1:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "VER finished P1 and LEC finished P6 with faster clean lap pace."}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "VER yarışı P1 bitirdi, LEC P6 tamamladı ve temiz tur temposunda daha hızlıydı."}}]},
        )

    orch_tr = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(
            OllamaSettings(provider="openai_compatible", ollama_base_url="http://127.0.0.1:8888/v1", ollama_model="gemma-test"),
            transport=httpx.MockTransport(handler_en_to_tr),
        ),
    )
    resp_tr = asyncio.run(
        orch_tr.chat(ChatRequest(race_id="2022_hungary_R", message="LEC vs VER kıyasla", language="tr"))
    )
    assert "Senior F1 Race Engineer" in seen_sys_prompts[0]
    assert calls_tr == 2
    assert "tamamladı" in resp_tr.reply

    # 3) Persistent CJK leak even after translation -> safe deterministic fallback
    def handler_always_cjk(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen-bad"}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "持续输出中文内容"}}]},
        )

    orch_bad = RaceEngineerOrchestrator(
        store=RaceStore(Path("data/processed")),
        ollama=OllamaClient(
            OllamaSettings(provider="openai_compatible", ollama_base_url="http://127.0.0.1:8888/v1", ollama_model="qwen-bad"),
            transport=httpx.MockTransport(handler_always_cjk),
        ),
    )
    resp_fb = asyncio.run(
        orch_bad.chat(ChatRequest(race_id="2022_hungary_R", message="LEC vs VER kıyasla", language="tr"))
    )
    assert "中" not in resp_fb.reply
    assert "LEC" in resp_fb.reply
