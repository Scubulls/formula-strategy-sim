"""Following, passing and pace variation, shared by every simulation.

Fitted on 15 dry races (2022-2026): 3,470 laps started within 1.2 s of the car ahead, 434 passes.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

FOLLOW_RANGE_SEC = 1.2
MIN_GAP_SEC = 0.3
PASS_MARGIN_SEC = 0.2

# A car's form drifts from its calibrated pace during a race, and single laps scatter around it.
# Measured spread: 0.20-0.28 s per quarter of a race (traffic included) and 0.51 s per lap.
PACE_DRIFT_SEC = 0.15
LAP_NOISE_SEC = 0.35
# Replaying a whole race uses pace measured over that same race, so little drift is left
REPLAY_PACE_DRIFT_SEC = 0.05

BUNCH_SPACING_SEC = 0.85
RED_SPACING_SEC = 0.4


def pass_probability(
    pace_advantage: np.ndarray | float, gap: np.ndarray | float, overtake_delta: float
) -> np.ndarray:
    """Chance that a car starting the lap `gap` s behind is ahead at the end of it.

    `overtake_delta` is the circuit's difficulty (0.65 Bahrain ... 2.5 Monaco).
    """
    score = 1.93 + 2.75 * np.asarray(pace_advantage) - 4.54 * np.asarray(gap) - 2.01 * overtake_delta
    return 1.0 / (1.0 + np.exp(-score))


def resolve_traffic(
    start: np.ndarray,
    finish: np.ndarray,
    pace: np.ndarray,
    exempt: np.ndarray,
    overtake_delta: float,
    passes: Callable[[int, np.ndarray], np.ndarray],
) -> np.ndarray:
    """Finish times of one green lap once cars have to follow or pass each other.

    Arrays are (runs, cars), with cars in track order at the start of the lap. `pace` is the
    expected lap time without random scatter. `exempt` cars (pitting, retired) are ignored.
    `passes(i, probability)` decides, per run, whether car `i` gets past the car ahead.
    """
    out = finish.copy()
    runs, cars = out.shape
    cleared = np.full(runs, -np.inf)  # latest finish among the cars two or more places ahead
    ahead = np.full(runs, -np.inf)  # finish, start and pace of the nearest car ahead
    ahead_start = np.full(runs, -np.inf)
    ahead_pace = np.zeros(runs)
    for i in range(cars):
        racing = ~exempt[:, i]
        gap = start[:, i] - ahead_start
        close = racing & (gap < FOLLOW_RANGE_SEC)
        advantage = ahead_pace - pace[:, i]
        chance = np.where(close, pass_probability(advantage, np.where(close, gap, 9.0), overtake_delta), 0.0)
        passed = close & passes(i, chance)

        # A faster car that cannot pass gives up its advantage and keeps its distance
        hold = np.where(close & (advantage > 0), np.maximum(MIN_GAP_SEC, gap), MIN_GAP_SEC)
        behind = np.maximum(np.maximum(out[:, i], ahead + hold), cleared + MIN_GAP_SEC)
        in_front = np.maximum(np.minimum(out[:, i], ahead - PASS_MARGIN_SEC), cleared + 0.05)
        out[:, i] = np.where(racing, np.where(passed, in_front, behind), out[:, i])

        cleared = np.where(racing, np.maximum(cleared, ahead), cleared)
        ahead = np.where(racing, out[:, i], ahead)
        ahead_start = np.where(racing, start[:, i], ahead_start)
        ahead_pace = np.where(racing, pace[:, i], ahead_pace)
    return out


def bunch_field(
    finish: np.ndarray,
    exempt: np.ndarray,
    spacing: np.ndarray | float,
    *,
    lap_sec: float = np.inf,
    slow_lap_loss: np.ndarray | float = 0.0,
) -> np.ndarray:
    """Close the field up behind the safety car over one lap.

    A car more than `lap_sec` behind has laps to make up, not a gap to close: it gains no more
    than the `slow_lap_loss` it saves by driving at racing speed until it reaches the queue.
    """
    place = np.argsort(np.argsort(finish, axis=1, kind="stable"), axis=1, kind="stable")
    queue = finish.min(axis=1, keepdims=True) + place * spacing
    closed = finish * 0.25 + queue * 0.75
    lapped = finish - finish.min(axis=1, keepdims=True) > lap_sec
    closed = np.where(lapped, np.maximum(closed, finish - slow_lap_loss), closed)
    return np.where(~exempt & (finish > queue + 1.2), closed, finish)


class MedianPass:
    """Pass rule for the single, non-random simulation: pass once success is more likely than not."""

    def __init__(self) -> None:
        self._held: dict[str, tuple[str, float]] = {}
        self.order: list[str] = []
        self.exempt: list[bool] = []

    def new_lap(self, order: list[str], exempt: list[bool]) -> None:
        self.order, self.exempt = order, exempt

    def __call__(self, i: int, chance: np.ndarray) -> np.ndarray:
        me = self.order[i]
        rival = next((self.order[k] for k in range(i - 1, -1, -1) if not self.exempt[k]), "")
        previous, held = self._held.get(me, ("", 1.0))
        held = (held if previous == rival else 1.0) * (1.0 - float(chance[0]))
        self._held[me] = (rival, held)
        return np.array([held <= 0.5])
