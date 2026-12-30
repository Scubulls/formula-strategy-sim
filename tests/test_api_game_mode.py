"""Game orders must reach the engine through the API, and stay out of the way when not used."""

from __future__ import annotations

from fastapi.testclient import TestClient

from f1_api.main import create_app

URL = "/api/v1/races/2022_hungary_R/continue-simulation"
BODY = {"race_id": "2022_hungary_R", "from_lap": 30, "random_seed": 7, "monte_carlo_runs": 200}


def test_game_orders_reach_the_engine() -> None:
    client = TestClient(create_app())
    plain = client.post(URL, json=BODY)
    assert plain.status_code == 200
    assert plain.json()["game"] is None

    order = {"lap": 35, "pace": "push", "pit_compound": "MEDIUM"} | {
        "battery": "deploy", "fuel": "lean"
    }
    game = {"driver": "LEC", "manual_pit": True, "orders": [order], "odds_from_lap": 34}
    played = client.post(URL, json=BODY | {"game": game})
    assert played.status_code == 200
    result = played.json()["game"]
    assert result["driver"] == "LEC"
    assert result["odds"]["from_lap"] == 34
    laps = {row["lap"]: row for row in result["laps"]}
    assert laps[35]["pace"] == "push"
    assert (laps[35]["battery"], laps[35]["fuel"]) == ("deploy", "lean")
    assert laps[35]["battery_pct"] < 50.0 < laps[35]["fuel_laps"] * 100
    assert laps[36]["compound"] == "MEDIUM"
