"""What the AI engineer may know while a game is running.

The race data of the app holds the real result, and the simulated race is already computed to the
flag. During a game the chat therefore sees only what the web app sends: laps already driven.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class GameCar(BaseModel):
    position: int
    driver: str
    compound: str = ""
    tyre_age: int | None = None
    tyre_life_pct: float | None = None
    retired: bool = False


class GameContext(BaseModel):
    """The running game as its player sees it."""

    driver: str
    lap: int
    total_laps: int
    cars: list[GameCar] = Field(default_factory=list, max_length=30)
    orders: list[str] = Field(default_factory=list, max_length=30)


GAME_PROMPT = (
    "Senior F1 Race Engineer on the radio during a race that is still being driven. "
    "The JSON holds everything known so far; nobody knows how the race ends. "
    "Give advice from these facts only and never invent numbers. This is a game, not the real "
    "race: if asked who wins or what happened in reality, say that it is not known yet and never "
    "name a real result. No markdown."
)


def game_facts(game: GameContext) -> dict[str, object]:
    """Facts for the model. The race is not named, so it cannot recall the real result."""
    own = next((c for c in game.cars if c.driver == game.driver and not c.retired), None)
    older = [
        c.driver
        for c in game.cars
        if own and own.tyre_age and c.tyre_age and not c.retired and c.tyre_age > own.tyre_age
    ]
    return {
        "your_driver": game.driver,
        "laps_done": game.lap,
        "laps_left": max(0, game.total_laps - game.lap),
        "order": [c.model_dump(exclude_none=True) for c in game.cars],
        "rivals_on_older_tyres_than_you": older,
        "your_orders": game.orders,
    }


def game_reply(game: GameContext, is_en: bool) -> str:
    """The answer without a model."""
    own = next((c for c in game.cars if c.driver == game.driver), None)
    left = max(0, game.total_laps - game.lap)
    if own is None:
        where = f"{game.driver}: {left} laps to go." if is_en else f"{game.driver}: {left} tur kaldı."
    elif own.retired:
        where = f"{game.driver} is out of the race." if is_en else f"{game.driver} yarış dışı kaldı."
    else:
        age = own.tyre_age if own.tyre_age is not None else "?"
        where = (
            f"{game.driver} is P{own.position} with {left} laps to go, on {own.compound} tyres "
            f"{age} laps old."
            if is_en
            else f"{game.driver} P{own.position}, {left} tur kaldı; lastik {own.compound}, "
            f"{age} tur kullanıldı."
        )
    rest = (
        "The result stays hidden until the flag, so race analysis is available after the game."
        if is_en
        else "Sonuç bayrağa kadar gizli; yarış analizini oyun bitince sorabilirsin."
    )
    return f"{where} {rest}"


def game_suggestions(game: GameContext, is_en: bool) -> list[str]:
    if is_en:
        return [
            f"Should {game.driver} pit soon?",
            "Which rivals have older tyres than us?",
            "Should we push or save the tyres now?",
        ]
    return [
        f"{game.driver} yakında pite girmeli mi?",
        "Hangi rakiplerin lastiği bizden eski?",
        "Şimdi bastıralım mı, lastiği mi koruyalım?",
    ]
