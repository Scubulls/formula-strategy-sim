"""The AI engineer with a model attached: speed settings, facts, wet races and Game Mode."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from f1_ai_engineer import (
    AIProviderConfig,
    ChatRequest,
    GameCar,
    GameContext,
    OllamaClient,
    OllamaSettings,
    RaceEngineerOrchestrator,
    SuggestionsRequest,
)
from f1_data_pipeline import RaceStore
from f1_sim_engine import WetRaceError

RACE = "2022_hungary_R"
DATA = Path("data/processed")
needs_race = pytest.mark.skipif(not (DATA / RACE).is_dir(), reason="Hungary 2022 not downloaded")


def make(answers, seen, status=200, model="gemma"):
    """An orchestrator whose model gives the answers in turn; `seen` collects the requests."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gemma"}]})
        body = json.loads(request.content)
        seen.append(body)
        if status != 200 and "chat_template_kwargs" in body:
            return httpx.Response(status)
        message = answers[min(len(seen), len(answers)) - 1]
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = OllamaClient(
        OllamaSettings(
            provider="openai_compatible", ollama_base_url="http://127.0.0.1:1/v1", ollama_model=model
        ),
        transport=httpx.MockTransport(handler),
    )
    return RaceEngineerOrchestrator(RaceStore(DATA), client)


def ask(orch, message, **more):
    return asyncio.run(orch.chat(ChatRequest(race_id=RACE, message=message, **more)))


def test_model_is_told_not_to_think_and_how_long_to_answer() -> None:
    seen: list[dict] = []
    orch = make([{"content": "ok"}], seen)
    asyncio.run(orch.ollama.chat([{"role": "user", "content": "x"}]))
    assert seen[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen[0]["max_tokens"] > 0


def test_server_without_the_thinking_switch_still_answers() -> None:
    seen: list[dict] = []
    orch = make([{"content": "ok"}], seen, status=400)
    out = asyncio.run(orch.ollama.chat([{"role": "user", "content": "x"}]))
    assert out["message"]["content"] == "ok"
    assert "chat_template_kwargs" not in seen[1]


def test_model_name_with_quantisation_matches_the_list() -> None:
    assert asyncio.run(make([], [], model="gemma:UD-Q8_K_XL").ollama.health()).model_installed


def test_saved_key_never_goes_to_another_server() -> None:
    client = OllamaClient(OllamaSettings(provider="offline"))
    here = {"provider": "openai_compatible", "base_url": "http://127.0.0.1:8888/v1", "model": "m"}
    client.reconfigure(AIProviderConfig(**here, api_key="secret"))
    client.reconfigure(AIProviderConfig(**here))
    assert client.api_key == "secret"
    client.reconfigure(AIProviderConfig(**{**here, "base_url": "http://other.test/v1"}))
    assert client.api_key == ""


@needs_race
def test_what_if_facts_say_which_way_the_time_goes() -> None:
    seen: list[dict] = []
    reply = ask(make([{"content": "LEC için bu tur daha yavaş."}], seen), "LEC 40. turda Medium taksaydı?")
    facts = seen[0]["messages"][1]["content"]
    assert reply.mode == "openai_compatible"
    assert "than the real strategy" in facts
    assert "delta_vs" not in facts


@needs_race
def test_no_stop_question_runs_a_race_without_stops() -> None:
    orch = RaceEngineerOrchestrator(RaceStore(DATA), OllamaClient(OllamaSettings(provider="offline")))
    for text, lang in (("LEC hiç pit yapmasaydı ne olurdu?", "tr"), ("What if LEC did not pit?", "en")):
        resp = ask(orch, text, language=lang)
        focus = next(r for r in resp.attached_simulation.deterministic_results if r.driver == "LEC")
        assert focus.pit_stops == []


@needs_race
def test_open_question_gets_the_race_summary_and_selected_driver() -> None:
    seen: list[dict] = []
    orch = make([{"content": "Ferrari pit sırasında yer kaybetti."}], seen)
    ask(orch, "Ferrari neden kaybetti?", selected_driver="SAI")
    base = seen[0]["messages"][1]["content"]
    assert "race_summary" in base and "laps_led" in base
    offline = RaceEngineerOrchestrator(RaceStore(DATA), OllamaClient(OllamaSettings(provider="offline")))
    assert "SAI P2" in ask(offline, "Ferrari neden kaybetti?", selected_driver="SAI").reply


@needs_race
def test_failing_tool_does_not_end_the_chat() -> None:
    call = {
        "id": "1",
        "function": {"name": "compare_drivers", "arguments": '{"race_id": "1999_nowhere_R"}'},
    }
    seen: list[dict] = []
    resp = ask(
        make([{"content": "", "tool_calls": [call]}, {"content": "Bu yarış için veri yok."}], seen),
        "Genel özet ver",
    )
    assert resp.reply == "Bu yarış için veri yok."
    assert "error" in seen[1]["messages"][-1]["content"]


@needs_race
@pytest.mark.parametrize("lang,words", [("tr", "yağmur lastiği"), ("en", "wet tyres")])
def test_wet_race_is_explained_without_the_model(monkeypatch, lang, words) -> None:
    def wet(*_args, **_kwargs):
        raise WetRaceError(RACE)

    seen: list[dict] = []
    orch = make([{"content": "a guess"}], seen)
    monkeypatch.setattr(orch, "_execute_tool", wet)
    resp = ask(orch, "best strategy for LEC", language=lang)
    assert words in resp.reply
    assert seen == []


@needs_race
def test_game_chat_sees_only_the_running_game() -> None:
    game = GameContext(
        driver="LEC",
        lap=30,
        total_laps=70,
        cars=[
            GameCar(position=1, driver="RUS", compound="MEDIUM", tyre_age=14),
            GameCar(position=2, driver="LEC", compound="MEDIUM", tyre_age=9),
        ],
    )
    seen: list[dict] = []
    orch = make([{"content": "LEC için lastik iyi, pite girme."}], seen)
    resp = ask(orch, "LEC için en iyi strateji ne?", game=game)
    sent = json.dumps(seen)
    assert resp.tool_calls == [] and resp.metrics == [] and resp.attached_simulation is None
    assert "tools" not in seen[0]
    # Neither the race nor its result may reach the model
    assert "hungary" not in sent.lower() and "VER" not in sent
    assert json.loads(seen[0]["messages"][1]["content"])["rivals_on_older_tyres_than_you"] == ["RUS"]

    tips = asyncio.run(orch.suggest_prompts(SuggestionsRequest(race_id=RACE, game=game)))
    assert len(seen) == 1 and "LEC" in tips.suggestions[0]
    offline = RaceEngineerOrchestrator(RaceStore(DATA), OllamaClient(OllamaSettings(provider="offline")))
    assert "P2" in ask(offline, "Kim kazandı?", game=game).reply


@needs_race
def test_everyday_words_are_not_drivers() -> None:
    from f1_ai_engineer.orchestrator import _extract_drivers

    field = ["HAD", "PER", "LEC", "HAM"]
    assert _extract_drivers("What if LEC had one stop per race", field) == ["LEC"]
    assert _extract_drivers("ham vs PER", field) == ["HAM", "PER"]
