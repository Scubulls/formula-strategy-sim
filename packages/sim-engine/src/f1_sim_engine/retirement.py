"""Chance that a car retires on a lap, including the effect of worn tyres.

Measured on 17 races (2022-2026, 19,506 laps): after lap 1, cars retired about once per 1,000
laps. Laps far beyond the tyre's expected life (1.4x or more) had 1.8 per 1,000. Only 4 of the
21 retirements happened there, so the tyre effect is a modest, adjustable assumption.
"""

from __future__ import annotations

import numpy as np

BASE_DNF_PER_LAP = 0.0010


def retirement_probability(
    tyre_age: np.ndarray | float,
    tyre_life_laps: np.ndarray | float,
    *,
    wear: np.ndarray | float = 1.0,
    risk: float = 1.0,
    tyre_weight: float = 1.0,
) -> np.ndarray:
    """Per-lap retirement probability.

    `tyre_life_laps` is the compound's calibrated life; the risk grows once age passes it.
    `risk` scales the whole probability (0 switches retirements off) and `tyre_weight` only
    the tyre part (0 ignores tyre age).
    """
    used = np.asarray(tyre_age, dtype=np.float64) * wear / np.maximum(1.0, tyre_life_laps)
    tyre = 1.0 + tyre_weight * np.maximum(0.0, used - 1.0)
    return np.minimum(0.25, BASE_DNF_PER_LAP * risk * tyre)
