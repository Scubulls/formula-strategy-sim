"""Fastest way to the flag on dry tyres, by backward induction over laps.

For every lap, compound, tyre age and set of used compounds it gives the seconds a stop on that
lap saves on tyres over the rest of the race. A stop pays off when that beats the pit-lane loss,
which makes stops under a safety car, late stops and the two-compound rule one decision.
"""

from __future__ import annotations

import numpy as np

from f1_data_pipeline.schemas import CompoundModel

DRY = ("SOFT", "MEDIUM", "HARD")
RULE_WAIVED = 7  # every dry compound counted as used: the rule is met or the race was wet
MIN_LAPS_AFTER_STOP = 2
_ILLEGAL = 1000.0
# 90% of real stints ended before about twice the calibrated life; the fit says nothing beyond it
LONGEST_STINT_LIVES = 2.0
_UNKNOWN_COST = 0.15


def tyre_cost(model: CompoundModel, age: np.ndarray, wear: float = 1.0) -> np.ndarray:
    """Seconds lost per lap against a fresh reference tyre."""
    beyond = np.maximum(0.0, age - LONGEST_STINT_LIVES * model.cliff_start_lap)
    return (
        model.base_offset_sec
        + model.linear_deg_sec_per_lap * (age - 1.0)
        + model.quadratic_cliff_sec * np.maximum(0.0, age - model.cliff_start_lap) ** 2
    ) * wear + _UNKNOWN_COST * beyond


class PitPlan:
    """Lookup tables for one race: `gain[lap, compound, age, used]` and `choice[lap, used]`."""

    def __init__(
        self,
        models: list[CompoundModel],
        available: list[str],
        total_laps: int,
        green_loss: float,
        wear: float = 1.0,
    ) -> None:
        self.max_age = total_laps + 60
        ages = np.arange(self.max_age + 1, dtype=np.float64)
        cost = np.stack([tyre_cost(m, np.maximum(ages, 1.0), wear) for m in models])
        options = [i for i, c in enumerate(DRY) if c in available] or list(range(len(DRY)))
        legal = np.array([bin(mask).count("1") >= 2 for mask in range(8)])

        shape = (total_laps + 2, len(DRY), self.max_age + 1, 8)
        self.gain = np.full(shape, -np.inf)
        self.choice = np.full((total_laps + 2, 8), options[0], dtype=np.int64)
        value = np.broadcast_to(np.where(legal, 0.0, _ILLEGAL), shape[1:]).copy()
        for lap in range(total_laps, 0, -1):
            older = np.minimum(np.arange(self.max_age + 1) + 1, self.max_age)
            stay = value[:, older, :]
            fresh = np.stack(
                [[value[c, 1, mask | 1 << c] for mask in range(8)] for c in options]
            )
            self.choice[lap] = np.array(options)[np.argmin(fresh, axis=0)]
            best = stay
            if total_laps - lap >= MIN_LAPS_AFTER_STOP:
                self.gain[lap] = stay - fresh.min(axis=0)
                best = np.minimum(stay, fresh.min(axis=0) + green_loss)
            value = cost[:, :, None] + best
