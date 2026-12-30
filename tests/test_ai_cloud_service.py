"""Cloud AI services: request forms, cost guard, plain error sentences and key safety. No real service is called."""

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
from f1_ai_engineer.model_errors import _SENTENCES
from f1_ai_engineer.ollama_client import is_cloud_url
from f1_data_pipeline import RaceStore

RACE = "2022_hungary_R"
DATA = Path("data/processed")
needs_race = pytest.mark.skipif(not (DATA / RACE).is_dir(), reason="Hungary 2022 not downloaded")
CLOUD = "https://api.example.com/v1"
KEY = "test-key-123"


def client(chat, *, url=CLOUD, model="big", models=("cheap", "big"), key_status=200, seen=None):
    """A client whose service answers a chat body with `chat(body)`; `seen` collects every request."""
    seen = seen if seen is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/key"):
            return httpx.Response(key_status, json={})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        return chat(json.loads(request.content))

    return OllamaClient(
        OllamaSettings(
            provider="openai_compatible", ollama_base_url=url, ollama_model=model, api_key=KEY
        ),
        transport=httpx.MockTransport(handler),
    )


def ok(_body):
    return httpx.Response(200, json={"choices": [{"message": {"content": "Box this lap."}}]})


def bodies(seen):
    return [json.loads(r.content) for r in seen if r.method == "POST"]


def say(c):
    return asyncio.run(c.chat([{"role": "user", "content": "x"}]))["message"]["content"]


@pytest.mark.parametrize(
    ("url", "cloud"),
    [
        ("https://api.openai.com/v1", True),
        ("https://8.8.8.8/v1", True),
        ("http://localhost:1234/v1", False),
        ("http://127.0.0.1:8888/v1", False),
        ("http://192.168.1.20:8080/v1", False),
        ("http://[::1]:8080/v1", False),
        ("http://ollama:11434", False),
        ("http://host.docker.internal:11434", False),
        ("localhost:11434", False),
        ("", False),
    ],
)
def test_which_addresses_are_in_the_cloud(url: str, cloud: bool) -> None:
    assert is_cloud_url(url) is cloud


def test_cloud_request_has_no_local_only_field() -> None:
    seen: list[httpx.Request] = []
    assert say(client(ok, seen=seen)) == "Box this lap."
    (body,) = bodies(seen)
    assert "chat_template_kwargs" not in body and body["max_tokens"] > 0


def test_model_that_refuses_temperature_is_asked_again_and_remembered() -> None:
    def newer_model(body):
        return httpx.Response(400, json={}) if "temperature" in body or "max_tokens" in body else ok(body)

    seen: list[httpx.Request] = []
    c = client(newer_model, seen=seen)
    assert say(c) == "Box this lap."
    assert say(c) == "Box this lap."
    assert ["temperature" in b for b in bodies(seen)] == [True, False, False]


def test_key_never_travels_without_encryption() -> None:
    seen: list[httpx.Request] = []
    health = asyncio.run(client(ok, url="http://api.example.com/v1", seen=seen).health())
    assert not health.available and "https" in health.error_en
    assert seen == []


def test_openrouter_key_is_really_checked() -> None:
    health = asyncio.run(client(ok, url="https://openrouter.ai/api/v1", key_status=401).health())
    assert not health.available and "key" in health.error_en


def test_no_model_is_chosen_for_a_paid_service() -> None:
    assert not asyncio.run(client(ok, model="").health()).model_installed
    gemini = client(ok, model="gemini-x", models=("models/gemini-x",))
    assert asyncio.run(gemini.health()).model_installed


def test_model_list_is_not_asked_before_every_question() -> None:
    seen: list[httpx.Request] = []
    c = client(ok, seen=seen)
    asyncio.run(c.health())
    asyncio.run(c.health())
    assert len(seen) == 1
    c.reconfigure(AIProviderConfig(provider="openai_compatible", base_url=CLOUD, model="cheap"))
    assert asyncio.run(c.health()).model == "cheap"


def test_saved_key_stays_with_its_service() -> None:
    seen: list[httpx.Request] = []
    other = AIProviderConfig(provider="openai_compatible", base_url="https://other.example.com/v1")
    asyncio.run(client(ok, seen=seen).probe(other))
    assert "authorization" not in seen[0].headers


@needs_race
def test_suggestions_cost_nothing() -> None:
    seen: list[httpx.Request] = []
    orch = RaceEngineerOrchestrator(RaceStore(DATA), client(ok, seen=seen))
    out = asyncio.run(orch.suggest_prompts(SuggestionsRequest(race_id=RACE, force_refresh=True)))
    assert len(out.suggestions) >= 2 and seen == []


@needs_race
@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, f"Incorrect key {KEY}", "key"),
        (400, "Please pass a valid API key", "key"),
        (402, "", "credit"),
        (429, '{"code": "insufficient_quota"}', "credit"),
        (429, "slow down", "busy"),
        (404, "", "missing"),
        (400, "not a chat model", "refused"),
        (503, "", "down"),
    ],
)
@pytest.mark.parametrize("language", ["tr", "en"])
def test_failure_is_explained_and_the_computed_answer_stays(status, body, code, language) -> None:
    c = client(lambda _b: httpx.Response(status, text=body))
    orch = RaceEngineerOrchestrator(RaceStore(DATA), c)
    out = asyncio.run(
        orch.chat(ChatRequest(race_id=RACE, message="Compare LEC and VER", language=language))
    )
    assert out.mode == "deterministic_offline" and out.reply
    assert out.model_problem == _SENTENCES[code][0 if language == "tr" else 1]
    assert KEY not in out.model_dump_json()


def test_failure_is_explained_during_a_game_too() -> None:
    c = client(lambda _b: httpx.Response(402))
    game = GameContext(
        driver="LEC",
        lap=10,
        total_laps=70,
        cars=[GameCar(position=1, driver="LEC", compound="MEDIUM", tyre_age=10)],
    )
    out = asyncio.run(
        RaceEngineerOrchestrator(RaceStore(DATA), c).chat(
            ChatRequest(race_id=RACE, message="Should I pit?", language="en", game=game)
        )
    )
    assert out.reply and out.model_problem == _SENTENCES["credit"][1]
