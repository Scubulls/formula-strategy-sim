"""The scoring of scripts/measure_engine.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "measure_engine", Path(__file__).parents[1] / "scripts" / "measure_engine.py"
)
measure_engine = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(measure_engine)


def _row(driver: str, forecast: float, position: int, finish: int, win: float, **extra) -> dict:
    row = {"race": "r", "moment": 0.5, "driver": driver, "forecast": forecast, "win": win}
    row |= {"position": position, "finish": finish, "podium": 1.0, "points": 1.0}
    return row | {"stops": 1.0, "real_stops": 1, "finished": True} | extra


def test_score_ranks_finishers_and_checks_the_favourite() -> None:
    rows = pd.DataFrame(
        [
            _row("AAA", 2.4, 1, 2, 0.2),
            _row("BBB", 1.6, 2, 1, 0.7),
            # Out of the race: must not shift the others or count as a position error
            _row("CCC", 1.0, 3, 20, 0.1, finished=False, podium=0.0, points=0.0),
            _row("DDD", 4.0, 4, 3, 0.0),
        ]
    )
    s = measure_engine.score(rows).loc[("r", 0.5)]
    assert s.engine == 0
    assert s.hold == pytest.approx(2 / 3)
    assert (s.favourite_won, s.leader_won) == (1, 0)
    assert s.win_error == pytest.approx((0.2**2 + 0.3**2 + 0.1**2) / 4)
    assert s.podium_error == s.points_error == 0
